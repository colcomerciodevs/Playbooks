# Portal de Infraestructura: instalación

Servidor de Ansible **10.181.8.209** (TESTSEGULBBOGDIS01, Oracle Linux 9.6, k3s con AWX).
URL: **https://portalinfra.colcomercio.com.co** (puerto 443, a través de Traefik de k3s). Módulos: Gestión Usuarios y Certificados (ver ../../README.md).
AWX: **https://awxinfra.colcomercio.com.co**.

```
navegador ──HTTPS :443──> Traefik (k3s)
                            ├─ awxinfra.colcomercio.com.co    → AWX (Ingress del operador, hostname del recurso AWX)
                            └─ portalinfra.colcomercio.com.co → 10.181.8.209:8091 (servicio systemd portal-usuarios)
                                                                 ├─ lee /ansible/Playbooks/AWX/portal_infraestructura (portal/, modulos/gestion_usuarios/{vars,inventario})
                                                                 ├─ lee /data/work/gestion_usuarios/{reportes,keys}
                                                                 └─ API https://awxinfra.colcomercio.com.co (sesión de cada persona)
```

Reemplazan por completo a awxtest.coldecom.com y portal-usuarios.coldecom.com (ya no se publican).

## Módulo Certificados (2026-12)

Genera la llave privada y el CSR con el playbook existente `/ansible/Playbooks/Certificados/generar_csr.yml`, ejecutado
por el portal con el ansible-core del servidor (`/usr/local/bin/ansible-playbook`), **sin AWX y sin root**:
- El playbook acepta `cert_become` y `cert_owner` (por defecto `true` y `root`: el uso manual de siempre no cambia).
  El portal pasa `cert_become=false`, `cert_owner=ansible` y `cert_path=/data/work/certificados/cert_<año>`.
- La colección `community.crypto` 2.26.0 va dentro del proyecto (`collections/`), porque la del servidor está en `/root`.
- Lo ven quienes estén en el equipo de AWX **Certificados** (sin plantillas) o sean administradores de AWX.
- El CSR lo descarga cualquiera del módulo; la llave privada solo quien la generó, en su sesión (queda en el registro).
- Variables opcionales en portal.env: `CERT_PLAYBOOK`, `CERT_DIR`, `CERT_ANSIBLE`, `CERT_EQUIPO`.

Instalación (root, una vez):

```bash
install -d -m 0700 -o ansible -g ansible /data/work/certificados
install -m 0644 /ansible/Playbooks/AWX/portal_infraestructura/portal/despliegue/portal-usuarios.service /etc/systemd/system/
systemctl daemon-reload && systemctl restart portal-usuarios     # ReadWritePaths incluye /data/work/certificados
```

## Cambio de URL (2026-12)

Como root, sin jobs corriendo en AWX, los dos pasos seguidos (ver los comentarios de `cambio_urls.sh`):

```bash
cd /ansible/Playbooks/AWX/portal_infraestructura/portal/despliegue
bash cambio_urls.sh awx      # copia del recurso AWX + certificado autofirmado + hostname nuevo en el recurso AWX
bash cambio_urls.sh portal   # nueva URL del portal + AWX_URL nueva en /etc/portal_usuarios/portal.env + reinicio
```

El paso `awx` solo cambia el nombre publicado y el certificado: no toca base de datos, plantillas, inventarios,
credenciales ni historial. El operador puede reiniciar los pods web/task (1-3 min sin AWX). Imprime el comando exacto
para deshacer (`kubectl -n awx patch awx ...`) y deja una copia del recurso en `/root/awx-cr-antes-cambio-url.*.yaml`.

**Certificado definitivo de la CA:** en `cambio_urls.sh` (función `certificado`) están comentadas las dos líneas que
apuntan a `/etc/pki/tls/certs/<host>-ca.crt` (con la cadena) y `/etc/pki/tls/private/<host>-ca.key`. Cuando lleguen los
certificados: dejarlos ahí, descomentar esas líneas y ejecutar `bash cambio_urls.sh certificados` (solo renueva los secretos).

Después del cambio se pueden retirar los registros DNS de awxtest.coldecom.com y portal-usuarios.coldecom.com, y los
secretos viejos (`awx-secret-tls` en awx si ya no se usa, `portal-usuarios-tls` en portal-usuarios).

- El código vive en `portal/` dentro del proyecto: llega con cada sincronización.
- El portal **no corre en el clúster**: es un servicio systemd. En k3s solo hay un namespace propio
  (`portal-usuarios`) con un Ingress, un Service y un Endpoints que apuntan al servidor. Nada de AWX se modifica.
- El 8091 **no** está abierto en el firewall público: solo lo alcanza la red de pods (zona `trusted`, 10.42.0.0/16).

## Puertos de este servidor (revisado 2026-12-01)

| Puerto | Quién |
|---|---|
| 80, 443 | Traefik (k3s, LoadBalancer): AWX y el portal |
| 8080 | Apache (httpd) |
| 8443 | Interno de k3s (métricas del operador de AWX) |
| 6443, 10250 | API y kubelet de Kubernetes |
| 4118 | ds_agent (Deep Security) |
| 8091 | Portal (IP del servidor, sin abrir en el firewall público) |

Requisitos ya presentes: Python 3.9 y `python3-pyyaml`. No hace falta nginx.

Todo como root. `export KUBECONFIG=/etc/rancher/k3s/k3s.yaml PATH=$PATH:/usr/local/bin` para kubectl.

## 1. Lectura del proyecto para el usuario ansible

```bash
setfacl -R    -m u:ansible:rX /ansible/Playbooks/AWX/portal_infraestructura
setfacl -R -d -m u:ansible:rX /ansible/Playbooks/AWX/portal_infraestructura
```

`ansible` (UID 1000) es el dueño de `/data/work/gestion_usuarios` (lo usan los pods de AWX): así el portal lee
los informes y las llaves (0600). No debe poder escribir en el proyecto.

## 2. Configuración y registro

```bash
install -d -m 0755 /etc/portal_usuarios
install -m 0644 /ansible/Playbooks/AWX/portal_infraestructura/portal/despliegue/portal.env /etc/portal_usuarios/portal.env
install -d -m 0750 -o ansible -g ansible /var/log/portal_usuarios
```

## 3. Servicio

```bash
install -m 0644 /ansible/Playbooks/AWX/portal_infraestructura/portal/despliegue/portal-usuarios.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now portal-usuarios
journalctl -u portal-usuarios -n 5 --no-pager      # "Proyecto: /ansible/...", "http://10.181.8.209:8091", "modo REAL"
```

## 4. Certificado (autofirmado, temporal)

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 825 \
  -subj "/CN=portal-usuarios.coldecom.com" \
  -addext "subjectAltName=DNS:portal-usuarios.coldecom.com" \
  -keyout /etc/pki/tls/private/portal-usuarios-autofirmado.key \
  -out    /etc/pki/tls/certs/portal-usuarios-autofirmado.crt
chmod 0600 /etc/pki/tls/private/portal-usuarios-autofirmado.key
```

## 5. Publicación en Traefik (k3s)

```bash
M=/ansible/Playbooks/AWX/portal_infraestructura/portal/despliegue/k8s-portal-usuarios.yaml
kubectl create namespace portal-usuarios
kubectl create secret tls portal-usuarios-tls -n portal-usuarios \
  --cert=/etc/pki/tls/certs/portal-usuarios-autofirmado.crt \
  --key=/etc/pki/tls/private/portal-usuarios-autofirmado.key
kubectl apply --dry-run=server -f $M && kubectl apply -f $M
kubectl -n portal-usuarios get ingress,svc,endpoints
curl -sk -o /dev/null -w '%{http_code}\n' https://portal-usuarios.coldecom.com/      # 200
```

El Traefik de este k3s (2.11) toma el destino de un objeto `Endpoints` (no de un `EndpointSlice`): si se usa
`EndpointSlice`, responde 404 y su registro dice "endpoints not found".

**Certificado definitivo:** volver a crear el secreto con el `.crt` (con la cadena) y la `.key` definitivos:

```bash
kubectl -n portal-usuarios delete secret portal-usuarios-tls
kubectl -n portal-usuarios create secret tls portal-usuarios-tls --cert=<definitivo.crt> --key=<definitivo.key>
```

## 6. DNS

Registro **A `portal-usuarios.coldecom.com` → 10.181.8.209** (ya creado).

## Actualizar el portal

Sincronizar el proyecto (rsync / Git) y `systemctl restart portal-usuarios`.

## Retirar el portal

```bash
kubectl delete namespace portal-usuarios
systemctl disable --now portal-usuarios
rm /etc/systemd/system/portal-usuarios.service && systemctl daemon-reload
```

## Seguridad

- Inicio de sesión con las cuentas de AWX; cada persona solo ve y lanza lo que AWX le permite.
- La contraseña no se guarda; la sesión con AWX vive en memoria del portal y vence a los 30 min.
- Cookie de sesión `HttpOnly`, `SameSite=Strict` y `Secure`; cabeceras CSP, `X-Frame-Options: DENY`, `nosniff`, `no-referrer`.
- Descargas: solo de jobs lanzados en la misma sesión; las de llaves quedan en `/var/log/portal_usuarios/portal.log`.
- El servicio corre como `ansible` sin poder usar sudo (`NoNewPrivileges`), no puede escribir fuera de
  `/var/log/portal_usuarios` (`ProtectSystem=strict`) ni modificar su propio código.

## Certificados de la CA interna (2026-12-10)

AWX y el portal usan certificados de **CAColdecom** (vencen el 2027-12-20, igual que la CA). Para instalarlos o renovarlos:
copiar a una carpeta del servidor `CAinterna.cer`, `httpsawxinfra.colcomercio.com.co.cer`, `awxinfra.colcomercio.com.co.key`,
`portalinfra.colcomercio.com.co.cer` y `portalinfra.colcomercio.com.co.key`, y como root:

```
bash /ansible/Playbooks/AWX/portal_infraestructura/portal/despliegue/instalar_certificados.sh <carpeta>
```

Valida cada llave contra su certificado y la CA, instala `/etc/pki/tls/{certs,private}/<host>-ca.{crt,key}`, agrega la CA a
`/etc/pki/ca-trust`, renueva los secretos TLS (`cambio_urls.sh certificados`), deja `AWX_VERIFICAR_SSL=si` y borra la carpeta
de origen. Las llaves privadas nunca van al proyecto (Git ni rsync).

## Módulo Reportes de Capacidad (2026-12-10)

Como root, una sola vez: carpeta de datos (la escriben los pods de AWX, UID 1000 = ansible) y permiso de escritura del portal
(edita `grupos.json`):

```
install -d -o ansible -g ansible -m 0750 /data/work/capacidad /data/work/capacidad/reportes
install -o ansible -g ansible -m 0640 /ansible/Playbooks/AWX/portal_infraestructura/modulos/capacidad/grupos.inicial.json /data/work/capacidad/grupos.json
sed -i 's#^ReadWritePaths=.*#ReadWritePaths=/var/log/portal_usuarios /data/work/certificados /data/work/capacidad#' /etc/systemd/system/portal-usuarios.service
echo 'CAP_PLANTILLA_ID=<id de «CAPACIDAD | Generar reporte»>' >> /etc/portal_usuarios/portal.env
systemctl daemon-reload && systemctl restart portal-usuarios
```
