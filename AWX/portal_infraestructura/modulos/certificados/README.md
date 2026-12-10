# Módulo Certificados

Genera la llave privada (.key) y el request (.csr) de un certificado para enviarlo a la CA, y permite descargarlos
desde el portal.

- **Quién lo ve:** miembros del equipo de AWX «Certificados» (los administradores de AWX también).
- **Qué ejecuta:** el playbook `/ansible/Playbooks/Certificados/generar_csr.yml` (fuera de este proyecto) con el
  `ansible-playbook` del servidor (`/usr/local/bin/ansible-playbook`), como el usuario del servicio (ansible). No usa AWX.
- **Dónde guarda:** `/data/work/certificados/cert_<año>/` (al regenerar, lo anterior pasa a `anteriores/<fecha>/`).
  La llave se descarga solo en la misma sesión que la generó.
- **Esta carpeta:** `collections/` con community.crypto 2.26.0, que el portal pasa en `ANSIBLE_COLLECTIONS_PATHS`.
- **Código:** `cert_*` y `/api/cert/…` en `portal/servidor.py`; vista `modCertificados` en `portal/static/index.html`.
