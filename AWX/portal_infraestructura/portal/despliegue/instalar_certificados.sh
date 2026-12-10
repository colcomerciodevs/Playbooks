#!/usr/bin/env bash
# Instala los certificados de la CA interna (CAColdecom) para AWX y el portal, en lugar de los autofirmados.
# Se ejecuta como root en 10.181.8.209:   bash instalar_certificados.sh <carpeta>
# <carpeta> debe tener (los nombres que entrega Ciberseguridad):
#   CAinterna.cer                                   certificado de la CA (raíz)
#   httpsawxinfra.colcomercio.com.co.cer  + awxinfra.colcomercio.com.co.key
#   portalinfra.colcomercio.com.co.cer    + portalinfra.colcomercio.com.co.key
# Qué hace: comprueba que cada llave corresponda a su certificado y que la CA lo firme; guarda certificado+cadena y
# llave en /etc/pki/tls/{certs,private}/<host>-ca.{crt,key}; agrega la CA a la confianza del servidor; renueva los
# secretos TLS de k3s (cambio_urls.sh certificados; Traefik los toma sin reiniciar) y el portal pasa a validar el
# certificado de AWX (AWX_VERIFICAR_SSL=si). Al final borra la carpeta de origen (tiene las llaves privadas).
# Deshacer: borrar los <host>-ca.{crt,key} y ejecutar «bash cambio_urls.sh certificados» (vuelve al autofirmado).
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
ORIGEN=${1:?Uso: bash $0 <carpeta con los certificados>}
CERTS=/etc/pki/tls/certs
KEYS=/etc/pki/tls/private
ENV=/etc/portal_usuarios/portal.env
falla() { echo "ERROR: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || falla "ejecutar como root"
CA=$ORIGEN/CAinterna.cer
[ -s "$CA" ] || falla "falta $CA"

instalar() {   # $1 = host, $2 = archivo .cer, $3 = archivo .key
  local host=$1 cer=$ORIGEN/$2 key=$ORIGEN/$3
  [ -s "$cer" ] && [ -s "$key" ] || falla "faltan $cer o $key"
  [ "$(openssl x509 -in "$cer" -noout -pubkey | sha256sum)" = "$(openssl pkey -in "$key" -pubout | sha256sum)" ] \
    || falla "la llave $key no corresponde a $cer"
  openssl verify -CAfile "$CA" "$cer" >/dev/null || falla "$cer no está firmado por la CA"
  openssl x509 -in "$cer" -noout -ext subjectAltName | grep -qw "DNS:$host" || falla "$cer no incluye $host"
  cat "$cer" "$CA" > "$CERTS/$host-ca.crt"; chmod 0644 "$CERTS/$host-ca.crt"
  install -m 0600 "$key" "$KEYS/$host-ca.key"
  echo "$host: instalado, vence $(openssl x509 -in "$cer" -noout -enddate | cut -d= -f2)"
}
instalar awxinfra.colcomercio.com.co    httpsawxinfra.colcomercio.com.co.cer awxinfra.colcomercio.com.co.key
instalar portalinfra.colcomercio.com.co portalinfra.colcomercio.com.co.cer   portalinfra.colcomercio.com.co.key

install -m 0644 "$CA" /etc/pki/ca-trust/source/anchors/CAColdecom.crt
update-ca-trust extract

bash "$DIR/cambio_urls.sh" certificados

cp -p "$ENV" "$ENV.antes-certificados-ca"
sed -i 's/^AWX_VERIFICAR_SSL=.*/AWX_VERIFICAR_SSL=si/' "$ENV"
systemctl restart portal-usuarios; sleep 3; systemctl is-active portal-usuarios

echo; echo "== Verificación (con la confianza del sistema, sin -k)"
sleep 5
for u in https://awxinfra.colcomercio.com.co/api/v2/ping/ https://portalinfra.colcomercio.com.co/; do
  echo "$u -> $(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$u" || echo 'FALLA TLS')"
done
sudo -u ansible python3 -c "import urllib.request; urllib.request.urlopen('https://awxinfra.colcomercio.com.co/api/v2/ping/', timeout=15); print('portal (usuario ansible) -> AWX con certificado validado: OK')"

rm -rf -- "$ORIGEN"
echo "Carpeta de origen borrada: $ORIGEN"
