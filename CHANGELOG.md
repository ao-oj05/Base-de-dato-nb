# Changelog

## [v1.0-entrega] - 2026-12-06

- **Ejecutor corregido (`benchmark_runner.py` v2):** detección real de OOM y *spill* mediante `cgroup memory.events`, `pg_stat_database.temp_files` y `serverStatus`, reemplazando la versión previa a `eb4c9d6` que registraba valores fijos.
- **Matriz principal re-ejecutada (3 pasadas completas):** `results/measurements_consolidated.csv` con **162 filas** (54 celdas × 3 repeticiones, ventana `20/90/20 s`), validada como **`VÁLIDO`** con `validate_csv.py --measure 90`.
- **Evidencia experimental agregada:** metadatos por corrida (`results/*_details.jsonl`), planes reales (`explain` / `EXPLAIN ANALYZE BUFFERS`), capturas `docker inspect`, celda piloto (`results/piloto.csv`, `VÁLIDO`) y registro `results/logs/spill_oom_evidence.log`.
- **Corridas suplementarias (`60/300/60 s`, `PROFILE_C_SEVERE` sin swap):**
  - `results/suplementaria_sin_swap.csv` (`Q1 c=1, 10`, 12 filas, `VÁLIDO` con `--measure 300`).
  - `results/suplementaria_sin_swap_c50.csv` (`Q1 c=50`, 6 filas, `VÁLIDO` con `--measure 300`: `status=oom` 3/3 en PostgreSQL con `oom_kill_delta = 16, 22, 17`; `status=timeout` 3/3 en MongoDB).
  - Corrida suplementaria con swap (`c=50`, `docker-compose.swap.yml`): **no ejecutada** por bloqueo al levantar contenedores (`20:29–20:39`) antes del corte duro de las `20:48`.
- **Corrección de análisis y reporte:** afirmaciones sobre el swap ajustadas a lo respaldado por los datos (hipótesis no demostrada en la matriz principal; `spill_delta` de PG `c=50` sin swap marcado como no medible tras OOM).
- **Documentación y cumplimiento:** agregados Resumen ejecutivo, §9.4/§9.5, Anexo C (cumplimiento contra el playbook) y Anexo D (historial de revisiones) en el reporte final y su PDF.
