# Checklist de Cumplimiento — Entrega Práctica IT2iD

| Requisito | Estado | Justificación / Evidencia en el repositorio |
|---|---|---|
| **Playbook §8.1 — Repositorio de código** (`docker-compose.yml`, `synthetic_data_generator.py`, `benchmark_runner.py`, `queries/`, `run_benchmarks.sh` / `run_pass.ps1`) | **Cumplido** | Todos los scripts presentes, `queries/` idénticas al runner, prueba de reproducibilidad superada en clon temporal (`validate_csv.py`, `compute_m3.py`, `report_generator.py`). |
| **Playbook §8.2 — CSV de 14 columnas exactas** | **Cumplido** | `results/measurements_consolidated.csv` (162 filas, 54 celdas × 3 repeticiones) validado como **`VÁLIDO`** con `validate_csv.py --measure 90`. |
| **Playbook §8.3 — Reporte con 7 secciones en orden** | **Cumplido** | `reporte/243687_AliciaJacqueline_ReportePractica.md` y `.pdf` siguen §1–§7 en orden exacto + §8 Limitaciones + Anexos. |
| **Diap. 5 — Anotar perfil, límites Docker reales, versión del motor y spill/OOM** | **Cumplido** | Verificados en `results_*_details.jsonl` (`docker_limits_real`, `settings`, `spill_delta`, `oom_kill_delta`) y documentados en §1, Tabla 2 y §6. |
| **Diap. 7 — Reportar ambas variantes de Q2** (`allowDiskUse` y `work_mem`) | **Cumplido** | `Q2_disk`, `Q2_nodisk`, `Q2_4MB` y `Q2_64MB` medidos y reportados por separado en Tablas 1–3. |
| **Diap. 10 — Evidencia (CSV + logs de spill/OOM + reporte)** | **Cumplido** | `results/measurements_consolidated.csv`, `results/*_details.jsonl`, `results/logs/*` (`explain` / `EXPLAIN ANALYZE`) y reporte PDF. |
| **Diap. 11 — Responder 6 preguntas del revisor con tablas/figuras/planes** | **Cumplido** | Anexo A responde las 6 preguntas apuntando a Tablas 1–3, Figuras 1–5 y `results/logs/*`. |
| **Diap. 13 — Celda piloto validada antes de la matriz** | **Cumplido** | `results/piloto.csv` (`VÁLIDO`) y `results/piloto_details.jsonl` documentados en §2. |
| **Protocolo de ventanas `60/300/60 s` y `mem_swappiness: 0`** | **Parcial** | Se usaron ventanas acotadas (`20/90/20 s`, `QUERY_TIMEOUT_S=120s`) por límite de tiempo y `mem_swappiness` no aplica en cgroups v2 (declarado en §2 y §8). |
| **Imágenes fijadas por digest e índices exactos** | **Parcial** | Se usó `mongo:latest` (`9.0.4`) y `postgres:16-alpine` (`16.15`) sin digest SHA-256, y PG incluye índices extra (`order_id`, `GIN`) declarados en §8. |
| **M3 CPU (`container_cpu_usage_seconds_total`)** | **Parcial** | Calculado para 48/54 celdas en `compute_m3.py`; en `mongodb` Medium/Severe `Q1` Prometheus devolvió `0.0` (excluido como `nan` y declarado en §6 y §8). |
