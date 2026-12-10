#!/usr/bin/python
# -*- coding: utf-8 -*-
"""Módulo Reportes de Capacidad: consulta Zabbix y guarda el informe de cada grupo de aplicación.

Por cada IP del grupo: CPU y RAM (promedio, máximo y los 3 picos con fecha), vCPU, memoria total, umbrales de los
triggers de Zabbix y la tendencia diaria. Escribe, con el mismo formato que la aplicación anterior (10.181.11.169):
  <destino>/<GRUPO>/mensuales/<GRUPO>_<AAAA-MM>.json            (+ graphs/<…>_trends.json)
  <destino>/<GRUPO>/parciales/<GRUPO>_<AAAA-MM>_<dd-dd>.json    (rango que no es un mes completo)
Fechas en hora de Colombia (UTC-5, sin horario de verano). Solo biblioteca estándar (Python 2.7 y 3).
"""
from __future__ import absolute_import, division, print_function

import calendar
import json
import os
import re
import ssl
import time

try:
    from urllib.request import Request, urlopen
    from urllib.error import HTTPError, URLError
except ImportError:  # Python 2
    from urllib2 import Request, urlopen, HTTPError, URLError

try:
    from concurrent.futures import ThreadPoolExecutor
except ImportError:  # Python 2 sin futures: secuencial
    ThreadPoolExecutor = None

from ansible.module_utils.basic import AnsibleModule

DOCUMENTATION = r"""
module: zabbix_capacidad
short_description: Informe de capacidad (CPU/RAM) de grupos de aplicación desde Zabbix
options:
  url: {type: str, required: true, description: URL de api_jsonrpc.php}
  token: {type: str, required: true, no_log: true, description: Token de la API de Zabbix}
  grupos_archivo: {type: path, required: true, description: grupos.json (grupo -> IPs)}
  seleccion: {type: str, default: "", description: "Grupos separados por coma; vacío = todos"}
  mes: {type: str, default: "", description: "AAAA-MM; vacío (y sin inicio/fin) = mes anterior"}
  inicio: {type: str, default: "", description: "AAAA-MM-DD (informe parcial)"}
  fin: {type: str, default: "", description: "AAAA-MM-DD (informe parcial)"}
  destino: {type: path, required: true, description: Carpeta de los informes}
  validar_tls: {type: bool, default: false}
  hilos: {type: int, default: 8}
"""

UTC_OFFSET = -5 * 3600  # Colombia
METRICAS = [
    ("cores", ["number of cpus", "number of cores", "cpu count", "num of cpu"]),
    ("memoria", ["total memory", "memory total"]),
    ("cpu", ["cpu utilization", "cpu usage", "utilización de cpu", "uso de cpu"]),
    ("ram", ["memory utilization", "memory usage", "utilización de memoria", "uso de memoria"]),
]
_RE_GRUPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./-]{0,59}$")


def a_ts(fecha_hora):
    """'AAAA-MM-DD HH:MM:SS' (hora Colombia) -> epoch."""
    return calendar.timegm(time.strptime(fecha_hora, "%Y-%m-%d %H:%M:%S")) - UTC_OFFSET


def de_ts(ts, formato):
    return time.strftime(formato, time.gmtime(int(ts) + UTC_OFFSET))


def periodo(mes, inicio, fin, ahora=None):
    """Devuelve (inicio, fin, tipo, etiqueta, sufijo, anio_mes) o lanza ValueError."""
    if inicio or fin:
        if not (inicio and fin):
            raise ValueError("Para un informe parcial indique fecha inicial y final (AAAA-MM-DD).")
        i, f = time.strptime(inicio, "%Y-%m-%d"), time.strptime(fin, "%Y-%m-%d")
        if (i.tm_year, i.tm_mon) != (f.tm_year, f.tm_mon) or f < i:
            raise ValueError("El rango debe estar dentro de un mismo mes y la fecha final no puede ser anterior a la inicial.")
        ultimo = calendar.monthrange(i.tm_year, i.tm_mon)[1]
        anio_mes = "%04d-%02d" % (i.tm_year, i.tm_mon)
        if i.tm_mday == 1 and f.tm_mday == ultimo:
            mes = anio_mes
        else:
            rango = "%02d-%02d" % (i.tm_mday, f.tm_mday)
            return (inicio + " 00:00:00", fin + " 23:59:59", "parcial", "%s (Días %s)" % (anio_mes, rango),
                    "_%s_%s" % (anio_mes, rango), anio_mes)
    if not mes:
        hoy = time.gmtime((ahora or time.time()) + UTC_OFFSET)
        anio, m = (hoy.tm_year, hoy.tm_mon - 1) if hoy.tm_mon > 1 else (hoy.tm_year - 1, 12)
        mes = "%04d-%02d" % (anio, m)
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", mes):
        raise ValueError("Mes inválido (use AAAA-MM): %s" % mes)
    anio, m = int(mes[:4]), int(mes[5:])
    ultimo = calendar.monthrange(anio, m)[1]
    return ("%s-01 00:00:00" % mes, "%s-%02d 23:59:59" % (mes, ultimo), "mensual", mes, "_" + mes, mes)


class Zabbix(object):
    def __init__(self, url, token, validar_tls):
        self.url, self.token = url, token.strip()
        self.ctx = ssl.create_default_context()
        if not validar_tls:  # zbxcolcomercio.com usa certificado autofirmado
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE
        self.auth_en_cuerpo = None  # Zabbix < 6.4 pide 'auth' en el cuerpo; 6.4+ acepta el encabezado Bearer

    def _post(self, cuerpo):
        req = Request(self.url, data=json.dumps(cuerpo).encode("utf-8"))
        req.add_header("Content-Type", "application/json-rpc")
        req.add_header("Authorization", "Bearer " + self.token)
        return json.loads(urlopen(req, timeout=30, context=self.ctx).read().decode("utf-8"))

    def llamar(self, metodo, params):
        modos = [self.auth_en_cuerpo] if self.auth_en_cuerpo is not None else [False, True]
        ultimo = None
        for con_auth in modos:
            cuerpo = {"jsonrpc": "2.0", "method": metodo, "params": params, "id": 1}
            if con_auth:
                cuerpo["auth"] = self.token
            try:
                r = self._post(cuerpo)
            except HTTPError as e:
                ultimo = "HTTP %s" % e.code
                continue
            if "error" in r:
                ultimo = "%s %s" % (r["error"].get("message", ""), r["error"].get("data", ""))
                if re.search(r"auth|token|session|permission|not authori", ultimo, re.I):
                    continue
                raise RuntimeError("Zabbix %s: %s" % (metodo, ultimo.strip()))
            self.auth_en_cuerpo = con_auth
            return r.get("result", [])
        raise RuntimeError("Zabbix rechazó la autenticación (%s)" % (ultimo or "sin detalle"))

    def serie(self, item, ts_i, ts_f, tendencias, solo_ultimo):
        """Lista de {avg, max, clock}. trend.get para rangos largos; history.get si no hay tendencias (o al revés)."""
        def trend():
            return [{"avg": float(p["value_avg"]), "max": float(p["value_max"]), "clock": int(p["clock"])}
                    for p in self.llamar("trend.get", {"output": ["value_avg", "value_max", "clock"],
                                                        "itemids": [item["itemid"]], "time_from": ts_i, "time_till": ts_f})]

        def history():
            for tipo in [int(item.get("value_type", 0))] + [t for t in (0, 3) if t != int(item.get("value_type", 0))]:
                p = {"output": ["value", "clock"], "itemids": [item["itemid"]], "time_from": ts_i, "time_till": ts_f,
                     "history": tipo}
                if solo_ultimo:
                    p.update({"limit": 1, "sortfield": "clock", "sortorder": "DESC"})
                datos = self.llamar("history.get", p)
                if datos:
                    return [{"avg": float(x["value"]), "max": float(x["value"]), "clock": int(x["clock"])} for x in datos], False
            return [], False

        if tendencias:
            d = trend()
            return (d, True) if d else history()
        d, _ = history()
        return (d, False) if d else (trend(), True)

    def maquina(self, ip, ts_i, ts_f):
        hosts = self.llamar("host.get", {"output": ["hostid", "name"], "filter": {"ip": [ip]}}) or \
            self.llamar("host.get", {"output": ["hostid", "name"], "filter": {"name": [ip]}})
        if not hosts:
            return {"ip": ip, "error": "No está en Zabbix"}
        hostid, nombre = hosts[0]["hostid"], hosts[0]["name"]
        r = {"nombre": nombre, "ip": ip, "memoria_gb": 0, "cpu_cores": 0, "cpu_avg_pct": 0.0, "cpu_max_pct": 0.0,
             "cpu_max_date": "N/A", "ram_avg_pct": 0.0, "ram_max_pct": 0.0, "ram_max_date": "N/A", "umbrales": []}
        items = self.llamar("item.get", {"output": ["itemid", "name", "units", "value_type"], "hostids": hostid})
        tendencias = (ts_f - ts_i) / 86400.0 > 3
        dias = {}
        for clave, variaciones in METRICAS:
            item = next((i for i in items if any(v in i.get("name", "").lower() for v in variaciones)), None)
            if not item:
                continue
            uso = clave in ("cpu", "ram")
            puntos, es_trend = self.serie(item, ts_i, ts_f, tendencias, solo_ultimo=not uso)
            if uso:
                for t in self.llamar("trigger.get", {"output": ["description", "expression"], "itemids": [item["itemid"]],
                                                      "expandDescription": True, "expandExpression": True}):
                    m = re.search(r"([><=]+)\s*(\d+(?:\.\d+)?|\{\$[^}]+\})", t.get("expression", ""))
                    txt = "%s [%s %s]" % (t["description"], m.group(1), m.group(2)) if m else t["description"]
                    if txt not in r["umbrales"] and "No trae datos" not in txt:
                        r["umbrales"].append(txt)
            if not puntos:
                continue
            if clave == "cores":
                r["cpu_cores"] = int(max(p["max"] for p in puntos))
            elif clave == "memoria":
                r["memoria_gb"] = round(max(p["max"] for p in puntos) / 1024.0 ** 3, 2)
            else:
                prom = sum(p["avg"] for p in puntos) / len(puntos)
                fmt = "%Y-%m-%d %H:00" if es_trend else "%Y-%m-%d %H:%M"
                picos = " | ".join("%s (%.1f%%)" % (de_ts(p["clock"], fmt), p["max"])
                                   for p in sorted(puntos, key=lambda x: x["max"], reverse=True)[:3])
                r[clave + "_avg_pct"] = round(prom, 2)
                r[clave + "_max_pct"] = round(max(p["max"] for p in puntos), 2)
                r[clave + "_max_date"] = picos
                for p in puntos:
                    d = dias.setdefault(de_ts(p["clock"], "%Y-%m-%d"), {"cpu": [], "ram": []})
                    d[clave].append(p)
        r["tendencias"] = [{"date": dia,
                            "avg_cpu": round(sum(p["avg"] for p in v["cpu"]) / len(v["cpu"]), 2) if v["cpu"] else 0,
                            "max_cpu": round(max(p["max"] for p in v["cpu"]), 2) if v["cpu"] else 0,
                            "avg_ram": round(sum(p["avg"] for p in v["ram"]) / len(v["ram"]), 2) if v["ram"] else 0,
                            "max_ram": round(max(p["max"] for p in v["ram"]), 2) if v["ram"] else 0}
                           for dia, v in sorted(dias.items())]
        return r


def escribir(ruta, datos):
    """Escritura atómica (el portal puede estar leyendo el archivo)."""
    if not os.path.isdir(os.path.dirname(ruta)):
        os.makedirs(os.path.dirname(ruta), 0o750)
    tmp = ruta + ".tmp"
    with open(tmp, "w") as f:
        f.write(json.dumps(datos, indent=2))  # ASCII: igual en Python 2 y 3
    os.rename(tmp, ruta)


def main():
    mod = AnsibleModule(argument_spec=dict(
        url=dict(type="str", required=True), token=dict(type="str", required=True, no_log=True),
        grupos_archivo=dict(type="path", required=True), seleccion=dict(type="str", default=""),
        mes=dict(type="str", default=""), inicio=dict(type="str", default=""), fin=dict(type="str", default=""),
        destino=dict(type="path", required=True), validar_tls=dict(type="bool", default=False),
        hilos=dict(type="int", default=8)))
    p = mod.params
    try:
        ini, fin, tipo, etiqueta, sufijo, anio_mes = periodo(p["mes"].strip(), p["inicio"].strip(), p["fin"].strip())
    except ValueError as e:
        mod.fail_json(msg=str(e))
    try:
        with open(p["grupos_archivo"]) as f:
            grupos = dict((g["nombre"], g["ips"]) for g in json.load(f)["grupos"])
    except Exception as e:
        mod.fail_json(msg="No se pudo leer %s: %s" % (p["grupos_archivo"], e))
    pedidos = [x.strip() for x in p["seleccion"].split(",") if x.strip()] or sorted(grupos)
    desconocidos = [g for g in pedidos if g not in grupos]
    if desconocidos:
        mod.fail_json(msg="Grupos que no existen en grupos.json: %s (existen: %s)" % (", ".join(desconocidos), ", ".join(sorted(grupos))))

    zbx = Zabbix(p["url"], p["token"], p["validar_tls"])
    ts_i, ts_f = a_ts(ini), a_ts(fin)
    resumen = []
    for nombre in pedidos:
        ips = grupos[nombre]
        if ThreadPoolExecutor and len(ips) > 1:
            with ThreadPoolExecutor(max_workers=max(1, p["hilos"])) as ex:
                futuros = [ex.submit(zbx.maquina, ip, ts_i, ts_f) for ip in ips]
                resultados = []
                for ip, fu in zip(ips, futuros):
                    try:
                        resultados.append(fu.result())
                    except Exception as e:
                        resultados.append({"ip": ip, "error": str(e)[:200]})
        else:
            resultados = []
            for ip in ips:
                try:
                    resultados.append(zbx.maquina(ip, ts_i, ts_f))
                except Exception as e:
                    resultados.append({"ip": ip, "error": str(e)[:200]})
        servidores = [r for r in resultados if "error" not in r]
        sin_datos = [{"ip": r["ip"], "motivo": r["error"]} for r in resultados if "error" in r]
        if not servidores:
            if any("autenticación" in s["motivo"] for s in sin_datos):
                mod.fail_json(msg="Zabbix rechazó el token: revise la credencial «Zabbix Producción» en AWX.")
            resumen.append({"grupo": nombre, "archivo": "", "servidores": 0, "sin_datos": sin_datos})
            continue
        seguro = re.sub(r"[^A-Za-z0-9_.-]", "_", nombre)
        carpeta = os.path.join(p["destino"], seguro, "mensuales" if tipo == "mensual" else "parciales")
        archivo = os.path.join(carpeta, seguro + sufijo + ".json")
        tendencias = dict((s["nombre"], s.pop("tendencias", [])) for s in servidores)
        escribir(os.path.join(carpeta, "graphs", seguro + sufijo + "_trends.json"),
                 {"aplicacion": nombre, "mes": etiqueta, "data": tendencias})
        escribir(archivo, {"aplicacion": nombre, "tipo": tipo, "periodo": {"inicio": ini, "fin": fin},
                           "mes_reporte": etiqueta, "servidores": servidores, "sin_datos": sin_datos,
                           "generado": de_ts(time.time(), "%Y-%m-%d %H:%M"), "origen": "portal"})
        resumen.append({"grupo": nombre, "archivo": archivo, "servidores": len(servidores), "sin_datos": sin_datos})
    mod.exit_json(changed=any(r["archivo"] for r in resumen), periodo={"inicio": ini, "fin": fin, "tipo": tipo,
                  "etiqueta": etiqueta}, grupos=resumen)


if __name__ == "__main__":
    main()
