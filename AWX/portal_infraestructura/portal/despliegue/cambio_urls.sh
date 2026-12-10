#!/usr/bin/env bash
# Cambio de URL de AWX y del portal (2026-12):
#   https://awxtest.coldecom.com          -> https://awxinfra.colcomercio.com.co
#   https://portal-usuarios.coldecom.com  -> https://portalinfra.colcomercio.com.co
#
# Las URL anteriores se REEMPLAZAN por completo (dejan de responder).
#
# Se ejecuta como root en 10.181.8.209, en dos pasos seguidos (primero AWX, luego el portal):
#   bash cambio_urls.sh awx      # cambia el hostname en el recurso AWX del operador (spec.hostname / ingress_hosts)
#   bash cambio_urls.sh portal   # nueva URL del portal y el portal pasa a usar la API en la nueva URL de AWX
#
# AWX: solo cambia el nombre publicado y su certificado. No toca la base de datos, plantillas, inventarios,
# credenciales, proyectos ni el historial. El operador reconcilia el Ingress y puede reiniciar los pods web/task
# (1-3 min sin AWX): hágalo SIN JOBS CORRIENDO. Antes guarda una copia del recurso AWX y muestra cómo deshacer.
# Se puede repetir sin problema.
set -euo pipefail
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml PATH=$PATH:/usr/local/bin

DIR=$(cd "$(dirname "$0")" && pwd)
AWX_HOST=awxinfra.colcomercio.com.co
PORTAL_HOST=portalinfra.colcomercio.com.co
CERTS=/etc/pki/tls/certs
KEYS=/etc/pki/tls/private

paso() { echo; echo "== $*"; }
falla() { echo "ERROR: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || falla "ejecutar como root"
command -v kubectl >/dev/null || falla "kubectl no encontrado"

# Certificado autofirmado (temporal) y secreto TLS de k3s.
#   $1 = nombre de host, $2 = namespace, $3 = nombre del secreto
certificado() {
  local host=$1 ns=$2 secreto=$3
  local crt=$CERTS/$host-autofirmado.crt key=$KEYS/$host-autofirmado.key
  if [ ! -s "$crt" ]; then
    paso "Certificado autofirmado para $host"
    openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=$host" \
      -addext "subjectAltName=DNS:$host" -keyout "$key" -out "$crt"
    chmod 0600 "$key"
  fi

  # ---- CERTIFICADO DEFINITIVO DE NUESTRA CA (CAColdecom, instalado 2026-12-10, vence 2027-12-20) -----------
  # Certificado del servidor CON la cadena (servidor + CA) y su llave privada:
  #   /etc/pki/tls/certs/<host>-ca.crt     y     /etc/pki/tls/private/<host>-ca.key   (0600)
  # Si existen, se usan en lugar del autofirmado (que queda como respaldo). Renovar: reemplazar esos dos archivos
  # y ejecutar «bash cambio_urls.sh certificados». Traefik toma el certificado nuevo solo, sin reiniciar nada.
  # La CA está en /etc/pki/ca-trust/source/anchors/CAColdecom.crt: el portal valida AWX (AWX_VERIFICAR_SSL=si).
  if [ -s "$CERTS/$host-ca.crt" ] && [ -s "$KEYS/$host-ca.key" ]; then
    crt=$CERTS/$host-ca.crt
    key=$KEYS/$host-ca.key
  fi
  # ----------------------------------------------------------------------------------------------------------

  paso "Secreto TLS $ns/$secreto con $crt"
  kubectl -n "$ns" create secret tls "$secreto" --cert="$crt" --key="$key" --dry-run=client -o yaml | kubectl apply -f -
}

responde() {   # $1 = URL; muestra el código HTTP (Traefik responde 404 si aún no hay regla para ese nombre)
  curl -sk -o /dev/null -w '%{http_code}' --max-time 15 "$1" || true
}

case "${1:-}" in
  awx)
    paso "Comprobaciones"
    getent hosts "$AWX_HOST" || falla "$AWX_HOST no resuelve en este servidor (DNS)"
    [ "$(kubectl -n awx get awx -o name | wc -l)" = 1 ] || falla "se esperaba exactamente un recurso AWX en el namespace awx"
    AWX_CR=$(kubectl -n awx get awx -o jsonpath='{.items[0].metadata.name}')
    h_actual=$(kubectl -n awx get awx "$AWX_CR" -o jsonpath='{.spec.hostname}')
    hosts_actual=$(kubectl -n awx get awx "$AWX_CR" -o jsonpath='{.spec.ingress_hosts}')
    tls_actual=$(kubectl -n awx get awx "$AWX_CR" -o jsonpath='{.spec.ingress_tls_secret}')
    echo "Recurso AWX: $AWX_CR | hostname: ${h_actual:-(vacío)} | ingress_hosts: ${hosts_actual:-(vacío)} | ingress_tls_secret: ${tls_actual:-(vacío)}"
    echo "Ingress actuales:"; kubectl -n awx get ingress -o custom-columns=NOMBRE:.metadata.name,HOSTS:.spec.rules[*].host
    read -r -p "¿Hay jobs corriendo en AWX? Confirme que NO para continuar (escriba SI-CONTINUAR): " r
    [ "$r" = "SI-CONTINUAR" ] || falla "cancelado"

    COPIA=/root/awx-cr-antes-cambio-url.$(date +%Y%m%d%H%M%S).yaml
    kubectl -n awx get awx "$AWX_CR" -o yaml > "$COPIA"
    echo "Copia del recurso AWX: $COPIA"

    certificado "$AWX_HOST" awx awxinfra-tls

    paso "Cambiar el hostname en el recurso AWX (lo aplica el operador)"
    if [ -n "$hosts_actual" ]; then
      parche='{"spec":{"ingress_hosts":[{"hostname":"'$AWX_HOST'","tls_secret":"awxinfra-tls"}]}}'
      deshacer='{"spec":{"ingress_hosts":'$hosts_actual'}}'
    else
      parche='{"spec":{"hostname":"'$AWX_HOST'","ingress_tls_secret":"awxinfra-tls"}}'
      deshacer='{"spec":{"hostname":"'$h_actual'","ingress_tls_secret":"'$tls_actual'"}}'
    fi
    echo "Para DESHACER: kubectl -n awx patch awx $AWX_CR --type merge -p '$deshacer'"
    kubectl -n awx patch awx "$AWX_CR" --type merge -p "$parche"

    paso "Esperando a que el operador actualice el Ingress (hasta 15 min)"
    for i in $(seq 1 90); do
      kubectl -n awx get ingress -o jsonpath='{..host}' | grep -qw "$AWX_HOST" && break
      sleep 10
    done
    kubectl -n awx get ingress -o custom-columns=NOMBRE:.metadata.name,HOSTS:.spec.rules[*].host
    kubectl -n awx rollout status deployment --timeout=600s || true

    paso "Verificación"
    for i in $(seq 1 30); do [ "$(responde "https://$AWX_HOST/api/v2/ping/")" = 200 ] && break; sleep 10; done
    echo "https://$AWX_HOST/api/v2/ping/           -> $(responde "https://$AWX_HOST/api/v2/ping/") (esperado 200)"
    echo "https://awxtest.coldecom.com/api/v2/ping/ -> $(responde https://awxtest.coldecom.com/api/v2/ping/) (esperado 404: ya no se publica)"
    echo "Siguiente paso, de inmediato: bash $0 portal"
    ;;

  portal)
    paso "Comprobaciones"
    getent hosts "$PORTAL_HOST" || falla "$PORTAL_HOST no resuelve en este servidor (DNS)"
    [ "$(responde "https://$AWX_HOST/api/v2/ping/")" = 200 ] || falla "AWX aún no responde en https://$AWX_HOST: ejecute primero 'bash cambio_urls.sh awx'"

    certificado "$PORTAL_HOST" portal-usuarios portalinfra-tls

    paso "Ingress del portal (solo la nueva URL)"
    kubectl apply --dry-run=server -f "$DIR/k8s-portal-usuarios.yaml"
    kubectl apply -f "$DIR/k8s-portal-usuarios.yaml"

    paso "El portal usa la API de AWX en https://$AWX_HOST"
    ENV=/etc/portal_usuarios/portal.env
    cp -p "$ENV" "$ENV.antes-cambio-url.$(date +%Y%m%d%H%M%S)"
    sed -i "s|^AWX_URL=.*|AWX_URL=https://$AWX_HOST|" "$ENV"
    grep '^AWX_URL=' "$ENV"
    systemctl restart portal-usuarios
    sleep 3
    systemctl is-active portal-usuarios

    paso "Verificación"
    echo "https://$PORTAL_HOST/             -> $(responde "https://$PORTAL_HOST/") (esperado 200)"
    echo "https://portal-usuarios.coldecom.com/ -> $(responde https://portal-usuarios.coldecom.com/) (esperado 404: ya no se publica)"
    curl -sk --max-time 15 "https://$PORTAL_HOST/api/sesion"; echo "   (debe mostrar \"awx\": \"https://$AWX_HOST\")"
    ;;

  certificados)   # solo renueva los secretos TLS (p. ej. con el certificado definitivo de la CA); sin otros cambios
    certificado "$AWX_HOST" awx awxinfra-tls
    certificado "$PORTAL_HOST" portal-usuarios portalinfra-tls
    ;;

  *)
    echo "Uso: bash $0 awx | portal | certificados   (primero awx, luego portal)"; exit 2 ;;
esac
