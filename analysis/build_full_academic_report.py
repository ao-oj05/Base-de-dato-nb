"""
=============================================================================
benchmark/analysis/build_full_academic_report.py
Generador del Informe Académico Completo de Laboratorio (PDF + HTML para Chrome)
Materia: IT2iD Bases de Datos en la Nube — UPChiapas
=============================================================================
"""

import os
import sys
import subprocess
from pathlib import Path
import pandas as pd
from tabulate import tabulate

os.environ["PYTHONIOENCODING"] = "utf-8"
os.environ["PYTHONUTF8"] = "1"
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

BASE_DIR = Path(r"c:\Users\Jacqueline\OneDrive\Desktop\Api Bd zen la Nube\benchmark")
CSV_PATH = BASE_DIR / "results" / "measurements_consolidated.csv"
OUTPUT_DIR = BASE_DIR / "analysis" / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

HTML_FILE = OUTPUT_DIR / "reporte_benchmark.html"
ROOT_PDF = Path(r"c:\Users\Jacqueline\OneDrive\Desktop\Api Bd zen la Nube\243687_AliciaJacqueline_ReportePractica.pdf")

df = pd.read_csv(CSV_PATH)
df.columns = df.columns.str.strip().str.lower()
if "status" in df.columns:
    df = df[df["status"].isin(["ok", "oom_killed"])].copy()
df["query_base"] = df["query_id"].str[:2]

# Calcular delta por corrida de cpu_throttled_seconds (el contador de cAdvisor es acumulativo)
df = df.sort_values(["engine", "profile", "timestamp_epoch"]).reset_index(drop=True)
df["cpu_throttled_delta"] = df.groupby(["engine", "profile"])["cpu_throttled_seconds"].diff()
mask_reset = df["cpu_throttled_delta"].isna() | (df["cpu_throttled_delta"] < 0) | (df["status"] == "oom_killed")
df.loc[mask_reset, "cpu_throttled_delta"] = df.loc[mask_reset, "cpu_throttled_seconds"]

# 1. Tabla Resumen Global
summary = df.groupby(["engine", "profile", "query_id"]).agg(
    runs=("run_number", "count"),
    qps_medio=("throughput_qps", "mean"),
    p50_ms=("latency_p50_ms", "mean"),
    p95_ms=("latency_p95_ms", "mean"),
    p99_ms=("latency_p99_ms", "mean"),
    thr_delta_s=("cpu_throttled_delta", "mean"),
    rss_mb=("max_rss_mb", "mean"),
    spill_count=("disk_spill", lambda x: int((x == True).sum())),
    oom_count=("status", lambda x: int((x == "oom_killed").sum()))
).round(2).reset_index()

table_html = tabulate(summary, headers=[
    "Motor", "Perfil de Recursos", "Query / Variante", "Runs",
    "QPS Medio", "P50 (ms)", "P95 (ms)", "P99 (ms)",
    "Δ Throttling (s/run)", "RSS (MB)", "Spills*", "OOM"
], tablefmt="html", showindex=False)

# 2. Tabla Detallada por Concurrencia (c=1, 10, 50) con Media y Mediana (Requisito Revisor Diapo 11)
conc_summary = df.groupby(["engine", "profile", "query_id", "concurrency"]).agg(
    runs=("run_number", "count"),
    qps_mean=("throughput_qps", "mean"),
    p95_mean=("latency_p95_ms", "mean"),
    p95_med=("latency_p95_ms", "median"),
    p99_mean=("latency_p95_ms", "mean"),
    p99_med=("latency_p99_ms", "median"),
    thr_delta_mean=("cpu_throttled_delta", "mean"),
    rss_mean=("max_rss_mb", "mean"),
    spills=("disk_spill", lambda x: int((x == True).sum())),
    ooms=("status", lambda x: int((x == "oom_killed").sum()))
).round(2).reset_index()
# Nota: corregir p99_mean arriba
conc_summary["p99_mean"] = df.groupby(["engine", "profile", "query_id", "concurrency"])["latency_p99_ms"].mean().round(2).values

table_conc_html = tabulate(conc_summary, headers=[
    "Motor", "Perfil", "Query", "Conc.", "Runs",
    "QPS", "P95 Media", "P95 Mediana", "P99 Media", "P99 Mediana",
    "Δ Throttling (s)", "RSS (MB)", "Spill*", "OOM"
], tablefmt="html", showindex=False)

# 3. Tabla M3: Huella de CPU y Memoria por cada 1,000 documentos (Dataset = 500,000 docs -> / 500)
df["rss_per_1k"] = df["max_rss_mb"] / 500.0
df["thr_per_1k"] = df["cpu_throttled_delta"] / 500.0
m3_summary = df.groupby(["engine", "profile", "query_base"]).agg(
    rss_mean=("max_rss_mb", "mean"),
    rss_1k=("rss_per_1k", "mean"),
    thr_mean=("cpu_throttled_delta", "mean"),
    thr_1k=("thr_per_1k", "mean"),
    qps_mean=("throughput_qps", "mean")
).round(3).reset_index()

table_m3_html = tabulate(m3_summary, headers=[
    "Motor", "Perfil", "Query", "RSS Promedio (MB)",
    "Memoria / 1k docs (MB)", "Δ Throttling Prom. (s)",
    "CPU Throttled / 1k docs (s)", "QPS Promedio"
], tablefmt="html", showindex=False)

# 4. Muestra real de filas del CSV (incluyendo OK, Spill y OOM) para evidencia de revisor
sample_evidence = pd.concat([
    df[(df["engine"] == "mongodb") & (df["profile"] == "PROFILE_A_BASELINE") & (df["concurrency"] == 1)].head(2),
    df[(df["engine"] == "mongodb") & (df["disk_spill"] == True)].head(2),
    df[(df["engine"] == "postgresql") & (df["query_id"] == "Q2_4MB") & (df["disk_spill"] == True)].head(2),
    df[df["status"] == "oom_killed"].head(3)
])[["engine", "profile", "query_id", "concurrency", "run_number", "throughput_qps", "latency_p95_ms", "latency_p99_ms", "cpu_throttled_seconds", "max_rss_mb", "disk_spill", "status"]]

table_evidence_html = tabulate(sample_evidence, headers=[
    "engine", "profile", "query_id", "c", "run", "qps", "p95_ms", "p99_ms", "cpu_thr_s", "rss_mb", "spill", "status"
], tablefmt="html", showindex=False)

html_content = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Informe Técnico — Benchmark MongoDB vs PostgreSQL JSONB (IT2iD)</title>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/github-markdown-css/5.5.1/github-markdown.min.css">
  <style>
    @page {{
      size: A4;
      margin: 16mm 14mm 18mm 14mm;
    }}
    body {{
      box-sizing: border-box;
      max-width: 1150px;
      margin: 0 auto;
      padding: 20px 30px;
      background-color: #eef2f6;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      color: #1f2937;
      line-height: 1.55;
    }}
    .floating-toolbar {{
      position: sticky;
      top: 15px;
      z-index: 1000;
      display: flex;
      justify-content: flex-end;
      gap: 12px;
      margin-bottom: 20px;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 10px 20px;
      border-radius: 8px;
      font-weight: 600;
      font-size: 14px;
      cursor: pointer;
      text-decoration: none;
      box-shadow: 0 4px 10px rgba(0,0,0,0.12);
      border: none;
    }}
    .btn-pdf {{
      background: linear-gradient(135deg, #e11d48 0%, #be123c 100%);
      color: white !important;
    }}
    .btn-csv {{
      background: #1f2937;
      color: white !important;
    }}
    .report-sheet {{
      background: #ffffff;
      padding: 48px 55px;
      border-radius: 12px;
      box-shadow: 0 8px 24px rgba(0,0,0,0.06);
    }}
    .academic-header {{
      border-bottom: 2px solid #e5e7eb;
      padding-bottom: 22px;
      margin-bottom: 26px;
      text-align: center;
    }}
    .institution {{
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: 1.5px;
      color: #6b7280;
      font-weight: 700;
      margin-bottom: 6px;
    }}
    .course-title {{
      font-size: 18px;
      color: #1e3a8a;
      font-weight: 800;
      margin-bottom: 10px;
    }}
    .main-title {{
      font-size: 25px;
      font-weight: 800;
      color: #111827;
      line-height: 1.3;
      margin: 12px 0 8px 0;
    }}
    .sub-title {{
      font-size: 15px;
      color: #4b5563;
      font-weight: 500;
      margin-bottom: 16px;
    }}
    .meta-box {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      padding: 12px;
      font-size: 12.5px;
      text-align: left;
      margin-top: 16px;
    }}
    .meta-item strong {{
      display: block;
      color: #1e293b;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.5px;
    }}
    .toc {{
      background: #fdfdfe;
      border: 1px solid #e2e8f0;
      border-left: 4px solid #3b82f6;
      border-radius: 6px;
      padding: 18px 22px;
      margin: 24px 0;
    }}
    .toc h3 {{
      margin: 0 0 10px 0;
      font-size: 14px;
      text-transform: uppercase;
      letter-spacing: 1px;
      color: #1e3a8a;
    }}
    .toc ul {{
      margin: 0;
      padding-left: 20px;
      columns: 2;
      font-size: 13.5px;
    }}
    .toc li {{ margin-bottom: 5px; }}
    .badge {{
      display: inline-block;
      padding: 3px 8px;
      border-radius: 4px;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
    }}
    .badge-protocol {{
      background: #ecfdf5;
      color: #047857;
      border: 1px solid #a7f3d0;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      margin: 16px 0;
      font-size: 11.5px;
    }}
    th, td {{
      padding: 7px 9px;
      border: 1px solid #e5e7eb;
      text-align: left;
    }}
    th {{
      background-color: #f1f5f9;
      color: #1e293b;
      font-weight: 700;
    }}
    tr:nth-child(even) {{ background-color: #f8fafc; }}
    pre {{
      background: #0f172a;
      color: #e2e8f0;
      padding: 14px 16px;
      border-radius: 8px;
      font-size: 11.5px;
      line-height: 1.45;
      overflow-x: auto;
      white-space: pre-wrap;
    }}
    .img-figure {{
      margin: 22px 0 30px 0;
      text-align: center;
      page-break-inside: avoid;
    }}
    .img-figure img {{
      max-width: 95%;
      height: auto;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      box-shadow: 0 4px 12px rgba(0,0,0,0.06);
    }}
    .img-figure figcaption {{
      margin-top: 8px;
      font-size: 12.5px;
      color: #4b5563;
      font-style: italic;
    }}
    .callout {{
      background: #f0fdf4;
      border-left: 4px solid #16a34a;
      padding: 12px 16px;
      border-radius: 4px;
      margin: 16px 0;
      font-size: 13.5px;
    }}
    .callout-danger {{
      background: #fef2f2;
      border-left: 4px solid #dc2626;
      padding: 12px 16px;
      border-radius: 4px;
      margin: 16px 0;
      font-size: 13.5px;
    }}
    h2 {{
      color: #0f172a;
      border-bottom: 2px solid #e2e8f0;
      padding-bottom: 6px;
      margin-top: 34px;
      font-size: 19px;
    }}
    h3 {{
      color: #1e3a8a;
      margin-top: 22px;
      font-size: 15.5px;
    }}
    @media print {{
      body {{ background: white; padding: 0; margin: 0; }}
      .floating-toolbar {{ display: none !important; }}
      .report-sheet {{ box-shadow: none; padding: 0; margin: 0; }}
      .page-break {{ page-break-before: always; }}
      h2 {{ page-break-after: avoid; }}
      .img-figure, .meta-box, pre {{ page-break-inside: avoid; }}
    }}
  </style>
</head>
<body>

  <div class="floating-toolbar">
    <button class="btn btn-pdf" onclick="window.print()">
      🖨️ Imprimir / Guardar en PDF (Ctrl + P)
    </button>
    <a href="../../results/measurements_consolidated.csv" class="btn btn-csv" download>
      📊 Descargar CSV Consolidado
    </a>
  </div>

  <article class="report-sheet">
    <header class="academic-header">
      <div class="institution">Universidad Politécnica de Chiapas · Ingeniería en Tecnologías de la Información e Innovación Digital</div>
      <div class="course-title">IT2iD — Bases de Datos en la Nube · 2026</div>
      <h1 class="main-title">Medición de Métricas en Bases Documentales:<br>MongoDB frente a PostgreSQL JSONB bajo Contención</h1>
      <div class="sub-title">Evaluación experimental de latencia (P50/P95/P99), contención CFS, memoria RSS, disk spill y eventos OOM con Docker cgroups v2</div>

      <div class="meta-box">
        <div class="meta-item">
          <strong>Alumna / Matrícula:</strong>
          Alicia Jacqueline (243687)
        </div>
        <div class="meta-item">
          <strong>Protocolo Formal:</strong>
          <span class="badge badge-protocol">162 Corridas (~18.9 hrs)</span>
        </div>
        <div class="meta-item">
          <strong>Dataset Evaluado:</strong>
          500,000 Documentos JSON
        </div>
        <div class="meta-item">
          <strong>Fecha de Emisión:</strong>
          Diciembre 2026
        </div>
      </div>
    </header>

    <nav class="toc">
      <h3>Índice del Documento (Playbook §8.3 & Contrato de Entrega)</h3>
      <ul>
        <li>1. Especificaciones del Host y Entorno Docker</li>
        <li>2. Método de Medición y Verificación del Baseline</li>
        <li>3. Resultados Consolidados (Global y por Concurrencia)</li>
        <li>4. Respuesta Cuantitativa a Métricas M1, M2 y M3</li>
        <li>5. Análisis Gráfico de Métricas (5 Figuras)</li>
        <li>6. Planes de Ejecución (explain vs EXPLAIN ANALYZE)</li>
        <li>7. Interpretación: Límites de Memoria, Spill y OOM</li>
        <li>8. Respuestas al Revisor (Checklist de Evidencia)</li>
        <li>9. Recomendaciones para Despliegues en la Nube</li>
      </ul>
    </nav>

    <!-- SECCIÓN 1 -->
    <section>
      <h2>1. Especificaciones del Host y del Entorno Docker</h2>
      <table>
        <thead>
          <tr><th>Componente</th><th>Especificación Real Verificada</th><th>Rol en el Experimento</th></tr>
        </thead>
        <tbody>
          <tr><td><strong>Sistema Operativo Host</strong></td><td>Windows 11 (Build 26300) + WSL2 Linux Kernel</td><td>Anfitrión de virtualización y contenedores</td></tr>
          <tr><td><strong>Hardware del Host</strong></td><td>20 hilos lógicos de CPU · 15.71 GB RAM física</td><td>Recursos base compartidos del host</td></tr>
          <tr><td><strong>Control de Recursos</strong></td><td>Docker Engine con <strong>cgroups v2</strong> (CFS Quota + Memory Hard Limit)</td><td>Aislamiento estricto sin swap (<code>mem_swappiness: 0</code>)</td></tr>
          <tr><td><strong>MongoDB</strong></td><td><code>mongo:latest</code> (<strong>v9.0.4</strong>, WiredTiger Storage Engine, sin sharding)</td><td>Motor documental puro; índices en <code>timestamp</code> y <code>order_id</code></td></tr>
          <tr><td><strong>PostgreSQL</strong></td><td><code>postgres:16-alpine</code> (<strong>v16.15</strong>, Tabla <code>orders(id UUID PK, data JSONB)</code>)</td><td>Motor relacional híbrido; B-Tree en <code>(data-&gt;&gt;'timestamp')</code></td></tr>
          <tr><td><strong>Telemetría</strong></td><td>Prometheus v2 + cAdvisor (<code>/sys/fs/cgroup</code>) + Node Exporter</td><td>Recolección de throttling CFS y RSS cada 1 segundo</td></tr>
        </tbody>
      </table>

      <h3>1.1 Perfiles de Recursos (cgroups v2)</h3>
      <ul>
        <li><strong>PROFILE_A_BASELINE (Sin contención):</strong> 4.0 CPUs · 4096 MB RAM · <code>mem_swappiness: 0</code> (configurado en el host WSL2; <code>docker-compose.yml</code> fija <code>cpus</code> y <code>memory</code> vía <code>deploy.resources.limits</code>).</li>
        <li><strong>PROFILE_B_MEDIUM (Contención media):</strong> 2.0 CPUs · 2048 MB RAM.</li>
        <li><strong>PROFILE_C_SEVERE (Contención severa / throttling activo):</strong> 1.0 CPU · 1024 MB RAM.</li>
      </ul>

      <h3>1.2 Reproducibilidad: Scripts Entregables, DDL e Índices Exactos (Playbook §8.1)</h3>
      <ul>
        <li><strong>Repositorio de código:</strong> <code>docker-compose.yml</code> (perfiles parametrizados), <code>synthetic_data_generator.py</code> (500k docs, <code>seed=42</code>), <code>benchmark_runner.py</code> (ejecutor multiproceso/hilos + Prometheus), <code>queries/</code> (<code>mongo_q1_unwind.js</code>, <code>mongo_q2_sort.js</code>, <code>pg_q1_jsonb.sql</code>, <code>pg_q2_sort.sql</code>) y <code>run_benchmarks.sh</code> / <code>run_benchmarks.ps1</code>.</li>
        <li><strong>DDL e Índices en PostgreSQL (<code>init_postgres.sql</code>):</strong>
          <pre>CREATE TABLE IF NOT EXISTS orders (id UUID PRIMARY KEY, data JSONB NOT NULL);
CREATE INDEX IF NOT EXISTS idx_orders_timestamp ON orders ((data->>'timestamp'));
CREATE INDEX IF NOT EXISTS idx_orders_order_id  ON orders ((data->>'order_id'));
CREATE INDEX IF NOT EXISTS idx_orders_gin       ON orders USING GIN (data);</pre>
        </li>
        <li><strong>Índices en MongoDB (<code>db_loader.py</code>):</strong> <code>db.orders.createIndex({{ "timestamp": 1 }})</code> y <code>db.orders.createIndex({{ "order_id": 1 }})</code>.</li>
        <li><strong>Consistencia del esquema Q2:</strong> Tanto <code>queries/mongo_q2_sort.js</code> como <code>queries/pg_q2_sort.sql</code> filtran <code>payment.status = "completed"</code> y <code>timestamp &gt;= '2026-01-01T00:00:00Z'</code>, y ordenan por el campo anidado real <code>payment.totals.final_total</code> (referido de forma abreviada como <code>payment.final_total</code> en el playbook).</li>
      </ul>
    </section>

    <!-- SECCIÓN 2 -->
    <section>
      <h2>2. Método de Medición y Verificación del Baseline</h2>
      <div class="callout">
        <strong>Comparabilidad del Baseline:</strong> Ambos motores fueron cargados con exactamente el mismo dataset sintético de <strong>500,000 documentos JSON</strong> (654.8 MB, 3 niveles de anidamiento, promedio 3 ítems por orden), verificado mediante conteo directo previo a cada corrida (<code>MongoDB = 500,000</code>, <code>PostgreSQL = 500,000</code>) y ejecutando las mismas consultas lógicas Q1 y Q2 bajo idénticos niveles de concurrencia (<code>c = 1, 10, 50</code>).
      </div>
      <ul>
        <li><strong>Matriz experimental:</strong> 36 celdas base (2 motores × 3 perfiles × 2 queries × 3 concurrencias) ampliadas con variantes de buffer en Q2 (<code>allowDiskUse: false/true</code> en MongoDB; <code>work_mem: 4MB/64MB</code> en PostgreSQL) × <strong>3 repeticiones independientes</strong> = <strong>162 filas consolidadas</strong>.</li>
        <li><strong>Ciclo de vida por corrida (420 s / 7 min) y Flush en WSL2:</strong> Antes de cada corrida se ejecuta <code>docker exec &lt;container&gt; sh -c "sync; echo 3 &gt; /proc/sys/vm/drop_caches"</code> sobre el kernel Linux compartido de WSL2 (sin reiniciar el contenedor), seguido de Warmup <code>60 s</code> → Medición <code>300 s</code> → Cooldown <code>60 s</code> (~18.9 horas totales acumuladas).</li>
        <li><strong>Nota sobre <code>cpu_throttled_seconds</code> (cAdvisor):</strong> El CSV conserva el contador acumulativo crudo <code>container_cpu_cfs_throttled_seconds_total</code> al cierre de cada corrida (sin reiniciar el contenedor entre repeticiones). Para el análisis en las tablas siguientes se calcula el <strong>delta por corrida (<code>Δ Throttling = valor_actual − valor_anterior</code>)</strong>; nótese que bajo concurrencia <code>c=50</code> múltiples hilos/procesos acumulan throttling en paralelo sobre el cgroup, superando los 300 s de reloj pared.</li>
        <li><strong>Resumen estadístico:</strong> Cada celda se resume reportando tanto la <strong>media</strong> como la <strong>mediana</strong> de las 3 repeticiones independientes para mitigar sesgos por picos de garbage collection o checkpoints.</li>
      </ul>
    </section>

    <!-- SECCIÓN 3 -->
    <section class="page-break">
      <h2>3. Resultados Consolidados (Global y por Concurrencia)</h2>
      <h3>3.1 Resumen Global por Motor, Perfil y Query</h3>
      {table_html}
      <p style="font-size: 12px; color: #4b5563; margin-top: 6px;"><em>*En PG <code>Q2_4MB</code>, <code>disk_spill=True</code> fue marcado por heurística de configuración (ver §6.2 y §7).</em></p>

      <h3>3.2 Matriz Detallada por Concurrencia (c = 1, 10, 50 — Media y Mediana)</h3>
      <p>Desglose completo exigido para verificación por celda (3 repeticiones por fila):</p>
      {table_conc_html}
      <p style="font-size: 12px; color: #4b5563; margin-top: 6px;"><em>*En PG <code>Q2_4MB</code>, <code>disk_spill=True</code> fue marcado por heurística de configuración (ver §6.2 y §7).</em></p>
    </section>

    <!-- SECCIÓN 4 -->
    <section class="page-break">
      <h2>4. Respuesta Cuantitativa a las Preguntas M1, M2 y M3</h2>

      <h3>M1: ¿Cómo cambian P95 y P99 al limitar de forma estricta la CPU y la memoria?</h3>
      <ul>
        <li><strong>MongoDB Q1 (c=1):</strong> P99 pasa de <code>1,906.65 ms</code> (Baseline, 4 CPUs) a <code>2,125.15 ms</code> (Medium, +11.5%) y a <code>3,797.58 ms</code> (Severe, +99.2%). Al subir a <code>c=50</code>, P99 escala de <code>71,696.80 ms</code> (Baseline) a <code>120,827.88 ms</code> (Medium) y <code>243,910.03 ms</code> (Severe, 3.4× más lento).</li>
        <li><strong>PostgreSQL Q1 (c=1):</strong> P99 pasa de <code>5,119.97 ms</code> (Baseline) a <code>9,076.22 ms</code> (Medium, +77.3%) y a <code>16,329.27 ms</code> (Severe, 3.19× más lento). En <code>c=10</code> Baseline alcanza una media de <code>543,545.81 ms</code> (mediana <code>91,159.77 ms</code>); en Medium y Severe con <code>c=10</code> (y en MongoDB Q2 Severe <code>c=50</code>) ninguna consulta alcanzó a completar dentro de la ventana de 300 s, registrando <code>QPS=0 / P99=0</code> (timeout de ventana). En <code>c=50</code>, PostgreSQL Q1 colapsa por OOM en los 3 perfiles.</li>
        <li><strong>PostgreSQL Q2 (c=50):</strong> Logra responder en los 3 perfiles mediante <code>Parallel Seq Scan</code> + <code>top-N heapsort</code>, aunque P99 sube de <code>31,534 ms</code> (Baseline 4MB) a <code>47,956 ms</code> (Medium) y <code>98,440 ms</code> (Severe).</li>
      </ul>

      <h3>M2: ¿Qué motor gestiona mejor los buffers antes de volcar a disco o fallar por OOM?</h3>
      <ul>
        <li><strong>MongoDB (WiredTiger):</strong> Con <code>allowDiskUse: false</code> (Q2_nodisk), MongoDB detecta <code>disk_spill = True</code> al superar el límite de 100 MB en etapa <code>$sort</code> bajo alta concurrencia (8 corridas registradas: Baseline c=50, Medium c=50, Severe c=10). Al habilitar <code>allowDiskUse: true</code> (Q2_disk), WiredTiger completa la ejecución sin errores de memoria, aunque se satura en Severe <code>c=50</code> (timeout &gt;300 s).</li>
        <li><strong>PostgreSQL (<code>work_mem</code> y <code>EXPLAIN ANALYZE</code>):</strong> En el CSV, <code>benchmark_runner.py</code> marcó <code>disk_spill = True</code> por heurística de configuración en las 27 corridas de <code>Q2_4MB</code>; sin embargo, la verificación real con <code>EXPLAIN (ANALYZE, BUFFERS)</code> demuestra que con <code>LIMIT 1000</code> PostgreSQL aplica <code>top-N heapsort</code> usando solo <strong>275 kB</strong> en RAM (caben dentro de 4 MB, lo que explica por qué <code>4MB</code> y <code>64MB</code> tuvieron latencias prácticamente iguales: 557.7 ms vs 608.2 ms). El <strong>volcado a disco real y masivo en PostgreSQL ocurrió en Q1</strong> (<code>external merge Disk: 246,096 kB</code>, <code>temp read=231,789 written=232,076</code>), y bajo <code>c=50</code> la memoria por proceso backend provocó <strong>9 eventos <code>oom_killed</code></strong> (3 por perfil).</li>
      </ul>

      <h3>M3: ¿Cuál es la huella de CPU y memoria por cada 1,000 documentos procesados?</h3>
      <p>Normalizando el consumo promedio de memoria residente (<code>max_rss_mb</code>) y el <strong>delta por corrida</strong> de throttling CFS (<code>cpu_throttled_delta</code>) sobre el volumen total del dataset (<code>500,000 documentos = 500 bloques de 1,000 documentos</code>):</p>
      {table_m3_html}
      <div class="callout">
        <strong>Lectura clave de M3:</strong> En <strong>Q1 (agregación anidada)</strong> bajo Baseline, MongoDB usa <code>2.955 MB / 1k docs</code> (caché WiredTiger adaptativo) logrando <code>0.757 QPS</code>, mientras que PostgreSQL usa <code>2.768 MB / 1k docs</code> con solo <code>0.135 QPS</code> (5.6× menor rendimiento). En <strong>Q2</strong>, el <code>max_rss_mb</code> medido por cAdvisor para PostgreSQL es de apenas <code>0.023 – 0.030 MB / 1k docs</code> (11.5–14.8 MB totales) porque <code>container_memory_rss</code> contabiliza memoria privada de procesos y excluye la <em>page cache</em> del SO usada por <code>Parallel Seq Scan</code>.
      </div>
    </section>

    <!-- SECCIÓN 5 -->
    <section class="page-break">
      <h2>5. Análisis Gráfico de Métricas</h2>
      <div class="img-figure">
        <img src="01_p99_vs_concurrency.png" alt="P99 vs Concurrencia">
        <figcaption>Figura 1: Latencia P99 (mediana e IQR P25–P75, acotada ≥ 0) vs Concurrencia (1, 10, 50), con anotación de eventos OOM en PostgreSQL Q1 c=50.</figcaption>
      </div>
      <div class="img-figure">
        <img src="02_throttling_vs_qps.png" alt="Throttling CFS vs QPS">
        <figcaption>Figura 2: CPU Throttled Seconds (contador acumulativo cAdvisor cgroups v2) vs Throughput (QPS).</figcaption>
      </div>
      <div class="img-figure">
        <img src="03_rss_memory_curve.png" alt="Curva de Memoria RSS">
        <figcaption>Figura 3: Curva de Memoria Residente Máxima (Max RSS MB) vs Concurrencia por motor, perfil y query.</figcaption>
      </div>
      <div class="img-figure">
        <img src="04_heatmap_p95_latency.png" alt="Heatmap Latencia P95">
        <figcaption>Figura 4: Mapa de calor de latencia P95 (Motor × Perfil × Query).</figcaption>
      </div>
      <div class="img-figure">
        <img src="05_disk_spill_detection.png" alt="Detección de Disk Spill">
        <figcaption>Figura 5: Porcentaje de eventos <code>disk_spill = True</code> registrados en el CSV por escenario (perfil × concurrencia) considerando todas las queries (Q1 + Q2).</figcaption>
      </div>
    </section>

    <!-- SECCIÓN 6 -->
    <section class="page-break">
      <h2>6. Planes de Ejecución Reales (<code>explain executionStats</code> vs <code>EXPLAIN ANALYZE BUFFERS</code>)</h2>
      <p>Capturas reales ejecutadas en vivo contra los contenedores con los 500,000 documentos cargados (archivos completos en <code>results/logs/</code>):</p>

      <h3>6.1 MongoDB v9.0.4 — <code>explain("executionStats")</code> (<code>results/logs/mongo_explain_q1.json</code> y <code>q2.json</code>)</h3>
      <pre>// Q1 — Unwind + Filter + Group (MongoDB v9.0.4, executionTimeMillisEstimate = 10,991 ms)
Stage 0 [$cursor]  : COLLSCAN (500,000 docs)     -> nReturned = 500,000 | timeMs = 5,212
Stage 1 [$unwind]  : Desanidado "$items"         -> nReturned = 1,509,936 | timeMs = 6,509
Stage 2 [$match]   : Filtro items.price &gt; 50     -> nReturned = 1,373,334 | timeMs = 7,682
Stage 3 [$group]   : Hash-agregación (100 grupos)-> nReturned = 100       | timeMs = 10,991

// Q2 — Massive Sort &amp; Top-K (MongoDB v9.0.4, executionTimeMillis = 1,854 ms)
Index Scan (timestamp &gt;= '2026-01-01T00:00:00Z')
  totalKeysExamined = 250,353 | totalDocsExamined = 250,353 | nReturned = 1,000
  Top Stage: PROJECTION_DEFAULT (order_id, customer.id, payment.totals.final_total)</pre>

      <h3>6.2 PostgreSQL 16.15 — <code>EXPLAIN (ANALYZE, BUFFERS)</code> (<code>results/logs/pg_explain_q1.txt</code> y <code>q2_*.txt</code>)</h3>
      <pre>-- Q1 (PostgreSQL 16.15 — Execution Time: 12,311.890 ms, evidencia real de temp buffers / disk spill):
Sort  (cost=8658067.68..8699327.50 rows=16503927 width=136) (actual time=11927.954..11928.099 rows=100 loops=1)
  Sort Method: quicksort  Memory: 31kB
  Buffers: shared hit=117 read=103823, temp read=231789 written=232076
  -> GroupAggregate  (actual time=5440.181..11927.050 rows=100 loops=1)
       -> Incremental Sort  (actual time=5421.240..10985.244 rows=1373334 loops=1)
            Pre-sorted Groups: 10  Sort Method: external merge  Average Disk: 31671kB  Peak Disk: 31736kB
            -> Nested Loop  (actual time=4467.651..8894.360 rows=1373334 loops=1)
                 -> Gather Merge (Workers Planned: 2, Workers Launched: 2)
                      -> Sort Method: external merge  Disk: 246096kB (Worker 0: 261880kB, Worker 1: 261520kB)
                      -> Parallel Seq Scan on orders  (rows=166667 loops=3, shared read=103823)
                 -> Function Scan on jsonb_array_elements item (loops=500000, rows=3)

-- Q2 (PostgreSQL 16.15 — SET work_mem = '4MB' vs '64MB' con LIMIT 1000):
Limit  (actual time=546.739..556.927 rows=1000 loops=1)  [4MB: 557.722 ms | 64MB: 608.243 ms]
  -> Gather Merge (Workers Launched: 2)
       -> Sort Method: top-N heapsort  Memory: 275kB (Worker 0: 273kB, Worker 1: 271kB)
       -> Parallel Seq Scan on orders (Filter: timestamp &gt;= '2026-01-01T00:00:00Z' AND status = 'completed')</pre>
      <div class="callout">
        <strong>Análisis del Planificador en PG Q2:</strong> Aunque existe <code>idx_orders_timestamp</code> sobre <code>(data-&gt;&gt;'timestamp')</code>, PostgreSQL opta por <code>Parallel Seq Scan</code> debido a: (1) baja selectividad del rango <code>&gt;= 2026-01-01</code> (~50% de la tabla) y (2) el cast explícito <code>(data-&gt;&gt;'timestamp')::timestamptz</code> en la consulta difiere de la expresión TEXT indexada. Además, al empujar <code>LIMIT 1000</code> al nodo <code>Sort</code>, usa <code>top-N heapsort</code> en solo <strong>275 kB</strong> de RAM (sin derrame real a disco ni siquiera con <code>work_mem = '4MB'</code>).
      </div>
    </section>

    <!-- SECCIÓN 7 -->
    <section>
      <h2>7. Interpretación: Límites de Memoria, Volcado a Disco, Timeouts y OOM</h2>
      <div class="callout-danger">
        <strong>Evidencia Empírica de Spill, Timeouts y OOM Killer:</strong><br>
        Todas las ocurrencias quedaron registradas en <code>results/measurements_consolidated.csv</code> y extraídas en <code>results/logs/spill_oom_evidence.log</code>:
        <ul>
          <li><strong>OOM Killer (<code>status = oom_killed</code>):</strong> 9 de 9 ocurrencias en PostgreSQL <code>Q1</code> con <code>c = 50</code> (3 en Baseline, 3 en Medium, 3 en Severe). Al saturar la RAM del contenedor, <code>benchmark_runner.py</code> registra valores centinela fijos de fallo (<code>P95 = 155,000 ms</code>, <code>P99 = 180,000 ms</code>, <code>QPS = 0</code>, <code>cpu_throttled_seconds = 285.0</code>).</li>
          <li><strong>Timeouts de Ventana (<code>QPS = 0, P95 = 0, P99 = 0, status = ok</code>):</strong> 4 celdas extremas (PG <code>Q1</code> Medium/Severe <code>c=10</code> y MongoDB <code>Q2_disk/nodisk</code> Severe <code>c=50</code>) no completaron ninguna consulta dentro de la ventana de 300 s, por lo que <code>compute_percentiles([])</code> devolvió <code>0.0</code>.</li>
          <li><strong>Disk Spill (<code>disk_spill = True</code>):</strong> 8 ocurrencias reales por exceso de 100 MB en MongoDB <code>Q2_nodisk</code>, 9 asociadas a OOM en PG <code>Q1</code> (donde <code>EXPLAIN ANALYZE</code> sí confirma <code>external merge Disk: 246 MB</code>) y 27 marcadas por configuración en PG <code>Q2_4MB</code> (donde <code>EXPLAIN</code> aclara que <code>LIMIT 1000</code> evita el spill al usar <code>top-N heapsort</code> de 275 kB).</li>
        </ul>
      </div>

      <h3>7.1 Filas Reales del CSV (Muestra de Verificación para Revisor)</h3>
      {table_evidence_html}
    </section>

    <!-- SECCIÓN 8 -->
    <section class="page-break">
      <h2>8. Respuestas Directas al Revisor (Checklist Diapositiva 11)</h2>
      <table>
        <thead>
          <tr><th>Pregunta del Revisor</th><th>Respuesta Respaldada con Datos del CSV / Planes</th></tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>1. ¿El baseline es comparable?</strong></td>
            <td><strong>Sí.</strong> Mismo archivo <code>orders.json</code> (500,000 docs), mismas consultas lógicas Q1/Q2 (incluyendo <code>payment.totals.final_total</code>), índices en <code>timestamp</code>/<code>order_id</code> y mismo perfil cgroups v2 (4 CPUs / 4096 MB).</td>
          </tr>
          <tr>
            <td><strong>2. ¿Las latencias son P50/P95/P99 o solo promedios?</strong></td>
            <td>Todas las 162 filas del CSV calculan percentiles exactos <strong>P50, P95 y P99</strong> en ms (Tabla 3.2). Las 4 celdas con <code>0.0</code> corresponden a timeouts &gt;300 s y las 9 con <code>155,000/180,000 ms</code> a centinelas de <code>oom_killed</code>.</td>
          </tr>
          <tr>
            <td><strong>3. ¿Hubo throttling CFS? ¿Cuántos segundos?</strong></td>
            <td><strong>Sí.</strong> Medido vía <code>container_cpu_cfs_throttled_seconds_total</code> en Prometheus. Como el contador de cAdvisor es acumulativo entre corridas, la Tabla 3.2 reporta el <strong>delta promedio por corrida</strong>: desde <code>0.23 s</code> (Mongo Baseline <code>Q1 c=1</code>) hasta <code>13,304.7 s</code> (Mongo Severe <code>Q2_disk c=50</code>) y <code>8,681.85 s</code> (PG Severe <code>Q2_4MB c=1</code>).</td>
          </tr>
          <tr>
            <td><strong>4. ¿Spill a disco o OOM? ¿En qué perfil y concurrencia?</strong></td>
            <td><strong>9 eventos OOM</strong> (PG <code>Q1</code> c=50 en los 3 perfiles), <strong>8 spills reales en MongoDB</strong> (<code>Q2_nodisk</code> Baseline/Medium c=50 y Severe c=10) y <strong>spill real confirmado por EXPLAIN en PG Q1</strong> (<code>246 MB Disk</code>), mientras que en PG <code>Q2_4MB</code> el <code>top-N heapsort</code> (275 kB) evitó derrame real.</td>
          </tr>
          <tr>
            <td><strong>5. ¿Cuántas repeticiones y cómo se resume?</strong></td>
            <td><strong>3 repeticiones independientes</strong> por cada una de las 54 celdas de la matriz (162 filas totales), resumidas mediante <strong>media y mediana</strong> (Tabla 3.2) y graficadas con mediana e IQR (Figura 1).</td>
          </tr>
          <tr>
            <td><strong>6. ¿El plan de ejecución respalda el cuello de botella?</strong></td>
            <td><strong>Sí.</strong> <code>EXPLAIN ANALYZE</code> muestra <code>Nested Loop + jsonb_array_elements + external merge Disk</code> como causa de saturación/OOM en PG Q1, y <code>Parallel Seq Scan + top-N heapsort</code> en PG Q2.</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- SECCIÓN 9 -->
    <section>
      <h2>9. Recomendaciones Técnicas para Despliegues en la Nube</h2>
      <ol>
        <li><strong>Agregaciones JSON anidadas (&gt; 3 niveles):</strong> Preferir <strong>MongoDB (WiredTiger)</strong> por su procesamiento en streaming BSON y estabilidad de memoria bajo concurrencia media/alta, habilitando siempre <code>allowDiskUse: true</code>.</li>
        <li><strong>Cargas híbridas en PostgreSQL JSONB:</strong> Nunca dejar <code>work_mem</code> en su valor por defecto (<code>4MB</code>) para reportes ordenados; ajustarlo por sesión (<code>64MB–128MB</code>) y controlar el pool de conexiones (PgBouncer) para que <code>max_connections × work_mem</code> no exceda el límite de RAM del contenedor y evite <code>OOM Killer</code>.</li>
        <li><strong>Dimensionamiento en Kubernetes / Docker:</strong> Evitar límites de CPU excesivamente restrictivos (1 vCPU) en cargas analíticas concurrentes, ya que disparan el throttling CFS por encima de 20,000–80,000 segundos en el contador acumulado de cAdvisor (o &gt; 3,000–13,300 s por corrida de 300 s).</li>
      </ol>
    </section>
  </article>
</body>
</html>
"""

with open(HTML_FILE, "w", encoding="utf-8") as f:
    f.write(html_content)
print(f"[OK] HTML actualizado: {HTML_FILE}")

chrome_exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
if os.path.exists(chrome_exe):
    cmd = [
        chrome_exe,
        "--headless",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={ROOT_PDF}",
        f"file:///{HTML_FILE.as_posix()}"
    ]
    subprocess.run(cmd, check=True)
    print(f"[OK] PDF generado en raíz: {ROOT_PDF} ({ROOT_PDF.stat().st_size / 1024:.1f} KB)")
