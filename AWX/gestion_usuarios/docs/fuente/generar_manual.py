#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Genera docs/Manual_de_Uso.pdf: guía para gestionar usuarios desde el portal
(https://portalinfra.colcomercio.com.co). No describe el uso directo de AWX.

Reutiliza estilos y la tabla de perfiles de generar_arquitectura.py, y lee las cuentas
críticas y de servicio de vars/comunes.yml, los perfiles y los catálogos, para no repetir datos.

Uso:  python3 -B docs/fuente/generar_manual.py   (requiere reportlab)
"""
import glob
import html
import importlib.util
import os
import re
import sys
import unicodedata

import yaml

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer

sys.dont_write_bytecode = True
AQUI = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('arq', os.path.join(AQUI, 'generar_arquitectura.py'))
arq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(arq)
P, tabla, nota, Flujo = arq.P, arq.tabla, arq.nota, arq.Flujo
SALIDA = os.path.join(arq.RAIZ, 'docs', 'Manual_de_Uso.pdf')
COMUNES = yaml.safe_load(open(os.path.join(arq.RAIZ, 'vars', 'comunes.yml'), encoding='utf-8'))
PERFILES = yaml.safe_load(open(os.path.join(arq.RAIZ, 'vars', 'perfiles.yml'), encoding='utf-8'))

URL = 'https://portalinfra.colcomercio.com.co'
UID = COMUNES['uid_minimo_humano']
PROTEGIDAS = COMUNES['usuarios_protegidos']
SERVICIO = COMUNES['cuentas_servicio']

# Colores de las columnas de resultado
DETIENE = '<font color="#B3261E"><b>NO SE LANZA</b></font>'
OMITE = '<font color="#8A5A00"><b>SE OMITE</b></font>'
APLICA = '<font color="#1E6B3A"><b>SE APLICA</b></font>'
APRUEBA = '<font color="#8A5A00"><b>PIDE APROBACIÓN</b></font>'


def m(texto):
    return '<font name="Mono" size="7.6">%s</font>' % html.escape(texto)


def b(texto):
    """Nombre de un botón, opción o campo del portal, tal como se ve en pantalla."""
    return '<b>«%s»</b>' % texto


# ---------------------------------------------------------------------------
# 1. Cómo funciona
# ---------------------------------------------------------------------------
def portada():
    return [
        P('En pocas palabras', 'h1'),
        P('Usted no entra a los servidores. En el <b>Portal de Infraestructura</b>, módulo <b>Gestión Usuarios</b>, elige qué hacer, llena un formulario, lo '
          '<b>simula</b> para que el portal revise que todo esté bien y lo <b>lanza</b>. AWX hace el trabajo en todos los servidores '
          'que indicó y al final usted descarga desde el mismo portal un <b>informe en Excel</b> con cómo quedó cada cuenta.'),
        Spacer(1, 3),
        Flujo([('1. Ingresar', 'usuario y clave\nde AWX'), ('2. Elegir', 'crear, cambiar,\nforzar, bloquear…'),
               ('3. Llenar', 'servidores, cuentas\ny opciones'), ('4. Simular', 'el portal revisa\ntodo antes'),
               ('5. Lanzar', 'se ejecuta con\nsu usuario'), ('6. Descargar', 'el informe\ndel cambio')],
              pies={3: 'Si algo está mal:\nno deja lanzar', 4: 'Cuentas críticas:\nespera aprobación'}),
        P('La regla de oro', 'h1'),
        nota('<b>Primero se valida todo, después se cambia.</b> El portal no deja lanzar hasta que la simulación diga '
             '<b>«Listo para lanzar»</b>. Y ya lanzado, si una validación falla en el servidor, el trabajo termina con el mensaje '
             '<i>"No se modificó ningún servidor"</i>: ningún servidor queda a medias. Corrija lo que dice el mensaje y vuelva a lanzar.'),
        Spacer(1, 6),
        P('Qué opción usar', 'h1'),
        P('El menú de la izquierda del módulo Gestión Usuarios muestra solo las operaciones que su usuario de AWX puede ejecutar.'),
        tabla(['Quiero…', 'Opción del portal', '¿Pide aprobación?'], [
            ['Crear una cuenta que entra con contraseña', b('Crear cuentas') + ' → Acceso ' + b('Con contraseña'), 'No'],
            ['Crear una cuenta que entra con llave SSH (PuTTY)', b('Crear cuentas') + ' → Acceso ' + b('Con llave SSH'), 'No'],
            ['Crear todo un equipo (QA, JDA, OIM, soporte…)', b('Crear cuentas') + ' → Usuarios ' + b('Desde catálogo'), 'No'],
            ['Darle o cambiarle el perfil (sudo) a una cuenta que ya existe', b('Crear cuentas') + ' con '
             + b('Actualizar usuarios que ya existen') + ' marcado', 'No'],
            ['Dar a alguien un permiso sudo puntual que ningún perfil tiene', b('Crear cuentas') + ' → ' + b('Permisos explícitos'), 'No'],
            ['Crear un equipo y dejar a los que ya existían con la misma contraseña temporal (y desbloqueados)',
             b('Crear cuentas') + ' con ' + b('Asignar esta contraseña también a las cuentas que ya existen'), 'No'],
            ['Poner una contraseña nueva', b('Cambiar contraseña'), 'Solo con cuentas críticas'],
            ['Obligar a cambiar la contraseña sin cambiarla yo (uno, un catálogo o todos)', b('Forzar cambio'), 'Solo con cuentas críticas'],
            ['Bloquear, reactivar o eliminar una cuenta', b('Bloquear o eliminar'), 'Solo con cuentas críticas'],
            ['Dar o quitar acceso de lectura, ejecución o escritura a una carpeta', b('Permisos en carpetas'), 'Siempre'],
            ['Revisar cómo están las cuentas (no cambia nada)', b('Auditoría'), 'No'],
        ], [0.42, 0.38, 0.20]),
        Spacer(1, 3),
        nota('<b>Cuentas críticas</b> son root, tux, pos y las demás que el proyecto protege (lista completa en «Cuándo se pide '
             'aprobación»). Si las incluye, la simulación avisa <i>"Requerirá aprobación en AWX"</i> y, ya lanzado, el trabajo espera '
             'a que un aprobador lo acepte.'),
        PageBreak(),
    ]


# ---------------------------------------------------------------------------
# 2. Ingreso y pantalla
# ---------------------------------------------------------------------------
def ingreso():
    return [
        P('Ingresar al portal', 'h1'),
        tabla(['Paso', 'Qué hacer'], [
            ['1. Abrir', 'En el navegador: <b>%s</b>. Si aparece una advertencia de certificado, acéptela: por ahora el sitio usa un '
             'certificado propio (autofirmado).' % URL],
            ['2. Iniciar sesión', 'Con su <b>usuario y contraseña de AWX</b>. El portal no tiene usuarios propios ni guarda su contraseña.'],
            ['3. Revisar la franja superior', 'En rojo: <b>«MODO REAL · Lanzar ejecuta la plantilla en AWX con su usuario»</b>. Todo lo que '
             'lance queda a su nombre en AWX y en el registro del portal.'],
            ['4. Elegir el módulo', 'Al entrar aparece el <b>Inicio</b> con los módulos del portal. Pulse ' + b('Gestión Usuarios') + '. '
             'Solo aparecen los módulos que su usuario de AWX tiene permitidos; si falta uno, pídalo a un administrador. Para volver al inicio, '
             'pulse «Portal de Infraestructura» arriba a la izquierda.'],
            ['5. Salir', 'Botón ' + b('Salir') + ' (arriba a la derecha). La sesión también se cierra sola tras <b>30 minutos</b> sin uso; '
             'al volver a entrar sigue en la misma operación y conserva lo que había diligenciado (las contraseñas se vuelven a escribir). Los '
             'trabajos lanzados antes ya no se pueden seguir desde el portal (ver Preguntas frecuentes).'],
        ], [0.22, 0.78]),
        Spacer(1, 6),
        P('Las partes de la pantalla', 'h1'),
        tabla(['Zona', 'Qué tiene'], [
            ['<b>Menú (izquierda)</b>', 'Las operaciones: Crear cuentas, Cambiar contraseña, Forzar cambio, Bloquear o eliminar, Permisos en carpetas y Auditoría. '
             'Solo aparecen las operaciones que su usuario de AWX puede ejecutar; si falta una, pídala a un administrador.'],
            ['<b>Formulario (centro)</b>', 'Siempre empieza con <b>Solicitud</b> (ticket) y <b>Servidores</b>; después vienen los campos de la '
             'operación elegida. <b>Cada operación guarda lo suyo</b>: los servidores, el ticket y los datos que llene en Cambiar contraseña '
             'no aparecen en Crear cuentas ni en las demás, y siguen ahí si vuelve a esa operación.'],
            ['<b>Vista previa (derecha)</b>', 'Botones ' + b('Simular') + ', ' + b('Limpiar') + ' (borra lo diligenciado en todas las operaciones) y '
             + b('Lanzar en AWX') + ', que solo se habilita cuando la simulación queda «Listo para lanzar».'],
            ['<b>Lanzados en esta sesión</b>', 'Debajo de la vista previa: cada trabajo lanzado, su avance paso a paso, los informes para '
             'descargar y, al crear con llave, las llaves. ' + b('Contraer todos') + ' los pliega.'],
        ], [0.25, 0.75]),
        Spacer(1, 6),
        P('Campos que aparecen en todas las operaciones', 'h2'),
        tabla(['Campo', 'Qué poner', 'Ejemplo'], [
            ['Ticket o justificación', 'Número de ticket y una frase de por qué. Queda en el informe del cambio; si hay cuentas críticas, '
             'es lo primero que lee quien aprueba.', 'REQ-1234 alta de soporte JDA'],
            ['Servidores', 'Escriba en el buscador parte del nombre, la IP o el grupo. En cada resultado: ' + b('Incluir') + ' o '
             + b('Excluir') + '. <b>Para elegir varios a la vez</b>, márquelos con la casilla (o con clic en la fila), puede buscar otra '
             'cosa y seguir marcando, y al final pulse ' + b('Incluir marcados') + ' (o ' + b('Excluir marcados') + '); '
             + b('Marcar los N visibles') + ' marca todos los resultados de la búsqueda. Los grupos se marcan con un ícono de carpeta y '
             'dicen cuántos servidores tienen. Lo elegido queda como etiquetas (las excluidas en rojo, "sin …"); la × de cada etiqueta la '
             'quita. Debajo, el desplegable muestra la lista final de servidores con su IP y un filtro.',
             'Buscar 10.181.5., marcar tres servidores e Incluir marcados'],
            ['Usuario(s)', 'En Cambiar, Forzar y Bloquear: escriba cada cuenta y pulse Enter o coma. Las cuentas críticas se ven en rojo.',
             'jperez, mgomez'],
        ], [0.20, 0.56, 0.24]),
        Spacer(1, 3),
        nota('No se puede elegir localhost. Si un servidor no aparece en el buscador, no está en el inventario de gestión de usuarios: '
             'pida a un administrador que lo agregue.'),
        PageBreak(),
    ]


# ---------------------------------------------------------------------------
# 3. Operaciones
# ---------------------------------------------------------------------------
def operaciones():
    defecto = PERFILES['perfil_por_defecto']
    return [
        P('Crear cuentas', 'h1'),
        P('Crea cuentas nuevas y, si lo marca, actualiza las que ya existen (grupos, perfil y llave). <b>No pide aprobación.</b>'),
        tabla(['Sección y campo', 'Qué hacer'], [
            ['<b>Acceso</b>: ' + b('Con contraseña') + ' / ' + b('Con llave SSH'),
             'Con contraseña: la persona entra con una contraseña temporal. Con llave: entra con su llave SSH del almacén (se reutiliza '
             'si ya tiene una) y la cuenta no tiene contraseña. Algunos perfiles solo funcionan con contraseña y se bloquean con llave.'],
            ['Contraseña inicial y Confirmar', 'Solo con contraseña. La reciben las cuentas nuevas (y las que ya existen si marca la '
             'opción de abajo). Debajo, el portal indica si cumple la longitud mínima y si coincide.'],
            [b('Forzar cambio de contraseña en el primer ingreso'), 'Déjelo marcado en cuentas de personas.'],
            [b('Contraseña sin caducidad'), 'Desmarcada por defecto. Marcada: las cuentas <b>nuevas</b> quedan con contraseña que no caduca y '
             'sin cambio forzado (desactiva «Forzar cambio» y «Asignar esta contraseña…»). <b>No se debe usar para cuentas personales</b>, '
             'únicamente para cuentas de servicio que lo requieran.'],
            [b('Asignar esta contraseña también a las cuentas que ya existen'), 'Desmarcada por defecto. Marcada: a las cuentas que '
             'ya existen se les asigna la misma contraseña, <b>deben cambiarla en el próximo ingreso</b> y <b>se desbloquean</b> '
             '(intentos fallidos, expiración vencida o bloqueo hecho con Bloquear). No se aplica a cuentas de servicio, que se omiten. '
             'Sirve, por ejemplo, para lanzar un catálogo completo: crea a los nuevos y deja a los antiguos con la misma contraseña temporal. '
             'No devuelve el sudo retirado por un bloqueo: para eso marque también Actualizar usuarios que ya existen.'],
            [b('Renovar llave'), 'Solo con llave. <b>Crítica:</b> crea una llave nueva y la anterior deja de funcionar en los servidores '
             'elegidos. Úsela solo por pérdida o robo.'],
            [b('Permitir acceso SSH'), 'Déjelo marcado salvo que la cuenta no deba entrar por SSH.'],
            ['<b>Usuarios</b>: ' + b('Desde catálogo'), 'Elija el catálogo (un equipo ya guardado). La tarjeta muestra su descripción y, en '
             '«Ver las N cuentas», cada persona con su perfil, sus grupos y si solo funciona con contraseña.'],
            ['<b>Usuarios</b>: ' + b('Personas puntuales'), 'Una fila por persona: <b>Usuario</b> (minúsculas), <b>Nombre completo</b> y '
             '<b>Grupo</b> (opcional: reemplaza el grupo primario del perfil). ' + b('+ Agregar persona') + ' suma filas.'],
            ['<b>Perfil y opciones</b>: ' + b('Perfil') + ' / ' + b('Permisos explícitos'),
             'Cómo se da el sudo. <b>Perfil</b> (lo normal): uno de los perfiles del proyecto. <b>Permisos explícitos</b>: usted escribe '
             'los comandos puntuales que la persona necesita; úselo solo si ningún perfil lo cubre (ver «Permisos sudo explícitos»). '
             'Solo con contraseña y si el catálogo no fija el perfil.'],
            [b('Perfil de la cuenta'),
             'Qué puede hacer con sudo y en qué grupos queda. La tarjeta muestra el detalle. Si el catálogo ya define el perfil aparece '
             '<i>"Lo define el catálogo"</i> (con un candado) y la selección no se usa. Por defecto: %s (sin sudo).' % defecto],
            [b('Grupos secundarios'), 'Opcional, separados por coma. Se suman a los que da el perfil. No se aceptan grupos privilegiados '
             '(%s): esos solo los puede dar un perfil.' % ', '.join(COMUNES['grupos_prohibidos'])],
            [b('Actualizar usuarios que ya existen'), 'Marcado: a las cuentas que ya existen se les aplican grupos, perfil y llave; '
             'su contraseña solo cambia si marcó la opción anterior. Sin marcar: no se les aplican grupos ni perfil.'],
        ], [0.32, 0.68]),
        Spacer(1, 6),
        KeepTogether([
            P('Permisos sudo explícitos', 'h2'),
            P('Para permisos puntuales que ningún perfil da. Si varias personas van a necesitar lo mismo, pida que se cree un perfil.'),
            tabla(['Paso', 'Qué hacer'], [
                ['1. ' + b('Permisos explícitos'), 'En Perfil y opciones elija Permisos explícitos.'],
                ['2. Aplicar a', b('Cada usuario') + ': una regla propia por cuenta (lo normal). ' + b('Un grupo') + ': una sola regla para el '
                 'grupo que escriba; se crea si no existe, los usuarios se agregan a él y <b>todo miembro del grupo</b> recibe los permisos, '
                 'también los que ya estaban. No se aceptan grupos privilegiados ni los de un perfil (soporte, soporte_pys…).'],
                ['3. Comandos', 'Uno por línea, con sus argumentos exactos: ' + m('systemctl restart cups') + ' permite solo eso. Para editar '
                 'un archivo: ' + m('sudoedit /ruta/archivo') + '. Para un log: ' + m('tail -n 500 /var/log/messages') + ' o '
                 + m('journalctl -u cups --no-pager') + '. El desplegable «Cómo escribirlos» tiene ejemplos.'],
                ['4. ' + b('Validar permisos'), '<b>Obligatorio.</b> Cada comando sale en verde (permitido), amarillo (permitido, revíselo: '
                 'puede detener servicios o borrar, o un programa que el portal no conoce) o rojo (bloqueado o mal escrito, con el motivo). Si hay una alternativa segura aparece '
                 + b('Usar sugerencia') + ' (por ejemplo vim → sudoedit, systemct restat → systemctl restart). Si un perfil ya da esos permisos, lo indica con ' + b('Usar …')
                 + '. Debajo muestra la regla exacta que se escribirá. Si cambia algo, valide otra vez.'],
                ['5. Simular y lanzar', 'Como siempre. No pide aprobación. sudo pedirá la contraseña de la persona.'],
            ], [0.22, 0.78]),
            nota('Se bloquean shells, su, editores, paginadores, intérpretes, cp, mv, tar, find, chmod, comodines y caracteres de shell: '
                 'todos permiten llegar a root. ' + m('systemctl status') + ' y ' + m('journalctl') + ' van con ' + m('--no-pager') + ', '
                 'porque el paginador abre una shell de root. En las cuentas que ya existen solo se aplican con «Actualizar usuarios que ya '
                 'existen» y reemplazan el sudo de su perfil.'),
        ]),
        Spacer(1, 6),
        P('Cambiar contraseña', 'h1'),
        P('Asigna una contraseña nueva a una o varias cuentas. Pide aprobación solo si incluye cuentas críticas.'),
        tabla(['Campo', 'Qué hacer'], [
            ['Usuario(s)', 'Escriba las cuentas. Si incluye una crítica (root, tux…) aparece un recuadro rojo: escriba <b>CONFIRMAR</b>. '
             'Con cuentas críticas no se permite un objetivo amplio (todos los servidores o comodines).'],
            ['Nueva contraseña y Confirmar', 'La misma para todas las cuentas de la solicitud.'],
            [b('Forzar cambio en el próximo inicio de sesión'), 'Recomendado en cuentas de personas: la contraseña nueva es temporal.'],
            [b('Contraseña sin caducidad'), 'Solo para cuentas de aplicación. Es incompatible con Forzar cambio: desmarque uno.'],
            [b('Desbloquear la cuenta'), 'Reinicia intentos fallidos, quita una expiración vencida y revierte un bloqueo.'],
        ], [0.32, 0.68]),
        Spacer(1, 3),
        nota('Las cuentas críticas conservan su caducidad y nunca quedan con cambio forzado, aunque lo marque: si root quedara pidiendo '
             'cambio de clave, los procesos que entran con ella se detendrían. La simulación lo avisa.'),
        Spacer(1, 6),
        KeepTogether([
            P('Forzar cambio', 'h1'),
            P('Conserva la contraseña actual y obliga a cambiarla en el próximo ingreso. Pide aprobación solo si la lista de '
              'usuarios puntuales incluye cuentas de aplicación (%s).' % ', '.join(SERVICIO)),
            tabla(['Opción', 'Qué hace'], [
                [b('Usuarios puntuales'), 'Las cuentas que escriba. No acepta cuentas protegidas (root, tux…).'],
                [b('Catálogo'), 'Todas las cuentas del catálogo elegido.'],
                [b('Todas (UID ≥ %d)' % UID), 'Todas las cuentas de personas de cada servidor. Se omiten solas las críticas, las de aplicación, '
                 'las que no tienen contraseña (solo llave o bloqueadas), las expiradas, las que no pueden iniciar sesión y las que ya '
                 'tienen un cambio pendiente. <b>Antes</b>, lance una Auditoría y revise la hoja «Plan forzar cambio contraseña».'],
                [b('Desbloquear también la cuenta'), 'Además del cambio forzado, la desbloquea.'],
            ], [0.30, 0.70]),
        ]),
        Spacer(1, 3),
        nota('Con Catálogo o Todas nunca se pide aprobación: las cuentas críticas y de aplicación se omiten solas y el informe las lista '
             'como OMITIDA con el motivo.'),
        Spacer(1, 6),
        KeepTogether([
            P('Bloquear o eliminar', 'h1'),
            P('Bloquea, reactiva o elimina cuentas. No acepta cuentas protegidas (root, tux…). Pide aprobación solo si incluye cuentas '
              'de aplicación (%s).' % ', '.join(SERVICIO)),
            tabla(['Acción', 'Qué hace'], [
                [b('Bloquear'), 'Impide el ingreso y conserva el home. Es reversible.'],
                [b('Reactivar'), 'Revierte un bloqueo. <b>No</b> devuelve el sudo: vuelva a aplicar el perfil con Crear cuentas y «Actualizar '
                 'usuarios que ya existen».'],
                [b('Eliminar'), 'Borra la cuenta y su home. Con ' + b('Respaldar el home antes de eliminar') + ' (marcado por defecto) el '
                 'home se guarda antes en /var/backups/usuarios_eliminados/ de cada servidor. Hay que escribir <b>CONFIRMAR</b> y, al '
                 'lanzar, el nombre de la primera cuenta. Solo se eliminan cuentas con home en /home o /export/home. Antes de borrarla '
                 'se le quitan los permisos en carpetas que le dio «Permisos en carpetas».'],
            ], [0.20, 0.80]),
        ]),
        Spacer(1, 6),
        KeepTogether([
            P('Permisos en carpetas', 'h1'),
            P('Da o quita acceso a carpetas con <b>ACL</b>: se agrega (o quita) solo la entrada de la persona o del grupo. <b>No cambian el '
              'dueño, el grupo ni los permisos actuales</b> de la carpeta, y no se tocan permisos ACL puestos a mano. '
              '<b>Siempre pide aprobación.</b>'),
            tabla(['Campo', 'Qué hacer'], [
                [b('Otorgar') + ' / ' + b('Quitar'), 'Quitar solo retira lo que haya dado esta opción.'],
                [b('Usuarios') + ' / ' + b('Un grupo'), 'Una o varias cuentas, o un grupo que ya exista (lo reciben todas las personas del grupo).'],
                ['Carpetas', 'Una fila por carpeta: la <b>ruta exacta</b> (por ejemplo ' + m('/micros/interfaces/entrada') + ') y el permiso: '
                 '<b>lectura</b> (ver y leer), <b>ejecucion</b> (leer y ejecutar scripts, sin escribir) o <b>escritura</b> (leer, crear, '
                 'modificar y borrar).'],
                [b('Incluir subcarpetas y lo que se cree después'), 'Marcado por defecto. Si lo desmarca, solo la carpeta.'],
                [b('Validar carpetas'), '<b>Obligatorio.</b> Verde: permitida. Amarillo: revisar (escritura, o un permiso escrito de otra forma, '
                 'con ' + b('Usar sugerencia') + '). Rojo: bloqueada con el motivo.'],
            ], [0.30, 0.70]),
            nota('<b>Se bloquean</b> rutas de un solo nivel (' + m('/app') + '), con comodines, ocultas (' + m('.ssh') + '), las del sistema '
                 '(/etc, /usr, /root, /var/lib, /tmp…) y el home completo de una persona; /var/log solo admite lectura. <b>En cada servidor, '
                 'sin cambiar nada y quedando en el informe</b>: la carpeta o la cuenta no existen, la carpeta no admite ACL (SIN SOPORTE ACL), '
                 'es un enlace, ya tiene permisos ACL puestos a mano para esa persona, o (con escritura) contiene programas de root. Si una '
                 'carpeta de arriba no deja pasar, se le da solo «paso» (entrar, sin ver su contenido). En ' + m('ls -l') + ' una carpeta con '
                 'ACL muestra un «+» al final de los permisos.'),
        ]),
        Spacer(1, 6),
        KeepTogether([
            P('Auditoría', 'h1'),
            P('Solo lectura: revisa las cuentas de los servidores elegidos y genera un Excel. No cambia nada ni pide aprobación. '
              'Es la única opción que entrega una auditoría completa; las demás entregan solo el informe del cambio.'),
            tabla(['Campo', 'Qué poner'], [
                [b('Todas las cuentas'), 'Audita todas las cuentas desde el UID mínimo. Es la revisión general de los servidores.'],
                [b('Cuentas puntuales'), 'Escriba una o varias cuentas (Enter o coma después de cada una): se auditan solo esas, sin importar '
                 'su UID, y el informe agrega la hoja «No encontradas» con los servidores donde no existen. Sirve para revisar a una persona '
                 'o a un equipo.'],
                ['UID mínimo a auditar', 'Solo con Todas las cuentas: %d (cuentas de personas). 0 incluye también las del sistema.' % UID],
                ['Días sin ingreso = inactiva', '90 por defecto: a partir de cuántos días sin entrar una cuenta se marca como inactiva.'],
            ], [0.32, 0.68]),
        ]),
        PageBreak(),
    ]


# ---------------------------------------------------------------------------
# 4. Simular, lanzar, aprobación y resultados
# ---------------------------------------------------------------------------
def simular_lanzar():
    return [
        P('Simular y lanzar', 'h1'),
        tabla(['Paso', 'Qué pasa'], [
            ['1. ' + b('Simular'), 'El portal revisa todo contra los perfiles, catálogos, cuentas protegidas e inventario del proyecto, y '
             'contra lo que AWX acepta. No cambia nada.'],
            ['2. Leer el resultado', '<b>Rojo «No se puede lanzar»</b>: la lista dice qué corregir. <b>Verde «Listo para lanzar»</b>: todo '
             'bien. <b>Amarillo</b>: avisos para leer antes de lanzar (por ejemplo "Requerirá aprobación en AWX", "Actualizar = SI…", '
             '"El objetivo abarca N servidores"). Debajo, la tarjeta resume qué se hará, en cuántos servidores y a nombre de quién, con '
             'los desplegables <b>Servidores</b> y <b>Cuentas</b>, y la petición exacta que se enviaría a AWX.'],
            ['3. ' + b('Lanzar en AWX'), 'Se habilita solo tras una simulación verde. <b>Cualquier cambio en el formulario lo deshabilita</b>: '
             'hay que simular otra vez.'],
            ['4. Confirmar', 'Una ventana repite el resumen y los avisos. Al eliminar cuentas pide además escribir el nombre de la primera. '
             + b('Lanzar') + ' envía el trabajo; ' + b('Cancelar') + ' vuelve al formulario.'],
        ], [0.22, 0.78]),
        Spacer(1, 6),
        P('Cuándo se pide aprobación', 'h1'),
        P('Solo cuando la lista de cuentas escrita incluye <b>cuentas críticas</b>. Crear cuentas y Auditoría nunca piden aprobación; '
          'Forzar cambio con Catálogo o Todas tampoco, porque esas cuentas se omiten solas.'),
        tabla(['Cuentas críticas', 'Cuáles son (vars/comunes.yml)'], [
            ['<b>Protegidas</b>', ', '.join(PROTEGIDAS)],
            ['<b>De aplicación</b>', ', '.join(SERVICIO)],
        ], [0.20, 0.80]),
        Spacer(1, 3),
        tabla(['Qué ve en el portal', 'Qué significa'], [
            ['En la simulación: <i>"Requerirá aprobación en AWX (cuentas críticas: pos)"</i>', 'Se puede lanzar; el trabajo esperará la aprobación.'],
            ['Paso <b>¿Cuentas críticas? (rojo = sí, va a aprobación)</b>: «no requiere aprobación»', 'No hay cuentas críticas: sigue directo.'],
            ['El mismo paso: «requiere aprobación (cuentas críticas)»', 'No es un error: el trabajo pasa a la aprobación.'],
            ['Arriba del trabajo: <b>«esperando aprobación»</b> y <i>"Esperando aprobación en AWX"</i>',
             'Falta que el aprobador acepte. Avísele con el número del trabajo. Si lo rechaza o pasan <b>4 horas</b>, termina sin cambios.'],
        ], [0.50, 0.50]),
        Spacer(1, 6),
        P('Seguir el trabajo y descargar resultados', 'h1'),
        P('En <b>Lanzados en esta sesión</b> cada trabajo muestra su número, la operación, el estado (pendiente, corriendo, exitoso, '
          'fallido…) y sus pasos. Se actualiza solo cada 5 segundos. Al terminar aparecen:'),
        tabla(['Elemento', 'Qué es'], [
            [b('Informe del cambio (Excel)'), 'En Crear, Cambiar, Forzar y Bloquear: <b>un solo informe</b>, con lo que se pidió y lo que '
             'pasó en cada cuenta y servidor, ya verificado (ver «El informe del cambio»).'],
            [b('Informe de auditoría (Excel)'), 'Solo en Auditoría: la revisión completa de las cuentas.'],
            ['Tablas en pantalla', 'En un cambio: <b>Resultado por cuenta y servidor</b> (con la columna Verificado en verde SÍ o rojo NO) '
             'y <b>Servidores</b>. En Auditoría: <b>Cuentas no encontradas</b> (con cuentas puntuales) y <b>Hallazgos de la auditoría</b>. '
             'Muestran las primeras filas; el Excel tiene todo.'],
            ['Resumen de consola', 'Desplegable con el resumen que dejó el trabajo.'],
            ['Errores', 'Si algo falló, los últimos mensajes de error, con el servidor y la tarea.'],
            [b('Abrir en AWX ↗'), 'El mismo trabajo en AWX, por si un administrador necesita el detalle técnico.'],
        ], [0.36, 0.64]),
        Spacer(1, 3),
        nota('<b>Las descargas solo funcionan en la sesión que lanzó el trabajo.</b> Descargue el informe antes de salir o de que la sesión '
             'venza. Si lo pierde, un administrador lo tiene en /data/work/gestion_usuarios/reportes/.'),
        Spacer(1, 6),
        KeepTogether([
            P('Cuentas con llave SSH: descargar las llaves', 'h2'),
            P('Al crear con llave, el trabajo muestra el recuadro <b>Llaves de este job</b>, que distingue las llaves '
              '<b>generadas o renovadas</b> de las que <b>ya existían y se reutilizaron</b>, y el botón ' + b('Descargar llaves (.zip)') + '.'),
            tabla(['Pregunta', 'Respuesta'], [
                ['¿Qué trae el .zip?', 'Una carpeta por persona con su llave privada, la .pub y la <b>.ppk</b> para PuTTY.'],
                ['¿Cómo se entrega?', 'Solo a su dueño y por un canal seguro: contiene la llave <b>privada</b>. No la deje en carpetas compartidas. '
                 'Cada descarga queda registrada.'],
                ['¿Se crea una llave por servidor?', 'No. Cada persona tiene una sola llave para todos los servidores; si ya tiene, se reutiliza.'],
                ['¿Y si la perdió o se la robaron?', 'Crear cuentas con llave y ' + b('Renovar llave') + '. Se reemplaza <b>solo</b> en los '
                 'servidores elegidos; en los demás sigue la anterior.'],
                ['¿Puede usar contraseña?', 'No. Una cuenta con llave no tiene contraseña; si tiene sudo, sudo no le pide clave.'],
            ], [0.30, 0.70]),
        ]),
        PageBreak(),
    ]


# ---------------------------------------------------------------------------
# 5. Cuentas protegidas y ejemplos
# ---------------------------------------------------------------------------
def protecciones():
    personas = [c for c in PROTEGIDAS if c in ('root', 'tux', 'adminso', 'azureuser', 'opc', 'ec2-user', 'cloud-user', 'ubuntu')]
    automat = [c for c in PROTEGIDAS if c in ('ansible_test', 'iacolcoauto', 'awx')]
    sistema = [c for c in PROTEGIDAS if c not in personas + automat]
    return [
        P('Cuentas que el sistema protege', 'h1'),
        P('Hay tres tipos de cuentas que no se tratan como las de una persona. Conocerlos explica casi todos los "no se puede lanzar" '
          'y "se omitió" que verá.'),
        tabla(['Tipo', 'Cuáles son', 'Por qué se protegen'], [
            ['<b>Protegidas</b>', 'Administradoras: %s.<br/>Automatización: %s.<br/>Sistema: %s.'
             % (', '.join(personas), ', '.join(automat), ', '.join(sistema)),
             'Si se tocan por error se puede perder el acceso a los servidores o romper la automatización.'],
            ['<b>De sistema</b>', 'Cualquier cuenta con número de usuario (UID) menor a %d.' % UID,
             'Las usa el sistema operativo o una aplicación, no una persona.'],
            ['<b>De aplicación</b>', 'Lista fija: %s. Tienen UID de persona, pero son de una aplicación.' % ', '.join(SERVICIO),
             'Obligarlas a cambiar la contraseña detendría la aplicación.'],
        ], [0.18, 0.47, 0.35]),
        Spacer(1, 6),
        P('Palabras que verá', 'h2'),
        tabla(['Palabra', 'Qué significa', 'Qué hacer'], [
            [DETIENE, 'La simulación queda en rojo y no deja lanzar; o, si se detecta ya en el servidor, el trabajo termina sin cambiar '
             '<b>ningún</b> servidor.', 'Corregir lo que dice el mensaje y simular de nuevo.'],
            [APRUEBA, 'Se lanza, pero espera a que un aprobador lo acepte.', 'Avisar al aprobador.'],
            [OMITE, 'Esa cuenta se salta y el resto sí se procesa. El informe la lista con el motivo.', 'Nada, si era lo esperado.'],
            [APLICA, 'Se hace el cambio.', '-'],
        ], [0.19, 0.53, 0.28]),
        Spacer(1, 6),
        P('Qué pasa con cada tipo de cuenta, según la operación', 'h2'),
        tabla(['Si pide…', 'Protegida (root, tux…)', 'De aplicación (%s…)' % ', '.join(SERVICIO[:2]), 'De sistema (UID &lt; %d)' % UID,
               'No existe en un servidor'], [
            ['<b>Crear cuentas</b>', DETIENE, 'Se crea o actualiza como cualquier otra (sin aprobación).',
             'Si ya existe y marcó Actualizar o Renovar llave: ' + DETIENE + '. Si no, ' + OMITE + '.', APLICA + ': se crea.'],
            ['<b>Cambiar contraseña</b>', APRUEBA + ', con CONFIRMAR y servidores concretos. Conserva su caducidad.', APRUEBA,
             OMITE, OMITE + ' en ese servidor.'],
            ['<b>Forzar cambio</b>, usuarios puntuales', DETIENE, APRUEBA, OMITE,
             OMITE + '. Si existe pero no tiene contraseña (solo llave o bloqueada): ' + DETIENE + '.'],
            ['<b>Forzar cambio</b>, catálogo o todas', OMITE, OMITE, OMITE, 'Solo se toman las cuentas que existen.'],
            ['<b>Bloquear o eliminar</b>', DETIENE, APRUEBA, OMITE, OMITE + ' en ese servidor.'],
            ['<b>Permisos en carpetas</b>', DETIENE, 'Siempre hay aprobación.', 'Siempre hay aprobación.', 'NO EXISTE en el informe.'],
            ['<b>Auditoría</b>', 'Se revisa.', 'Se revisa.', 'Se revisa si el UID mínimo lo incluye o si la escribió como cuenta puntual.',
             'Con cuentas puntuales: aparece en «Cuentas no encontradas».'],
        ], [0.17, 0.22, 0.20, 0.20, 0.21]),
        Spacer(1, 4),
        nota('<b>Las cuentas de automatización</b> (%s) solo las gestiona un administrador al preparar un servidor nuevo. Ninguna opción del '
             'portal las toca.' % ', '.join(automat)),
        PageBreak(),
    ]


def ejemplos():
    casos = [
        ('Cambiar la clave de pos en un servidor',
         'Cambiar contraseña · Usuario(s): pos · Servidores: srv-pos-01',
         'La simulación queda verde con el aviso <i>"Requerirá aprobación en AWX (cuentas críticas: pos)"</i>. Al lanzar, el paso «¿Cuentas críticas?» queda '
         'en «requiere aprobación» y el trabajo espera. Cuando el aprobador acepta, la clave cambia y el informe queda para descargar.'),
        ('Cambiar la clave de root con «Forzar cambio» marcado',
         'Cambiar contraseña · Usuario(s): root · CONFIRMAR · Servidores: srv-pos-01 · Forzar cambio: marcado',
         'Pide aprobación. La clave de root <b>sí cambia</b>, pero «Forzar cambio» <b>se ignora</b> para root: conserva su caducidad, para '
         'no detener los procesos que entran con ella. El informe lo dice.'),
        ('Cambiar la clave de root en todo un grupo grande',
         'Servidores: el grupo de todos los servidores o un comodín · Usuario(s): root',
         '<b>No se puede lanzar.</b> Para una cuenta protegida hay que indicar servidores concretos y escribir CONFIRMAR, para que un '
         'error no cambie root en todo el parque.'),
        ('Forzar el cambio de contraseña a todo el personal de GEOPOS',
         'Forzar cambio · Todas (UID ≥ %d) · Servidores: grupo GEOPOS' % UID,
         'Se aplica a las cuentas de persona, sin aprobación. Se <b>omiten solas</b>: protegidas, de aplicación (%s), las que solo entran '
         'con llave, sin shell, expiradas y con un cambio ya pendiente. El informe lista a quién se aplicó. <b>Consejo:</b> lance antes '
         'una Auditoría y revise la hoja «Plan forzar cambio contraseña».' % ', '.join(SERVICIO[:2])),
        ('Bloquear a dos personas, pero se coló root',
         'Bloquear o eliminar · Usuario(s): jperez, root · Bloquear',
         '<b>No se puede lanzar</b>: la simulación dice "No se aceptan cuentas críticas: root". Quite root (la × de su etiqueta) y simule de nuevo.'),
        ('Crear a alguien que ya existe en algunos servidores',
         'Crear cuentas · Personas puntuales: jperez · Actualizar usuarios que ya existen: sin marcar',
         'Se crea donde no existe. Donde ya existe <b>se omite</b> y no se toca su contraseña. Marcando Actualizar se le aplican grupos '
         'y perfil, y la contraseña tampoco cambia.'),
    ]
    salida = [P('Ejemplos: qué pasa si…', 'h1'), P('Casos reales para entender las reglas anteriores.')]
    for i, (titulo, pide, pasa) in enumerate(casos, 1):
        salida.append(KeepTogether([
            P('%d. %s' % (i, titulo), 'h2'),
            tabla(['Lo que se llena en el portal', 'Lo que pasa'], [[pide, pasa]], [0.38, 0.62]),
        ]))
    salida.append(PageBreak())
    return salida


# ---------------------------------------------------------------------------
# 6. Perfiles, catálogos y recetas
# ---------------------------------------------------------------------------
def _sin_marcas(texto):
    return html.unescape(re.sub('<[^>]+>', '', texto)).strip()


def clave(texto):
    """Nombre del destino PDF de un título (enlaces del índice y marcadores)."""
    plano = unicodedata.normalize('NFKD', _sin_marcas(texto).lower()).encode('ascii', 'ignore').decode()
    return 's_' + re.sub('[^a-z0-9]+', '_', plano).strip('_')[:60]


def solo_contrasena(nombre):
    p = PERFILES['perfiles'].get(nombre, {})
    return bool(p.get('solo_contrasena')) or ('grupo_sudo' in p and not p.get('sudo_nopasswd'))


def catalogos():
    """Lee vars/catalogos/*.yml: nombre, descripción, usuarios, perfiles, grupos y método."""
    salida = []
    for ruta in sorted(glob.glob(os.path.join(arq.RAIZ, 'vars', 'catalogos', '*.yml'))):
        texto = open(ruta, encoding='utf-8').read()
        datos = yaml.safe_load(texto) or {}
        base = datos.get('catalogo_defaults', {}) or {}
        usuarios = datos.get('usuarios', []) or []
        perfiles = sorted({u.get('perfil', base.get('perfil', '')) for u in usuarios})
        grupos = []
        for x in perfiles:
            p = PERFILES['perfiles'].get(x) or {}
            grupos += ([p['grupo'] + ' (primario)'] if p.get('grupo') else []) + list(p.get('grupos') or [])
        desc = re.search(r'^# Catálogo: (.*?)\.?\s*$', texto, re.M)
        if any(solo_contrasena(x) for x in perfiles if x):
            metodo = 'Solo con contraseña'
        elif re.search(r'Uso recomendado: Método = llave', texto):
            metodo = 'Llave recomendada'
        else:
            metodo = 'Contraseña o llave'
        salida.append({
            'nombre': os.path.basename(ruta)[:-4], 'desc': desc.group(1) if desc else '', 'n': len(usuarios),
            'usuarios': [u['usuario'] for u in usuarios],
            'perfil': ', '.join(x for x in perfiles if x) or 'El que elija en el portal',
            'grupo': ', '.join(dict.fromkeys(grupos)) or 'Uno con el nombre de cada usuario', 'metodo': metodo,
        })
    return salida


def receta(titulo, intro, campos, queda, cuidado):
    return [KeepTogether([
        P(titulo, 'h2'),
        P(intro),
        tabla(['Campo del portal', 'Qué poner'], campos, [0.36, 0.64]),
        Spacer(1, 3),
        tabla(['Qué queda en cada servidor'], [[queda]], [1.0]),
        Spacer(1, 3),
        nota(cuidado),
    ]), Spacer(1, 6)]


def campos_crear(acceso, usuarios, perfil, actualizar, extra=None):
    filas = [['Operación', b('Crear cuentas')],
             ['Ticket o justificación', 'El ticket de la solicitud'],
             ['Servidores', 'Los servidores o grupos donde debe quedar la cuenta'],
             ['Acceso', acceso],
             ['Usuarios', usuarios],
             ['Perfil de la cuenta', perfil],
             ['Actualizar usuarios que ya existen', actualizar]]
    return filas + (extra or [])


CON_CLAVE = (b('Con contraseña') + ', contraseña temporal (se entrega por un canal seguro) y ' + b('Forzar cambio de contraseña en el primer ingreso')
             + ' marcado')


def perfiles():
    perf = PERFILES['perfiles']
    qa, oim, geo = perf['perfil_qa'], perf['perfil_integracion_oim'], perf['perfil_soporte_geopos']
    jda, pys = perf['perfil_soporte_jda'], perf['perfil_soporte_pys_crm']
    cats = {c['nombre']: c for c in catalogos()}
    salida = [
        P('Perfiles y catálogos', 'h1'),
        tabla(['Concepto', 'Qué es', 'Dónde se ve en el portal'], [
            ['<b>Perfil</b>', 'Qué puede hacer la cuenta con sudo (nada, todo o una lista de comandos) y en qué <b>grupos</b> queda: '
             'grupo primario y grupos secundarios que siempre agrega.', 'Crear cuentas → ' + b('Perfil de la cuenta') + ': la tarjeta '
             'muestra sudo, grupos, comandos y prohibidos.'],
            ['<b>Catálogo</b>', 'Un equipo de personas ya guardado en el proyecto, con su perfil. <b>No lleva grupos</b>: los da el perfil.',
             'Crear cuentas → ' + b('Desde catálogo') + ', y Forzar cambio → ' + b('Catálogo') + '.'],
        ], [0.13, 0.50, 0.37]),
        P('Quién manda cuando hay datos repetidos', 'h2'),
        tabla(['Orden', 'Fuente'], [
            ['1', 'El perfil escrito para esa persona dentro del catálogo.'],
            ['2', 'El perfil del catálogo para todo el equipo. Si todo el catálogo lo define, el selector queda bloqueado (candado).'],
            ['3', 'El ' + b('Perfil de la cuenta') + ' que elija en el portal.'],
            ['Grupos', 'Los da el perfil y se <b>suman</b> a los ' + b('Grupos secundarios') + ' que escriba. El <b>Grupo</b> de una persona '
             'puntual reemplaza el grupo primario del perfil.'],
        ], [0.10, 0.90]),
        Spacer(1, 6),
        arq.perfiles_tabla(
            '<b>Contraseña de sudo.</b> Con contraseña, sudo pide la del propio usuario y la recuerda unos 5 minutos. Con llave no la pide, '
            'porque la cuenta no tiene. Si un comando del perfil no existe en un servidor, se omite allí con aviso. Los «prohibidos» evitan '
            'sudo -i, sudo -s o sudo su - por descuido, pero con sudo completo no son una barrera de seguridad. Si el perfil da la regla a un '
            '<b>grupo</b> (perfil_qa: soporte; perfil_soporte_pys_crm: soporte_pys), la recibe todo miembro de ese grupo en el servidor.'),
        Spacer(1, 6),
        P('Catálogos disponibles', 'h2'),
        tabla(['Catálogo', 'Para qué', 'N.º', 'Perfil', 'Grupos (del perfil)', 'Acceso'],
              [[m(c['nombre']), html.escape(c['desc'][:1].upper() + c['desc'][1:]), str(c['n']),
                c['perfil'], html.escape(c['grupo']), c['metodo']] for c in cats.values()],
              [0.19, 0.27, 0.05, 0.20, 0.15, 0.14]),
        Spacer(1, 3),
        nota('<b>Solo con contraseña:</b> los perfiles %s no funcionan con llave: con Acceso «Con llave SSH» el portal los deshabilita '
             'y la simulación no deja lanzar.' % ', '.join(n for n in perf if solo_contrasena(n))),
        PageBreak(),
    ]

    salida += receta(
        'Receta: personal de QA (catálogo soporte_qa)',
        'Crea las %d cuentas de QA con <b>perfil_qa</b>: sudo completo para el grupo <b>%s</b>, sin poder abrir una consola de root.'
        % (cats['soporte_qa']['n'], qa['grupo_sudo']),
        campos_crear(CON_CLAVE, b('Desde catálogo') + ' → <b>soporte_qa</b>', 'Lo define el catálogo (bloqueado: perfil_qa)',
                     'Marcado si algunas ya existen y deben quedar en el grupo %s con este sudo' % qa['grupo_sudo']),
        'Grupo primario <b>%s</b>. Una regla de sudo para todo el grupo (%s): %s excepto %s. Pueden reiniciar servicios y editar '
        'archivos con sudo; no pueden %s, %s, %s ni %s. Un script se ejecuta directo (%s) y para escribir en un archivo de root: %s.'
        % (qa['grupo_sudo'], m('/etc/sudoers.d/grupo_' + qa['grupo_sudo']), m('%%%s ALL=(ALL) ALL' % qa['grupo_sudo']),
           ', '.join(qa['prohibidos']), m('sudo su -'), m('sudo -i'), m('sudo -s'), m('sudo bash'), m('sudo /ruta/script.sh'),
           m('echo x | sudo tee archivo')),
        '<b>Tenga en cuenta:</b> (1) la regla es del <b>grupo</b>: la recibe todo miembro de %s en ese servidor. (2) A una cuenta que ya '
        'existe no se le cambia la contraseña aunque marque Actualizar: use Cambiar contraseña o Forzar cambio con el catálogo soporte_qa.'
        % qa['grupo_sudo'])

    salida += receta(
        'Receta: soporte JDA (catálogo soporte_jda)',
        'Crea al equipo de soporte JDA (%s) con <b>perfil_soporte_jda</b>: firewall, impresoras CUPS (también por web), logs y red, '
        'sin poder volverse root.' % ', '.join(cats['soporte_jda']['usuarios']),
        campos_crear(CON_CLAVE, b('Desde catálogo') + ' → <b>soporte_jda</b>', 'Lo define el catálogo (bloqueado: perfil_soporte_jda)',
                     'Marcado si alguien ya tenía cuenta y debe recibir este perfil'),
        'Grupos <b>%s</b>: sys da la administración de impresoras en la web de CUPS (%s, con el mismo usuario y contraseña del servidor) y '
        'systemd-journal permite %s sin sudo. Con sudo (pide la contraseña del usuario): %s con cualquier argumento; además %s, %s y '
        'arrancar, detener o reiniciar cups. Ejemplos: %s, %s, %s.'
        % (', '.join(jda['grupos']), m('https://IP:631/admin'), m('journalctl'), ', '.join(jda['comandos_libres']),
           m('iptables-save'), m('nft list ruleset'), m('sudo firewall-cmd --permanent --add-port=5740/tcp'),
           m('sudo firewall-cmd --reload'), m('sudo lpadmin -p IMPRESORA01 -E -v socket://IP:9100 -m everywhere')),
        '<b>Tenga en cuenta:</b> (1) %s está prohibido: pasaría órdenes crudas al firewall como root. (2) %s y %s no van con sudo: su '
        'paginador permitiría llegar a root. (3) Si a alguien lo crean como persona puntual, el perfil igual le da los grupos sys y '
        'systemd-journal; sin sys, la web de CUPS responde "Prohibido". (4) Tras crear, la persona debe cerrar sesión y volver a entrar.'
        % (m('firewall-cmd --direct'), m('journalctl'), m('systemctl status')))

    salida += receta(
        'Receta: soporte PyS CRM (perfil_soporte_pys_crm)',
        'Para el equipo de PyS CRM, que administra contenedores y edita archivos del sistema (crontab de root…): sudo completo vía el '
        'grupo <b>%s</b> y grupo <b>docker</b>. No tiene catálogo propio.' % pys['grupo_sudo'],
        campos_crear(CON_CLAVE, b('Personas puntuales') + ': una fila por persona; deje <b>Grupo</b> vacío',
                     '<b>perfil_soporte_pys_crm</b>', 'Marcado si alguien ya tenía cuenta y debe quedar en el grupo %s' % pys['grupo_sudo']),
        'Grupo primario <b>%s</b> (se crea si no existe) y secundario <b>docker</b> (si existe en el servidor). Una regla de sudo para todo '
        'el grupo (%s): todo excepto %s. sudo pide la contraseña del propio usuario.'
        % (pys['grupo'], m('/etc/sudoers.d/grupo_' + pys['grupo_sudo']), ', '.join(pys['prohibidos'])),
        '<b>Tenga en cuenta:</b> (1) el grupo docker <b>equivale a root</b> y con sudo completo también se puede llegar a root (editores, '
        'crontab de root): los prohibidos solo evitan el uso casual. La auditoría marcará docker como grupo privilegiado en estas cuentas; '
        'es lo esperado. (2) Para darle el permiso a alguien más basta agregarlo al grupo %s. (3) Tras crear, la persona debe cerrar sesión '
        'y volver a entrar para tomar los grupos.' % pys['grupo_sudo'])

    salida += receta(
        'Receta: cuenta del conector OIM (catálogo integracion_oim)',
        'Crea <b>%s</b>, la cuenta con la que el conector UNIX de Oracle Identity Manager administra cuentas, en reemplazo de root. '
        'Pruebe primero en <b>un solo servidor</b>.' % ', '.join(cats['integracion_oim']['usuarios']),
        campos_crear(b('Con contraseña') + ': la que usará el conector (se entrega a OIM por un canal seguro). «Forzar cambio» no aplica: '
                     'el catálogo la deja sin caducidad', b('Desde catálogo') + ' → <b>integracion_oim</b>',
                     'Lo define el catálogo (bloqueado: perfil_integracion_oim)',
                     '<b>Sin marcar</b> (es una cuenta de servicio: si ya existe, no se lanza)'),
        'Shell %s, /usr/sbin en el PATH y prompt terminado en %s. Contraseña <b>sin caducidad</b>. sudo <b>sin contraseña</b> (el conector no '
        'responde el prompt de sudo), %s, con cualquier argumento: %s. Solo puede entrar por SSH desde los servidores OIM.'
        % (m('/bin/sh'), m('#'), html.escape(', '.join(oim['defaults'])), ', '.join(oim['comandos_libres'])),
        '<b>Tenga en cuenta:</b> (1) con estos comandos la cuenta <b>equivale a root</b>, como lo exige el conector; queda registrada en el '
        'log de sudo. (2) Es una cuenta de aplicación: cambiar su contraseña pide aprobación y el forzado en bloque nunca la toca. '
        '(3) Verificación en el servidor: %s (Password expires: never) y %s.' % (m('chage -l svc_oim'), m('sudo -l -U svc_oim')))

    salida += [KeepTogether([
        P('Receta: soporte Geopos (perfil_soporte_geopos)', 'h2'),
        P('Para el personal que atiende las cajas y servidores Geopos: maneja los servicios Geopos, consulta logs, procesos, red y disco, '
          'y ejecuta los scripts de rifa y sonido, <b>sin poder volverse root</b>. Se usa con los catálogos soporte_zona_norte y '
          'soporte_zona_centro o con personas puntuales.'),
        tabla(['Campo del portal', 'Qué poner'], campos_crear(
            CON_CLAVE + '; o ' + b('Con llave SSH'),
            b('Desde catálogo') + ' → <b>soporte_zona_norte</b> o <b>soporte_zona_centro</b>; o ' + b('Personas puntuales'),
            'Con catálogo lo define el catálogo; con personas puntuales elija <b>perfil_soporte_geopos</b>',
            'Marcado si alguien ya tiene cuenta y hay que cambiarle el sudo a este perfil (su contraseña no cambia)'), [0.36, 0.64]),
        Spacer(1, 3),
        tabla(['Antes, como root', 'Ahora, con su usuario'], [
            [m('geopos status') + ' (y geopromotion, tomcat6-*)', m('sudo geopos status') + '. Acciones: ' + ', '.join(geo['acciones'])],
            [m('cat /geopos2/rifa/caja_geo>>/dev/ttyUSB0'), m('sudo tee -a /dev/ttyUSB0 < /geopos2/rifa/caja_geo > /dev/null')],
            [m('sh /geopos2/rifa/demonio.sh &'), m('sudo -b sh /geopos2/rifa/demonio.sh') + ' (-b lo deja en segundo plano)'],
            [m('sh /root/demonio-sonido.sh &'), m('sudo -b sh /root/demonio-sonido.sh')],
            ['Logs, procesos, red y disco', m('sudo tail -f archivo.log') + ', ' + m('sudo lsof -i :8080') + ', ' + m('sudo ss -tulpn')
             + ', ' + m('sudo kill PID') + ', ' + m('sudo du -sh /ruta')],
            ['Uso de disco y hora', m('df -h') + ' y ' + m('date') + ': <b>sin sudo</b>. Igual ' + m('ps') + ', ' + m('top') + ' y '
             + m('systemctl status servicio') + '.'],
        ], [0.40, 0.60]),
        Spacer(1, 3),
        nota('<b>Tenga en cuenta:</b> (1) con sudo puede usar %s, más los servicios y scripts de la tabla; cualquier otra cosa responde '
             '"not allowed". (2) Los scripts van <b>exactamente</b> como en la tabla. (3) cat, tail y grep con sudo pueden leer cualquier '
             'archivo del servidor.' % ', '.join(geo['comandos_libres'])),
    ]), Spacer(1, 6)]

    salida += [
        P('Cambiar o quitar el perfil de una cuenta', 'h2'),
        tabla(['Situación', 'Qué hacer en el portal'], [
            ['Cambiar el perfil de una cuenta que ya existe', 'Crear cuentas, persona puntual con su usuario, el perfil nuevo y '
             + b('Actualizar usuarios que ya existen') + '. Se reemplaza su sudo; contraseña, grupo primario y home no cambian.'],
            ['Quitarle el sudo', 'Igual, con perfil <b>%s</b>. Si el sudo le llega por un grupo (soporte de QA, soporte_pys), hay que '
             'sacarlo del grupo: pídalo a un administrador.' % PERFILES['perfil_por_defecto']],
            ['Un comando del perfil no está en un servidor', 'Ese comando se omite allí y el resultado lo avisa. El resto sí queda.'],
            ['Bloquear o eliminar', 'También se le quita su regla de sudo propia.'],
            ['Reactivar', '<b>No</b> devuelve el sudo: vuelva a aplicar su perfil con Actualizar.'],
        ], [0.32, 0.68]),
        P('Agregar personas a un catálogo o pedir un perfil nuevo', 'h2'),
        P('Los catálogos y perfiles son archivos del proyecto: los cambia un administrador y el portal los toma solo. Envíe la lista con '
          'estos datos (solo usuario es obligatorio):'),
        tabla(['Dato', 'Qué es', 'Si no se indica'], [
            ['usuario', 'Nombre de la cuenta, en minúscula', '(obligatorio)'],
            ['nombre', 'Nombre completo o descripción', 'El usuario'],
            ['perfil', 'Uno de los perfiles de la tabla (también define sus grupos)', 'El que se elija en el portal'],
            ['shell, home, uid', 'Shell, carpeta personal y número de usuario fijos', '/bin/bash, /home/usuario y el siguiente libre'],
            ['entorno', 'Líneas para ~/.profile (PATH, prompt…)', 'Ninguna'],
            ['contrasena_sin_caducidad', 'true en cuentas de servicio: no caduca ni se fuerza el cambio', 'false'],
            ['ssh_origen', 'IPs o redes desde las que la cuenta puede entrar por SSH', 'Desde cualquier origen'],
        ], [0.25, 0.45, 0.30], ['m', 'c', 'c']),
        nota('<b>Grupos:</b> no se piden por persona. Si un equipo necesita grupos distintos, se ajusta (o se crea) su <b>perfil</b>.'),
        PageBreak(),
    ]
    return salida


# ---------------------------------------------------------------------------
# 7. Informes
# ---------------------------------------------------------------------------
def informes():
    return [
        P('El informe del cambio (Excel)', 'h1'),
        P('Cada cambio (crear, cambiar, forzar, bloquear, reactivar o eliminar) deja un Excel que se descarga con '
          + b('Informe del cambio (Excel)') + '. Se llama según la operación, por ejemplo '
          + m('forzar_cambio_contrasena_<fecha>.xlsx') + ', cambio_contrasena, crear_usuarios_contrasena, crear_usuarios_llave, '
          'bloquear_cuentas, reactivar_cuentas o eliminar_cuentas. Se genera aunque un servidor falle a mitad y nunca incluye contraseñas.'),
        tabla(['Hoja', 'Qué tiene'], [
            ['<b>Resumen</b>', 'Fecha, operación, servidores, lo que se pidió, ticket, quién lo lanzó y número de trabajo. Luego, cuántos '
             'servidores terminaron, fallaron o no respondieron; cuántas cuentas cambiaron y cuántas no (con los motivos) y qué sigue.'],
            ['<b>Por usuario</b>', 'Una fila por usuario: en qué servidores se aplicó, en cuáles no y por qué. Resultado APLICADO, PARCIAL, '
             'SIN CAMBIOS o REVISAR. Es la lista para avisar a cada persona.'],
            ['<b>Detalle</b>', 'Una fila por cuenta y servidor: resultado, motivo, si se verificó y el estado <b>ANTES</b> y <b>DESPUÉS</b> '
             '(contraseña, último cambio, vencimiento y expiración), grupos, UID y shell. Es la tabla que el portal muestra en pantalla.'],
            ['<b>Servidores</b>', 'Cada servidor: OK, FALLÓ DURANTE EL CAMBIO (con el error) o SIN RESPUESTA, y cuántas cuentas cambió.'],
        ], [0.18, 0.82]),
        P('Resultado de cada cuenta', 'h2'),
        tabla(['Resultado', 'Qué significa'], [
            ['FORZADO', 'Conserva su contraseña, pero en el próximo ingreso el sistema le pedirá la actual y una nueva.'],
            ['CONTRASEÑA CAMBIADA', 'Se le asignó la contraseña nueva.'],
            ['CREADA / ACTUALIZADA / LLAVE RENOVADA', 'Alta nueva, cuenta existente actualizada o llave reemplazada.'],
            ['BLOQUEADA / REACTIVADA / ELIMINADA', 'Resultado de Bloquear o eliminar.'],
            ['APLICADA / QUITADA / SIN SOPORTE ACL', 'Resultado de Permisos en carpetas (una fila por carpeta). SIN SOPORTE ACL: esa carpeta no admite ACL; no se cambió nada.'],
            ['OMITIDA', 'No se tocó a propósito: la columna Detalle dice por qué (crítica, de aplicación, sin contraseña, expirada…).'],
            ['YA EXISTÍA / NO EXISTE', 'No había nada que hacer en ese servidor.'],
            ['NO APLICADO / SIN TERMINAR', 'El servidor falló antes de aplicarlo: vuelva a lanzar solo sobre ese servidor.'],
        ], [0.36, 0.64]),
        P('<b>Verificado</b>: después del cambio se vuelve a leer la cuenta. SÍ (verde) = quedó como se esperaba; NO (rojo) = revisar; '
          '"No disponible" = Solaris.', 'c'),
        Spacer(1, 6),
        P('Si el trabajo falla', 'h2'),
        tabla(['Lo que ve', 'Qué significa'], [
            ['Fallido con "No se modificó ningún servidor"', 'Una validación lo detuvo antes de cambiar nada. El mensaje dice qué corregir.'],
            ['Fallido sin ese mensaje', 'Falló un servidor mientras se aplicaba. Descargue el informe igual: en Servidores está el error y en '
             'Detalle qué cuentas alcanzaron a quedar. Avise a un administrador con el número del trabajo.'],
            ['Un servidor SIN RESPUESTA', 'No respondió; se omitió y los demás siguieron. Lance de nuevo solo sobre ese servidor más tarde.'],
        ], [0.36, 0.64]),
        PageBreak(),
        P('El informe de auditoría (Excel)', 'h1'),
        P('Se descarga con ' + b('Informe de auditoría (Excel)') + ' y solo lo genera la opción Auditoría: '
          + m('auditoria_usuarios_<fecha>.xlsx') + ', con todas las cuentas o solo las puntuales que escribió. Las hojas tienen filtros '
          'y las severidades van en color (CRÍTICO rojo, ALTO naranja, MEDIO amarillo).'),
        tabla(['Hoja', 'Qué tiene'], [
            ['<b>Resumen</b>', 'Cobertura, sudo, hallazgos por severidad y cuántas cuentas se forzarían en bloque.'],
            ['<b>Tipos de hallazgo</b>', '<b>Empiece aquí.</b> Una fila por tipo de problema: qué significa, qué se recomienda y cuántas '
             'cuentas lo tienen.'],
            ['<b>Usuarios</b>', 'Una fila por usuario: en cuántos servidores existe, último acceso, hallazgo más grave, sudo y contraseña.'],
            ['<b>Plan forzar cambio contraseña</b>', 'Prepara Forzar cambio → Todas: dónde se le forzaría a cada usuario y por qué no en los '
             'demás, con una recomendación: REVISAR, CONFIRMAR, APLICAR, EXCLUIDA o CORREGIR.'],
            ['<b>Servidores</b>', 'Cada servidor: hostname, IP, sistema, totales y estado de root. Los que no respondieron: SIN RESPUESTA.'],
            ['<b>Sudo</b>', 'Cuentas con sudo: total o limitado, qué contraseña pide, comandos permitidos y de qué regla sale.'],
            ['<b>Hallazgos</b>', 'Todos los hallazgos, de CRÍTICO a INFO. El portal muestra los primeros en pantalla.'],
            ['<b>Detalle</b>', 'Cada cuenta en cada servidor, con todos sus datos.'],
            ['<b>No encontradas</b>', 'Solo con cuentas puntuales: en qué servidores no existe cada cuenta pedida.'],
        ], [0.22, 0.78]),
        P('Estado de la contraseña', 'h2'),
        tabla(['Lo que dice', 'Qué significa'], [
            ['Activa', 'Tiene contraseña y la puede usar.'],
            ['Bloqueada (tiene contraseña, no se puede usar)', 'Se bloqueó. Al reactivarla vuelve la misma contraseña.'],
            ['Sin contraseña: entra solo con llave', 'Cuenta creada con llave SSH.'],
            ['Sin contraseña (cuenta sin inicio de sesión)', 'Cuenta de aplicación o del sistema, sin shell interactivo.'],
            ['Vacía: entra SIN contraseña', 'Riesgo crítico: cualquiera entra sin clave.'],
            ['… · vencida desde FECHA', 'La contraseña caducó. Ojo: también impide entrar con llave.'],
            ['… · debe cambiarla al ingresar', 'Tiene un cambio forzado pendiente.'],
            ['… · cuenta expirada', 'La cuenta está deshabilitada por fecha.'],
        ], [0.40, 0.60]),
        nota('<b>Antes de un forzado masivo:</b> en la hoja Plan forzar cambio contraseña filtre Recomendación = REVISAR y CONFIRMAR. Si '
             'aparece una cuenta de aplicación (no de una persona), pida que la agreguen a las cuentas de aplicación del proyecto y vuelva '
             'a auditar.'),
        PageBreak(),
    ]


def preguntas():
    return [
        P('Preguntas frecuentes', 'h1'),
        tabla(['Pregunta', 'Respuesta'], [
            ['El navegador dice que el sitio no es seguro', 'Por ahora el portal usa un certificado propio. Acepte la advertencia; la conexión '
             'sí va cifrada.'],
            ['Falta una operación en el menú (o un módulo en el inicio)', 'Su usuario de AWX no tiene permiso sobre ella. Pídalo a un administrador.'],
            ['El botón «Lanzar en AWX» no se habilita', 'Simule primero. Si cambió algo después de simular, simule otra vez.'],
            ['Me equivoqué de servidores, ¿qué hago?', 'Si está esperando aprobación, pida que la rechacen. Si ya se aplicó, use la operación '
             'contraria (por ejemplo, bloquear lo que se creó por error).'],
            ['Cerré el navegador o venció la sesión', 'El trabajo sigue corriendo en AWX, pero el portal ya no lo muestra ni deja descargar sus '
             'archivos. Pida el informe a un administrador (/data/work/gestion_usuarios/reportes/) o revíselo en AWX si tiene acceso. '
             'Si solo venció la sesión (sin cerrar la pestaña), al volver a entrar con el mismo usuario sigue en la misma operación con lo '
             'que había diligenciado, salvo las contraseñas.'],
            ['¿La contraseña queda en algún registro?', 'No. El portal no la guarda; AWX la recibe cifrada y no aparece en la salida.'],
            ['¿Por qué el paso «¿Cuentas críticas?» dice «requiere aprobación»?', 'La lista incluye cuentas críticas. No es un error: espere la aprobación.'],
            ['La simulación dice "no existe en el inventario"', 'Ese servidor o grupo no está en el inventario de gestión de usuarios.'],
            ['Pedí «sin caducidad» y «forzar cambio» a la vez', 'No se puede lanzar: son opuestas. Desmarque una.'],
            ['¿Qué pasa con servidores antiguos?', 'Nada distinto para usted: funcionan igual.'],
            ['¿Dónde está el detalle técnico?', 'docs/Arquitectura_Gestion_Usuarios.pdf (qué ejecuta cada operación) y '
             'docs/Implementacion_Portal.pdf (cómo está instalado el portal).'],
        ], [0.36, 0.64]),
    ]


# ---------------------------------------------------------------------------
# Índice, pie y construcción en dos pasadas
# ---------------------------------------------------------------------------
def referencia(titulos):
    """Primera hoja: accesos rápidos y contenido, con enlaces (las páginas salen de la primera pasada)."""
    pag = {t[2]: t[3] for t in titulos}

    def fila(quiero, destino, texto=None):
        k = clave(destino)
        return [quiero, '<a href="#%s" color="#1F3A5F"><u>%s</u></a>' % (k, texto or destino), str(pag.get(k, ''))]

    salida = [
        P('Manual de uso', 'titulo'),
        P('Gestión de usuarios Linux desde el portal · %s' % URL, 'sub'),
        P('Accesos rápidos', 'h2'),
        tabla(['Quiero…', 'Vaya a', 'Pág.'], [
            fila('Entender cómo funciona en 1 minuto', 'En pocas palabras'),
            fila('Saber qué opción usar', 'Qué opción usar'),
            fila('Entrar y conocer la pantalla', 'Ingresar al portal'),
            fila('Crear cuentas', 'Crear cuentas'),
            fila('Saber por qué pide aprobación', 'Cuándo se pide aprobación'),
            fila('Descargar el informe o las llaves', 'Seguir el trabajo y descargar resultados'),
            fila('Crear al equipo de QA', 'Receta: personal de QA (catálogo soporte_qa)', 'Receta: personal de QA'),
            fila('Crear al equipo de JDA', 'Receta: soporte JDA (catálogo soporte_jda)', 'Receta: soporte JDA'),
            fila('Crear al equipo de PyS CRM', 'Receta: soporte PyS CRM (perfil_soporte_pys_crm)', 'Receta: soporte PyS CRM'),
            fila('Ver qué permisos da cada perfil', 'Perfiles de cuenta'),
            fila('Saber por qué no se lanzó o se omitió una cuenta', 'Cuentas que el sistema protege'),
            fila('Entender los informes Excel', 'El informe del cambio (Excel)'),
        ], [0.45, 0.47, 0.08]),
        Spacer(1, 8),
        P('Contenido', 'h2'),
    ]
    filas = []
    for nivel, texto, k, p in titulos:
        if nivel == 1:
            filas.append(['<a href="#%s" color="#1F3A5F">%s</a>' % (k, html.escape(texto)), str(p)])
        elif k.startswith(('s_receta', 's_catalogos_disponibles', 's_perfiles_de_cuenta')):
            filas.append(['&nbsp;&nbsp;&nbsp;&nbsp;<a href="#%s" color="#1F3A5F">%s</a>' % (k, html.escape(texto)), str(p)])
    salida += [
        tabla(['Sección', 'Pág.'], filas or [['(se completa en la segunda pasada)', '']], [0.92, 0.08]),
        Spacer(1, 6),
        nota('<b>Para navegar:</b> los textos subrayados y el contenido son enlaces. El panel de <b>marcadores</b> del visor de PDF '
             'muestra todas las secciones, y el pie de cada página tiene un enlace para volver a esta hoja.'),
        PageBreak(),
    ]
    return salida


class Documento(SimpleDocTemplate):
    """Registra cada título h1/h2: destino para los enlaces, marcador del PDF y página para el contenido."""

    def afterFlowable(self, f):
        if isinstance(f, Paragraph) and f.style.name in ('h1', 'h2') and self.page > 1:
            texto = _sin_marcas(f.getPlainText())
            nivel = 1 if f.style.name == 'h1' else 2
            k = clave(texto)
            self.canv.bookmarkHorizontalAbsolute(k, self.frame._y + f.height + 6)
            self.canv.addOutlineEntry(texto, k, level=nivel - 1, closed=True)
            self.titulos.append((nivel, texto, k, self.page))


def pie(canvas, doc):
    canvas.saveState()
    canvas.setFont('Texto', 7.5)
    canvas.setFillColor(arq.GRIS)
    if doc.page == 1:
        canvas.bookmarkPage('indice')
        canvas.showOutline()  # el visor abre con el panel de marcadores
        canvas.drawString(16 * mm, 9 * mm, 'gestion_usuarios · Manual de uso del portal')
    else:
        texto = 'gestion_usuarios · Manual de uso del portal · ← Volver al índice'
        canvas.drawString(16 * mm, 9 * mm, texto)
        ancho = canvas.stringWidth(texto, 'Texto', 7.5)
        canvas.linkRect('', 'indice', (16 * mm, 8 * mm, 16 * mm + ancho, 12 * mm), relative=0, thickness=0)
    canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, 'Página %d' % doc.page)
    canvas.restoreState()


def construir(titulos):
    historia = (referencia(titulos) + portada() + ingreso() + operaciones() + simular_lanzar() + protecciones() + ejemplos()
                + perfiles() + informes() + preguntas())
    doc = Documento(SALIDA, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=15 * mm, bottomMargin=16 * mm,
                    title='Manual de uso del portal de gestión de usuarios', author='gestion_usuarios',
                    subject='Cómo gestionar usuarios Linux desde el portal')
    doc.titulos = []
    doc.build(historia, onFirstPage=pie, onLaterPages=pie)
    return doc.titulos


def main():
    # Dos pasadas: la primera averigua en qué página queda cada título; la segunda escribe el contenido con esas páginas.
    # La hoja de referencia termina con salto de página, así que su largo no mueve las demás.
    # Si el índice ocupa más de una hoja, la segunda pasada mueve todo: se repite hasta que no cambie.
    titulos = construir([])
    for _ in range(3):
        final = construir(titulos)
        if [t[3] for t in final] == [t[3] for t in titulos]:
            break
        titulos = final
    else:
        raise SystemExit('las páginas no se estabilizaron')
    print('Generado:', SALIDA)


if __name__ == '__main__':
    main()
