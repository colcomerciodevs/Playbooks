# Portal de Infraestructura

Frontend de AWX para Corbeta · Colombiana de Comercio S.A.: cada persona entra con su usuario de AWX y ve solo
los módulos y operaciones que AWX le permite.

- Portal: https://portalinfra.colcomercio.com.co
- AWX: https://awxinfra.colcomercio.com.co
- Servidor: 10.181.8.209, en `/ansible/Playbooks/AWX/portal_infraestructura/` (repo Playbooks)

## Estructura

```
portal_infraestructura/
├── README.md                 este índice
├── CHANGELOG.md              historial de cambios
├── portal/                   aplicación web (común a todos los módulos)
│   ├── servidor.py           backend: sesión AWX, permisos, API de cada módulo
│   ├── static/               página (index.html), logo y favicon
│   └── despliegue/           systemd, portal.env, Ingress k8s, cambio de URL, LEEME.md (instalación)
├── modulos/
│   ├── gestion_usuarios/     proyecto Ansible que ejecuta AWX (plantillas «USUARIOS | …»)
│   ├── certificados/         colección para generar CSR y llave con el ansible-core del servidor
│   └── capacidad/            plantilla de AWX que consulta Zabbix (informes de CPU y RAM)
└── docs/                     PDF y sus generadores (docs/fuente/), logo original (docs/marca/)
```

## Módulos

| Módulo | Cómo se ejecuta | Quién lo ve | Detalle |
|---|---|---|---|
| Gestión Usuarios | Plantillas de AWX `USUARIOS \| …` (playbooks en `modulos/gestion_usuarios/`) | Quien tenga permiso de ejecutar al menos una de esas plantillas; dentro, solo ve sus operaciones | [modulos/gestion_usuarios/README.md](modulos/gestion_usuarios/README.md) |
| Reportes de Capacidad | Plantilla de AWX `CAPACIDAD \| Generar reporte` (consulta Zabbix; `modulos/capacidad/`) | Equipos de AWX «Capacidad» (ver y generar) y «Capacidad-Admin» (además, editar grupos) | [modulos/capacidad/README.md](modulos/capacidad/README.md) |
| Certificados | `ansible-playbook` del servidor con `/ansible/Playbooks/Certificados/generar_csr.yml` | Miembros del equipo de AWX «Certificados» | [modulos/certificados/README.md](modulos/certificados/README.md) |

## Documentación

- [docs/Manual_de_Uso.pdf](docs/Manual_de_Uso.pdf): uso del portal (Gestión Usuarios).
- [docs/Implementacion_Portal.pdf](docs/Implementacion_Portal.pdf): arquitectura, instalación, seguridad y operación del portal.
- [docs/Arquitectura_Gestion_Usuarios.pdf](docs/Arquitectura_Gestion_Usuarios.pdf): detalle técnico de Gestión Usuarios (encuestas, comandos, IDs de AWX).
- [portal/despliegue/LEEME.md](portal/despliegue/LEEME.md): instalación y operación en el servidor (systemd, Traefik, cambio de URL).

Regenerar los PDF (después de cambiar encuestas, perfiles o cuentas protegidas):

```
python3 modulos/gestion_usuarios/awx/generar_encuestas.py
python3 -B docs/fuente/generar_arquitectura.py
python3 -B docs/fuente/generar_manual.py
python3 -B docs/fuente/generar_implementacion_portal.py
```

## Cómo agregar un módulo

1. **Lo que ejecuta:** una carpeta `modulos/<modulo>/` con su proyecto Ansible (si corre en AWX, una plantilla por
   operación apuntando a `AWX/portal_infraestructura/modulos/<modulo>/<playbook>.yml`) o, si corre fuera de AWX,
   sus dependencias (como `modulos/certificados/`). Con un `README.md` que explique qué hace y quién lo usa.
2. **Registro en el portal:** una entrada en `MODULOS` de `portal/servidor.py` con `id`, `nombre`, `descripcion` y el
   permiso: `"ops"` (plantillas de AWX que debe poder ejecutar) o `"equipo"` (equipo de AWX al que debe pertenecer).
   Los módulos sin permiso no se muestran.
3. **Pantalla:** una vista `<div id="mod…">` en `portal/static/index.html`, su entrada en `VISTAS_MODULO` (ruta
   `#/<id>`) y su ícono en `ICONOS`.
4. **API:** endpoints `/api/<modulo>/…` en `servidor.py`, comprobando `modulo_permitido()` en cada uno.
5. **Documentación:** fila en la tabla de módulos de este README, entrada en `CHANGELOG.md` y, si cambia la
   instalación (rutas, permisos de systemd), `portal/despliegue/LEEME.md`.
