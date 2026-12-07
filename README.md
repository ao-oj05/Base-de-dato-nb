# Benchmark: MongoDB vs PostgreSQL JSONB bajo contención de CPU y Memoria (cgroups v2)

Suite experimental y de análisis para la materia **IT2iD Bases de Datos en la Nube** (Universidad Politécnica de Chiapas, 7.º A). Ver historial de cambios en [`CHANGELOG.md`](CHANGELOG.md).

---

## 1. Requisitos y versiones

- **Docker Engine** con soporte de **cgroups v2** y **Docker Compose v2** (`docker compose version`). *Nota: `docker-compose` v1 ignora `deploy.resources.limits`; `benchmark_runner.py` verifica los límites reales con `docker inspect` y aborta si no coinciden.*
- **Python 3.10+** (probado en Python 3.12)
- Dependencias Python (`requirements.txt`): `pymongo`, `psycopg2-binary`, `numpy`, `pandas`, `requests`, `matplotlib`, `seaborn`, `tabulate`, `faker`, `tqdm`.

```powershell
pip install -r requirements.txt
```

---

## 2. Estructura del repositorio

```text
benchmark/
├── docker-compose.yml              # Perfiles cgroups v2 (baseline/medium/severe) + Prometheus/cAdvisor/Node Exporter
├── init_postgres.sql               # DDL tabla orders (UUID + JSONB) e índices en PostgreSQL
├── prometheus.yml                  # Scrape cada 1 s para cAdvisor y Node Exporter
├── requirements.txt                # Dependencias Python
├── synthetic_data_generator.py     # Generador de 500,000 documentos JSON (3 niveles, --seed 42)
├── db_loader.py                    # Carga inicial a MongoDB y PostgreSQL e índices
├── benchmark_runner.py             # Runner v2: mediciones reales, timeout por consulta, detección OOM/spill
├── run_pass.ps1                    # Ejecuta 1 pasada completa (54 celdas) y valida el CSV
├── run_benchmarks.sh               # Automatización equivalente para bash/Linux/WSL2
├── noche.ps1                       # Orquestador nocturno con hora de corte y consolidación
├── consolidate.py                  # Consolida solo pasadas completas (18 celdas × 3 perfiles)
├── validate_csv.py                 # Validador de esquema (§8.2), centinelas, ceros y Ley de Little
├── compute_m3.py                   # Cálculo de huella M3 (CPU y memoria por documentos procesados)
├── queries/
│   ├── mongo_q1_unwind.js          # Q1 MongoDB ($unwind + $match + $group)
│   ├── mongo_q2_sort.js            # Q2 MongoDB (Top-1000, allowDiskUse false/true)
│   ├── pg_q1_jsonb.sql             # Q1 PostgreSQL (jsonb_array_elements + GROUP BY)
│   └── pg_q2_sort.sql              # Q2 PostgreSQL (Top-1000, work_mem 4MB / 64MB)
├── results/
│   ├── results_<perfil>_r<N>.csv   # Resultados por perfil y pasada (14 columnas exactas)
│   ├── results_<perfil>_r<N>_details.jsonl # Metadatos reales (settings, cpu_usage_seconds, spill_delta, oom)
│   ├── measurements_consolidated.csv       # Consolidado de pasadas completas (162 filas, 90 s)
│   ├── suplementaria_sin_swap.csv          # Corrida suplementaria 1 severe sin swap (Q1 c=1,10, 60/300/60 s)
│   ├── suplementaria_sin_swap_details.jsonl # Metadatos reales de la corrida suplementaria 1
│   ├── suplementaria_sin_swap_c50.csv      # Corrida suplementaria 2 severe sin swap (Q1 c=50, 60/300/60 s)
│   ├── suplementaria_sin_swap_c50_details.jsonl # Metadatos reales de la corrida suplementaria 2 (OOM en PG)
│   └── logs/                       # Planes de ejecución reales y evidencias docker inspect / spill / OOM
├── analysis/
│   ├── make_spill_oom_log.py       # Extrae evidencia real de spill/OOM desde *_details.jsonl
│   ├── report_generator.py         # Tablas por celda (mediana y min-max) y 5 figuras PNG
│   └── output/                     # Gráficas PNG, tablas Markdown y auditoría numérica
├── docs_internas/                  # Notas internas, checklist de entrega y resumen final
└── reporte/
    ├── 243687_AliciaJacqueline_ReportePractica.md
    └── 243687_AliciaJacqueline_ReportePractica.pdf
```

---

## 3. Procedimiento de ejecución

### Paso 1: Generar y cargar el dataset (500,000 documentos, `seed=42`)
```powershell
python synthetic_data_generator.py --records 500000 --seed 42 --output orders.json
docker compose --profile baseline up -d
python db_loader.py --file orders.json
docker compose --profile baseline down
```

### Paso 2: Celda piloto (Diapositiva 13)
Antes de lanzar la matriz completa, verifica telemetría, límites de contenedor y formato de salida con una celda piloto:
```powershell
docker compose up -d cadvisor prometheus node_exporter
docker compose --profile baseline up -d
python benchmark_runner.py --profile baseline --engine postgresql --query Q1 --concurrency 1 --run-numbers 1 `
  --warmup 10 --measure 30 --cooldown 10 --output results/piloto.csv
python validate_csv.py results/piloto.csv --measure 30
docker compose --profile baseline down
```

### Paso 3: Ejecutar una pasada completa (54 celdas)
`run_pass.ps1` levanta telemetría, ejecuta los 3 perfiles (`baseline`, `medium`, `severe`) para una repetición `N`, consolida con `consolidate.py` y valida con `validate_csv.py`:
```powershell
.\run_pass.ps1 -Run 1 -Warmup 20 -Measure 90 -Cooldown 20 -Timeout 120
```
`run_benchmarks.sh` usa por defecto el protocolo del playbook (`60/300/60 s`). La matriz principal se corrió con `run_pass.ps1` (`20/90/20 s`). Para reproducirla en bash: `WARMUP_SECS=20 MEASURE_SECS=90 COOLDOWN_SECS=20 bash run_benchmarks.sh all 1`.

### Paso 4: Orquestador nocturno (`noche.ps1`)
Para completar pasadas adicionales con una hora límite de corte (`-Cutoff`):
```powershell
.\noche.ps1 -Cutoff "2026-12-06 06:00"
```
Al finalizar genera `results/ALL_DONE`, `results/ALCANCE.txt`, `results/validacion_final.txt` y los planes en `results/logs/`.

---

## 4. Parámetros de ventana, esquema CSV y significado de `status`

- **Parámetros de `benchmark_runner.py`:**
  - `--warmup`: segundos de calentamiento descartados (playbook: `60`, pasadas acotadas: `20`).
  - `--measure`: ventana real de medición en segundos (playbook: `300`, pasadas acotadas: `90`).
  - `--cooldown`: segundos de enfriamiento entre corridas (playbook: `60`, pasadas acotadas: `20`).
  - `--timeout`: timeout máximo por consulta individual en segundos (`120` por defecto).
  - `--explain-dir`: captura `explain("executionStats")` y `EXPLAIN (ANALYZE, BUFFERS)`.

- **Esquema CSV (§8.2, 14 columnas exactas):**
  `timestamp_epoch, engine, profile, query_id, concurrency, run_number, throughput_qps, latency_p50_ms, latency_p95_ms, latency_p99_ms, cpu_throttled_seconds, max_rss_mb, disk_spill, status`
  - `query_id` conserva la variante en Q2: `Q2_disk`, `Q2_nodisk` (MongoDB), `Q2_4MB`, `Q2_64MB` (PostgreSQL).
  - **Celdas vacías:** si una métrica no pudo medirse o todas las consultas fallaron/hicieron timeout, la celda queda **vacía** (nunca `0` ni centinela).
  - **Valores de `status`:**
    - `ok`: consultas completadas dentro de la ventana sin spill ni OOM.
    - `spill`: completó con volcado a disco detectado (`serverStatus` / `memlimit` en MongoDB; `pg_stat_database.temp_files` en PostgreSQL).
    - `oom`: se detectó terminación por falta de memoria (`docker inspect OOMKilled`, aumento en `RestartCount` o `/sys/fs/cgroup/memory.events oom_kill`).
    - `timeout`: 0 consultas completadas por expirar `--timeout` o límite de memoria.
    - `error`: fallo de conexión, límites Docker inválidos o error del motor.

---

## 5. Validación y regeneración de tablas, M3 y figuras

```powershell
# 1. Consolidar solo pasadas completas y validar
python consolidate.py
python validate_csv.py results/measurements_consolidated.csv --measure (Get-Content results/measure_s.txt)

# 2. Calcular huella M3 (CPU y memoria por documentos procesados)
python compute_m3.py --csv results/measurements_consolidated.csv --details-glob "results/*_details.jsonl"

# 3. Regenerar tablas por celda (mediana y min-max) y 5 gráficas PNG
python analysis/report_generator.py --input results/measurements_consolidated.csv --output-dir analysis/output
```
