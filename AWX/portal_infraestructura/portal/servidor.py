#!/usr/bin/env python3
"""Portal de gestión de usuarios (autoservicio frente a AWX). Instalación: portal/despliegue/LEEME.md

- Inicio de sesión con las cuentas de AWX, igual que la interfaz web de AWX: GET/POST /api/login/.
  La sesión de AWX (cookies) queda solo en la memoria del portal y vence sola (30 min).
  La clave no se guarda. No se crean tokens ni objetos en AWX.
- Lee el proyecto del módulo gestion_usuarios en modo solo lectura (catálogos, perfiles, comunes, inventario).
- Lee las encuestas en vivo desde AWX al iniciar sesión.
- PORTAL_MODO=simulacion (por defecto): solo muestra lo que se enviaría.
  PORTAL_MODO=real: además permite lanzar la plantilla con la sesión de la persona y seguir el job.

Uso:  python3 servidor.py [puerto]                     (simulación, 127.0.0.1:8080)
      PORTAL_MODO=real python3 servidor.py [puerto]    (lanza de verdad)
"""
import datetime
import difflib
import glob
import hashlib
import io
import ipaddress
import http.cookiejar
import json
import os
import pwd
import re
import secrets
import shlex
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yaml

AQUI = os.path.dirname(os.path.abspath(__file__))
# Raíz de portal_infraestructura: portal/ (esta aplicación) y modulos/<módulo>/ (lo que usa cada módulo).
RAIZ = os.path.dirname(AQUI)
# Proyecto Ansible del módulo Gestión Usuarios (el mismo que usa AWX). En el servidor de Ansible:
#   PROYECTO=/ansible/Playbooks/AWX/portal_infraestructura/modulos/gestion_usuarios
# No depende de cómo llegue el proyecto a esa carpeta (Git, Azure DevOps, rsync...).
PROYECTO = os.environ.get("PROYECTO", os.path.join(RAIZ, "modulos", "gestion_usuarios"))
AWX_URL = os.environ.get("AWX_URL", "https://awxinfra.colcomercio.com.co").rstrip("/")
AWX_VERIFICAR_SSL = os.environ.get("AWX_VERIFICAR_SSL", "no").lower() in ("si", "sí", "yes", "true", "1")
MODO_REAL = os.environ.get("PORTAL_MODO", "simulacion").lower() == "real"
SESION_SEGUNDOS = 1800  # igual que SESSION_COOKIE_AGE de AWX
REPETIDO_SEGUNDOS = 60  # misma solicitud lanzada dos veces en este lapso = doble clic
REGISTRO = os.environ.get("PORTAL_REGISTRO", os.path.join(AQUI, "portal.log"))
# Carpeta persistente de gestion_usuarios (gestion_dir_persistente de vars/comunes.yml): los informes
# Excel (reportes/) y el almacén de llaves (keys/). En el servidor de Ansible es la misma ruta.
GESTION_DIR = os.environ.get("GESTION_DIR", "/data/work/gestion_usuarios")
DIR_REPORTES = os.path.join(GESTION_DIR, "reportes")
DIR_LLAVES = os.path.join(GESTION_DIR, "keys")
# Detrás de Traefik con HTTPS: la cookie de sesión lleva "Secure" (el navegador solo la envía por HTTPS).
COOKIE_SEGURA = os.environ.get("PORTAL_COOKIE_SEGURA", "no").lower() in ("si", "sí", "yes", "true", "1")
_COOKIE = "HttpOnly; SameSite=Strict; Path=/" + ("; Secure" if COOKIE_SEGURA else "")
# Dirección de escucha. Detrás de Traefik (k3s) debe ser la IP del servidor: el pod de Traefik no llega
# al 127.0.0.1 del servidor. El puerto NO se abre en el firewall público (solo lo alcanza la red de pods).
ESCUCHA = os.environ.get("PORTAL_ESCUCHA", "127.0.0.1")
# Cabeceras de seguridad (la página no carga nada externo).
CABECERAS_SEGURIDAD = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
# ---- Módulo Reportes de Capacidad: informes de la plantilla de AWX en CAP_DIR; grupos editables por Capacidad-Admin ----
CAP_DIR = os.environ.get("CAP_DIR", "/data/work/capacidad")                 # dueño ansible (los pods de AWX escriben ahí)
CAP_EQUIPO = os.environ.get("CAP_EQUIPO", "Capacidad")                      # ver y generar informes
CAP_EQUIPO_ADMIN = os.environ.get("CAP_EQUIPO_ADMIN", "Capacidad-Admin")    # además, editar grupos
CAP_PLANTILLA_ID = int(os.environ.get("CAP_PLANTILLA_ID", "0"))             # «CAPACIDAD | Generar reporte» (0 = aún no existe)
# ---- Módulo Certificados: playbook existente del servidor, ejecutado con el ansible-core local (no AWX) ----
CERT_COLECCIONES = os.path.join(RAIZ, "modulos", "certificados", "collections")  # community.crypto
CERT_PLAYBOOK = os.environ.get("CERT_PLAYBOOK", "/ansible/Playbooks/Certificados/generar_csr.yml")
CERT_DIR = os.environ.get("CERT_DIR", "/data/work/certificados")          # dueño ansible, 0700
CERT_ANSIBLE = os.environ.get("CERT_ANSIBLE", "/usr/local/bin/ansible-playbook")
CERT_EQUIPO = os.environ.get("CERT_EQUIPO", "Certificados")               # equipo de AWX con acceso al módulo
CERT_MAX_SAN = 50
_cert_candado = threading.Lock()
# Pie de página y «Acerca de» (opcionales en portal.env): área responsable y contacto de soporte.
PORTAL_VERSION = "2.0"
PORTAL_AREA = os.environ.get("PORTAL_AREA", "")
PORTAL_SOPORTE = os.environ.get("PORTAL_SOPORTE", "")
VENTANA_LLAVES = 120  # segundos de margen alrededor del job para decidir si una llave la generó ese job

# Operaciones del portal -> plantilla de AWX
# Módulos del portal. Cada uno agrupa operaciones (plantillas de AWX): la persona ve el módulo si puede
# ejecutar al menos una de ellas. Para un módulo nuevo: agregar sus operaciones a OPERACIONES y una entrada aquí.
# "ops": se ve si la persona puede ejecutar alguna de esas plantillas. "equipo": se ve si pertenece a ese equipo
# de AWX (o es administrador de AWX), para módulos que no usan plantillas de AWX.
MODULOS = [
    {"id": "gestion-usuarios", "nombre": "Gestión Usuarios",
     "descripcion": "Crear, cambiar contraseña, forzar cambio, bloquear o eliminar cuentas Linux, permisos en carpetas y auditoría.",
     "ops": ["crear_contrasena", "crear_llave", "cambiar", "forzar", "bloquear", "carpetas", "auditoria"]},
    {"id": "certificados", "nombre": "Certificados",
     "descripcion": "Generar la llave privada y el CSR (request) de un certificado para enviarlo a la CA, y descargarlos.",
     "equipo": CERT_EQUIPO},
    {"id": "capacidad", "nombre": "Reportes de Capacidad",
     "descripcion": "Consumo de CPU y RAM de las aplicaciones críticas (datos de Zabbix): informes mensuales, gráficas y tendencias.",
     "equipo": [CAP_EQUIPO, CAP_EQUIPO_ADMIN]},
]

OPERACIONES = {
    "crear_contrasena": {"tipo": "workflow_job_templates", "id": 54, "nombre": "USUARIOS | WF - Crear con contraseña"},
    "crear_llave":      {"tipo": "workflow_job_templates", "id": 61, "nombre": "USUARIOS | WF - Crear con llave"},
    "cambiar":          {"tipo": "workflow_job_templates", "id": 52, "nombre": "USUARIOS | WF - Cambiar contraseña"},
    "forzar":           {"tipo": "workflow_job_templates", "id": 63, "nombre": "USUARIOS | WF - Forzar cambio de contraseña"},
    "bloquear":         {"tipo": "workflow_job_templates", "id": 56, "nombre": "USUARIOS | WF - Bloquear o eliminar"},
    "auditoria":        {"tipo": "job_templates",          "id": 49, "nombre": "USUARIOS | 3 - Auditoría"},
    # id 0 = aún no existe en AWX: la opción aparece bloqueada hasta poner el id real del workflow.
    # solo_admin: en pruebas, solo la usa el superusuario de AWX (los demás la ven deshabilitada).
    "carpetas":         {"tipo": "workflow_job_templates", "id": 68, "nombre": "USUARIOS | WF - Permisos en carpetas",
                         "solo_admin": True},
}

SESIONES = {}  # sid -> {usuario, nombre, admin, permitidas, encuestas, awx, expira, lanzados, jobs}
_candado = threading.Lock()


# ---------------------------------------------------------------------------
# AWX: sesión de la persona (cookies sessionid + csrftoken), como la interfaz web
# ---------------------------------------------------------------------------
class SesionAwxVencida(Exception):
    pass


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    """No seguir redirecciones: tras iniciar sesión AWX redirige a 'next' y basta con la cookie."""
    def redirect_request(self, *args, **kwargs):
        return None


class ClienteAwx:
    def __init__(self):
        self.cookies = http.cookiejar.CookieJar()
        ctx = ssl.create_default_context()
        if not AWX_VERIFICAR_SSL:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        self.abridor = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ctx), urllib.request.HTTPCookieProcessor(self.cookies), _SinRedireccion())

    def _cookie(self, nombre):
        return next((c.value for c in self.cookies if c.name == nombre), "")

    def _peticion(self, metodo, ruta, cuerpo=None, tipo="application/json"):
        req = urllib.request.Request(AWX_URL + ruta, data=cuerpo, method=metodo)
        # /api/login/ es la página de inicio de sesión de AWX: solo responde HTML (con JSON da 406)
        req.add_header("Accept", "text/html" if ruta.startswith(("/api/login/", "/api/logout/")) else "application/json")
        req.add_header("Referer", AWX_URL + "/api/login/")
        if cuerpo is not None:
            req.add_header("Content-Type", tipo)
        if metodo != "GET" and self._cookie("csrftoken"):
            req.add_header("X-CSRFToken", self._cookie("csrftoken"))
        return self.abridor.open(req, timeout=30)

    def iniciar(self, usuario, clave):
        """True si AWX aceptó usuario y clave (queda la cookie sessionid)."""
        self._peticion("GET", "/api/login/").read()
        cuerpo = urllib.parse.urlencode({"username": usuario, "password": clave, "next": "/api/v2/"}).encode()
        codigo = 200
        try:
            self._peticion("POST", "/api/login/", cuerpo, "application/x-www-form-urlencoded").read()
        except urllib.error.HTTPError as e:
            codigo = e.code
            if e.code not in (301, 302, 303, 400, 401):  # 3xx = éxito (redirige a 'next'); 400/401 = rechazo
                raise
        # Diagnóstico sin datos sensibles: solo el código y los NOMBRES de las cookies
        sys.stderr.write(f"login AWX: respuesta {codigo}, cookies {sorted(c.name for c in self.cookies)}\n")
        return codigo not in (400, 401) and self.hay_sesion()

    def hay_sesion(self):
        # AWX 24 llama a la cookie 'awx_sessionid'; versiones anteriores, 'sessionid'
        return any(c.name.endswith("sessionid") and c.value for c in self.cookies)

    def get(self, ruta):
        try:
            with self._peticion("GET", ruta) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise SesionAwxVencida() from None
            raise

    def post(self, ruta, datos):
        """Devuelve (código, json). No lanza excepción por 4xx: el portal muestra el mensaje de AWX."""
        try:
            with self._peticion("POST", ruta, json.dumps(datos).encode()) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise SesionAwxVencida() from None
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {"detail": f"AWX respondió {e.code}"}

    def cerrar(self):
        try:
            self._peticion("GET", "/api/logout/").read()
        except Exception:
            pass


def iniciar_sesion(usuario, clave):
    """Devuelve (sesion, error). Inicia sesión en AWX, calcula permisos y lee las encuestas."""
    if not usuario or not clave:
        return None, "Escriba usuario y contraseña."
    awx = ClienteAwx()
    try:
        if not awx.iniciar(usuario, clave):
            return None, "Usuario o contraseña incorrectos."
        me = awx.get("/api/v2/me/")["results"][0]
    except urllib.error.HTTPError as e:
        return None, f"AWX respondió {e.code}."
    except SesionAwxVencida:
        return None, "Usuario o contraseña incorrectos."
    except Exception as e:
        return None, f"No se pudo contactar AWX ({type(e).__name__})."

    permitidas, encuestas = [], {}
    for op, t in OPERACIONES.items():
        if t.get("solo_admin") and not me.get("is_superuser"):
            continue
        try:
            if not awx.get(f"/api/v2/{t['tipo']}/?id={t['id']}&role_level=execute_role").get("count"):
                continue
            spec = awx.get(f"/api/v2/{t['tipo']}/{t['id']}/survey_spec/").get("spec", [])
            encuestas[op] = {"id": t["id"], "nombre": t["nombre"], "preguntas": {q["variable"]: q for q in spec}}
            permitidas.append(op)
        except Exception:
            pass
    # Módulos por equipo de AWX (sin plantillas): pertenece al equipo o es administrador de AWX.
    equipos = []
    try:
        equipos = [t["name"] for t in awx.get(f"/api/v2/users/{me['id']}/teams/?page_size=200").get("results", [])]
    except Exception:
        pass
    sesion = {
        "usuario": me["username"],
        "nombre": (f"{me.get('first_name', '')} {me.get('last_name', '')}").strip() or me["username"],
        "admin": bool(me.get("is_superuser")),
        "permitidas": permitidas,
        "equipos": equipos,
        "encuestas": encuestas,
        "awx": awx,
        "cert_llaves": {},   # token -> ruta de la .key generada por esta persona en esta sesión
        "expira": time.time() + SESION_SEGUNDOS,
        "lanzados": {},  # huella de la solicitud -> (momento, id del job)
        "jobs": {},      # id -> {tipo, plantilla, resumen, url, fecha}: solo se siguen jobs lanzados en esta sesión
    }
    return sesion, None


def modulo_permitido(s, mod_id):
    m = next((x for x in MODULOS if x["id"] == mod_id), None)
    if not m:
        return False
    if "equipo" in m:   # uno o varios equipos de AWX (basta pertenecer a uno)
        equipos = m["equipo"] if isinstance(m["equipo"], list) else [m["equipo"]]
        return s["admin"] or any(e in s.get("equipos", []) for e in equipos)
    return any(o in s["permitidas"] for o in m["ops"])


# ============================ Módulo Certificados ============================
_RE_DNS = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_RE_IPV4 = re.compile(r"^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$")


def _cert_carpeta():
    return os.path.join(CERT_DIR, "cert_%d" % datetime.date.today().year)


def cert_datos_fijos():
    """Datos de la organización de vars.yml (se muestran en el portal; no se editan)."""
    try:
        with open(os.path.join(os.path.dirname(CERT_PLAYBOOK), "vars.yml"), encoding="utf-8") as f:
            v = yaml.safe_load(f) or {}
    except OSError:
        return []
    campos = [("País", "country_name"), ("Departamento", "state_name"), ("Ciudad", "locality_name"),
              ("Organización", "organization_name"), ("Unidad", "organizational_unit_name"), ("Dirección", "street_address"),
              ("Código postal", "postal_code"), ("Número de serie (NIT)", "serial_number"), ("Categoría", "business_category"),
              ("Jurisdicción", "jurisdiction_country")]
    return [[t, str(v.get(k, ""))] for t, k in campos if k in v]


def cert_validar(d):
    """Normaliza y valida CN y SAN. Devuelve {ok, errores, avisos, cn, san, existe}."""
    errores, avisos = [], []
    cn = (d.get("cn") or "").strip().lower().rstrip(".")
    if not cn:
        errores.append("Escriba el nombre común (CN).")
    elif not _RE_DNS.match(cn) or len(cn) > 64:
        errores.append(f"Nombre común inválido: «{cn}». Use un nombre DNS (ej. www.ktronix.com o *.ktronix.com), máximo 64 caracteres.")
    san, vistos = [], set()
    for x in re.split(r"[\s,;]+", (d.get("san") or "").strip()):
        x = re.sub(r"^(dns|ip):", "", x.strip().lower()).rstrip(".")
        if not x or x in vistos:
            continue
        vistos.add(x)
        if _RE_IPV4.match(x):
            san.append("IP:" + x)
        elif _RE_DNS.match(x) and len(x) <= 253:
            san.append("DNS:" + x)
        else:
            errores.append(f"Nombre alternativo inválido: «{x}». Use nombres DNS (ej. ktronix.com) o direcciones IPv4.")
    if cn and not errores and cn not in vistos:
        san.insert(0, "DNS:" + cn)
        avisos.append(f"Se agregó el nombre común {cn} a los nombres alternativos (las CA lo exigen).")
    if len(san) > CERT_MAX_SAN:
        errores.append(f"Máximo {CERT_MAX_SAN} nombres alternativos.")
    existe = bool(cn) and not errores and os.path.exists(os.path.join(_cert_carpeta(), cn + ".key"))
    if existe:
        avisos.append(f"Ya existe una llave para {cn} en {_cert_carpeta()}. Marque «Regenerar» para crear una nueva "
                      "(la anterior se guarda en la carpeta anteriores/).")
    return {"ok": not errores, "errores": errores, "avisos": avisos, "cn": cn, "san": san, "existe": existe}


def _cert_nombre_descarga(nombre):
    return nombre.replace("*", "wildcard")


def cert_lista():
    """Certificados generados (los CSR; la llave privada solo la descarga quien la generó, en su sesión)."""
    filas = []
    for csr in sorted(glob.glob(os.path.join(CERT_DIR, "cert_*", "*.csr")), key=os.path.getmtime, reverse=True)[:200]:
        meta = {}
        try:
            with open(csr[:-4] + ".json", encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            pass
        filas.append({"cn": os.path.basename(csr)[:-4], "carpeta": os.path.basename(os.path.dirname(csr)),
                      "fecha": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(csr))),
                      "usuario": meta.get("usuario", ""), "san": meta.get("san", []), "comentario": meta.get("comentario", "")})
    return {"ok": True, "certificados": filas, "carpeta": _cert_carpeta(), "datos_fijos": cert_datos_fijos()}


def cert_generar(d, s):
    v = cert_validar(d)
    if not v["ok"]:
        return v
    if v["existe"] and not d.get("regenerar"):
        return {**v, "ok": False, "errores": ["Ya existe una llave para ese nombre común: marque «Regenerar» si necesita una nueva."]}
    comentario = (d.get("comentario") or "").strip()[:300]
    carpeta, cn = _cert_carpeta(), v["cn"]
    base = os.path.join(carpeta, cn)
    with _cert_candado:
        if v["existe"]:   # el playbook reutiliza una llave existente: la anterior se aparta antes
            destino = os.path.join(carpeta, "anteriores", time.strftime("%Y%m%d-%H%M%S"))
            os.makedirs(destino, mode=0o700, exist_ok=True)
            for ext in (".key", ".csr", ".json", ".log"):
                if os.path.exists(base + ext):
                    shutil.move(base + ext, os.path.join(destino, cn + ext))
        os.makedirs(carpeta, mode=0o700, exist_ok=True)
        # Sin root: el portal corre como ansible; los archivos quedan a su nombre (cert_become/cert_owner del playbook).
        ev = {"cn": cn, "san": ",".join(v["san"]), "cert_path": carpeta, "cert_become": False,
              "cert_owner": pwd.getpwuid(os.getuid()).pw_name}
        tmp = os.path.join(carpeta, ".ev-%s.json" % secrets.token_hex(6))
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump(ev, f)
        # El servicio no ve /home (ProtectHome): temporales de ansible en /tmp (privado del servicio, PrivateTmp).
        entorno = {**os.environ, "HOME": "/tmp", "ANSIBLE_LOCAL_TEMP": "/tmp/.ansible-portal",
                   "ANSIBLE_REMOTE_TEMP": "/tmp/.ansible-portal/remoto",
                   "ANSIBLE_COLLECTIONS_PATHS": CERT_COLECCIONES,
                   "ANSIBLE_LOCALHOST_WARNING": "false", "ANSIBLE_NOCOLOR": "1", "ANSIBLE_RETRY_FILES_ENABLED": "false"}
        try:
            r = subprocess.run(shlex.split(CERT_ANSIBLE) + [CERT_PLAYBOOK, "-e", "@" + tmp], cwd=os.path.dirname(CERT_PLAYBOOK),
                               env=entorno, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
            salida, rc = r.stdout.decode("utf-8", "replace"), r.returncode
        except subprocess.TimeoutExpired:
            salida, rc = "Tiempo agotado (180 s).", -1
        except OSError as e:
            salida, rc = f"No se pudo ejecutar {CERT_ANSIBLE}: {e}", -1
        finally:
            os.unlink(tmp)
        with open(os.open(base + ".log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(salida)
    ok = rc == 0 and os.path.exists(base + ".key") and os.path.exists(base + ".csr")
    registrar(s, "certificado_generado" if ok else "certificado_fallido", cn=cn, san=v["san"], comentario=comentario,
              regenerado=v["existe"])
    if not ok:
        resumen = [l for l in salida.splitlines() if "fatal" in l or "ERROR" in l or "msg" in l][-5:] or salida.splitlines()[-5:]
        return {"ok": False, "errores": ["No se pudo generar el CSR."] + resumen, "avisos": v["avisos"]}
    with open(os.open(base + ".json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump({"usuario": s["usuario"], "fecha": time.strftime("%Y-%m-%d %H:%M:%S"), "san": v["san"],
                   "comentario": comentario}, f, ensure_ascii=False)
    token = secrets.token_urlsafe(16)
    s["cert_llaves"][token] = base + ".key"
    return {"ok": True, "cn": cn, "san": v["san"], "carpeta": carpeta, "avisos": v["avisos"], "token_llave": token,
            "csr_carpeta": os.path.basename(carpeta)}


# ========================= Módulo Reportes de Capacidad =========================
# Los informes los genera la plantilla de AWX «CAPACIDAD | Generar reporte» (modulos/capacidad/reporte_capacidad.yml)
# en CAP_DIR/reportes; los grupos de aplicación (grupo -> IPs) están en CAP_DIR/grupos.json, que edita Capacidad-Admin.
_CAP_TIPOS = {"mensuales": "mensual", "parciales": "parcial"}
_RE_CAP_GRUPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./-]{0,59}$")
_RE_CAP_ARCHIVO = re.compile(r"^[A-Za-z0-9_.-]+\.json$")
CAP_ATENCION, CAP_CRITICO = 80, 90   # % máximo de CPU o RAM: >80 alta carga, >=90 crítico (mismas reglas que la app anterior)


def cap_es_admin(s):
    return s["admin"] or CAP_EQUIPO_ADMIN in s.get("equipos", [])


def cap_grupos_leer():
    try:
        with open(os.path.join(CAP_DIR, "grupos.json"), encoding="utf-8") as f:
            d = json.load(f)
        return {"ok": True, "grupos": d.get("grupos", []), "modificado": d.get("modificado", ""), "por": d.get("por", "")}
    except FileNotFoundError:
        return {"ok": True, "grupos": [], "modificado": "", "por": "", "avisos": [f"Aún no existe {CAP_DIR}/grupos.json."]}


def cap_grupos_guardar(d, s):
    """Reemplaza la lista completa de grupos (la envía la pantalla de edición). Valida nombres e IPv4."""
    errores, grupos, vistos, total = [], [], set(), 0
    for g in d.get("grupos") or []:
        nombre = str(g.get("nombre") or "").strip()
        if not _RE_CAP_GRUPO.match(nombre):
            errores.append(f"Nombre de grupo inválido: «{nombre[:60]}» (letras, números, espacio, _ . / -; hasta 60).")
            continue
        if nombre.upper() in vistos:
            errores.append(f"Grupo repetido: {nombre}.")
            continue
        vistos.add(nombre.upper())
        ips = []
        for ip in (g.get("ips") or []):
            ip = str(ip).strip()
            if not ip:
                continue
            try:
                if ipaddress.ip_address(ip).version != 4:
                    raise ValueError
            except ValueError:
                errores.append(f"{nombre}: «{ip[:40]}» no es una IPv4.")
                continue
            if ip in ips:
                continue
            ips.append(ip)
        if not ips:
            errores.append(f"El grupo {nombre} no tiene IPs.")
        total += len(ips)
        grupos.append({"nombre": nombre, "ips": ips})
    if total > 2000:
        errores.append("Demasiadas IPs (máximo 2000).")
    if errores:
        return {"ok": False, "errores": errores}
    antes = {g["nombre"]: set(g["ips"]) for g in cap_grupos_leer()["grupos"]}
    ahora = {g["nombre"]: set(g["ips"]) for g in grupos}
    cambios = {"creados": sorted(set(ahora) - set(antes)), "eliminados": sorted(set(antes) - set(ahora)),
               "modificados": sorted(n for n in set(ahora) & set(antes) if ahora[n] != antes[n])}
    destino = os.path.join(CAP_DIR, "grupos.json")
    if os.path.isfile(destino):
        shutil.copy2(destino, destino + ".anterior")
    tmp = destino + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"grupos": grupos, "modificado": time.strftime("%Y-%m-%d %H:%M"), "por": s["usuario"]}, f,
                  ensure_ascii=False, indent=2)
    os.replace(tmp, destino)
    registrar(s, "capacidad_grupos", **cambios, grupos=len(grupos), ips=total)
    return {"ok": True, **cap_grupos_leer(), "cambios": cambios}


def cap_lista():
    base, informes = os.path.join(CAP_DIR, "reportes"), []
    for grupo in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        for carpeta, tipo in _CAP_TIPOS.items():
            for ruta in glob.glob(os.path.join(base, glob.escape(grupo), carpeta, "*.json")):
                try:
                    with open(ruta, encoding="utf-8") as f:
                        d = json.load(f)
                except (OSError, ValueError):
                    continue
                sv = d.get("servidores") or []
                informes.append({"ruta": f"{grupo}/{carpeta}/{os.path.basename(ruta)}", "grupo": d.get("aplicacion", grupo),
                                 "periodo": d.get("mes_reporte", ""), "tipo": tipo, "servidores": len(sv),
                                 "criticos": sum(1 for x in sv if cap_estado(x) == "critico"),
                                 "atencion": sum(1 for x in sv if cap_estado(x) == "alta"),
                                 "generado": d.get("generado", ""), "inicio": (d.get("periodo") or {}).get("inicio", "")})
    informes.sort(key=lambda x: (x["inicio"], x["grupo"]), reverse=True)
    return {"ok": True, "informes": informes}


def cap_estado(srv):
    m = max(srv.get("cpu_max_pct") or 0, srv.get("ram_max_pct") or 0)
    return "critico" if m >= CAP_CRITICO else "alta" if m > CAP_ATENCION else "estable"


def cap_resumen(d):
    """Resumen por reglas (sin IA): solo datos del informe."""
    sv = d.get("servidores") or []
    for x in sv:
        x["estado"] = cap_estado(x)
    criticos = [x for x in sv if x["estado"] == "critico"]
    alta = [x for x in sv if x["estado"] == "alta"]
    frases = [f"{d.get('aplicacion', '')} · {d.get('mes_reporte', '')}: {len(sv)} servidores analizados; "
              f"{len(criticos)} en estado crítico (pico ≥ {CAP_CRITICO} %), {len(alta)} con alta carga (pico > {CAP_ATENCION} %) "
              f"y {len(sv) - len(criticos) - len(alta)} estables."]
    for x in sorted(criticos + alta, key=lambda x: -max(x.get("cpu_max_pct") or 0, x.get("ram_max_pct") or 0)):
        partes = []
        for clave, nombre in (("cpu", "CPU"), ("ram", "RAM")):
            if (x.get(f"{clave}_max_pct") or 0) > CAP_ATENCION:
                pico = (x.get(f"{clave}_max_date") or "").split(" | ")[0]
                partes.append(f"{nombre} máx. {x[f'{clave}_max_pct']:.1f} % ({pico}; promedio {x.get(f'{clave}_avg_pct') or 0:.1f} %)")
        frases.append(f"{'CRÍTICO' if x['estado'] == 'critico' else 'Alta carga'} · {x.get('nombre')} "
                      f"({x.get('cpu_cores') or '?'} vCPU, {x.get('memoria_gb') or '?'} GB): " + "; ".join(partes) + ".")
    if d.get("sin_datos"):
        frases.append("Sin datos en Zabbix: " + ", ".join(f"{x['ip']} ({x['motivo']})" for x in d["sin_datos"]) + ".")
    return frases


def cap_informe(ruta_rel):
    partes = ruta_rel.split("/")
    if (len(partes) != 3 or not _RE_CAP_GRUPO.match(partes[0]) or partes[1] not in _CAP_TIPOS
            or not _RE_CAP_ARCHIVO.match(partes[2])):
        return {"ok": False, "errores": ["Informe no válido."]}
    base = os.path.join(CAP_DIR, "reportes")
    real = _dentro(os.path.join(base, *partes), base)
    if not real or not os.path.isfile(real):
        return {"ok": False, "errores": ["El informe no existe."]}
    with open(real, encoding="utf-8") as f:
        d = json.load(f)
    tendencias = {}
    graf = os.path.join(os.path.dirname(real), "graphs", partes[2][:-5] + "_trends.json")
    if os.path.isfile(graf):
        with open(graf, encoding="utf-8") as f:
            tendencias = json.load(f).get("data", {})
    d.pop("analisis_ia", None)   # texto de la IA anterior: no verificado, no se muestra
    return {"ok": True, "ruta": ruta_rel, "tipo": _CAP_TIPOS[partes[1]], "resumen": cap_resumen(d), "informe": d,
            "tendencias": tendencias, "umbrales": {"atencion": CAP_ATENCION, "critico": CAP_CRITICO}}


def cap_generar(d, s):
    """Lanza la plantilla de AWX con la sesión de la persona (AWX decide si tiene permiso de ejecutarla)."""
    if not MODO_REAL:
        return {"ok": False, "errores": ["El portal está en modo simulación: no lanza plantillas."]}
    if not CAP_PLANTILLA_ID:
        return {"ok": False, "errores": ["La plantilla «CAPACIDAD | Generar reporte» aún no está configurada (CAP_PLANTILLA_ID)."]}
    existentes = {g["nombre"] for g in cap_grupos_leer()["grupos"]}
    grupos = [g for g in (d.get("grupos") or []) if isinstance(g, str)]
    errores = [f"El grupo {g} no existe." for g in grupos if g not in existentes]
    if not grupos:
        errores.append("Elija al menos un grupo.")
    ev = {"cap_grupos": ",".join(grupos), "cap_mes": "", "cap_inicio": "", "cap_fin": ""}
    if d.get("modo") == "rango":
        ini, fin = str(d.get("inicio") or ""), str(d.get("fin") or "")
        try:
            a, b = datetime.date.fromisoformat(ini), datetime.date.fromisoformat(fin)
            if (a.year, a.month) != (b.year, b.month) or b < a:
                errores.append("El rango debe estar dentro de un mismo mes y la fecha final no puede ser anterior a la inicial.")
            elif b > datetime.date.today():
                errores.append("La fecha final no puede ser futura.")
        except ValueError:
            errores.append("Indique fecha inicial y final.")
        ev.update(cap_inicio=ini, cap_fin=fin)
    else:
        mes = str(d.get("mes") or "")
        if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", mes):
            errores.append("Indique el mes (AAAA-MM).")
        elif mes > time.strftime("%Y-%m"):
            errores.append("El mes no puede ser futuro.")
        ev["cap_mes"] = mes
    if errores:
        return {"ok": False, "errores": errores}
    try:
        codigo, resp = s["awx"].post(f"/api/v2/job_templates/{CAP_PLANTILLA_ID}/launch/", {"extra_vars": ev})
    except SesionAwxVencida:
        raise
    except Exception as e:
        return {"ok": False, "errores": [f"No se pudo lanzar en AWX ({type(e).__name__})."]}
    if codigo not in (200, 201):
        registrar(s, "capacidad_rechazado", plantilla=CAP_PLANTILLA_ID, codigo=codigo, grupos=grupos)
        return {"ok": False, "errores": [f"AWX rechazó el lanzamiento ({codigo}): {_mensaje_awx(resp)}"]}
    job_id = resp.get("job") or resp.get("id")
    periodo = ev["cap_mes"] or f"{ev['cap_inicio']} a {ev['cap_fin']}"
    with _candado:
        s["jobs"][str(job_id)] = {"tipo": "job", "plantilla": "CAPACIDAD | Generar reporte",
                                  "resumen": f"{', '.join(grupos)} · {periodo}", "url": url_job("job", job_id),
                                  "fecha": time.strftime("%H:%M"), "_op": "capacidad"}
    registrar(s, "capacidad_lanzado", plantilla=CAP_PLANTILLA_ID, job=job_id, grupos=grupos, periodo=periodo)
    return {"ok": True, "job": {"id": job_id, "url": url_job("job", job_id)}}


def registrar(sesion, evento, **campos):
    """Registro local del portal. Nunca incluye contraseñas ni extra_vars completos."""
    linea = {"fecha": time.strftime("%Y-%m-%d %H:%M:%S"), "usuario": sesion["usuario"], "evento": evento, **campos}
    with _candado, open(REGISTRO, "a", encoding="utf-8") as f:
        f.write(json.dumps(linea, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# Lectura del proyecto (cada petición relee: refleja cambios sin reiniciar)
# ---------------------------------------------------------------------------
def _yaml(ruta):
    with open(ruta, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _descripcion_catalogo(ruta):
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            m = re.match(r"#\s*Catálogo:\s*(.+)", linea)
            if m:
                return m.group(1).strip()
    return ""


def leer_inventario(ruta):
    """Parser simple de INI de Ansible: grupos, hosts y :children."""
    hosts, hijos, ips, actual, tipo = {}, {}, {}, None, None
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if not linea or linea[0] in "#;":
                continue
            m = re.match(r"\[([^\]:]+)(?::(\w+))?\]$", linea)
            if m:
                actual, tipo = m.group(1), m.group(2)
                if tipo == "children":
                    hijos.setdefault(actual, [])
                elif tipo is None:
                    hosts.setdefault(actual, [])
                continue
            nombre = linea.split()[0]
            if tipo == "children":
                hijos[actual].append(nombre)
            elif tipo is None and actual:
                hosts[actual].append(nombre)
                m = re.search(r"\bansible_host=(\S+)", linea)
                if m:
                    ips[nombre] = m.group(1)

    def resolver(g, visto=()):
        r = set(hosts.get(g, []))
        for h in hijos.get(g, []):
            if h not in visto:
                r |= resolver(h, visto + (g,))
        return r

    grupos = {g: sorted(resolver(g)) for g in set(hosts) | set(hijos)}
    todos = sorted(set().union(*grupos.values())) if grupos else []
    grupos["all"] = todos
    return grupos, todos, ips


def leer_datos(sesion):
    comunes = _yaml(os.path.join(PROYECTO, "vars/comunes.yml"))
    perf = _yaml(os.path.join(PROYECTO, "vars/perfiles.yml"))
    perfiles = {}
    for nombre, p in (perf.get("perfiles") or {}).items():
        cmds = list(p.get("comandos") or [])
        for s in p.get("servicios") or []:
            for a in p.get("acciones") or []:
                cmds.append(f"systemctl/service {s} {a}")
        exactos = list(p.get("comandos") or []) + [f"{s} {a}" for s in p.get("servicios") or [] for a in p.get("acciones") or []]
        perfiles[nombre] = {
            "_exactos": [re.sub(r"\s+", " ", x).strip() for x in exactos],   # para ver si un perfil cubre un permiso explícito
            "descripcion": p.get("descripcion", ""),
            "sudo": p.get("sudo", "ninguno"),
            "nopasswd": bool(p.get("sudo_nopasswd", False)),
            "grupo_sudo": p.get("grupo_sudo", ""),
            "solo_contrasena": bool(p.get("solo_contrasena", False))
            or (bool(p.get("grupo_sudo")) and not p.get("sudo_nopasswd", False)),
            "comandos_libres": p.get("comandos_libres") or [],
            "comandos": cmds,
            "prohibidos": p.get("prohibidos") or [],
            "grupo": p.get("grupo", ""),          # grupo primario que da el perfil
            "grupos": p.get("grupos") or [],      # grupos secundarios que siempre agrega
        }

    catalogos = {}
    for ruta in sorted(glob.glob(os.path.join(PROYECTO, "vars/catalogos/*.yml"))):
        nombre = os.path.splitext(os.path.basename(ruta))[0]
        c = _yaml(ruta)
        dflt = c.get("catalogo_defaults") or {}
        usuarios = []
        for u in c.get("usuarios") or []:
            r = dict(dflt)
            r.update(u)
            usuarios.append({
                "usuario": str(r.get("usuario", r.get("name", ""))).lower().strip(),
                "nombre": r.get("nombre", r.get("comment", "")),
                "grupo": r.get("grupo", ""),    # debe venir vacío: los grupos los da el perfil
                "grupos": r.get("grupos") or [],
                "perfil": r.get("perfil", ""),  # vacío = manda la encuesta
                "sin_caducidad": bool(r.get("contrasena_sin_caducidad", False)),
                "ssh_origen": [str(x) for x in (r.get("ssh_origen") or [])],
            })
        catalogos[nombre] = {"descripcion": _descripcion_catalogo(ruta), "usuarios": usuarios}

    grupos, todos, ips = leer_inventario(os.path.join(PROYECTO, "inventario/hosts.ini"))
    # Grupos de cada servidor (para mostrarlos al buscar), sin 'all'
    grupos_de = {}
    for g, hs in grupos.items():
        if g != "all":
            for h in hs:
                grupos_de.setdefault(h, []).append(g)

    return {
        "comunes": {
            "regex_usuario": comunes.get("regex_nombre_usuario", "^[a-z_][a-z0-9_.-]{0,31}$"),
            "grupos_prohibidos": comunes.get("grupos_prohibidos", []),
            "usuarios_protegidos": comunes.get("usuarios_protegidos", []),
            "cuentas_servicio": comunes.get("cuentas_servicio", []),
            "long_min": int(comunes.get("contrasena_longitud_minima", 8)),
            "perfil_defecto": perf.get("perfil_por_defecto", "perfil_estandar"),
            "carpetas": {
                "max": int(comunes.get("carpetas_max", 20)),
                "permisos": comunes.get("carpetas_permisos") or {},
                "prohibidas": comunes.get("carpetas_prohibidas") or [],
                "solo_lectura": comunes.get("carpetas_solo_lectura") or [],
                "homes": comunes.get("carpetas_homes") or [],
            },
            "sudo_explicito": {
                "max": int(comunes.get("sudo_explicito_max_comandos", 20)),
                "bloqueados": comunes.get("sudo_explicito_bloqueados") or [],
                "argumentos_bloqueados": comunes.get("sudo_explicito_argumentos_bloqueados") or {},
                "sin_paginador": comunes.get("sudo_explicito_sin_paginador") or {},
                "revisar": comunes.get("sudo_explicito_revisar") or [],
            },
        },
        "perfiles": perfiles,
        "catalogos": catalogos,
        "grupos": {g: len(h) for g, h in grupos.items()},
        "hosts": todos,
        "ips": ips,
        "grupos_de": {h: sorted(gs) for h, gs in grupos_de.items()},
        "_grupos_hosts": grupos,
        "encuestas": sesion["encuestas"],  # leídas de AWX al iniciar sesión
    }


# ---------------------------------------------------------------------------
# Validación común
# ---------------------------------------------------------------------------
def resolver_objetivo(objetivo, grupos, todos):
    incluir, excluir, errores = set(), set(), []
    for tok in [t.strip() for t in re.split(r"[,:]", objetivo) if t.strip()]:
        neg = tok.startswith("!")
        nombre = tok.lstrip("!&")
        if nombre.lower() in ("localhost", "127.0.0.1"):
            errores.append("No se permite localhost como objetivo.")
            continue
        if tok.startswith("&"):
            errores.append(f"'{tok}': las intersecciones (&) no están soportadas en el portal.")
            continue
        if nombre in grupos:
            hs = set(grupos[nombre])
        elif nombre in todos:
            hs = {nombre}
        else:
            errores.append(f"'{nombre}' no existe en el inventario.")
            continue
        (excluir if neg else incluir).update(hs)
    return sorted(incluir - excluir), errores


def validar_contra_encuesta(ev, preguntas):
    """Lo mismo que hace AWX al lanzar: variables conocidas, obligatorias, opciones y longitudes."""
    errores = []
    for k in sorted(set(ev) - set(preguntas)):
        errores.append(f"La variable '{k}' no está en la encuesta de AWX.")
    for var, q in preguntas.items():
        v = ev.get(var)
        vacio = v is None or (isinstance(v, str) and v == "")
        if vacio:
            if q.get("required"):
                errores.append(f"«{q['question_name']}» es obligatoria.")
            continue
        if q["type"] == "multiplechoice" and v not in q["choices"]:
            errores.append(f"«{q['question_name']}»: '{v}' no es una opción de la encuesta.")
        elif q["type"] in ("text", "textarea", "password") and not (q.get("min") or 0) <= len(str(v)) <= (q.get("max") or 10**6):
            errores.append(f"«{q['question_name']}»: entre {q.get('min') or 0} y {q.get('max')} caracteres.")
        elif q["type"] == "integer":
            try:
                n = int(v)
                if not (q.get("min") or 0) <= n <= (q.get("max") or 10**9):
                    raise ValueError
            except (TypeError, ValueError):
                errores.append(f"«{q['question_name']}»: número entre {q.get('min')} y {q.get('max')}.")
    return errores


def _lista_usuarios(texto_o_lista):
    if isinstance(texto_o_lista, list):
        xs = texto_o_lista
    else:
        xs = re.split(r"[,\s]+", texto_o_lista or "")
    vistos, r = set(), []
    for x in xs:
        x = x.strip().lower()
        if x and x not in vistos:
            vistos.add(x)
            r.append(x)
    return r


def _si_no(v):
    return "SI" if v else "NO"


# ---------------------------------------------------------------------------
# Operaciones: cada una arma extra_vars y aplica las reglas de su playbook
# ---------------------------------------------------------------------------
def op_crear(d, datos, metodo, errores, avisos, ctx):
    c = datos["comunes"]
    rx = re.compile(c["regex_usuario"])
    preg = datos["encuestas"][ctx["op"]]["preguntas"]
    origen = d.get("origen")
    perfil_encuesta = d.get("perfil") or c["perfil_defecto"]
    usuarios = []
    if origen == "catalogo":
        cat = d.get("catalogo")
        if cat not in datos["catalogos"]:
            errores.append("Elija un catálogo.")
        else:
            for u in datos["catalogos"][cat]["usuarios"]:
                if u["grupo"] or u["grupos"]:
                    errores.append(f"El catálogo {cat} define grupos para '{u['usuario']}': los grupos van en el perfil.")
                usuarios.append(dict(u, grupo="", perfil=u["perfil"] or perfil_encuesta,
                                     origen_perfil="catálogo" if u["perfil"] else "encuesta"))
    elif origen == "encuesta":
        for f in d.get("usuarios", []):
            u = (f.get("usuario") or "").strip().lower()
            if u:
                usuarios.append({"usuario": u, "nombre": (f.get("nombre") or "").strip(),
                                 "grupo": (f.get("grupo") or "").strip(), "perfil": perfil_encuesta,
                                 "origen_perfil": "encuesta", "sin_caducidad": False})
    else:
        errores.append("Elija el origen de la lista de usuarios.")
    if origen and not usuarios:
        errores.append("No hay usuarios para crear.")

    # Sudo: perfil o permisos explícitos (solo con contraseña). Con explícitos, las cuentas se validan como
    # perfil_estandar (sin sudo ni grupos) y el playbook arma el perfil temporal permisos_explicitos.
    explicito = d.get("sudo_modo") == "explicito"
    sudo_v = None
    if explicito:
        if metodo != "contrasena":
            errores.append("Los permisos sudo explícitos solo se pueden usar con contraseña (sudo pide la del usuario).")
        if [u for u in usuarios if u.get("origen_perfil") == "catálogo"]:
            errores.append("Este catálogo define el perfil de sus cuentas: no admite permisos explícitos. Elija «Perfil».")
        if "crear_sudo_modo" not in preg:
            errores.append("La encuesta de Crear con contraseña en AWX aún no tiene los permisos sudo explícitos: hay que actualizarla.")
        for u in usuarios:
            u["perfil"], u["origen_perfil"] = c["perfil_defecto"], "explícitos"
        sudo_v = validar_sudo(d.get("sudo_comandos"), datos, d.get("sudo_aplicar") or "usuario",
                              (d.get("sudo_grupo") or "").strip().lower(), [u["usuario"] for u in usuarios])
        errores += sudo_v["errores"]
        if _lineas_sudo(d.get("sudo_validado")) != sudo_v["comandos"]:
            errores.append("Pulse «Validar permisos» (los comandos cambiaron o no se han validado).")

    vistos, solo_clave = set(), {}
    for u in usuarios:
        n = u["usuario"]
        if not rx.match(n):
            errores.append(f"'{n}': nombre inválido (minúsculas, máx. 32, empieza por letra o _).")
        if n in c["usuarios_protegidos"]:
            errores.append(f"'{n}' es una cuenta protegida.")
        if n in vistos:
            errores.append(f"'{n}' está repetido.")
        vistos.add(n)
        if re.search(r"[:;\n]", u["nombre"]):
            errores.append(f"'{n}': el nombre completo no puede tener ':' ni ';'.")
        g = u["grupo"]
        if g and (not rx.match(g) or g in c["grupos_prohibidos"]):
            errores.append(f"'{n}': grupo '{g}' inválido o privilegiado.")
        p = datos["perfiles"].get(u["perfil"])
        if not p:
            errores.append(f"'{n}': el perfil '{u['perfil']}' no existe.")
        elif metodo == "llave" and p["solo_contrasena"]:
            solo_clave.setdefault(u["perfil"], []).append(n)
    for perfil, cuentas in solo_clave.items():
        errores.append(f"El perfil {perfil} solo funciona con contraseña ({len(cuentas)} cuenta(s): "
                       f"{', '.join(cuentas[:5])}{'…' if len(cuentas) > 5 else ''}). Use Crear con contraseña.")

    secundarios = [g.strip() for g in (d.get("grupos_secundarios") or "").split(",") if g.strip()]
    for g in secundarios:
        if not rx.match(g) or g in c["grupos_prohibidos"]:
            errores.append(f"Grupo secundario '{g}' inválido o privilegiado.")

    ev = {
        "crear_origen": origen,
        "crear_grupos_secundarios": ",".join(secundarios),
        "crear_permitir_ssh": _si_no(d.get("ssh", True)),
        "crear_perfil": perfil_encuesta,
        "crear_actualizar_existentes": _si_no(d.get("actualizar", False)),
    }
    if origen == "catalogo":
        ev["crear_catalogo"] = d.get("catalogo")
    else:
        ev["crear_usuarios_texto"] = "\n".join(
            ";".join((u["usuario"], u["nombre"], u["grupo"])).rstrip(";") for u in usuarios)
    if metodo == "contrasena":
        clave = d.get("contrasena") or ""
        if clave != (d.get("confirmacion") or ""):
            errores.append("La contraseña y su confirmación no coinciden.")
        ev["crear_contrasena_inicial"] = clave
        ev["crear_forzar_cambio"] = _si_no(d.get("forzar", True))
        if d.get("sin_caducidad"):
            if "crear_sin_caducidad" not in preg:
                errores.append("La encuesta de Crear con contraseña en AWX aún no tiene la opción «Contraseña sin caducidad»: "
                               "hay que actualizarla.")
            if d.get("forzar", True):
                errores.append("«Contraseña sin caducidad» exige desmarcar «Forzar cambio».")
            if d.get("restablecer"):
                errores.append("«Contraseña sin caducidad» no se puede combinar con «Asignar esta contraseña también a las "
                               "cuentas que ya existen».")
            avisos.append("Contraseña SIN CADUCIDAD para las cuentas nuevas: no se debe usar para cuentas personales, "
                          "únicamente para cuentas de servicio que lo requieran.")
            for u in usuarios:
                u["sin_caducidad"] = True
        if "crear_sin_caducidad" in preg:
            ev["crear_sin_caducidad"] = _si_no(d.get("sin_caducidad", False))
        if d.get("restablecer"):
            if "crear_restablecer_existentes" not in preg:
                errores.append("La encuesta de Crear con contraseña en AWX aún no tiene la opción «Asignar esta contraseña "
                               "también a las cuentas que ya existen»: hay que actualizarla.")
            servicio = [u["usuario"] for u in usuarios if u["usuario"] in c["cuentas_servicio"] or u.get("sin_caducidad")]
            avisos.append("A las cuentas que YA existan se les asigna esta contraseña, deberán cambiarla en el próximo ingreso "
                          "y se desbloquean." + (f" Se omiten las de servicio: {', '.join(servicio)}." if servicio else ""))
        if "crear_restablecer_existentes" in preg:
            ev["crear_restablecer_existentes"] = _si_no(d.get("restablecer", False))
    else:
        ev["crear_renovar_llave"] = _si_no(d.get("renovar_llave", False))
        if d.get("renovar_llave"):
            avisos.append("RENOVAR LLAVE = SI: se genera una llave nueva y la anterior deja de funcionar.")
    for u in usuarios:
        if u.get("ssh_origen"):
            avisos.append(f"{u['usuario']}: SSH solo desde {', '.join(u['ssh_origen'])} (bloque Match en sshd_config; no afecta a otras cuentas).")
    if d.get("actualizar"):
        avisos.append("Actualizar = SI: a las cuentas que ya existan se les aplican grupos, perfil y llave (no cambia su contraseña).")
    if "crear_sudo_modo" in preg:
        ev.update({"crear_sudo_modo": "explicito" if explicito else "perfil",
                   "crear_sudo_comandos": "\n".join(sudo_v["comandos"]) if explicito else "",
                   "crear_sudo_aplicar": (d.get("sudo_aplicar") or "usuario") if explicito else "usuario",
                   "crear_sudo_grupo": (d.get("sudo_grupo") or "").strip().lower() if explicito and d.get("sudo_aplicar") == "grupo" else ""})
    if explicito:
        ev["crear_perfil"] = c["perfil_defecto"]
        if d.get("sudo_aplicar") == "grupo":
            avisos.append(f"Los permisos se dan al grupo {(d.get('sudo_grupo') or '').strip().lower()}: los recibe TODA persona de ese "
                          "grupo en cada servidor, también las que ya estaban. Los usuarios de la solicitud se agregan al grupo.")
        avisos.append("A las cuentas que ya existan los permisos explícitos solo se les aplican con «Actualizar usuarios que ya existen», "
                      "y reemplazan el sudo de su perfil.")
        if sudo_v["perfiles_que_cubren"]:
            avisos.append(f"El perfil {', '.join(sudo_v['perfiles_que_cubren'])} ya da estos permisos: considere usarlo.")
    if preg.get("crear_perfil") and origen == "encuesta" and perfil_encuesta not in preg["crear_perfil"]["choices"] and not explicito:
        errores.append(f"El perfil '{perfil_encuesta}' no está disponible en esta plantilla.")

    # Grupos efectivos, igual que el playbook: primario = el escrito > el del perfil > uno con el nombre
    # del usuario; secundarios = los escritos + los del perfil.
    for u in usuarios:
        p = datos["perfiles"].get(u["perfil"]) or {}
        u["grupo"] = u["grupo"] or p.get("grupo") or u["usuario"]
        u["grupos_secundarios"] = ", ".join(dict.fromkeys(secundarios + list(p.get("grupos") or [])
                                                          + ([(d.get("sudo_grupo") or "").strip().lower()]
                                                             if explicito and d.get("sudo_aplicar") == "grupo" else [])))
        if explicito:
            u["perfil"] = "permisos_explicitos"
    for nombre in sorted({u["perfil"] for u in usuarios}):
        p = datos["perfiles"].get(nombre) or {}
        if p.get("grupo") or p.get("grupos"):
            partes = ([f"grupo primario {p['grupo']} (cuentas nuevas)"] if p.get("grupo") else []) + \
                     ([f"grupos {', '.join(p['grupos'])}"] if p.get("grupos") else [])
            avisos.append(f"El perfil {nombre} da {' y '.join(partes)}"
                          f"{' (los secundarios solo se agregan donde existan)' if p.get('grupos') else ''}.")
    ctx["cuentas"] = [{k: u[k] for k in ("usuario", "nombre", "grupo", "grupos_secundarios", "perfil", "origen_perfil", "sin_caducidad")}
                      for u in usuarios]
    ctx["resumen"] = (f"Crear {len(usuarios)} cuenta(s) con {'contraseña' if metodo == 'contrasena' else 'llave SSH'}"
                      f" · perfil {', '.join(sorted({u['perfil'] for u in usuarios})) or '—'}")
    return ev


# ---------------------------------------------------------------------------
# Permisos sudo explícitos (Crear con contraseña): mismas reglas que roles/usuarios_crear/tasks/sudo_explicito.yml,
# más sugerencias, perfiles que ya los cubren y la regla que se escribiría.
# ---------------------------------------------------------------------------
_EDITORES = {"vi", "vim", "view", "vimdiff", "rvim", "nvim", "nano", "pico", "emacs", "ed", "ex", "joe", "mcedit"}
_PAGINADORES = {"less", "more", "most", "pg"}
_RAROS = ["*", "?", "[", "]", '"', "'", "`", "$", ";", "|", "&", "<", ">", "\\"]


# Subcomandos válidos de systemctl y acciones de service (para detectar errores de escritura).
_SYSTEMCTL = {"start", "stop", "restart", "reload", "try-restart", "reload-or-restart", "try-reload-or-restart", "status",
              "is-active", "is-enabled", "is-failed", "enable", "disable", "reenable", "mask", "unmask", "kill",
              "reset-failed", "show", "cat", "help", "list-units", "list-unit-files", "list-timers", "list-sockets",
              "list-jobs", "list-dependencies", "daemon-reload", "edit", "link", "set-environment",
              "import-environment", "daemon-reexec", "isolate", "set-property", "preset", "revert",
              "reboot", "poweroff", "halt", "suspend", "hibernate", "rescue", "emergency", "default"}
_SERVICE = {"start", "stop", "restart", "reload", "force-reload", "status", "condrestart", "try-restart"}


def _programas_conocidos(datos):
    """Programas que se conocen: los del servidor del portal y los que nombran los perfiles y las listas."""
    reg = datos["comunes"]["sudo_explicito"]
    r = set(reg["bloqueados"]) | set(reg["revisar"]) | set(reg["sin_paginador"]) | {"sudoedit"}
    for d in ("/usr/bin", "/usr/sbin", "/bin", "/sbin", "/usr/local/bin", "/usr/local/sbin"):
        try:
            r.update(os.listdir(d))
        except OSError:
            pass
    for p in datos["perfiles"].values():
        for x in p.get("_exactos", []) + p.get("comandos_libres", []):
            if x.strip():
                r.add(x.split(" ")[0].rsplit("/", 1)[-1])
    return r


def _lineas_sudo(texto):
    r = []
    for x in (texto or "").splitlines():
        x = re.sub(r"\s+", " ", x).strip()
        if x and not x.startswith("#") and x not in r:
            r.append(x)
    return r


def _accion_invalida(base, args):
    """Primera palabra que no es opción: debe ser una acción válida (systemctl ACCIÓN …, service SERVICIO ACCIÓN)."""
    pal = [a for a in args if not a.startswith("-")]
    if base == "systemctl":
        return pal[0] if pal and pal[0] not in _SYSTEMCTL else ""
    return pal[1] if len(pal) > 1 and pal[1] not in _SERVICE else ""


def _unidad(base, args):
    pal = [a for a in args if not a.startswith("-")]
    if base == "systemctl":
        return " ".join(pal[1:])
    return pal[0] if pal else ""


def validar_sudo(texto, datos, aplicar="usuario", grupo="", usuarios=(), quien=""):
    """Revisa cada comando y devuelve filas {comando, estado (ok|revisar|bloqueado), motivo, sugerencia}."""
    reg = datos["comunes"]["sudo_explicito"]
    lineas = _lineas_sudo(texto)
    filas, errores = [], []
    conocidos = _programas_conocidos(datos)
    # Perfiles que se pueden sugerir: limitados y sin programas bloqueados (perfil_integracion_oim incluye sh: equivale a root).
    sugeribles = {n: p for n, p in datos["perfiles"].items() if p.get("sudo") == "limitado"
                  and not any(x.split(" ")[0].rsplit("/", 1)[-1] in reg["bloqueados"] for x in p.get("_exactos", []) + p.get("comandos_libres", []))}
    for c in lineas:
        w = c.split(" ")
        prog, args = w[0], w[1:]
        base = prog.rsplit("/", 1)[-1]
        raros = [x for x in _RAROS if x in c]
        sinpag = reg["sin_paginador"].get(base)
        estado, motivo, sug = "ok", "", ""
        if not (re.match(r"^[A-Za-z0-9._+-]+$", prog) or re.match(r"^(/[A-Za-z0-9._+-]+)+$", prog)):
            estado, motivo = "bloqueado", "El programa debe ser un nombre (systemctl) o una ruta absoluta (/opt/app/bin/x)."
        elif raros:
            estado, motivo = "bloqueado", f"No use comodines ni caracteres de shell ({' '.join(raros)}): escriba los argumentos exactos."
        elif base == "sudoedit":
            if prog != "sudoedit" or not args or any(not a.startswith("/") for a in args):
                estado, motivo = "bloqueado", "Use «sudoedit /ruta/del/archivo» (archivos con ruta absoluta)."
            else:
                motivo = "Edita el archivo con el editor del usuario, sin darle una shell de root. Es la forma segura de editar."
        elif base in reg["bloqueados"]:
            estado = "bloqueado"
            motivo = f"{base} permite llegar a root (abrir una shell, cambiar archivos del sistema o ejecutar otros programas)."
            rutas = [a for a in args if a.startswith("/")]
            if base in _EDITORES and rutas:
                sug = "sudoedit " + " ".join(rutas)
            elif base in _PAGINADORES | {"cat"} and rutas:
                sug = "tail -n 500 " + rutas[0]
            elif base in _EDITORES:
                sug = "sudoedit /ruta/del/archivo"
            else:
                motivo += " Si de verdad lo necesita, pida que se revise como perfil."
        elif [a for a in args if a in reg["argumentos_bloqueados"].get(base, [])]:
            malos = [a for a in args if a in reg["argumentos_bloqueados"][base]]
            estado, motivo = "bloqueado", f"El argumento {', '.join(malos)} de {base} está bloqueado (abre un editor o cambia la configuración)."
        elif sinpag is not None and "--no-pager" not in args and (not sinpag or not args or any(a in sinpag for a in args)):
            estado = "bloqueado"
            motivo = f"{base} abre un paginador (less) desde el que se llega a una shell de root: agregue --no-pager."
            sug = " ".join([prog, "--no-pager"] + args)
        elif "/" not in prog and base not in conocidos:
            parecidos = difflib.get_close_matches(base, sorted(conocidos), n=1, cutoff=0.75)
            if parecidos:   # casi igual a uno conocido: casi seguro es un error de escritura
                estado = "bloqueado"
                motivo = f"No existe el programa «{base}»: ¿quiso decir {parecidos[0]}?"
                sug = " ".join([parecidos[0]] + args)
                mala = _accion_invalida(parecidos[0], args) if parecidos[0] in ("systemctl", "service") else ""
                acc = difflib.get_close_matches(mala, sorted(_SYSTEMCTL if parecidos[0] == "systemctl" else _SERVICE),
                                                n=1, cutoff=0.6) if mala else []
                if acc:   # corregir también la acción (systemct restat → systemctl restart)
                    motivo += f" Y «{mala}» no es una acción: ¿{acc[0]}?"
                    sug = " ".join([parecidos[0]] + [acc[0] if x == mala else x for x in args])
            else:
                estado = "revisar"
                motivo = (f"No se encontró «{base}» en el servidor del portal: revise que esté bien escrito. Si es de una "
                          "aplicación, mejor escriba su ruta completa (/opt/app/bin/programa). En un servidor donde no exista, "
                          "ese comando se omite y queda en el informe.")
        elif base in ("systemctl", "service") and _accion_invalida(base, args):
            validas = _SYSTEMCTL if base == "systemctl" else _SERVICE
            mala = _accion_invalida(base, args)
            parecidos = difflib.get_close_matches(mala, sorted(validas), n=1, cutoff=0.6)
            estado = "bloqueado"
            motivo = f"«{mala}» no es una acción de {base}." + (f" ¿Quiso decir {parecidos[0]}?" if parecidos else "")
            if parecidos:
                sug = " ".join([prog] + [parecidos[0] if a == mala else a for a in args])
        elif base in reg["revisar"]:
            estado, motivo = "revisar", "Permitido, pero puede detener servicios o el servidor, o borrar: confirme que es lo que se necesita."
        elif base in ("systemctl", "service") and _unidad(base, args):
            motivo = (f"Argumentos exactos. El portal no puede comprobar el nombre del servicio «{_unidad(base, args)}»: "
                      "revise que esté bien escrito (si no existe en un servidor, sudo lo permite pero fallará).")
        elif not args:
            motivo = "Sin argumentos: solo podrá ejecutarlo así, sin ninguno."
        else:
            motivo = "Argumentos exactos: solo podrá ejecutarlo tal cual."
        if estado == "bloqueado":
            errores.append(f"«{c}»: {motivo}")
        # Perfiles que ya dan este comando exacto (o el programa con cualquier argumento).
        dan = [n for n, p in sugeribles.items() if c in p.get("_exactos", []) or base in p.get("comandos_libres", [])]
        filas.append({"comando": c, "estado": estado, "motivo": motivo, "sugerencia": sug, "perfiles": dan})
    if not lineas:
        errores.append("Escriba al menos un comando.")
    if len(lineas) > reg["max"]:
        errores.append(f"Máximo {reg['max']} comandos.")
    validos = [f["comando"] for f in filas if f["estado"] != "bloqueado"]
    cubren = [n for n, p in sugeribles.items() if lineas
              and all(f["comando"] in p.get("_exactos", []) or f["comando"].split(" ")[0] in p.get("comandos_libres", []) for f in filas)]
    c = datos["comunes"]
    if aplicar == "grupo":
        de_perfil = sorted({p["grupo_sudo"] for p in datos["perfiles"].values() if p.get("grupo_sudo")})
        if not re.match(c["regex_usuario"], grupo or ""):
            errores.append("Escriba un nombre de grupo válido (minúsculas, máx. 32).")
        elif grupo in c["grupos_prohibidos"]:
            errores.append(f"El grupo {grupo} es privilegiado: no se puede usar.")
        elif grupo in de_perfil:
            errores.append(f"El grupo {grupo} ya lo usa un perfil para su sudo: elija ese perfil u otro nombre de grupo.")
    elif aplicar != "usuario":
        errores.append("Elija si los permisos son por usuario o por grupo.")
    quien_regla = f"%{grupo or 'grupo'}" if aplicar == "grupo" else (usuarios[0] if usuarios else "usuario")
    regla = ""
    if validos:
        regla = (f"# Permisos sudo explícitos{(' · ticket ' + quien) if quien else ''}\n"
                 f"Defaults:{quien_regla} !targetpw, !rootpw, !runaspw\n"
                 f"{quien_regla} ALL=(ALL) !ALL\n"
                 f"{quien_regla} ALL=(ALL) " + ", \\\n    ".join(validos))
        if aplicar == "usuario" and len(usuarios) > 1:
            regla += f"\n# … y una regla igual para cada una de las {len(usuarios)} cuentas."
    archivo = f"/etc/sudoers.d/grupo_{grupo}" if aplicar == "grupo" else "/etc/sudoers.d/<usuario>"
    return {"ok": not errores, "errores": errores, "filas": filas, "comandos": lineas, "perfiles_que_cubren": cubren,
            "regla": regla, "archivo": archivo,
            "nota": "En cada servidor se usa la ruta real del programa (p. ej. /usr/bin/systemctl); si un programa no existe allí, "
                    "ese comando se omite y queda en el informe. sudo pedirá la contraseña del usuario."}


# ---------------------------------------------------------------------------
# Permisos en carpetas (ACL): mismas reglas que roles/usuarios_carpetas/tasks/preparar.yml y library/acl_carpetas.py
# ---------------------------------------------------------------------------
_PERMISO_SINONIMOS = {"r": "lectura", "rx": "ejecucion", "r-x": "ejecucion", "leer": "lectura", "lectura": "lectura",
                      "ejecucion": "ejecucion", "ejecución": "ejecucion", "ejecutar": "ejecucion", "rw": "escritura",
                      "rwx": "escritura", "escritura": "escritura", "escribir": "escritura"}
_PERMISO_TXT = {"lectura": "ver y leer", "ejecucion": "leer y ejecutar archivos, sin escribir",
                "escritura": "leer, crear, modificar y borrar"}


def _bajo(ruta, base):
    return ruta == base or ruta.startswith(base.rstrip("/") + "/")


def lineas_carpetas(texto):
    """[(ruta, permiso)] en el orden escrito, sin repetidos (misma lectura que preparar.yml)."""
    r, vistas = [], set()
    for linea in (texto or "").splitlines():
        w = re.sub(r"[;,\s]+", " ", linea).strip().split(" ")
        if not w[0] or w[0].startswith("#"):
            continue
        ruta = w[0].rstrip("/") or "/"
        if ruta not in vistas:
            vistas.add(ruta)
            r.append((ruta, (w[1] if len(w) > 1 else "").lower()))
    return r


def validar_carpetas(texto, datos, accion="otorgar"):
    c = datos["comunes"]["carpetas"]
    filas, errores = [], []
    for ruta, permiso in lineas_carpetas(texto):
        partes = [x for x in ruta.split("/") if x]
        estado, motivo, sug = "ok", "", ""
        bajo = [b for b in c["prohibidas"] if _bajo(ruta, b)]
        home = [b for b in c["homes"] if ruta.startswith(b + "/") and len(ruta[len(b) + 1:].split("/")) == 1]
        solo = [b for b in c["solo_lectura"] if _bajo(ruta, b)]
        norm = _PERMISO_SINONIMOS.get(permiso, permiso)
        if not re.match(r"^(/[A-Za-z0-9._@+-]+)+$", ruta):
            estado, motivo = "bloqueado", "Ruta inválida: absoluta (empieza por /), sin espacios, comodines (*) ni caracteres especiales."
            if not ruta.startswith("/") and re.match(r"^[A-Za-z0-9._@+/-]+$", ruta):
                sug = ("/" + ruta + " " + permiso).strip()
        elif len(partes) < 2:
            estado, motivo = "bloqueado", "Demasiado amplia: daría acceso a todo lo que hay debajo. Pida la carpeta exacta (al menos dos niveles, p. ej. /app/logs)."
        elif any(x.startswith(".") for x in partes):
            estado, motivo = "bloqueado", "No se permiten carpetas ocultas (.ssh, .config…) ni . / .."
        elif bajo:
            estado, motivo = "bloqueado", f"Carpeta prohibida ({bajo[0]}): dar acceso ahí permite llegar a root o leer secretos."
        elif home:
            estado, motivo = "bloqueado", "Es el home completo de una persona: pida una subcarpeta concreta."
        elif accion == "otorgar" and norm not in c["permisos"]:
            estado = "bloqueado"
            motivo = "Indique el permiso: lectura, ejecucion o escritura." + (f" («{permiso}» no es válido.)" if permiso else "")
            sug = f"{ruta} lectura"
        elif accion == "otorgar" and solo and norm != "lectura":
            estado, motivo, sug = "bloqueado", f"{solo[0]} solo admite lectura.", f"{ruta} lectura"
        elif accion == "otorgar":
            if norm != permiso:
                sug = f"{ruta} {norm}"
                estado, motivo = "revisar", f"Se entiende «{norm}» ({_PERMISO_TXT[norm]}). Use la sugerencia para escribirlo así."
            elif norm == "escritura":
                estado = "revisar"
                motivo = ("Escritura: en cada servidor se omite si la carpeta tiene programas o scripts de root (podría llegar a root). "
                          "Confirme que no la usa un proceso de root (cron, servicios).")
            else:
                motivo = f"Permiso {norm}: {_PERMISO_TXT[norm]}."
        else:
            motivo = "Se quitarán solo los permisos que haya dado esta opción."
        if estado == "bloqueado":
            errores.append(f"«{ruta}»: {motivo}")
        filas.append({"ruta": ruta, "permiso": norm if accion == "otorgar" else "", "estado": estado, "motivo": motivo,
                      "sugerencia": sug})
    if not filas:
        errores.append("Escriba al menos una carpeta.")
    if len(filas) > c["max"]:
        errores.append(f"Máximo {c['max']} carpetas.")
    if any(f["estado"] == "revisar" and f["sugerencia"] for f in filas):
        errores.append("Use las sugerencias para escribir el permiso con su nombre (lectura, ejecucion o escritura).")
    return {"ok": not errores, "errores": errores, "filas": filas,
            "texto": "\n".join(f"{f['ruta']} {f['permiso']}".strip() for f in filas),
            "nota": "En cada servidor: si la carpeta no existe, no admite ACL o ya tiene permisos ACL puestos a mano para esa "
                    "persona, no se cambia nada y queda en el informe. Nunca se cambian dueño, grupo ni modo."}


def op_carpetas(d, datos, errores, avisos, ctx):
    accion = d.get("accion_carpetas") or "otorgar"
    aplicar = d.get("aplicar") or "usuario"
    usuarios = _lista_usuarios(d.get("usuarios")) if aplicar == "usuario" else []
    grupo = (d.get("grupo") or "").strip().lower()
    c = datos["comunes"]
    if accion not in ("otorgar", "quitar"):
        errores.append("Elija otorgar o quitar.")
    if aplicar == "usuario":
        _validar_lista(usuarios, datos, errores, [], permitir_criticas=False)
    elif not re.match(c["regex_usuario"], grupo):
        errores.append("Escriba un nombre de grupo válido.")
    elif grupo in c["grupos_prohibidos"]:
        errores.append(f"El grupo {grupo} es privilegiado: no se puede usar.")
    v = validar_carpetas(d.get("carpetas"), datos, accion)
    errores += v["errores"]
    if lineas_carpetas(d.get("carpetas_validado")) != lineas_carpetas(v["texto"]) or not d.get("carpetas_validado"):
        errores.append("Pulse «Validar carpetas» (las carpetas cambiaron o no se han validado).")
    recursivo = bool(d.get("subcarpetas", True))
    avisos.append("Siempre requiere aprobación en AWX: quedará esperando hasta que un aprobador la acepte (máx. 4 horas).")
    if aplicar == "grupo":
        avisos.append(f"El permiso es para el grupo {grupo}: lo reciben TODAS las personas del grupo en cada servidor.")
    if not recursivo:
        avisos.append("Solo la carpeta: no se aplica a su contenido ni a lo que se cree después.")
    quien = [{"usuario": u} for u in usuarios] if aplicar == "usuario" else [{"usuario": f"grupo {grupo}"}]
    ctx["cuentas"] = quien
    ctx["resumen"] = (f"{'Otorgar' if accion == 'otorgar' else 'Quitar'} permisos en {len(v['filas'])} carpeta(s) a "
                      + (f"{len(usuarios)} usuario(s)" if aplicar == "usuario" else f"el grupo {grupo}"))
    return {"carpetas_accion": accion, "carpetas_aplicar": aplicar, "carpetas_usuarios": ",".join(usuarios),
            "carpetas_grupo": grupo if aplicar == "grupo" else "", "carpetas_lista": v["texto"],
            "carpetas_subcarpetas": _si_no(recursivo)}


def _validar_lista(usuarios, datos, errores, avisos, permitir_criticas):
    rx = re.compile(datos["comunes"]["regex_usuario"])
    criticas = []
    if not usuarios:
        errores.append("Escriba al menos un usuario.")
    for u in usuarios:
        if not rx.match(u):
            errores.append(f"'{u}': nombre de usuario inválido.")
        if u in datos["comunes"]["usuarios_protegidos"]:
            criticas.append(u)
    if criticas and not permitir_criticas:
        errores.append(f"No se aceptan cuentas críticas: {', '.join(criticas)}.")
    # Mismo criterio que 05_evaluar_aprobacion.yml (primer nodo de los workflows 2a, 2b y 4).
    aprobar = [u for u in usuarios if u in datos["comunes"]["usuarios_protegidos"] + datos["comunes"]["cuentas_servicio"]]
    if aprobar and (permitir_criticas or not criticas):
        avisos.append(f"Requerirá aprobación en AWX (cuentas críticas: {', '.join(aprobar)}). "
                      "Quedará esperando hasta que un aprobador la acepte (máx. 4 horas).")
    return criticas


def op_cambiar(d, datos, errores, avisos, ctx):
    usuarios = _lista_usuarios(d.get("usuarios"))
    criticas = _validar_lista(usuarios, datos, errores, avisos, permitir_criticas=True)
    nunca, forzar = bool(d.get("nunca_caduca")), bool(d.get("forzar", True))
    confirmar = (d.get("confirmar_critica") or "").strip()
    if criticas:
        if confirmar != "CONFIRMAR":
            errores.append(f"Cuenta(s) crítica(s) ({', '.join(criticas)}): escriba CONFIRMAR.")
        if ctx["amplio"]:
            errores.append("Con cuentas críticas no se permite un objetivo amplio (all, comodines).")
        avisos.append(f"Cuentas críticas ({', '.join(criticas)}): conservan su caducidad y no se les fuerza el cambio.")
    if nunca and forzar:
        errores.append("«Sin caducidad» exige «Forzar cambio = NO».")
    if nunca:
        avisos.append("Sin caducidad: no se recomienda en cuentas personales.")
    clave = d.get("contrasena") or ""
    if clave != (d.get("confirmacion") or ""):
        errores.append("La contraseña y su confirmación no coinciden.")
    ctx["cuentas"] = [{"usuario": u, "nota": "crítica" if u in criticas else ""} for u in usuarios]
    ctx["resumen"] = f"Cambiar la contraseña de {len(usuarios)} cuenta(s)" + (" y desbloquear" if d.get("desbloquear") else "")
    return {
        "contrasena_usuarios": ",".join(usuarios),
        "contrasena_confirmar_critica": confirmar if criticas else "",
        "contrasena_nueva": clave,
        "contrasena_confirmacion": d.get("confirmacion") or "",
        "contrasena_nunca_caduca": _si_no(nunca),
        "contrasena_forzar_cambio": _si_no(forzar),
        "contrasena_desbloquear": _si_no(d.get("desbloquear")),
    }


def op_forzar(d, datos, errores, avisos, ctx):
    origen = d.get("origen_forzar") or "lista"
    ev = {"contrasena_origen": origen, "contrasena_desbloquear": _si_no(d.get("desbloquear"))}
    if origen == "lista":
        usuarios = _lista_usuarios(d.get("usuarios"))
        _validar_lista(usuarios, datos, errores, avisos, permitir_criticas=False)
        ev["contrasena_usuarios"] = ",".join(usuarios)
        ctx["cuentas"] = [{"usuario": u} for u in usuarios]
        ctx["resumen"] = f"Forzar el cambio de contraseña a {len(usuarios)} cuenta(s)"
    elif origen == "catalogo":
        cat = d.get("catalogo")
        if cat not in datos["catalogos"]:
            errores.append("Elija un catálogo.")
            cuentas = []
        else:
            cuentas = datos["catalogos"][cat]["usuarios"]
        ev["contrasena_catalogo"] = cat
        ctx["cuentas"] = [{"usuario": u["usuario"], "nombre": u["nombre"]} for u in cuentas]
        ctx["resumen"] = f"Forzar el cambio de contraseña a las {len(cuentas)} cuentas del catálogo {cat}"
    else:
        ctx["resumen"] = "Forzar el cambio de contraseña a TODAS las cuentas con UID ≥ 1000 de cada servidor"
        avisos.append("En bloque: se excluyen cuentas críticas, de servicio, sin contraseña, expiradas y con cambio ya pendiente. "
                      "Revise antes la auditoría.")
    if origen != "lista":
        avisos.append("En bloque, las cuentas que no corresponden se omiten y se informan en el job (no lo detienen).")
    return ev


def op_bloquear(d, datos, errores, avisos, ctx):
    usuarios = _lista_usuarios(d.get("usuarios"))
    _validar_lista(usuarios, datos, errores, avisos, permitir_criticas=False)
    accion = d.get("accion") or "bloquear"
    ev = {"eliminar_usuarios": ",".join(usuarios), "eliminar_accion": accion,
          "eliminar_respaldar_home": _si_no(d.get("respaldar", True)), "eliminar_confirmacion": ""}
    if accion == "eliminar":
        conf = (d.get("confirmacion_eliminar") or "").strip()
        if conf != "CONFIRMAR":
            errores.append("Para eliminar escriba CONFIRMAR.")
        ev["eliminar_confirmacion"] = conf
        avisos.append("ELIMINAR borra la cuenta y su home. " +
                      ("Antes se respalda el home en /var/backups/usuarios_eliminados/." if d.get("respaldar", True)
                       else "SIN respaldo del home: no se podrá recuperar."))
    textos = {"bloquear": "Bloquear (reversible, conserva el home)", "reactivar": "Reactivar", "eliminar": "ELIMINAR"}
    ctx["cuentas"] = [{"usuario": u} for u in usuarios]
    ctx["resumen"] = f"{textos.get(accion, accion)} {len(usuarios)} cuenta(s)"
    return ev


def op_auditoria(d, datos, errores, avisos, ctx):
    ev = {"auditoria_uid_minimo": d.get("uid_minimo", 1000), "auditoria_dias_inactividad": d.get("dias_inactividad", 90)}
    usuarios = _lista_usuarios(d.get("usuarios")) if d.get("alcance") == "cuentas" else []
    if d.get("alcance") == "cuentas":
        if not usuarios:
            errores.append("Escriba al menos un usuario, o elija «Todas las cuentas».")
        rx = re.compile(datos["comunes"]["regex_usuario"])
        errores += [f"'{u}': nombre de usuario inválido." for u in usuarios if not rx.match(u)]
        if "auditoria_cuentas" not in datos["encuestas"]["auditoria"]["preguntas"]:
            errores.append("La encuesta de la Auditoría en AWX aún no tiene la pregunta «Cuentas a auditar»: hay que actualizarla.")
        ctx["cuentas"] = [{"usuario": u} for u in usuarios]
        ctx["resumen"] = f"Auditoría de {len(usuarios)} cuenta(s) puntual(es) (solo lectura: no cambia nada en los servidores)"
    else:
        ctx["resumen"] = (f"Auditoría de todas las cuentas con UID ≥ {ev['auditoria_uid_minimo']} "
                          "(solo lectura: no cambia nada en los servidores)")
    ev["auditoria_cuentas"] = ",".join(usuarios) if usuarios else "todas"
    return ev


def simular(d, datos, sesion):
    op = d.get("operacion")
    if op not in OPERACIONES:
        return {"ok": False, "errores": ["Operación desconocida."]}
    if op not in sesion["permitidas"]:
        return {"ok": False, "errores": [f"Su usuario de AWX ({sesion['usuario']}) no tiene permiso de ejecutar esta plantilla."]}
    enc = datos["encuestas"][op]
    errores, avisos = [], []

    objetivo = ",".join(d.get("incluir", []) + ["!" + x for x in d.get("excluir", [])])
    servidores, e = resolver_objetivo(objetivo, datos["_grupos_hosts"], datos["hosts"])
    errores += e
    if not d.get("incluir"):
        errores.append("Elija al menos un grupo o servidor.")
    elif not servidores and not e:
        errores.append("El objetivo no deja ningún servidor (todo quedó excluido).")
    ctx = {"op": op, "amplio": any(x == "all" or "*" in x or x.startswith("~") for x in d.get("incluir", []))}

    if op == "crear_contrasena":
        ev = op_crear(d, datos, "contrasena", errores, avisos, ctx)
    elif op == "crear_llave":
        ev = op_crear(d, datos, "llave", errores, avisos, ctx)
    elif op == "cambiar":
        ev = op_cambiar(d, datos, errores, avisos, ctx)
    elif op == "forzar":
        ev = op_forzar(d, datos, errores, avisos, ctx)
    elif op == "bloquear":
        ev = op_bloquear(d, datos, errores, avisos, ctx)
    elif op == "carpetas":
        ev = op_carpetas(d, datos, errores, avisos, ctx)
    else:
        ev = op_auditoria(d, datos, errores, avisos, ctx)

    ev["objetivo"] = objetivo
    if "ticket_cambio" in enc["preguntas"]:
        ev["ticket_cambio"] = (d.get("ticket") or "").strip()
    ev = {k: v for k, v in ev.items() if k in enc["preguntas"] or k in ("objetivo", "ticket_cambio")}

    errores += validar_contra_encuesta(ev, enc["preguntas"])
    if len(servidores) > 50:
        avisos.append(f"El objetivo abarca {len(servidores)} servidores.")

    # Contraseñas enmascaradas: nunca se devuelven al navegador
    ev_real = dict(ev)
    for var, q in enc["preguntas"].items():
        if q["type"] == "password" and ev.get(var):
            ev[var] = "********"

    # Sin duplicados, en el orden en que aparecen
    errores = list(dict.fromkeys(errores))
    return {
        "ok": not errores,
        "errores": errores,
        "avisos": avisos,
        "operacion": op,
        "plantilla": {"id": enc["id"], "nombre": enc["nombre"]},
        "endpoint": f"POST /api/v2/{OPERACIONES[op]['tipo']}/{enc['id']}/launch/",
        "resumen": ctx.get("resumen", ""),
        "servidores": servidores,
        "cuentas": ctx.get("cuentas", []),
        "extra_vars": ev,
        "lanzado_por": sesion["usuario"],
        "_ev_real": ev_real,  # solo uso interno (lanzar); se quita antes de responder
    }


# ---------------------------------------------------------------------------
# Lanzar y seguir el job (solo en modo real)
# ---------------------------------------------------------------------------
def _mensaje_awx(r):
    if isinstance(r, dict):
        partes = []
        for k, v in r.items():
            v = v if isinstance(v, list) else [v]
            partes.append(("" if k in ("detail", "__all__") else f"{k}: ") + "; ".join(str(x) for x in v))
        return " | ".join(partes) or "sin detalle"
    return str(r)


def _accion(ev):
    """Para el registro: en Bloquear o eliminar, la acción concreta (bloquear, reactivar, eliminar)."""
    return {"accion": ev["eliminar_accion"]} if ev.get("eliminar_accion") else {}


def lanzar(d, datos, sesion):
    if not MODO_REAL:
        return {"ok": False, "errores": ["El portal está en modo simulación: no lanza plantillas."]}
    r = simular(d, datos, sesion)  # se vuelve a validar todo en el servidor, justo antes de lanzar
    ev = r.pop("_ev_real", None)
    if not r["ok"]:
        return r
    op = r["operacion"]
    if op == "bloquear" and ev.get("eliminar_accion") == "eliminar":
        primero = ev["eliminar_usuarios"].split(",")[0]
        if (d.get("confirmar_lanzamiento") or "").strip().lower() != primero:
            return {"ok": False, "errores": [f"Para eliminar, escriba en la confirmación el usuario «{primero}»."]}

    huella = hashlib.sha256(json.dumps([op, ev], sort_keys=True).encode()).hexdigest()
    ahora = time.time()
    with _candado:
        previo = sesion["lanzados"].get(huella)
        if previo and ahora - previo[0] < REPETIDO_SEGUNDOS:
            return {"ok": False, "errores": [f"Esta misma solicitud ya se lanzó hace {int(ahora - previo[0])} s (job {previo[1]})."]}
        sesion["lanzados"][huella] = (ahora, None)  # reserva: evita el doble clic simultáneo

    t = OPERACIONES[op]
    base = f"/api/v2/{t['tipo']}/{t['id']}/launch/"
    try:
        previa = sesion["awx"].get(base)
        faltan = []
        if previa.get("passwords_needed_to_start"):
            faltan.append("contraseñas de credenciales")
        if previa.get("credential_needed_to_start"):
            faltan.append("credencial")
        if previa.get("inventory_needed_to_start"):
            faltan.append("inventario")
        faltan += [v for v in previa.get("variables_needed_to_start", []) if v not in ev]
        if faltan:
            sesion["lanzados"].pop(huella, None)
            return {"ok": False, "errores": ["AWX pide datos que el portal no envía: " + ", ".join(faltan)]}
        codigo, resp = sesion["awx"].post(base, {"extra_vars": ev})
    except SesionAwxVencida:
        sesion["lanzados"].pop(huella, None)
        raise
    except Exception as e:
        sesion["lanzados"].pop(huella, None)
        return {"ok": False, "errores": [f"No se pudo lanzar en AWX ({type(e).__name__})."]}

    if codigo not in (200, 201):
        sesion["lanzados"].pop(huella, None)
        registrar(sesion, "rechazado", operacion=op, **_accion(ev), plantilla=t["id"], codigo=codigo,
                  ticket=ev.get("ticket_cambio", ""))
        return {"ok": False, "errores": [f"AWX rechazó el lanzamiento ({codigo}): {_mensaje_awx(resp)}"]}

    job_id = resp.get("workflow_job") or resp.get("job") or resp.get("id")
    tipo = "workflow" if t["tipo"] == "workflow_job_templates" else "job"
    with _candado:
        sesion["lanzados"][huella] = (ahora, job_id)
        sesion["jobs"][str(job_id)] = {"tipo": tipo, "plantilla": t["nombre"], "resumen": r.get("resumen", ""),
                                       "url": url_job(tipo, job_id), "fecha": time.strftime("%H:%M"),
                                       "_op": op, "_cuentas": [c["usuario"] for c in r.get("cuentas", [])]}
    registrar(sesion, "lanzado", operacion=op, **_accion(ev), plantilla=t["id"], job=job_id,
              ticket=ev.get("ticket_cambio", ""), objetivo=ev.get("objetivo", ""),
              cuentas=len(r.get("cuentas", [])), usuarios=[c["usuario"] for c in r.get("cuentas", [])][:50],
              servidores=len(r["servidores"]))
    r.update({"lanzado": True, "job": {"id": job_id, "tipo": tipo, "url": url_job(tipo, job_id)}})
    return r


def url_job(tipo, job_id):
    return f"{AWX_URL}/#/jobs/{'workflow' if tipo == 'workflow' else 'playbook'}/{job_id}/output"


# ---------------------------------------------------------------------------
# Informes Excel y llaves (archivos de GESTION_DIR)
# ---------------------------------------------------------------------------
def _dentro(ruta, base):
    """Ruta real de un archivo que está dentro de base (evita ../ y enlaces hacia fuera), o None."""
    real, raiz = os.path.realpath(ruta), os.path.realpath(base)
    return real if real.startswith(raiz + os.sep) and os.path.isfile(real) else None


_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def leer_xlsx(ruta, hojas):
    """{hoja: [filas]} de un .xlsx (el que escribe library/generar_excel.py, o cualquiera simple)."""
    out = {}
    with zipfile.ZipFile(ruta) as z:
        libro = ET.fromstring(z.read("xl/workbook.xml"))
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        comunes = []
        if "xl/sharedStrings.xml" in z.namelist():
            comunes = ["".join(t.text or "" for t in si.iter(_NS + "t"))
                       for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(_NS + "si")]
        for h in libro.iter(_NS + "sheet"):
            if h.get("name") not in hojas:
                continue
            destino = rels.get(h.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"), "")
            parte = destino.lstrip("/") if destino.startswith("/") else "xl/" + destino
            filas = []
            for fila in ET.fromstring(z.read(parte)).iter(_NS + "row"):
                valores = {}
                for c in fila.iter(_NS + "c"):
                    col = 0
                    for letra in re.match(r"[A-Z]+", c.get("r", "A")).group(0):
                        col = col * 26 + ord(letra) - 64
                    if c.get("t") == "inlineStr":
                        v = "".join(t.text or "" for t in c.iter(_NS + "t"))
                    else:
                        x = c.find(_NS + "v")
                        v = x.text if x is not None and x.text else ""
                        if c.get("t") == "s" and v:
                            v = comunes[int(v)]
                    valores[col] = v
                filas.append([valores.get(i, "") for i in range(1, max(valores, default=0) + 1)])
            out[h.get("name")] = filas
    return out


def _tabla(filas, columnas, titulo, maximo, vacia=""):
    """Toma de una hoja (primera fila = títulos) solo las columnas pedidas."""
    if not filas:
        return None
    titulos = filas[0]
    idx = [titulos.index(c) for c in columnas if c in titulos]
    datos = [[(f[i] if i < len(f) else "") for i in idx] for f in filas[1:] if any(f)]
    # Hoja sin datos: generar_excel escribe su mensaje ('vacia') como única fila de una sola celda.
    if len(titulos) > 1 and len(filas) == 2 and len([x for x in filas[1] if x]) == 1 and len(filas[1]) == 1:
        return {"titulo": titulo, "columnas": [titulos[i] for i in idx], "filas": [], "total": 0, "vacia": filas[1][0]}
    return {"titulo": titulo, "columnas": [titulos[i] for i in idx], "filas": datos[:maximo],
            "total": len(datos), "vacia": vacia}


# Qué se muestra de cada informe en el portal (el Excel completo se descarga).
VISTAS = {
    "cambio": [("Detalle", ["Servidor", "Usuario", "Carpeta", "Permiso", "Resultado", "Detalle", "Verificado"],
                "Resultado por cuenta y servidor", 300, ""),
               ("Servidores", ["Servidor", "IP", "Estado", "Observación"], "Servidores", 100, "")],
    # Auditoría de cuentas puntuales (el Excel trae la hoja «No encontradas»): primero los datos de esas cuentas.
    "auditoria_puntual": [("Detalle", ["Servidor", "Usuario", "Sudo (comandos en la hoja Sudo)", "Sudo: contraseña que pide",
                                       "Estado de la contraseña", "Contraseña caduca", "Cuenta expira", "Llaves SSH",
                                       "Último acceso", "Puede iniciar sesión"], "Cuentas auditadas", 300, "Ninguna de las cuentas pedidas existe."),
                          ("No encontradas", ["Servidor", "Cuenta"], "Cuentas no encontradas", 100, ""),
                          ("Hallazgos", ["Severidad", "Servidor", "Usuario", "Tipo", "Detalle"], "Hallazgos de esas cuentas", 150,
                           "Sin hallazgos.")],
    "auditoria": [("No encontradas", ["Servidor", "Cuenta"], "Cuentas no encontradas", 100, ""),
                  ("Hallazgos", ["Severidad", "Servidor", "Usuario", "Tipo", "Detalle"], "Hallazgos de la auditoría", 150,
                   "Sin hallazgos.")],
}


def _informe(sesion, ruta, clase, nombre):
    """Descarga (con token: el navegador nunca envía rutas) y tablas resumidas de un Excel."""
    real = _dentro(ruta, DIR_REPORTES) if ruta else None
    if not real:
        return {"nombre": nombre, "archivo": os.path.basename(ruta or ""), "disponible": False}, []
    with _candado:
        tokens = sesion.setdefault("_tokens", {})
        token = tokens.setdefault(real, secrets.token_urlsafe(16))
        sesion.setdefault("archivos", {})[token] = real
    tablas = []
    try:
        nombres = [v[0] for v in VISTAS[clase]] + (["Detalle"] if clase == "auditoria" else [])
        hojas = leer_xlsx(real, nombres)
        if clase == "auditoria" and "No encontradas" in hojas:
            clase = "auditoria_puntual"
        for hoja, cols, titulo, maximo, vacia in VISTAS[clase]:
            t = _tabla(hojas.get(hoja), cols, titulo, maximo, vacia)
            if t:
                tablas.append(t)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, ET.ParseError):
        pass
    return {"nombre": nombre, "archivo": os.path.basename(real), "disponible": True, "token": token}, tablas


def _fecha_awx(texto):
    try:
        return datetime.datetime.fromisoformat((texto or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def llaves_del_job(info, w):
    """Cuentas del job (Crear con llave, terminado bien) con llave en el almacén, separadas en generadas o
    renovadas por este job y reutilizadas (ya existían). Las dos se pueden descargar; queda en portal.log."""
    ini, fin = _fecha_awx(w.get("started")), _fecha_awx(w.get("finished"))
    if info.get("_op") != "crear_llave" or w.get("status") != "successful" or not ini or not fin:
        return [], []
    nuevas, reutilizadas = [], []
    for u in info.get("_cuentas", []):
        real = _dentro(os.path.join(DIR_LLAVES, u), DIR_LLAVES)
        if real and ini - VENTANA_LLAVES <= os.path.getmtime(real) <= fin + VENTANA_LLAVES:
            nuevas.append(u)
        elif real:
            reutilizadas.append(u)
    return nuevas, reutilizadas


def zip_llaves(cuentas):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for u in cuentas:
            for sufijo in ("", ".pub", ".ppk"):
                real = _dentro(os.path.join(DIR_LLAVES, u + sufijo), DIR_LLAVES)
                if real:
                    z.write(real, f"{u}/{u}{sufijo}")
    return buf.getvalue()


def _resultado_job(awx, job_id, sesion):
    """Informe, artefactos y errores de un job de playbook ya terminado."""
    j = awx.get(f"/api/v2/jobs/{job_id}/")
    art = j.get("artifacts") or {}
    out = {"informe": art.get("informe_cambio", ""), "explicacion": j.get("job_explanation", ""),
           "descargas": [], "tablas": []}
    if art.get("informe_cambio"):
        d, t = _informe(sesion, art["informe_cambio"], "cambio", "Informe del cambio (Excel)")
        out["descargas"].append(d)
        out["tablas"] += t
    if isinstance(art.get("auditoria_usuarios"), dict) and art["auditoria_usuarios"].get("xlsx"):
        d, t = _informe(sesion, art["auditoria_usuarios"]["xlsx"], "auditoria", "Informe de auditoría (Excel)")
        out["descargas"].append(d)
        out["tablas"] += t
    if "auditoria_usuarios" in art:
        out["auditoria"] = art["auditoria_usuarios"]
        ev = awx.get(f"/api/v2/jobs/{job_id}/job_events/?event=runner_on_ok&task__startswith=Reporte%20%7C%20Resumen&page_size=1")
        if ev.get("results"):
            msg = (ev["results"][0].get("event_data", {}).get("res") or {}).get("msg")
            out["resumen_consola"] = msg if isinstance(msg, list) else [str(msg)] if msg else []
    if j.get("failed"):
        fallos = awx.get(f"/api/v2/jobs/{job_id}/job_events/?event=runner_on_failed&page_size=5&order_by=-counter")
        out["errores"] = []
        for e in fallos.get("results", []):
            res = e.get("event_data", {}).get("res") or {}
            out["errores"].append(f"{e.get('host_name') or ''} · {e.get('task', '')}: {str(res.get('msg', ''))[:400]}")
    return out


# Primer nodo de los workflows 2a, 2b y 4: decide si se pide aprobación (05_evaluar_aprobacion.yml).
PLANTILLA_EVALUAR = "USUARIOS | ¿Cuentas críticas? (rojo = sí, va a aprobación)"


def estado(job_id, sesion):
    info = sesion["jobs"].get(str(job_id))
    tipo = info and info["tipo"]
    if not tipo:
        return {"ok": False, "errores": ["Solo se pueden seguir jobs lanzados desde esta sesión del portal."]}
    awx = sesion["awx"]
    terminados = ("successful", "failed", "error", "canceled")
    if tipo == "job":
        j = awx.get(f"/api/v2/jobs/{job_id}/")
        r = {"ok": True, "id": job_id, "tipo": tipo, "url": url_job(tipo, job_id), "nombre": j.get("name"),
             "estado": j.get("status"), "terminado": j.get("status") in terminados, "pasos": []}
        if r["terminado"]:
            r["resultado"] = _resultado_job(awx, job_id, sesion)
        return r

    w = awx.get(f"/api/v2/workflow_jobs/{job_id}/")
    nodos = awx.get(f"/api/v2/workflow_jobs/{job_id}/workflow_nodes/?page_size=50").get("results", [])
    pasos = []
    for n in sorted(nodos, key=lambda n: n["id"]):
        sf = n.get("summary_fields", {})
        plantilla = sf.get("unified_job_template", {}) or {}
        job = sf.get("job") or {}
        estado_paso = job.get("status") or ("no se ejecutó" if n.get("do_not_run") else "pendiente")
        evaluador = plantilla.get("name") == PLANTILLA_EVALUAR
        if evaluador:
            # 05_evaluar_aprobacion.yml falla a propósito cuando hay cuentas críticas: no es un error.
            estado_paso = {"failed": "requiere_aprobacion", "successful": "sin_aprobacion"}.get(estado_paso, estado_paso)
        pasos.append({
            "nombre": plantilla.get("name", "?"),
            "tipo": "evaluador" if evaluador else plantilla.get("unified_job_type", ""),
            "estado": estado_paso,
            "job": job.get("id"),
        })
    r = {"ok": True, "id": job_id, "tipo": tipo, "url": url_job(tipo, job_id), "nombre": w.get("name"),
         "estado": w.get("status"), "terminado": w.get("status") in terminados, "pasos": pasos,
         "esperando_aprobacion": any(p["tipo"] == "workflow_approval" and p["estado"] == "pending" for p in pasos)}
    if r["terminado"]:
        r["resultados"] = [dict(_resultado_job(awx, p["job"], sesion), paso=p["nombre"])
                           for p in pasos if p["tipo"] == "job" and p["job"] and p["estado"] in terminados]
        nuevas, reutilizadas = llaves_del_job(info, w)
        if info.get("_op") == "crear_llave":
            r["llaves"] = {"cuentas": nuevas, "reutilizadas": reutilizadas}
    return r


# ---------------------------------------------------------------------------
# Servidor HTTP
# ---------------------------------------------------------------------------
class Manejador(BaseHTTPRequestHandler):
    def _enviar(self, codigo, cuerpo, tipo, cookie=None):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        for k, v in CABECERAS_SEGURIDAD.items():
            self.send_header(k, v)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(cuerpo)

    def _archivo(self, cuerpo, nombre, tipo):
        nombre = re.sub(r"[^A-Za-z0-9._-]", "_", nombre)
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Content-Disposition", f'attachment; filename="{nombre}"')
        self.send_header("Cache-Control", "no-store")
        for k, v in CABECERAS_SEGURIDAD.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(cuerpo)

    def _json(self, obj, codigo=200, cookie=None):
        self._enviar(codigo, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", cookie)

    def _sesion(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        sid = c["sid"].value if "sid" in c else None
        with _candado:
            s = SESIONES.get(sid)
            if s and s["expira"] < time.time():
                SESIONES.pop(sid, None)
                s = None
            if s:
                s["expira"] = time.time() + SESION_SEGUNDOS  # renovación por actividad
        return sid, s

    def _vencida(self, sid):
        with _candado:
            SESIONES.pop(sid, None)
        return self._json({"ok": False, "errores": ["La sesión de AWX venció. Vuelva a iniciar sesión."]}, 401,
                          cookie=f"sid=; {_COOKIE}; Max-Age=0")

    def _leer_json(self):
        largo = int(self.headers.get("Content-Length", 0))
        if largo > 1_000_000:
            raise ValueError("petición demasiado grande")
        if "application/json" not in self.headers.get("Content-Type", ""):
            raise ValueError("se esperaba JSON")
        return json.loads(self.rfile.read(largo) or b"{}")

    def do_GET(self):
        ruta = urllib.parse.urlparse(self.path)
        if ruta.path in ("/", "/index.html"):
            with open(os.path.join(AQUI, "static/index.html"), "rb") as f:
                return self._enviar(200, f.read(), "text/html; charset=utf-8")
        if ruta.path in ("/static/logo_corbeta.png", "/static/favicon.png"):   # imágenes de la marca (públicas)
            with open(os.path.join(AQUI, ruta.path.lstrip("/")), "rb") as f:
                return self._enviar(200, f.read(), "image/png")
        if ruta.path == "/static/vendor/chart.umd.min.js":   # Chart.js 4 (MIT), gráficas del módulo Capacidad
            with open(os.path.join(AQUI, "static/vendor/chart.umd.min.js"), "rb") as f:
                return self._enviar(200, f.read(), "text/javascript; charset=utf-8")
        sid, s = self._sesion()
        if ruta.path == "/api/sesion":
            base = {"awx": AWX_URL, "modo": "real" if MODO_REAL else "simulacion", "version": PORTAL_VERSION,
                    "area": PORTAL_AREA, "soporte": PORTAL_SOPORTE}
            if not s:
                return self._json({"autenticado": False, **base})
            modulos = [{**m, "habilitado": modulo_permitido(s, m["id"])} for m in MODULOS]
            return self._json({"autenticado": True, "usuario": s["usuario"], "nombre": s["nombre"],
                               "admin": s["admin"], "permitidas": s["permitidas"], "modulos": modulos,
                               "cap_admin": cap_es_admin(s), **base})
        if not s:
            return self._json({"ok": False, "errores": ["sesión requerida"]}, 401)
        try:
            if ruta.path == "/api/datos":
                datos = leer_datos(s)
                datos.pop("_grupos_hosts")
                return self._json(datos)
            if ruta.path == "/api/lanzados":
                return self._json({"ok": True, "jobs": [{**{c: x for c, x in v.items() if not c.startswith("_")}, "id": k}
                                                        for k, v in s["jobs"].items()]})
            if ruta.path == "/api/estado":
                job_id = (urllib.parse.parse_qs(ruta.query).get("id") or [""])[0]
                return self._json(estado(job_id, s))
            if ruta.path.startswith("/api/cert/"):
                if not modulo_permitido(s, "certificados"):
                    return self._json({"ok": False, "errores": ["Sin permiso para el módulo Certificados."]}, 403)
                q = urllib.parse.parse_qs(ruta.query)
                if ruta.path == "/api/cert/lista":
                    return self._json(cert_lista())
                if ruta.path == "/api/cert/csr":       # el CSR es público (va a la CA): cualquiera del módulo
                    carpeta, cn = (q.get("carpeta") or [""])[0], (q.get("cn") or [""])[0]
                    real = os.path.join(CERT_DIR, carpeta, cn + ".csr")
                    if not re.match(r"^cert_\d{4}$", carpeta) or "/" in cn or not os.path.isfile(real):
                        return self._json({"ok": False, "errores": ["CSR no encontrado."]}, 404)
                    with open(real, "rb") as f:
                        cuerpo = f.read()
                    registrar(s, "certificado_descarga_csr", cn=cn)
                    return self._archivo(cuerpo, _cert_nombre_descarga(cn) + ".csr", "application/pkcs10")
                if ruta.path == "/api/cert/llave":     # privada: solo quien la generó, en esta sesión
                    real = s["cert_llaves"].get((q.get("t") or [""])[0])
                    if not real or not os.path.isfile(real):
                        return self._json({"ok": False, "errores": ["Llave no disponible: solo la descarga quien la "
                                                                    "generó, en la misma sesión."]}, 404)
                    with open(real, "rb") as f:
                        cuerpo = f.read()
                    registrar(s, "certificado_descarga_llave", cn=os.path.basename(real)[:-4])
                    return self._archivo(cuerpo, _cert_nombre_descarga(os.path.basename(real)), "application/octet-stream")
            if ruta.path.startswith("/api/cap/"):
                if not modulo_permitido(s, "capacidad"):
                    return self._json({"ok": False, "errores": ["Sin permiso para el módulo Reportes de Capacidad."]}, 403)
                q = urllib.parse.parse_qs(ruta.query)
                if ruta.path == "/api/cap/lista":
                    return self._json(cap_lista())
                if ruta.path == "/api/cap/informe":
                    return self._json(cap_informe((q.get("r") or [""])[0]))
                if ruta.path == "/api/cap/grupos":
                    return self._json({**cap_grupos_leer(), "editar": cap_es_admin(s), "generar": bool(CAP_PLANTILLA_ID)})
            if ruta.path == "/api/descargar":
                token = (urllib.parse.parse_qs(ruta.query).get("t") or [""])[0]
                real = s.get("archivos", {}).get(token)
                real = real and _dentro(real, DIR_REPORTES)
                if not real:
                    return self._json({"ok": False, "errores": ["Archivo no disponible en esta sesión."]}, 404)
                with open(real, "rb") as f:
                    cuerpo = f.read()
                registrar(s, "descarga_informe", archivo=os.path.basename(real))
                return self._archivo(cuerpo, os.path.basename(real),
                                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            if ruta.path == "/api/llaves":
                job_id = (urllib.parse.parse_qs(ruta.query).get("id") or [""])[0]
                info = s["jobs"].get(str(job_id))
                if not info or info.get("_op") != "crear_llave":
                    return self._json({"ok": False, "errores": ["Solo para jobs de Crear con llave lanzados en esta sesión."]}, 404)
                w = s["awx"].get(f"/api/v2/workflow_jobs/{int(job_id)}/")
                nuevas, reutilizadas = llaves_del_job(info, w)
                cuentas = nuevas + reutilizadas
                if not cuentas:
                    return self._json({"ok": False, "errores": ["No hay llaves para este job (o aún no terminó bien)."]}, 404)
                try:
                    cuerpo = zip_llaves(cuentas)
                except OSError as e:
                    return self._json({"ok": False, "errores": [f"No se pudieron leer las llaves ({e.strerror})."]}, 500)
                registrar(s, "descarga_llaves", job=int(job_id), usuarios=cuentas, reutilizadas=reutilizadas)
                return self._archivo(cuerpo, f"llaves_job{int(job_id)}.zip", "application/zip")
        except SesionAwxVencida:
            return self._vencida(sid)
        except Exception as e:
            return self._json({"ok": False, "errores": [f"Error consultando AWX ({type(e).__name__})."]}, 502)
        self._json({"error": "no existe"}, 404)

    def do_POST(self):
        try:
            d = self._leer_json()
        except Exception as e:
            return self._json({"ok": False, "errores": [str(e)]}, 400)

        if self.path == "/api/login":
            sesion, error = iniciar_sesion((d.get("usuario") or "").strip(), d.get("clave") or "")
            d.clear()
            if error:
                return self._json({"ok": False, "error": error}, 401)
            sid = secrets.token_urlsafe(32)
            with _candado:
                SESIONES[sid] = sesion
            registrar(sesion, "inicio_sesion")
            return self._json({"ok": True}, cookie=f"sid={sid}; {_COOKIE}; Max-Age={SESION_SEGUNDOS}")

        sid, s = self._sesion()
        if self.path == "/api/logout":
            with _candado:
                SESIONES.pop(sid, None)
            if s:
                s["awx"].cerrar()
            return self._json({"ok": True}, cookie=f"sid=; {_COOKIE}; Max-Age=0")
        if not s:
            return self._json({"ok": False, "errores": ["La sesión expiró. Vuelva a iniciar sesión."]}, 401)
        try:
            if self.path == "/api/simular":
                r = simular(d, leer_datos(s), s)
                r.pop("_ev_real", None)
                return self._json(r)
            if self.path == "/api/lanzar":
                return self._json(lanzar(d, leer_datos(s), s))
            if self.path == "/api/validar_carpetas":
                return self._json(validar_carpetas(d.get("carpetas"), leer_datos(s), d.get("accion") or "otorgar"))
            if self.path.startswith("/api/cert/"):
                if not modulo_permitido(s, "certificados"):
                    return self._json({"ok": False, "errores": ["Sin permiso para el módulo Certificados."]}, 403)
                if self.path == "/api/cert/validar":
                    return self._json(cert_validar(d))
                if self.path == "/api/cert/generar":
                    if not MODO_REAL:
                        v = cert_validar(d)
                        return self._json({**v, "ok": False, "errores": v["errores"] or ["Modo simulación: no se genera el CSR."]})
                    return self._json(cert_generar(d, s))
            if self.path.startswith("/api/cap/"):
                if not modulo_permitido(s, "capacidad"):
                    return self._json({"ok": False, "errores": ["Sin permiso para el módulo Reportes de Capacidad."]}, 403)
                if self.path == "/api/cap/generar":
                    return self._json(cap_generar(d, s))
                if self.path == "/api/cap/grupos":
                    if not cap_es_admin(s):
                        return self._json({"ok": False, "errores": ["Solo el equipo Capacidad-Admin puede editar grupos."]}, 403)
                    return self._json(cap_grupos_guardar(d, s))
            if self.path == "/api/validar_sudo":
                return self._json(validar_sudo(d.get("comandos"), leer_datos(s), d.get("aplicar") or "usuario",
                                               (d.get("grupo") or "").strip().lower(), d.get("usuarios") or [],
                                               (d.get("ticket") or "").strip()[:80]))
        except SesionAwxVencida:
            return self._vencida(sid)
        except Exception as e:  # prototipo: mostrar el error sin datos de la petición
            return self._json({"ok": False, "errores": [f"Error interno: {type(e).__name__}: {e}"]}, 500)
        finally:
            d.clear()
        self._json({"error": "no existe"}, 404)

    def log_message(self, fmt, *args):  # sin cuerpos ni contraseñas en el log
        sys.stderr.write("%s %s\n" % (self.command, urllib.parse.urlparse(self.path).path))


if __name__ == "__main__":
    puerto = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    modo = "REAL (lanza en AWX)" if MODO_REAL else "simulación"
    if not os.path.isfile(os.path.join(PROYECTO, "vars/perfiles.yml")):
        sys.exit(f"No se encuentra el proyecto en {PROYECTO} (falta vars/perfiles.yml). Defina PROYECTO=<carpeta>.")
    print(f"Proyecto: {PROYECTO}", flush=True)
    if not os.path.isdir(GESTION_DIR):
        print(f"AVISO: no existe {GESTION_DIR} (GESTION_DIR): no habrá descargas de informes ni de llaves.", flush=True)
    print(f"Portal en http://{ESCUCHA}:{puerto} — modo {modo} — AWX: {AWX_URL} — Ctrl+C para salir", flush=True)
    ThreadingHTTPServer((ESCUCHA, puerto), Manejador).serve_forever()
