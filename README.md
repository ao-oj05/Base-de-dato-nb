# 🚀 Benchmark: MongoDB vs PostgreSQL JSONB bajo contención de CPU y Memoria (cgroups v2)

Este proyecto implementa la suite completa de experimentación y medición de métricas para la materia **IT2iD Bases de Datos en la Nube**.

---

## 📁 Estructura del Proyecto

```
benchmark/
├── docker-compose.yml              # Orquestación con perfiles de recursos (cgroups v2)
├── prometheus.yml                  # Configuración de métricas de Prometheus
├── init_postgres.sql               # Inicialización de tablas e índices para PostgreSQL JSONB
├── requirements.txt                # Dependencias Python
├── synthetic_data_generator.py     # Generador de 500k documentos anidados
├── db_loader.py                    # Carga masiva en MongoDB y PostgreSQL con reintentos
├── benchmark_runner.py             # Ejecutor concurrente, cálculo P50/P95/P99 y telemetría
├── run_benchmarks.sh               # Automatización para Linux/WSL2
├── run_benchmarks.ps1              # Automatización para Windows PowerShell
├── queries/
│   ├── mongo_q1_unwind.js          # Q1 MongoDB (Unwind, Filter & Grouping)
│   ├── mongo_q2_sort.js            # Q2 MongoDB (Massive Sort & Top-K)
│   ├── pg_q1_jsonb.sql             # Q1 PostgreSQL JSONB
│   └── pg_q2_sort.sql              # Q2 PostgreSQL JSONB
├── results/
│   └── measurements_consolidated.csv # Mediciones en formato CSV
└── analysis/
    ├── report_generator.py         # Generador de gráficas y reporte de métricas
    └── output/                     # Gráficas PNG + reporte_benchmark.md
```

---

## ⚡ Guía Rápida de Ejecución

### Paso 1: Instalar Dependencias de Python
Abre una terminal en la carpeta `benchmark/` y ejecuta:
```powershell
pip install -r requirements.txt
```

### Paso 2: Generar Dataset Sintético (500,000 registros)
```powershell
python synthetic_data_generator.py --records 500000 --output orders.json
```

### Paso 3: Cargar Datos a las Bases de Datos
Asegúrate de que Docker Desktop esté encendido y corre:
```powershell
# Levantar contenedores baseline para la carga
docker-compose --profile baseline up -d

# Cargar los datos a MongoDB y PostgreSQL
python db_loader.py --file orders.json

# Bajar contenedores
docker-compose --profile baseline down
```

### Paso 4: Ejecutar la Matriz de Pruebas
Puedes ejecutarlo de dos maneras:

**Opción A — Automatizado Completo (PowerShell):**
```powershell
.\run_benchmarks.ps1 -Profile all -Runs 3
```

**Opción B — Por perfil individual (ej. Baseline):**
```powershell
docker-compose --profile baseline up -d
python benchmark_runner.py --profile baseline --runs 3 --output results/results_baseline.csv
docker-compose --profile baseline down
```

### Paso 5: Generar Gráficas y Reporte Final
```powershell
python analysis/report_generator.py --input results/measurements_consolidated.csv --output-dir analysis/output
```
Esto generará:
1. `01_p99_vs_concurrency.png`
2. `02_throttling_vs_qps.png`
3. `03_rss_memory_curve.png`
4. `04_heatmap_p95_latency.png`
5. `05_disk_spill_detection.png`
6. `reporte_benchmark.md`

