# Portal de gestión de usuarios: instalación

Servidor de Ansible **10.181.8.209** (TESTSEGULBBOGDIS01, Oracle Linux 9.6, k3s con AWX).
URL: **https://portal-usuarios.coldecom.com** (puerto 443, a través de Traefik de k3s).

```
navegador ──HTTPS :443──> Traefik (k3s)
                            ├─ awxtest.coldecom.com          → AWX (sin cambios)
                            └─ portal-usuarios.coldecom.com  → 10.181.8.209:8091 (servicio systemd portal-usuarios)
                                                                 ├─ lee /ansible/Playbooks/AWX/gestion_usuarios (portal/, vars/, inventario/)
                                                                 ├─ lee /data/work/gestion_usuarios/{reportes,keys}
                                                                 └─ API https://awxtest.coldecom.com (sesión de cada persona)
```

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
setfacl -R    -m u:ansible:rX /ansible/Playbooks/AWX/gestion_usuarios
setfacl -R -d -m u:ansible:rX /ansible/Playbooks/AWX/gestion_usuarios
```

`ansible` (UID 1000) es el dueño de `/data/work/gestion_usuarios` (lo usan los pods de AWX): así el portal lee
los informes y las llaves (0600). No debe poder escribir en el proyecto.

## 2. Configuración y registro

```bash
install -d -m 0755 /etc/portal_usuarios
install -m 0644 /ansible/Playbooks/AWX/gestion_usuarios/portal/despliegue/portal.env /etc/portal_usuarios/portal.env
install -d -m 0750 -o ansible -g ansible /var/log/portal_usuarios
```

## 3. Servicio

```bash
install -m 0644 /ansible/Playbooks/AWX/gestion_usuarios/portal/despliegue/portal-usuarios.service /etc/systemd/system/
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
M=/ansible/Playbooks/AWX/gestion_usuarios/portal/despliegue/k8s-portal-usuarios.yaml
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
