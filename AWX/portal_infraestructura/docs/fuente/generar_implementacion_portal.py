#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Genera docs/Implementacion_Portal.pdf: cómo se implementó el portal de gestión de usuarios
(https://portalinfra.colcomercio.com.co) en el servidor de Ansible, cómo funciona y cómo se opera.

Reutiliza los estilos de generar_arquitectura.py. Los pasos de instalación son los de
portal/despliegue/LEEME.md; si cambian allí, actualice también este documento.

Uso:  python3 -B docs/fuente/generar_implementacion_portal.py   (requiere reportlab)
"""
import importlib.util
import os
import sys

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, SimpleDocTemplate, Spacer

sys.dont_write_bytecode = True
AQUI = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('arq', os.path.join(AQUI, 'generar_arquitectura.py'))
arq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(arq)
P, tabla, nota, Flujo = arq.P, arq.tabla, arq.nota, arq.Flujo
SALIDA = os.path.join(arq.RAIZ, 'docs', 'Implementacion_Portal.pdf')

SRV = '10.181.8.209'
HOST = 'TESTSEGULBBOGDIS01'
URL = 'https://portalinfra.colcomercio.com.co'
RAIZ_SRV = '/ansible/Playbooks/AWX/portal_infraestructura'
PROY = RAIZ_SRV + '/modulos/gestion_usuarios'
M = RAIZ_SRV + '/portal/despliegue/k8s-portal-usuarios.yaml'


def m(t):
    return '<font name="Mono" size="7.6">%s</font>' % t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def bloque(lineas):
    """Comandos en una caja monoespaciada."""
    return tabla(['Comandos (como root)'], [['<br/>'.join(m(x) if x else '' for x in lineas)]], [1.0], ['c'])


def resumen():
    return [
        P('Implementación del portal de gestión de usuarios', 'titulo'),
        P('Servidor de Ansible %s (%s) · %s · Implementado el 2026-12-01' % (SRV, HOST, URL), 'sub'),
        P('Qué es y por qué se hizo', 'h1'),
        P('El portal es una página web de autoservicio para gestionar usuarios Linux. Por detrás usa los mismos workflows y plantillas '
          'USUARIOS de AWX, pero ofrece un formulario guiado con validación previa (<b>Simular</b>), avisos de cuentas críticas, '
          'seguimiento del trabajo y descarga directa de los informes Excel y de las llaves SSH. Las personas ya no necesitan conocer '
          'las encuestas ni la interfaz de AWX.'),
        tabla(['Requisito', 'Cómo se cumplió'], [
            ['No tocar AWX', 'El portal es un servicio aparte. En k3s solo se agregó un namespace propio con un Ingress; nada del '
             'namespace de AWX se modificó. En AWX no se crean usuarios, tokens ni objetos: el portal usa la sesión de cada persona.'],
            ['Mismo servidor de Ansible', 'Corre en %s, donde ya están el proyecto y la carpeta persistente /data/work/gestion_usuarios.' % SRV],
            ['Un solo origen de verdad', 'Lee perfiles, catálogos, cuentas protegidas e inventario del <b>mismo proyecto</b> que usa AWX '
             '(%s). No depende de cómo llegue el código (Git, Azure DevOps o rsync).' % PROY],
            ['Permisos de AWX', 'Cada persona entra con su usuario de AWX y solo ve y lanza lo que AWX le permite.'],
            ['Subdominio propio', '%s, en el puerto 443, sin interferir con AWX (https://awxinfra.colcomercio.com.co).' % URL],
            ['Sin instalar software', 'Python 3.9 y python3-pyyaml ya estaban en el servidor. No se instaló nginx ni ningún paquete.'],
        ], [0.24, 0.76]),
        Spacer(1, 6),
        P('Arquitectura', 'h1'),
        Flujo([('Navegador', 'HTTPS 443\nportalinfra'), ('Traefik (k3s)', 'Ingress del\nnamespace portal'),
               ('Servicio k3s', 'Service + Endpoints\n%s:8091' % SRV), ('Portal (systemd)', 'servidor.py\nusuario ansible'),
               ('AWX', 'API con la sesión\nde la persona')]),
        tabla(['Componente', 'Detalle'], [
            ['<b>DNS</b>', 'Registros A portalinfra.colcomercio.com.co y awxinfra.colcomercio.com.co → %s (antes portal-usuarios.coldecom.com y awxtest.coldecom.com).' % SRV],
            ['<b>Traefik 2.11 (k3s)</b>', 'Ya atendía 80/443 para AWX. Enruta por nombre de host: awxinfra.colcomercio.com.co (hostname del recurso AWX del operador) va a AWX y '
             'portalinfra.colcomercio.com.co va al portal. TLS con los secretos awxinfra-tls y portalinfra-tls. Reemplazan por completo a awxtest.coldecom.com y portal-usuarios.coldecom.com.'],
            ['<b>Namespace portal-usuarios</b>', 'Ingress (clase traefik, solo entrypoint websecure), Service sin selector y un objeto '
             'Endpoints que apunta a %s:8091 (el portal no corre en el clúster).' % SRV],
            ['<b>Servicio systemd portal-usuarios</b>', 'python3 %s/portal/servidor.py 8091, como usuario ansible, escuchando solo en la IP '
             'del servidor. El 8091 no está abierto en el firewall público: solo lo alcanza la red de pods (zona trusted, 10.42.0.0/16).' % RAIZ_SRV],
            ['<b>Proyecto (solo lectura)</b>', '%s: portal/ (código) y modulos/gestion_usuarios/ (vars/ con perfiles, catálogos y comunes; inventario/).' % RAIZ_SRV],
            ['<b>Carpeta persistente (solo lectura)</b>', '/data/work/gestion_usuarios/reportes (Excel) y keys (llaves), la misma que '
             'escriben los pods de AWX.'],
            ['<b>AWX</b>', 'https://awxinfra.colcomercio.com.co: inicio de sesión, permisos, encuestas, lanzamiento y estado de los trabajos.'],
        ], [0.26, 0.74]),
        PageBreak(),
    ]


def decisiones():
    return [
        P('Decisiones de diseño', 'h1'),
        tabla(['Decisión', 'Alternativas', 'Por qué'], [
            ['Código dentro del proyecto (portal/)', 'Carpeta aparte en el servidor', 'Llega con cada sincronización del proyecto y '
             'siempre coincide con los perfiles y catálogos que usa AWX (opción A elegida).'],
            ['Servicio systemd en el host', 'Contenedor en k3s', 'Necesita leer el proyecto y /data/work tal como están en el host. Es un '
             'solo archivo Python sin dependencias nuevas, fácil de reiniciar y revisar.'],
            ['Usuario ansible (UID 1000)', 'Usuario nuevo, root', 'Es el dueño de /data/work/gestion_usuarios: las llaves privadas quedan '
             '0600 y otro usuario no podría leerlas. Root no hace falta.'],
            ['Publicar con un Ingress de Traefik en 443', 'nginx en el puerto 9443', 'Se probó nginx en 9443 y la VPN de los usuarios '
             'bloquea puertos no estándar. 80 y 443 ya son de Traefik; un Ingress en su propio namespace usa 443 sin tocar AWX ni pedir '
             'puertos a redes.'],
            ['Objeto Endpoints (no EndpointSlice)', 'EndpointSlice', 'El Traefik 2.11 de este k3s busca el destino en Endpoints; con '
             'EndpointSlice respondía 404 y su registro decía "endpoints not found".'],
            ['Escuchar en %s' % SRV, '127.0.0.1', 'El pod de Traefik no llega al 127.0.0.1 del host. El puerto no se abre en el firewall '
             'público.'],
            ['Inicio de sesión con AWX', 'Usuarios propios, token de servicio', 'No hay otra base de usuarios que mantener, AWX decide '
             'los permisos y cada lanzamiento queda a nombre de quien lo hizo. El portal no guarda contraseñas ni crea tokens.'],
            ['Certificado autofirmado', 'Certificado de la CA corporativa', 'Temporal mientras se emite el definitivo. Cambiarlo es '
             'recrear un secreto (ver Operación).'],
        ], [0.26, 0.20, 0.54]),
        Spacer(1, 6),
        P('Puertos del servidor (revisados antes de implementar)', 'h2'),
        tabla(['Puerto', 'Quién lo usa'], [
            ['80, 443', 'Traefik (k3s, LoadBalancer): AWX y el portal'],
            ['8080', 'Apache (httpd)'],
            ['8443', 'Interno de k3s (métricas del operador de AWX)'],
            ['6443, 10250', 'API y kubelet de Kubernetes'],
            ['4118', 'ds_agent (Deep Security)'],
            ['8091', 'Portal: solo en la IP del servidor y sin abrir en el firewall público'],
        ], [0.18, 0.82]),
        PageBreak(),
    ]


def instalacion():
    pasos = [
        ('0. Revisión previa (sin cambios)',
         'Sistema (Oracle Linux 9.6, SELinux permisivo), Python 3.9.21 con PyYAML, puertos en uso, dueño de /data/work (UID 1000 = '
         'ansible), k3s v1.31.2 con Traefik 2.11.10 y acceso a la API de AWX.',
         ['export KUBECONFIG=/etc/rancher/k3s/k3s.yaml PATH=$PATH:/usr/local/bin', 'ss -ltnp', 'id ansible',
          'kubectl get svc -A | grep -i traefik']),
        ('1. Lectura del proyecto para el usuario ansible',
         'rsync crea los archivos con permisos 0640 (umask local), que ansible no podía leer. Se dio lectura con ACL, también para los '
         'archivos que se creen después (ACL por defecto). ansible no puede escribir en el proyecto.',
         ['setfacl -R    -m u:ansible:rX ' + RAIZ_SRV, 'setfacl -R -d -m u:ansible:rX ' + RAIZ_SRV]),
        ('2. Configuración y registro',
         'portal.env no tiene secretos. El registro queda en /var/log/portal_usuarios, de ansible y sin acceso para otros.',
         ['install -d -m 0755 /etc/portal_usuarios',
          'install -m 0644 %s/portal/despliegue/portal.env /etc/portal_usuarios/portal.env' % RAIZ_SRV,
          'install -d -m 0750 -o ansible -g ansible /var/log/portal_usuarios']),
        ('3. Servicio',
         'La unidad corre como ansible con endurecimiento de systemd (ver Seguridad).',
         ['install -m 0644 %s/portal/despliegue/portal-usuarios.service /etc/systemd/system/' % RAIZ_SRV,
          'systemctl daemon-reload', 'systemctl enable --now portal-usuarios',
          'journalctl -u portal-usuarios -n 5 --no-pager   # "Proyecto: ...", "modo REAL"']),
        ('4. Certificado autofirmado (temporal)',
         'Válido 825 días, con el nombre del portal en el SAN.',
         ['openssl req -x509 -newkey rsa:2048 -nodes -days 825 \\',
          '  -subj "/CN=portal-usuarios.coldecom.com" \\',
          '  -addext "subjectAltName=DNS:portal-usuarios.coldecom.com" \\',
          '  -keyout /etc/pki/tls/private/portal-usuarios-autofirmado.key \\',
          '  -out    /etc/pki/tls/certs/portal-usuarios-autofirmado.crt',
          'chmod 0600 /etc/pki/tls/private/portal-usuarios-autofirmado.key']),
        ('5. Publicación en Traefik (k3s)',
         'Namespace, secreto TLS y el manifiesto del proyecto (Namespace, Service, Endpoints e Ingress). Primero se validó con '
         '--dry-run=server.',
         ['M=' + M, 'kubectl create namespace portal-usuarios',
          'kubectl create secret tls portal-usuarios-tls -n portal-usuarios \\',
          '  --cert=/etc/pki/tls/certs/portal-usuarios-autofirmado.crt \\',
          '  --key=/etc/pki/tls/private/portal-usuarios-autofirmado.key',
          'kubectl apply --dry-run=server -f $M && kubectl apply -f $M',
          'kubectl -n portal-usuarios get ingress,svc,endpoints']),
        ('6. DNS y verificación',
         'Registro A creado por el equipo de redes. Prueba final desde el servidor y desde un equipo por la VPN.',
         ['curl -sk -o /dev/null -w "%{http_code}\\n" ' + URL + '/   # 200']),
    ]
    salida = [P('Instalación paso a paso', 'h1'),
              P('Así se hizo, en fases y con aprobación en cada una. Todo como root. La misma guía está en '
                'portal/despliegue/LEEME.md.')]
    for titulo, texto, cmds in pasos:
        salida.append(KeepTogether([P(titulo, 'h2'), P(texto), bloque(cmds), Spacer(1, 4)]))
    salida.append(PageBreak())
    return salida


def archivos():
    return [
        P('Archivos y configuración', 'h1'),
        tabla(['Archivo o recurso', 'Qué es'], [
            [m('portal/servidor.py'), 'El portal: servidor HTTP, inicio de sesión con AWX, validación, lanzamiento, seguimiento y descargas. '
             'Solo biblioteca estándar de Python más PyYAML.'],
            [m('portal/static/index.html'), 'La página (HTML, CSS y JavaScript en un solo archivo, sin librerías externas).'],
            [m('portal/despliegue/portal-usuarios.service'), 'Unidad de systemd. Instalada en /etc/systemd/system/.'],
            [m('portal/despliegue/portal.env'), 'Configuración. Instalada en /etc/portal_usuarios/portal.env (copia de respaldo previa: '
             'portal.env.antes_ingress).'],
            [m('portal/despliegue/k8s-portal-usuarios.yaml'), 'Namespace, Service, Endpoints e Ingress de k3s.'],
            [m('portal/despliegue/LEEME.md'), 'Guía de instalación, actualización y retiro.'],
            [m('/var/log/portal_usuarios/portal.log'), 'Registro de auditoría del portal (una línea JSON por evento).'],
            [m('/etc/pki/tls/{certs,private}/portal-usuarios-autofirmado.*'), 'Certificado y llave autofirmados (secreto portal-usuarios-tls).'],
        ], [0.42, 0.58]),
        Spacer(1, 6),
        P('Variables de portal.env', 'h2'),
        tabla(['Variable', 'Valor', 'Para qué'], [
            [m('PORTAL_MODO'), m('real'), 'real lanza en AWX; simulacion solo muestra lo que enviaría (útil para pruebas).'],
            [m('AWX_URL'), m('https://awxtest.coldecom.com'), 'AWX al que se conecta.'],
            [m('AWX_VERIFICAR_SSL'), m('no'), 'AWX tiene certificado interno. Pasar a si cuando tenga uno de confianza.'],
            [m('PROYECTO'), m(PROY), 'Proyecto gestion_usuarios (perfiles, catálogos, comunes, inventario).'],
            [m('GESTION_DIR'), m('/data/work/gestion_usuarios'), 'Informes (reportes/) y llaves (keys/).'],
            [m('PORTAL_REGISTRO'), m('/var/log/portal_usuarios/portal.log'), 'Registro de auditoría.'],
            [m('PORTAL_COOKIE_SEGURA'), m('si'), 'La cookie de sesión lleva Secure: solo viaja por HTTPS.'],
            [m('PORTAL_ESCUCHA'), m(SRV), 'IP en la que escucha (Traefik no llega a 127.0.0.1).'],
        ], [0.26, 0.30, 0.44]),
        Spacer(1, 6),
        P('Qué hace AWX y qué hace el portal', 'h2'),
        tabla(['Operación del portal', 'Lo que lanza en AWX'], [
            ['Crear cuentas (con contraseña / con llave)', 'WF 54 Crear con contraseña / WF 61 Crear con llave (sin aprobación)'],
            ['Cambiar contraseña', 'WF 52 (aprobación solo con cuentas críticas)'],
            ['Forzar cambio', 'WF 63 (aprobación solo con cuentas críticas)'],
            ['Bloquear o eliminar', 'WF 56 (aprobación solo con cuentas críticas)'],
            ['Auditoría', 'Plantilla 49'],
        ], [0.40, 0.60]),
        P('Los IDs están en OPERACIONES de servidor.py. Si se recrea un workflow en AWX, hay que actualizar su ID allí y reiniciar.', 'c'),
        PageBreak(),
    ]


def funcionamiento():
    return [
        P('Cómo funciona por dentro', 'h1'),
        tabla(['Etapa', 'Qué hace el portal'], [
            ['<b>Inicio de sesión</b>', 'Inicia sesión en AWX con el usuario y la clave de la persona (como la página de AWX). La sesión de AWX '
             'queda solo en memoria del portal y vence a los 30 minutos; la clave no se guarda. Consulta en qué workflows tiene permiso '
             'de ejecución y lee sus encuestas en vivo.'],
            ['<b>Datos del formulario</b>', 'En cada petición relee del proyecto: perfiles, catálogos, cuentas protegidas y de servicio, e '
             'inventario. Un cambio sincronizado se ve sin reiniciar.'],
            ['<b>Simular</b>', 'Valida como lo harán los playbooks (nombres, cuentas protegidas, perfiles solo con contraseña, grupos '
             'privilegiados, CONFIRMAR, contraseñas) y contra la encuesta real de AWX (preguntas, opciones, largos). Avisa si se pedirá '
             'aprobación, con el mismo criterio que el playbook 05_evaluar_aprobacion.yml.'],
            ['<b>Lanzar</b>', 'Envía las respuestas a /launch/ del workflow con la sesión de la persona. Bloquea el doble clic: la misma '
             'solicitud no se lanza dos veces en 60 segundos.'],
            ['<b>Seguir</b>', 'Consulta el estado del workflow y de cada nodo cada 5 segundos. El nodo «¿Cuentas críticas?» se muestra como '
             '«requiere / no requiere aprobación», no como fallido.'],
            ['<b>Resultados</b>', 'Toma la ruta del Excel de los artefactos del trabajo, lo lee (sin librerías externas) para mostrar las '
             'tablas (en un cambio, el resultado verificado por cuenta y servidor; en la auditoría, hallazgos y cuentas no encontradas) '
             'y genera un enlace de descarga por sesión. Cada operación entrega un solo informe.'],
            ['<b>Formulario</b>', 'Cada operación guarda sus propios servidores y ticket. Si la sesión vence, al volver a entrar con el '
             'mismo usuario se sigue en la misma operación con lo diligenciado (sin contraseñas); otro usuario empieza en limpio. El '
             'buscador de servidores permite marcar varios resultados e incluirlos o excluirlos de una vez.'],
            ['<b>Llaves</b>', 'Al crear con llave, identifica las llaves generadas o renovadas por la fecha de los archivos en keys/ '
             'respecto del inicio y fin del trabajo (±120 s), y las reutilizadas. Las entrega en un .zip (privada, .pub y .ppk).'],
        ], [0.18, 0.82]),
        Spacer(1, 6),
        P('Rutas de la API del portal', 'h2'),
        tabla(['Ruta', 'Uso'], [
            [m('POST /api/login'), 'Iniciar sesión (usuario y clave de AWX).'],
            [m('POST /api/logout'), 'Cerrar sesión (también en AWX).'],
            [m('GET /api/sesion'), 'Quién está conectado y modo del portal.'],
            [m('GET /api/datos'), 'Perfiles, catálogos, inventario, encuestas y operaciones permitidas.'],
            [m('POST /api/simular'), 'Validar una solicitud sin lanzarla.'],
            [m('POST /api/validar_carpetas'), 'Revisar carpetas de «Permisos en carpetas» (semáforo y sugerencias), con las listas carpetas_* de vars/comunes.yml.'],
            [m('POST /api/validar_sudo'), 'Revisar permisos sudo explícitos (semáforo, sugerencias, perfiles que ya los dan y regla). '
             'Usa las listas sudo_explicito_* de vars/comunes.yml, las mismas del playbook.'],
            [m('POST /api/lanzar'), 'Lanzar en AWX (solo PORTAL_MODO=real).'],
            [m('GET /api/estado?id='), 'Estado, pasos y resultados de un trabajo lanzado en esta sesión.'],
            [m('GET /api/lanzados'), 'Trabajos lanzados en esta sesión.'],
            [m('GET /api/descargar?t='), 'Descargar un Excel con su enlace de un solo uso.'],
            [m('GET /api/llaves?id='), 'Descargar el .zip de llaves de un trabajo de esta sesión.'],
        ], [0.30, 0.70]),
        PageBreak(),
    ]


def seguridad():
    return [
        P('Seguridad', 'h1'),
        tabla(['Control', 'Detalle'], [
            ['Autenticación y permisos', 'Con las cuentas de AWX. Cada persona solo ve y lanza las operaciones sobre las que tiene permiso '
             'de ejecución en AWX; todo queda a su nombre en AWX.'],
            ['Contraseñas', 'No se guardan. Las contraseñas de las cuentas viajan a AWX como respuestas de encuesta (cifradas en AWX) y no '
             'se escriben en el registro del portal.'],
            ['Sesión', 'Cookie HttpOnly, SameSite=Strict y Secure. Vence a los 30 minutos, igual que AWX.'],
            ['Cabeceras', 'Content-Security-Policy restrictiva (nada externo), X-Frame-Options DENY, X-Content-Type-Options nosniff y '
             'Referrer-Policy no-referrer.'],
            ['Descargas', 'Solo de trabajos lanzados en la misma sesión, con enlaces aleatorios y verificando que el archivo esté dentro de '
             'reportes/ o keys/. Cada descarga de llaves queda registrada.'],
            ['Registro de auditoría', '/var/log/portal_usuarios/portal.log: inicio y cierre de sesión, simulaciones, lanzamientos (con la '
             'operación, la acción y las cuentas) y descargas.'],
            ['Endurecimiento del servicio', 'Usuario ansible sin poder usar sudo (NoNewPrivileges), sistema de archivos de solo lectura salvo '
             'su carpeta de registro (ProtectSystem=strict), sin acceso a /home, /tmp privado, sin dispositivos ni capacidades, UMask 0077 '
             'y solo redes IPv4/IPv6/Unix. No puede modificar su propio código.'],
            ['Red', 'El 8091 solo escucha en la IP del servidor y no está abierto en el firewall público. Desde fuera solo se llega por '
             'Traefik en 443 con TLS.'],
        ], [0.24, 0.76]),
        Spacer(1, 6),
        P('Operación', 'h1'),
        tabla(['Tarea', 'Cómo'], [
            ['Actualizar el portal', 'Sincronizar el proyecto (rsync o Git) y, como root: ' + m('systemctl restart portal-usuarios') + '. '
             'Perfiles, catálogos e inventario no necesitan reinicio.'],
            ['Ver si está arriba', m('systemctl status portal-usuarios') + ' y ' + m('curl -sk -o /dev/null -w "%{http_code}" ' + URL + '/') + ' (200).'],
            ['Registros', m('journalctl -u portal-usuarios') + ' (arranque y errores) y /var/log/portal_usuarios/portal.log (auditoría).'],
            ['Cambio de URL (2026-12)', m('bash portal/despliegue/cambio_urls.sh awx') + ' y luego ' + m('bash portal/despliegue/cambio_urls.sh portal') +
             ', como root y sin jobs corriendo. Cambia el hostname del recurso AWX (el operador actualiza el Ingress), crea los certificados autofirmados y los secretos, y deja el portal usando la API en la nueva URL de AWX.'],
            ['Certificado definitivo', 'En ' + m('cambio_urls.sh') + ' (función certificado) descomentar las dos líneas del certificado de la CA, '
             'dejar los archivos en /etc/pki/tls/{certs,private}/&lt;host&gt;-ca.{crt,key} y ejecutar ' + m('bash cambio_urls.sh certificados') + '. El .crt con la cadena completa. Traefik lo toma solo.'],
            ['Pasar a modo simulación', 'PORTAL_MODO=simulacion en /etc/portal_usuarios/portal.env y reiniciar.'],
            ['Retirar el portal', m('kubectl delete namespace portal-usuarios') + ', ' + m('systemctl disable --now portal-usuarios') + ' y '
             'borrar la unidad de /etc/systemd/system/ con ' + m('systemctl daemon-reload') + '.'],
        ], [0.22, 0.78]),
        Spacer(1, 6),
        P('Problemas encontrados y su solución', 'h2'),
        tabla(['Síntoma', 'Causa', 'Solución'], [
            ['El portal no abría por la VPN en 9443', 'La VPN bloquea puertos no estándar', 'Publicar por Traefik en 443 con un Ingress.'],
            ['Ingress respondía 404', 'Traefik 2.11 no usa EndpointSlice ("endpoints not found")', 'Usar un objeto Endpoints.'],
            ['ansible no leía 16 archivos del proyecto', 'rsync los crea 0640 (umask local)', 'ACL de lectura para ansible, también por defecto.'],
            ['502 tras mover el portal a la IP del servidor', 'nginx seguía apuntando a 127.0.0.1', 'Esperado: nginx se retiró.'],
            ['"Address already in use" al probar', 'Otra instancia del portal en el mismo puerto', 'Detener la instancia anterior.'],
        ], [0.30, 0.34, 0.36]),
        Spacer(1, 6),
        KeepTogether([P('Pendientes', 'h2'), tabla(['Pendiente', 'Detalle'], [
            ['Quitar el sudo temporal', 'srvinnops tuvo sudo temporal solo para el despliegue: ' + m('rm /etc/sudoers.d/zz_srvinnops_temporal') +
             '. Después, los reinicios del portal los hace alguien con root.'],
            ['Certificado definitivo', 'Reemplazar el autofirmado (ver Operación).'],
            ['Certificado de AWX', 'Cuando AWX tenga un certificado de confianza, AWX_VERIFICAR_SSL=si.'],
        ], [0.26, 0.74])]),
    ]


def pie(canvas, doc):
    canvas.saveState()
    canvas.setFont('Texto', 7.5)
    canvas.setFillColor(arq.GRIS)
    canvas.drawString(16 * mm, 9 * mm, 'gestion_usuarios · Implementación del portal')
    canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, 'Página %d' % doc.page)
    canvas.restoreState()


def main():
    doc = SimpleDocTemplate(SALIDA, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=15 * mm, bottomMargin=16 * mm,
                            title='Implementación del portal de gestión de usuarios', author='gestion_usuarios',
                            subject='Cómo se implementó y se opera el portal')
    doc.build(resumen() + decisiones() + instalacion() + archivos() + funcionamiento() + seguridad(), onFirstPage=pie, onLaterPages=pie)
    print('Generado:', SALIDA)


if __name__ == '__main__':
    main()
