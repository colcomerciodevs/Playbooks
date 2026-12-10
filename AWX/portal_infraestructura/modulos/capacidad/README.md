# Módulo Reportes de Capacidad

Consumo de CPU y RAM de las aplicaciones críticas (grupos de servidores), con datos de Zabbix: informes mensuales y
parciales, gráficas de tendencia y comparativa (Chart.js, mismo diseño de la aplicación anterior) y consolidado trimestral. Reemplaza la aplicación anterior de
10.181.11.169 (FastAPI + PostgreSQL + Ollama) y la plantilla vieja «Reporte Capacidad Zabbix».

| Quién (equipo de AWX) | Puede |
|---|---|
| **Capacidad** | ver informes y generar informes |
| **Capacidad-Admin** | lo anterior y editar los grupos de aplicación |
| superusuario de AWX | todo |

Generar requiere además permiso **Execute** sobre la plantilla (se da a los dos equipos).

## Piezas

- `reporte_capacidad.yml` + `library/zabbix_capacidad.py`: plantilla de AWX **«CAPACIDAD | Generar reporte»**. Corre en
  localhost (dentro del pod, no entra a los servidores), credencial **«Zabbix Producción»** (ZABBIX_URL, ZABBIX_TOKEN; TLS sin
  validar porque Zabbix usa certificado autofirmado), grupo de instancias Container_Group_Corbeta (monta /data/work).
  Encuesta: `cap_grupos` (coma; vacío = todos), `cap_mes` (AAAA-MM; vacío = mes anterior), `cap_inicio`/`cap_fin` (parcial).
  Programaciones: día 1 de cada mes (JDA 07:00, GEOPOS 09:00, PEOPLESOFT 11:00), mes anterior.
- `/data/work/capacidad/grupos.json`: grupos de aplicación → IPs. Lo edita Capacidad-Admin desde el portal (copia previa en
  `grupos.json.anterior`, cambio en el registro del portal). `grupos.inicial.json` es la migración desde la app anterior.
- `/data/work/capacidad/reportes/<GRUPO>/{mensuales,parciales}/…json` (+ `graphs/…_trends.json`): mismo formato que la
  app anterior, por eso el historial (abril–diciembre 2026) se copió tal cual.
- Portal: `cap_*` y `/api/cap/…` en `portal/servidor.py`; vista `modCapacidad` en `portal/static/index.html`
  (gráficas en SVG propio, sin librerías externas; PDF con «Imprimir»).

## Análisis sin IA

El resumen se arma con reglas sobre los datos: pico (máximo) de CPU o RAM ≥ 90 % = **crítico**, > 80 % = **alta carga**,
resto **estable**; para cada servidor en atención se indica el pico con fecha y hora, vCPU y RAM. El texto de la IA de la
app anterior (phi3.5) tenía errores (meses y valores inventados) y no se muestra.
