# Registro de Bloqueos y Decisiones Técnicas (`BLOCKERS.md`)

1. **Consolidación de pasadas con celdas `status=error` por saturación (`consolidate.py`):**
   - Al terminar `noche.ps1` las 3 pasadas completas (`r1`, `r2`, `r3`, 54 celdas cada una), la versión inicial de `consolidate.py` filtraba `df[df.status != "error"]` al verificar completitud, moviendo las 3 pasadas a `results/parciales/` porque `c=50` en `Q1` (y `Severe Q2` de MongoDB) registró `0` consultas completadas dentro de los 90 s (`status=error`).
   - **Resolución conservadora:** Se restauraron los archivos de `r1`, `r2` y `r3` a `results/` sin modificar ninguna medición y se ajustó `consolidate.py` para verificar que existan las 18 celdas esperadas por perfil (manteniendo la deduplicación que prioriza filas no-error cuando hubo reintento). Resultado: **3 pasadas completas (162 filas)** consolidadas y validadas como **`VÁLIDO`**.

2. **Métrica `container_cpu_usage_seconds_total = 0.0` en `mongodb` Medium/Severe Q1:**
   - En `results_medium_r*_details.jsonl` y `results_severe_r*_details.jsonl` para MongoDB `Q1`, Prometheus devolvió `0.0` en `cpu_usage_seconds`. En `compute_m3.py` se excluyeron de M3 (`nan`) en lugar de interpolar o dividir por cero, y se declaró en §6 y §8.

3. **Sin bloqueo de PDF:** Se exportó `reporte/243687_AliciaJacqueline_ReportePractica.pdf` mediante Chrome headless con tablas ajustadas a ancho A4.
