#!/usr/bin/python
# -*- coding: utf-8 -*-
# Compatible con Python 2.6+ (servidores legacy) y 3.x: sin format() automático ni comprensiones de dict/set.
"""Permisos en carpetas con ACL (opción 6 y limpieza al eliminar cuentas, opción 4).

Solo agrega o quita entradas ACL de UN usuario o grupo. Nunca cambia dueño, grupo ni modo, ni toca
entradas ACL que no haya puesto esta opción (las registra en <registro>/<u|g>_<nombre>.json).

  accion=otorgar      -> setfacl -m (y con recursivo: -R -P y ACL por defecto en las subcarpetas).
                         Da además paso (--x) por las carpetas superiores que no lo permitan.
  accion=quitar       -> quita solo lo que esta opción concedió (según el registro).
  accion=quitar_todo  -> quita todo lo registrado (al eliminar la cuenta).

Nada falla el job por una carpeta: cada una devuelve resultado y detalle para el informe.
"""
import grp
import json
import os
import platform
import pwd
import stat
import time

from ansible.module_utils.basic import AnsibleModule

MAX_ARCHIVOS = 200000   # revisión de ejecutables de root: más que esto se omite por seguridad
LOTE = 200              # carpetas por llamada a setfacl -d


def _bajo(ruta, base):
    base = base.rstrip('/') or '/'
    return ruta == base or ruta.startswith(base + '/')


def validar_ruta(ruta, permiso, p):
    """Mismas reglas que el portal y preparar.yml (defensa en profundidad). Devuelve motivo o ''."""
    partes = [x for x in ruta.split('/') if x]
    if not ruta.startswith('/') or len(partes) < 2:
        return 'La ruta debe ser absoluta y tener al menos dos niveles (por ejemplo /app/logs).'
    for x in partes:
        if x in ('.', '..') or x.startswith('.'):
            return 'No se permiten carpetas ocultas ni . / .. en la ruta.'
    for b in p['prohibidas']:
        if _bajo(ruta, b):
            return 'Carpeta prohibida (' + b + '): dar acceso ahí permite llegar a root o leer secretos.'
    for b in p['homes']:
        if len(partes) == len([x for x in b.split('/') if x]) + 1 and _bajo(ruta, b):
            return 'Es el home completo de una persona: pida una subcarpeta.'
    if permiso != 'lectura':
        for b in p['solo_lectura']:
            if _bajo(ruta, b):
                return b + ' solo admite lectura.'
    return ''


class Acl(object):
    def __init__(self, module):
        self.m = module
        p = module.params
        self.p = p
        self.tipo = p['tipo']                       # usuario | grupo
        self.nombre = p['nombre']
        self.corto = 'u' if self.tipo == 'usuario' else 'g'
        self.largo = 'user' if self.tipo == 'usuario' else 'group'
        self.check = module.check_mode
        self.registro_archivo = os.path.join(p['registro'], self.corto + '_' + self.nombre + '.json')
        self.cambio = False

    # ---------------------------------------------------------------- utilidades
    def run(self, args):
        rc, out, err = self.m.run_command(args)
        return rc, out, err

    def entradas(self, ruta):
        """Entradas ACL de este usuario/grupo en la carpeta (acceso y por defecto)."""
        rc, out, err = self.run(['getfacl', '-cp', '--', ruta])
        if rc != 0:
            return []
        r = []
        for linea in out.splitlines():
            e = linea.split('#')[0].strip()
            if e.startswith(self.largo + ':' + self.nombre + ':') or e.startswith('default:' + self.largo + ':' + self.nombre + ':'):
                r.append(e)
        return r

    def leer_registro(self):
        try:
            f = open(self.registro_archivo)
            try:
                return json.load(f)
            finally:
                f.close()
        except (IOError, OSError, ValueError):
            return {}

    def guardar_registro(self, reg):
        if self.check:
            return
        d = self.p['registro']
        if not os.path.isdir(d):
            os.makedirs(d, 448)   # 0700
        if not reg:
            if os.path.exists(self.registro_archivo):
                os.remove(self.registro_archivo)
            return
        tmp = self.registro_archivo + '.tmp'
        f = open(tmp, 'w')
        try:
            json.dump(reg, f, indent=1, sort_keys=True)
        finally:
            f.close()
        os.chmod(tmp, 384)        # 0600
        os.rename(tmp, self.registro_archivo)

    def existe_sujeto(self):
        try:
            if self.tipo == 'usuario':
                pwd.getpwnam(self.nombre)
            else:
                grp.getgrnam(self.nombre)
            return True
        except KeyError:
            return False

    def tiene_paso(self, carpeta):
        """True si el usuario/grupo ya puede atravesar la carpeta sin tocarla."""
        st = os.stat(carpeta)
        if st.st_mode & stat.S_IXOTH:
            return True
        if self.tipo == 'usuario':
            pw = pwd.getpwnam(self.nombre)
            if st.st_uid == pw.pw_uid:
                return bool(st.st_mode & stat.S_IXUSR)
            gids = [pw.pw_gid] + [g.gr_gid for g in grp.getgrall() if self.nombre in g.gr_mem]
            if st.st_gid in gids and st.st_mode & stat.S_IXGRP:
                return True
        else:
            if st.st_gid == grp.getgrnam(self.nombre).gr_gid and st.st_mode & stat.S_IXGRP:
                return True
        for e in self.entradas(carpeta):
            if not e.startswith('default:'):
                return 'x' in e.split(':')[-1]
        return False

    def peligro_escritura(self, ruta, recursivo):
        """Archivos de root ejecutables o con enlaces duros: con escritura se podría llegar a root."""
        dev = os.lstat(ruta).st_dev
        vistos = [0]

        def revisar(d, nombres):
            for n in nombres:
                f = os.path.join(d, n)
                vistos[0] += 1
                try:
                    st = os.lstat(f)
                except OSError:
                    continue
                if stat.S_ISREG(st.st_mode) and st.st_uid == 0:
                    if st.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
                        return 'contiene programas o scripts de root (por ejemplo ' + f + ')'
                    if st.st_nlink > 1:
                        return 'contiene archivos de root con enlaces duros (por ejemplo ' + f + ')'
            return ''

        if not recursivo:
            try:
                return revisar(ruta, os.listdir(ruta))
            except OSError:
                return ''
        for d, subdirs, archivos in os.walk(ruta):
            # no cruzar a otros sistemas de archivos
            subdirs[:] = [s for s in subdirs if os.lstat(os.path.join(d, s)).st_dev == dev]
            r = revisar(d, archivos)
            if r:
                return r
            if vistos[0] > MAX_ARCHIVOS:
                return 'tiene más de ' + str(MAX_ARCHIVOS) + ' archivos: no se pudo revisar completa'
        return ''

    def entradas_ajenas(self, ruta, recursivo, propias):
        """Entradas de este sujeto que no puso esta opción (en la carpeta o, con recursivo, debajo)."""
        if propias:
            return ''
        if not recursivo:
            return ruta if self.entradas(ruta) else ''
        rc, out, err = self.run(['getfacl', '-R', '-P', '-p', '--', ruta])
        actual = ''
        for linea in out.splitlines():
            if linea.startswith('# file: '):
                actual = linea[8:]
                continue
            e = linea.split('#')[0].strip()
            if e.startswith(self.largo + ':' + self.nombre + ':') or e.startswith('default:' + self.largo + ':' + self.nombre + ':'):
                return actual
        return ''

    def subcarpetas(self, ruta):
        dev = os.lstat(ruta).st_dev
        r = []
        for d, subdirs, archivos in os.walk(ruta):
            subdirs[:] = [s for s in subdirs if os.lstat(os.path.join(d, s)).st_dev == dev]
            r.append(d)
        return r

    def setfacl_dirs(self, opcion, spec, dirs):
        for i in range(0, len(dirs), LOTE):
            rc, out, err = self.run(['setfacl', '-d', opcion, spec, '--'] + dirs[i:i + LOTE])
            if rc != 0:
                return err.strip()
        return ''

    # ---------------------------------------------------------------- acciones
    def otorgar(self, c, reg):
        ruta, permiso = c['ruta'], c['permiso']
        recursivo = self.p['recursivo']
        perm = self.p['permisos'][permiso]
        spec = self.corto + ':' + self.nombre + ':' + perm
        r = {'ruta': ruta, 'permiso': permiso, 'antes': ', '.join(self.entradas(ruta)), 'padres': ''}
        propias = ruta in reg
        previo = reg.get(ruta, {}).get('permiso', '')
        ajena = self.entradas_ajenas(ruta, recursivo, propias)
        if ajena:
            r.update(resultado='OMITIDA', detalle='Ya tiene permisos ACL propios en ' + ajena +
                     ' que no puso esta opción: no se modifican. Revíselo con un administrador.')
            return r
        if permiso == 'escritura':
            peligro = self.peligro_escritura(ruta, recursivo)
            if peligro:
                r.update(resultado='OMITIDA', detalle='No se da escritura: la carpeta ' + peligro +
                         '. Con escritura se podría llegar a root.')
                return r
        if self.check:
            r.update(resultado='APLICADA', detalle='Simulación: se aplicaría ' + spec + (' (con subcarpetas)' if recursivo else ''),
                     despues=r['antes'])
            return r
        # 1) La carpeta: también sirve para saber si el sistema de archivos admite ACL.
        rc, out, err = self.run(['setfacl', '-m', spec, '--', ruta])
        if rc != 0:
            if 'not supported' in err.lower() or 'no soportad' in err.lower():
                r.update(resultado='SIN SOPORTE ACL', detalle='El sistema de archivos de esta carpeta no admite ACL '
                         '(montado sin «acl» o tipo sin ACL). No se cambió nada.')
            else:
                r.update(resultado='ERROR', detalle='setfacl: ' + err.strip()[:300])
            return r
        self.cambio = True
        error = ''
        if recursivo:
            rc, out, err = self.run(['setfacl', '-R', '-P', '-m', spec, '--', ruta])
            if rc != 0:
                error = err.strip()[:300]
            error = error or self.setfacl_dirs('-m', spec, self.subcarpetas(ruta))
        # 2) Paso por las carpetas superiores (solo --x, y solo si hoy no lo tiene).
        padres = []
        actual = os.path.dirname(ruta)
        while actual not in ('/', ''):
            if not self.tiene_paso(actual):
                rc, out, err = self.run(['setfacl', '-m', self.corto + ':' + self.nombre + ':x', '--', actual])
                if rc == 0:
                    padres.append(actual)
            actual = os.path.dirname(actual)
        padres.reverse()
        previos = reg.get(ruta, {}).get('padres', [])
        reg[ruta] = {'permiso': permiso, 'recursivo': recursivo, 'padres': sorted(set(previos + padres)),
                     'fecha': time.strftime('%Y-%m-%d %H:%M:%S'), 'ticket': self.p['ticket']}
        r['padres'] = ', '.join(padres)
        r['despues'] = ', '.join(self.entradas(ruta))
        if error:
            r.update(resultado='ERROR', detalle='Se aplicó en la carpeta, pero falló en parte de su contenido: ' + error)
        else:
            r.update(resultado='APLICADA', detalle=('Actualizada (antes: ' + previo + '). ' if propias else '')
                     + perm + (' en la carpeta, su contenido y lo que se cree después' if recursivo else ' solo en la carpeta')
                     + ('. Paso (--x) agregado en: ' + ', '.join(padres) if padres else ''))
        return r

    def quitar(self, ruta, reg):
        r = {'ruta': ruta, 'permiso': reg.get(ruta, {}).get('permiso', ''), 'antes': ', '.join(self.entradas(ruta)), 'padres': ''}
        if ruta not in reg:
            r.update(resultado='OMITIDA', detalle='Esta opción no concedió permisos aquí: no se tocan permisos que no puso.',
                     despues=r['antes'])
            return r
        if not os.path.isdir(ruta) or os.path.islink(ruta):
            del reg[ruta]
            r.update(resultado='QUITADA', detalle='La carpeta ya no existe: se borró del registro.', despues='')
            return r
        dato = reg[ruta]
        if self.check:
            r.update(resultado='QUITADA', detalle='Simulación: se quitarían los permisos de ' + self.nombre, despues=r['antes'])
            return r
        spec = self.corto + ':' + self.nombre
        errores = []
        if dato.get('recursivo'):
            rc, out, err = self.run(['setfacl', '-R', '-P', '-x', spec, '--', ruta])
            if rc != 0 and err.strip():
                errores.append(err.strip())
            e = self.setfacl_dirs('-x', spec, self.subcarpetas(ruta))
            if e:
                errores.append(e)
        else:
            rc, out, err = self.run(['setfacl', '-x', spec, '--', ruta])
            if rc != 0 and err.strip():
                errores.append(err.strip())
            self.setfacl_dirs('-x', spec, [ruta])
        self.cambio = True
        # Paso por carpetas superiores: solo si ninguna otra carpeta registrada lo necesita.
        quedan = [x for x in reg if x != ruta]
        quitados = []
        for padre in dato.get('padres', []):
            if any(padre in reg[x].get('padres', []) for x in quedan):
                continue
            necesitan = [x for x in quedan if _bajo(x, padre)]
            if necesitan:   # otra carpeta registrada aún necesita este paso: el registro pasa a ella
                reg[necesitan[0]]['padres'] = sorted(set(reg[necesitan[0]].get('padres', []) + [padre]))
                continue
            ent = [e for e in self.entradas(padre) if not e.startswith('default:')]
            if ent and ent[0].split(':')[-1] == '--x':
                rc, out, err = self.run(['setfacl', '-x', spec, '--', padre])
                if rc == 0:
                    quitados.append(padre)
        del reg[ruta]
        r['padres'] = ', '.join(quitados)
        r['despues'] = ', '.join(self.entradas(ruta))
        if errores:
            r.update(resultado='ERROR', detalle='No se pudo quitar todo: ' + ' | '.join(errores)[:300])
        else:
            r.update(resultado='QUITADA', detalle='Se quitaron los permisos ACL de ' + self.nombre
                     + ('. También el paso por: ' + ', '.join(quitados) if quitados else ''))
        return r


def main():
    module = AnsibleModule(
        argument_spec=dict(
            accion=dict(type='str', required=True, choices=['otorgar', 'quitar', 'quitar_todo']),
            tipo=dict(type='str', required=True, choices=['usuario', 'grupo']),
            nombre=dict(type='str', required=True),
            carpetas=dict(type='list', default=[]),
            recursivo=dict(type='bool', default=True),
            permisos=dict(type='dict', default={}),
            prohibidas=dict(type='list', default=[]),
            solo_lectura=dict(type='list', default=[]),
            homes=dict(type='list', default=[]),
            registro=dict(type='str', required=True),
            ticket=dict(type='str', default=''),
        ),
        supports_check_mode=True,
    )
    p = module.params
    a = Acl(module)
    resultados = []
    carpetas = p['carpetas']

    def todas(resultado, detalle):
        for c in carpetas:
            resultados.append({'ruta': c['ruta'], 'permiso': c.get('permiso', ''), 'resultado': resultado,
                               'detalle': detalle, 'antes': '', 'despues': '', 'padres': ''})
        module.exit_json(changed=False, resultados=resultados)

    if platform.system() != 'Linux':
        todas('SIN SOPORTE ACL', 'Esta opción solo trabaja en Linux (' + platform.system() + ' usa otro tipo de ACL).')
    if not module.get_bin_path('setfacl') or not module.get_bin_path('getfacl'):
        todas('SIN SOPORTE ACL', 'No están instalados setfacl/getfacl (paquete acl). No se cambió nada.')

    reg = a.leer_registro()
    if p['accion'] == 'quitar_todo':
        carpetas = [{'ruta': x} for x in sorted(reg)]
        if not carpetas:
            module.exit_json(changed=False, resultados=[])
    elif not a.existe_sujeto():
        todas('NO EXISTE', 'No existe ' + ('la cuenta ' if p['tipo'] == 'usuario' else 'el grupo ') + p['nombre']
              + ' en este servidor: no se cambió nada.')

    for c in carpetas:
        ruta = c['ruta'].rstrip('/') or '/'
        permiso = c.get('permiso', '')
        motivo = '' if p['accion'] == 'quitar_todo' else validar_ruta(ruta, permiso, p)
        base = {'ruta': ruta, 'permiso': permiso, 'antes': '', 'despues': '', 'padres': ''}
        if motivo:
            base.update(resultado='OMITIDA', detalle=motivo)
            resultados.append(base)
            continue
        if p['accion'] == 'otorgar':
            if not os.path.lexists(ruta):
                base.update(resultado='NO EXISTE', detalle='La carpeta no existe en este servidor.')
            elif not os.path.isdir(ruta) or os.path.islink(ruta):
                base.update(resultado='OMITIDA', detalle='No es una carpeta (o es un enlace simbólico).')
            elif os.path.realpath(ruta) != ruta:
                base.update(resultado='OMITIDA', detalle='La ruta pasa por un enlace simbólico (la real es '
                            + os.path.realpath(ruta) + '): pida la ruta real.')
            else:
                base = a.otorgar(dict(c, ruta=ruta), reg)
        else:
            base = a.quitar(ruta, reg)
        base.setdefault('despues', base.get('antes', ''))
        resultados.append(base)

    if a.cambio:
        a.guardar_registro(reg)
    module.exit_json(changed=a.cambio, resultados=resultados)


if __name__ == '__main__':
    main()
