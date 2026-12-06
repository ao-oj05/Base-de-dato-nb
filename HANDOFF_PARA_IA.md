# Instrucciones para la IA que continúa este trabajo (reporte IT2iD, MongoDB vs PostgreSQL JSONB)

Estas reglas son obligatorias. El reporte será revisado contra el repositorio y los CSV.

## Reglas de integridad
1. **Solo datos medidos.** No generes, completes, interpoles ni "simules" filas del CSV, timestamps, latencias, QPS, throttling, RSS, spills ni OOM. Si una celda no se ejecutó, no existe en el CSV y el reporte lo dice ("no ejecutada: motivo").
2. **Prohibidos los centinelas** (p. ej. 155000/180000/285, RSS = límite del contenedor, ceros por timeout). Fallos: `status = timeout/error/oom` y métricas vacías.
3. **OOM, spill y límites se detectan** (`cgroup memory.events`, `docker inspect`, `pg_stat_database.temp_files`, `serverStatus`). Nunca por heurística de latencia o de configuración.
4. **Un CSV con el esquema exacto del playbook §8.2 (14 columnas)**; `query_id` lleva la variante (`Q2_disk`, `Q2_nodisk`, `Q2_4MB`, `Q2_64MB`). Detalle extra: `*_details.jsonl`.
5. **Antes de usar cualquier CSV:** `python validate_csv.py results/measurements_consolidated.csv --measure <segundos>` debe dar **VÁLIDO**.

## Análisis (corrige lo que tenía el reporte anterior)
- Resume por celda (`motor × perfil × query × concurrencia`) con **mediana y min–max** de las repeticiones; nunca promedies concurrencias, ceros o fallos.
- Fallos/timeouts/OOM se reportan como **tasa de fallo aparte**, no como latencia.
- Con menos de ~100 consultas completadas por celda, `P99 ≈ máximo`: dilo.
- **Throttling:** usar el delta por ventana (columna ya viene así), no el contador acumulado. Fig. 2 = delta vs QPS.
- **M3:** huella de CPU = `container_cpu_usage_seconds_total` (delta) / documentos realmente procesados (consultas completadas × documentos escaneados); no dividir RSS ni throttling entre 500.
- RSS entre motores no es comparable (WiredTiger anónimo vs `shared_buffers`/page cache de PG): decláralo.
- Declarar configuración real de ambos motores (`*_details.jsonl` → `settings`: `work_mem`, `shared_buffers`, `parallel workers`, caché WiredTiger), versiones, límites Docker reales y si el flush de caché funcionó (`cache_flush_ok`).
- Conclusiones solo hasta donde llegue la evidencia: este host (WSL2, generador de carga en la misma máquina), ventanas reducidas, `n` repeticiones.
- Planes: `results/logs/*` generados con `--explain-dir` (`explain executionStats` / `EXPLAIN (ANALYZE, BUFFERS)`). La explicación del planificador debe corresponder a la consulta que realmente se ejecutó.
- Secciones del reporte (playbook §8.3): 1 host/Docker, 2 método y baseline, 3 resultados, 4 análisis gráfico, 5 planes, 6 interpretación, 7 recomendaciones.
- Incluir una sección de **limitaciones y desviaciones** (ventanas reducidas, celdas no ejecutadas, versiones, índices extra).
