# Módulo Gestión Usuarios (gestion_usuarios)

Parte del [Portal de Infraestructura](../../README.md). Proyecto Ansible que ejecuta AWX (plantillas «USUARIOS | …», playbooks en `AWX/portal_infraestructura/modulos/gestion_usuarios/`).

Gestión de usuarios Linux con Ansible y AWX: crear usuarios con un perfil de permisos, cambiar contraseñas, auditar cuentas y permisos sudo, y bloquear, reactivar o eliminar cuentas.

**Documentación:**
- [docs/Manual_de_Uso.pdf](../../docs/Manual_de_Uso.pdf): para quien gestiona usuarios desde el portal (https://portalinfra.colcomercio.com.co). Qué opción usar, cómo llenar cada formulario, cuándo se pide aprobación, recetas por equipo y cómo leer los informes.
- [docs/Implementacion_Portal.pdf](../../docs/Implementacion_Portal.pdf): cómo se implementó el portal en el servidor de Ansible (arquitectura, decisiones, instalación, seguridad y operación).
- [docs/Arquitectura_Gestion_Usuarios.pdf](../../docs/Arquitectura_Gestion_Usuarios.pdf): detalle técnico. Cada encuesta, los comandos que ejecuta, los IDs de AWX y los servidores con S.O. obsoleto (Python 2.6).

Después de cambiar encuestas, perfiles (`vars/perfiles.yml`) o cuentas protegidas (`vars/comunes.yml`), regenere los PDF desde la raíz (ver [README principal](../../README.md#documentación)).

Los servidores con S.O. obsoleto se prueban con la plantilla `USUARIOS | Test - Conexión legacy SSH` (`test_conexion.yml`).
