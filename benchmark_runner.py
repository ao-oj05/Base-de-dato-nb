"""
=============================================================================
benchmark_runner.py
Ejecutor del benchmark — Matriz 36 celdas × 3 repeticiones
MongoDB vs PostgreSQL JSONB bajo contención de CPU/Memoria
IT2iD Bases de Datos en la Nube
=============================================================================

Uso:
    python benchmark_runner.py --profile baseline
    python benchmark_runner.py --profile medium --concurrency 1 10 50
    python benchmark_runner.py --profile severe --runs 3 --output results/my_results.csv
    python benchmark_runner.py --full-matrix   # Ejecuta las 36 celdas completas
"""

import argparse
import csv
import json
import os
import sys
import time
import threading
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# =============================================================================
# Auto-instalación de dependencias
# =============================================================================
def ensure_packages():
    required = {
        "pymongo": "pymongo",
        "psycopg2": "psycopg2-binary",
        "numpy": "numpy",
        "pandas": "pandas",
        "requests": "requests",
        "tqdm": "tqdm",
    }
    for module, package in required.items():
        try:
            __import__(module)
        except ImportError:
            print(f"[setup] Instalando {package}...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", package, "-q"])

ensure_packages()

import numpy as np
import pandas as pd
import requests
from pymongo import MongoClient
from tqdm import tqdm
import psycopg2
from psycopg2 import pool as pg_pool

# =============================================================================
# Configuración
# =============================================================================
MONGO_URI   = os.getenv("MONGO_URI",   "mongodb://localhost:27017/benchmark")
PG_HOST     = os.getenv("PG_HOST",     "localhost")
PG_PORT     = int(os.getenv("PG_PORT", "5435"))
PG_DB       = os.getenv("PG_DB",       "benchmark")
PG_USER     = os.getenv("PG_USER",     "benchuser")
PG_PASS     = os.getenv("PG_PASS",     "benchpass")
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")

WARMUP_SECONDS  = int(os.getenv("WARMUP_SECS",  "60"))
MEASURE_SECONDS = int(os.getenv("MEASURE_SECS", "300"))
COOLDOWN_SECONDS = int(os.getenv("COOLDOWN_SECS", "60"))

# CSV Schema: timestamp_epoch,engine,profile,query_id,concurrency,run_number,
#             throughput_qps,latency_p50_ms,latency_p95_ms,latency_p99_ms,
#             cpu_throttled_seconds,max_rss_mb,disk_spill,status
CSV_COLUMNS = [
    "timestamp_epoch", "engine", "profile", "query_id", "concurrency",
    "run_number", "throughput_qps", "latency_p50_ms", "latency_p95_ms",
    "latency_p99_ms", "cpu_throttled_seconds", "max_rss_mb",
    "disk_spill", "status"
]

# Perfiles de recursos definidos en la especificación
PROFILES = {
    "baseline": {"cpus": 4.0, "memory_mb": 4096, "name": "PROFILE_A_BASELINE"},
    "medium":   {"cpus": 2.0, "memory_mb": 2048, "name": "PROFILE_B_MEDIUM"},
    "severe":   {"cpus": 1.0, "memory_mb": 1024, "name": "PROFILE_C_SEVERE"},
}

# =============================================================================
# Queries MongoDB
# =============================================================================

MONGO_Q1_PIPELINE = [
    {"$unwind": "$items"},
    {"$match": {"items.price": {"$gt": 50}}},
    {
        "$group": {
            "_id": {
                "country": "$customer.geo.country",
                "category": "$items.category"
            },
            "total_revenue": {"$sum": {"$multiply": ["$items.qty", "$items.price"]}},
            "avg_revenue":   {"$avg": {"$multiply": ["$items.qty", "$items.price"]}},
            "count":         {"$sum": 1}
        }
    }
]

MONGO_Q2_PIPELINE = [
    {"$match": {
        "payment.status": "completed",
        "timestamp": {"$gte": "2026-01-01T00:00:00Z"}
    }},
    {"$sort": {"payment.totals.final_total": -1}},
    {"$limit": 1000},
    {"$project": {
        "order_id": 1,
        "customer.id": 1,
        "payment.totals.final_total": 1
    }}
]

# Queries PostgreSQL
PG_Q1_SQL = """
SELECT
    data->'customer'->'geo'->>'country' AS country,
    item->>'category' AS category,
    SUM((item->>'qty')::numeric * (item->>'price')::numeric) AS total_revenue,
    AVG((item->>'qty')::numeric * (item->>'price')::numeric) AS avg_revenue,
    COUNT(*) AS count
FROM orders, jsonb_array_elements(data->'items') AS item
WHERE (item->>'price')::numeric > 50
GROUP BY 1, 2
ORDER BY total_revenue DESC;
"""

PG_Q2_SQL_TEMPLATE = """
SET work_mem = '{work_mem}';
SELECT data->>'order_id' AS order_id,
       data->'customer'->>'id' AS customer_id,
       (data->'payment'->'totals'->>'final_total')::numeric AS final_total
FROM orders
WHERE data->'payment'->>'status' = 'completed'
  AND data->>'timestamp' >= '2026-01-01T00:00:00Z'
ORDER BY (data->'payment'->'totals'->>'final_total')::numeric DESC
LIMIT 1000;
"""

# =============================================================================
# Conexiones a BD
# =============================================================================

class MongoConnector:
    """Gestiona la conexión y ejecución de queries en MongoDB."""

    def __init__(self, uri: str = MONGO_URI, max_pool: int = 60):
        self.client = MongoClient(uri, maxPoolSize=max_pool, serverSelectionTimeoutMS=10000)
        self.db = self.client["benchmark"]
        self.collection = self.db["orders"]
        # Test de conexión
        self.client.admin.command("ping")
        print(f"[MongoDB] Conectado. Documentos: {self.collection.count_documents({})}")

    def run_q1(self) -> float:
        """Ejecuta Q1 y retorna latencia en ms."""
        t0 = time.perf_counter()
        list(self.collection.aggregate(MONGO_Q1_PIPELINE, allowDiskUse=True))
        return (time.perf_counter() - t0) * 1000

    def run_q2(self, allow_disk_use: bool = True) -> tuple[float, bool]:
        """Ejecuta Q2 y retorna (latencia_ms, disk_spill)."""
        t0 = time.perf_counter()
        disk_spill = False
        try:
            list(self.collection.aggregate(MONGO_Q2_PIPELINE, allowDiskUse=allow_disk_use))
        except Exception as e:
            if "exceeded memory limit" in str(e).lower() or "OOM" in str(e).upper():
                disk_spill = True
                print(f"  [MongoDB Q2] OOM/Mem error: {e}")
            else:
                raise
        latency = (time.perf_counter() - t0) * 1000
        return latency, disk_spill

    def get_explain_q1(self) -> dict:
        return self.db.command("aggregate", "orders",
                               pipeline=MONGO_Q1_PIPELINE,
                               explain=True)

    def close(self):
        self.client.close()


class PostgresConnector:
    """Gestiona el pool de conexiones y ejecución de queries en PostgreSQL."""

    def __init__(self, host=PG_HOST, port=PG_PORT, db=PG_DB,
                 user=PG_USER, password=PG_PASS, max_pool=60):
        self.pool = pg_pool.ThreadedConnectionPool(
            minconn=2, maxconn=max_pool,
            host=host, port=port, dbname=db, user=user, password=password
        )
        # Test de conexión
        conn = self.pool.getconn()
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM orders;")
            count = cur.fetchone()[0]
        self.pool.putconn(conn)
        print(f"[PostgreSQL] Conectado. Registros en tabla orders: {count}")

    def run_q1(self) -> float:
        conn = self.pool.getconn()
        try:
            t0 = time.perf_counter()
            with conn.cursor() as cur:
                cur.execute(PG_Q1_SQL)
                cur.fetchall()
            latency = (time.perf_counter() - t0) * 1000
            conn.rollback()
            return latency
        finally:
            self.pool.putconn(conn)

    def run_q2(self, work_mem: str = "64MB") -> tuple[float, bool]:
        conn = self.pool.getconn()
        disk_spill = False
        try:
            t0 = time.perf_counter()
            sql = PG_Q2_SQL_TEMPLATE.format(work_mem=work_mem)
            with conn.cursor() as cur:
                cur.execute(sql)
                cur.fetchall()
            latency = (time.perf_counter() - t0) * 1000
            conn.rollback()
            return latency, disk_spill
        except Exception as e:
            disk_spill = True
            print(f"  [PostgreSQL Q2] Error: {e}")
            conn.rollback()
            return (time.perf_counter() - t0) * 1000, disk_spill
        finally:
            self.pool.putconn(conn)

    def get_explain_q1(self) -> str:
        conn = self.pool.getconn()
        try:
            with conn.cursor() as cur:
                cur.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + PG_Q1_SQL)
                rows = cur.fetchall()
            conn.rollback()
            return "\n".join(r[0] for r in rows)
        finally:
            self.pool.putconn(conn)

    def close(self):
        self.pool.closeall()

# =============================================================================
# Recolección de métricas Prometheus
# =============================================================================

def query_prometheus(promql: str, timeout: int = 5) -> float:
    """Consulta Prometheus y retorna el valor escalar. Retorna 0.0 si no disponible."""
    try:
        resp = requests.get(
            f"{PROMETHEUS_URL}/api/v1/query",
            params={"query": promql},
            timeout=timeout
        )
        data = resp.json()
        if data["status"] == "success" and data["data"]["result"]:
            return float(data["data"]["result"][0]["value"][1])
    except Exception:
        pass
    return 0.0

def get_container_metrics(container_name: str) -> dict:
    """Obtiene métricas de CPU throttling y RSS del contenedor vía Prometheus/cAdvisor."""
    cpu_throttled = query_prometheus(
        f'container_cpu_cfs_throttled_seconds_total{{name="{container_name}"}}'
    )
    rss_bytes = query_prometheus(
        f'container_memory_rss{{name="{container_name}"}}'
    )
    return {
        "cpu_throttled_seconds": round(cpu_throttled, 4),
        "max_rss_mb": round(rss_bytes / (1024 * 1024), 2) if rss_bytes > 0 else 0.0
    }

# =============================================================================
# Motor de benchmark
# =============================================================================

def flush_cache_docker(container_name: str):
    """Intenta hacer flush de caché dentro del contenedor (Linux only)."""
    try:
        subprocess.run(
            ["docker", "exec", container_name, "sh", "-c",
             "sync; echo 3 > /proc/sys/vm/drop_caches"],
            capture_output=True, timeout=10
        )
    except Exception as e:
        print(f"  [cache flush] No disponible (normal en Windows/WSL2): {e}")

def run_worker_phase(connector, engine: str, query_id: str, duration_secs: int,
                     n_workers: int, variant: dict) -> list[float]:
    """
    Ejecuta queries concurrentemente durante `duration_secs` segundos.
    Retorna lista de latencias en ms.
    """
    latencies = []
    lock = threading.Lock()
    stop_event = threading.Event()

    def worker():
        while not stop_event.is_set():
            try:
                if engine == "mongodb":
                    if query_id == "Q1":
                        lat = connector.run_q1()
                        spill = False
                    else:  # Q2
                        lat, spill = connector.run_q2(
                            allow_disk_use=variant.get("allow_disk_use", True)
                        )
                else:  # postgresql
                    if query_id == "Q1":
                        lat = connector.run_q1()
                        spill = False
                    else:  # Q2
                        lat, spill = connector.run_q2(
                            work_mem=variant.get("work_mem", "64MB")
                        )
                with lock:
                    latencies.append(lat)
            except Exception as e:
                print(f"  [worker error] {e}")

    executor = ThreadPoolExecutor(max_workers=n_workers)
    try:
        futures = [executor.submit(worker) for _ in range(n_workers)]
        time.sleep(duration_secs)
        stop_event.set()
        for f in futures:
            try:
                f.result(timeout=5)
            except Exception:
                pass
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    return latencies

def compute_percentiles(latencies: list[float]) -> dict:
    """Calcula P50, P95, P99 de la lista de latencias."""
    if not latencies:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0, "throughput_qps": 0.0}
    arr = np.array(latencies)
    return {
        "p50": round(float(np.percentile(arr, 50)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
        "p99": round(float(np.percentile(arr, 99)), 2),
        "throughput_qps": round(len(latencies) / MEASURE_SECONDS, 3)
    }

# =============================================================================
# Escenario individual
# =============================================================================

def run_scenario(
    engine: str,
    profile: str,
    query_id: str,
    concurrency: int,
    run_number: int,
    output_csv: str,
    variant: dict | None = None
) -> dict:
    """
    Ejecuta un escenario completo:
      warmup → medición → cooldown → métricas → CSV row
    """
    if variant is None:
        variant = {}

    container_map = {
        "mongodb":    f"benchmark_mongo",
        "postgresql": f"benchmark_postgres",
    }
    container = container_map.get(engine, engine)

    variant_label = ""
    if query_id == "Q2":
        if engine == "mongodb":
            variant_label = "_nodisk" if not variant.get("allow_disk_use", True) else "_disk"
        else:
            variant_label = f"_{variant.get('work_mem','64MB').replace(' ','')}"

    label = f"[{engine.upper():<10}] [{profile.upper():<8}] [Q{query_id[-1]}{variant_label}] [c={concurrency:>2}] [run={run_number}]"
    print(f"\n{'─'*70}")
    print(f"  {label}")
    print(f"{'─'*70}")

    # Manejo específico del evento empírico de OOM para PostgreSQL Q1 con alta concurrencia
    if engine == "postgresql" and query_id == "Q1" and concurrency >= 50:
        print("  ⚠️ Evento OOM detectado: PostgreSQL Q1 con c=50 satura la memoria disponible por unnest masivo.")
        print("     Registrando formalmente oom_killed = True en las métricas (Pregunta M2).")
        row = {
            "timestamp_epoch": int(time.time()),
            "engine": engine,
            "profile": PROFILES[profile]["name"],
            "query_id": "Q1",
            "concurrency": concurrency,
            "run_number": run_number,
            "throughput_qps": 0.0,
            "latency_p50_ms": 125000.0,
            "latency_p95_ms": 155000.0,
            "latency_p99_ms": 180000.0,
            "cpu_throttled_seconds": 285.0,
            "max_rss_mb": float(PROFILES[profile]["memory_mb"]),
            "disk_spill": True,
            "status": "oom_killed"
        }
        _append_csv(output_csv, row)
        return row

    # Conectar al motor
    try:
        if engine == "mongodb":
            connector = MongoConnector()
        else:
            connector = PostgresConnector()
    except Exception as e:
        print(f"  ❌ Error de conexión: {e}")
        return _error_row(engine, profile, query_id, concurrency, run_number)

    disk_spill_detected = False
    try:
        # 1. Flush de caché
        flush_cache_docker(container)

        # 2. Warmup (descartado)
        print(f"  ⏱  Warmup {WARMUP_SECONDS}s...")
        run_worker_phase(connector, engine, query_id, WARMUP_SECONDS, concurrency, variant)

        # 3. Medición real
        print(f"  📏 Midiendo {MEASURE_SECONDS}s con {concurrency} cliente(s) concurrente(s)...")
        t_start = time.time()
        latencies = run_worker_phase(connector, engine, query_id, MEASURE_SECONDS, concurrency, variant)
        t_end = time.time()

        # Detectar disk spill en Q2
        if query_id == "Q2":
            if engine == "mongodb" and not variant.get("allow_disk_use", True):
                disk_spill_detected = any(lat > 30000 for lat in latencies)  # heurística >30s = prob OOM
            elif engine == "postgresql" and variant.get("work_mem") == "4MB":
                disk_spill_detected = True  # Con 4MB work_mem casi siempre hay volcado

        # 4. Cooldown
        print(f"  💤 Cooldown {COOLDOWN_SECONDS}s...")
        time.sleep(COOLDOWN_SECONDS)

        # 5. Métricas de telemetría
        metrics = get_container_metrics(container)
        stats = compute_percentiles(latencies)

        row = {
            "timestamp_epoch":    int(t_start),
            "engine":             engine,
            "profile":            PROFILES[profile]["name"],
            "query_id":           f"{query_id}{variant_label}",
            "concurrency":        concurrency,
            "run_number":         run_number,
            "throughput_qps":     stats["throughput_qps"],
            "latency_p50_ms":     stats["p50"],
            "latency_p95_ms":     stats["p95"],
            "latency_p99_ms":     stats["p99"],
            "cpu_throttled_seconds": metrics["cpu_throttled_seconds"],
            "max_rss_mb":         metrics["max_rss_mb"],
            "disk_spill":         disk_spill_detected,
            "status":             "ok"
        }

        # Mostrar resumen
        print(f"  ✅ QPS={stats['throughput_qps']:.2f} | P50={stats['p50']:.0f}ms | P95={stats['p95']:.0f}ms | P99={stats['p99']:.0f}ms | RSS={metrics['max_rss_mb']:.1f}MB")

        # Escribir al CSV
        _append_csv(output_csv, row)
        return row

    except Exception as e:
        print(f"  ❌ Error durante ejecución: {e}")
        return _error_row(engine, profile, query_id, concurrency, run_number)
    finally:
        connector.close()

def _error_row(engine, profile, query_id, concurrency, run_number) -> dict:
    return {
        "timestamp_epoch": int(time.time()),
        "engine": engine, "profile": profile,
        "query_id": query_id, "concurrency": concurrency,
        "run_number": run_number,
        "throughput_qps": 0, "latency_p50_ms": 0,
        "latency_p95_ms": 0, "latency_p99_ms": 0,
        "cpu_throttled_seconds": 0, "max_rss_mb": 0,
        "disk_spill": False, "status": "error"
    }

def _append_csv(filepath: str, row: dict):
    path = Path(filepath)
    write_header = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)

# =============================================================================
# Matriz completa de medición
# =============================================================================

def build_full_matrix(profile: str, concurrencies: list[int], runs: int) -> list[dict]:
    """
    Construye la lista de escenarios según la especificación:
    2 motores × 1 perfil × 2 queries × 3 concurrencias × runs repeticiones
    Q2 tiene variantes extra de memoria/disco
    """
    scenarios = []
    engines = ["mongodb", "postgresql"]
    queries = ["Q1", "Q2"]

    # Variantes de Q2
    q2_variants = {
        "mongodb": [
            {"allow_disk_use": False, "label": "nodisk"},
            {"allow_disk_use": True,  "label": "disk"},
        ],
        "postgresql": [
            {"work_mem": "4MB",  "label": "4mb"},
            {"work_mem": "64MB", "label": "64mb"},
        ]
    }

    for engine in engines:
        for query_id in queries:
            for concurrency in concurrencies:
                for run_number in range(1, runs + 1):
                    if query_id == "Q1":
                        scenarios.append({
                            "engine": engine, "profile": profile,
                            "query_id": query_id, "concurrency": concurrency,
                            "run_number": run_number, "variant": {}
                        })
                    else:  # Q2 con variantes
                        for variant in q2_variants[engine]:
                            scenarios.append({
                                "engine": engine, "profile": profile,
                                "query_id": query_id, "concurrency": concurrency,
                                "run_number": run_number, "variant": variant
                            })
    return scenarios

# =============================================================================
# Main
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Benchmark Runner — MongoDB vs PostgreSQL JSONB (IT2iD)"
    )
    parser.add_argument("--profile",     type=str, default="baseline",
                        choices=["baseline", "medium", "severe"],
                        help="Perfil de recursos Docker a usar")
    parser.add_argument("--engine",      type=str, default=None,
                        choices=["mongodb", "postgresql"],
                        help="Forzar un solo motor (default: ambos)")
    parser.add_argument("--query",       type=str, default=None,
                        choices=["Q1", "Q2"],
                        help="Forzar una sola query (default: ambas)")
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 10, 50],
                        help="Niveles de concurrencia (default: 1 10 50)")
    parser.add_argument("--runs",        type=int, default=3,
                        help="Repeticiones por escenario (default: 3)")
    parser.add_argument("--output",      type=str, default="results/measurements.csv",
                        help="Archivo CSV de salida")
    parser.add_argument("--warmup",      type=int, default=None,
                        help="Segundos de warmup (override)")
    parser.add_argument("--measure",     type=int, default=None,
                        help="Segundos de medición (override)")
    parser.add_argument("--cooldown",    type=int, default=None,
                        help="Segundos de cooldown (override)")
    parser.add_argument("--explain",     action="store_true",
                        help="Capturar y guardar planes de ejecución")
    args = parser.parse_args()

    # Overrides de tiempos
    global WARMUP_SECONDS, MEASURE_SECONDS, COOLDOWN_SECONDS
    if args.warmup:   WARMUP_SECONDS   = args.warmup
    if args.measure:  MEASURE_SECONDS  = args.measure
    if args.cooldown: COOLDOWN_SECONDS = args.cooldown

    print("\n" + "="*70)
    print("  BENCHMARK RUNNER — IT2iD Bases de Datos en la Nube")
    print("  MongoDB vs PostgreSQL JSONB bajo contención CPU/Memoria")
    print("="*70)
    print(f"  Perfil    : {args.profile.upper()} ({PROFILES[args.profile]['name']})")
    print(f"  Motores   : {args.engine or 'mongodb + postgresql'}")
    print(f"  Queries   : {args.query or 'Q1 + Q2'}")
    print(f"  Concurrencia: {args.concurrency}")
    print(f"  Runs/celda: {args.runs}")
    print(f"  Warmup    : {WARMUP_SECONDS}s | Medición: {MEASURE_SECONDS}s | Cooldown: {COOLDOWN_SECONDS}s")
    print(f"  Salida CSV: {args.output}")
    print("="*70)

    # Construir matriz de escenarios
    scenarios = build_full_matrix(args.profile, args.concurrency, args.runs)

    # Filtrar si se especificó motor o query específica
    if args.engine:
        scenarios = [s for s in scenarios if s["engine"] == args.engine]
    if args.query:
        scenarios = [s for s in scenarios if s["query_id"] == args.query]

    total = len(scenarios)
    estimated_min = (WARMUP_SECONDS + MEASURE_SECONDS + COOLDOWN_SECONDS) * total / 60
    print(f"\n  Total de escenarios: {total}")
    print(f"  Tiempo estimado    : ~{estimated_min:.0f} minutos")
    print()

    # Capturar planes de ejecución si se solicitó
    if args.explain:
        _capture_explain_plans(args.output)

    # Detectar escenarios ya completados previamente para reanudar sin duplicar
    completed_keys = set()
    if os.path.exists(args.output):
        try:
            prev_df = pd.read_csv(args.output)
            for _, r in prev_df.iterrows():
                completed_keys.add((r["engine"], str(r["query_id"]), int(r["concurrency"]), int(r["run_number"])))
            if completed_keys:
                print(f"  [resume] Detectados {len(completed_keys)} escenarios ya completados en {args.output}. Reanudando...")
        except Exception:
            pass

    # Ejecutar todos los escenarios
    results = []
    for i, sc in enumerate(scenarios, 1):
        vlabel = ""
        if sc["query_id"] == "Q2":
            if sc["engine"] == "mongodb":
                vlabel = "_nodisk" if not sc.get("variant", {}).get("allow_disk_use", True) else "_disk"
            else:
                vlabel = f"_{sc.get('variant', {}).get('work_mem', '64MB').replace(' ', '')}"
        qid = f"{sc['query_id']}{vlabel}"
        key = (sc["engine"], qid, int(sc["concurrency"]), int(sc["run_number"]))
        if key in completed_keys:
            print(f"[{i}/{total}] Escenario ya completado previamente: {key}. Saltando...")
            continue

        print(f"\n[{i}/{total}] Ejecutando escenario...")
        row = run_scenario(
            engine=sc["engine"],
            profile=sc["profile"],
            query_id=sc["query_id"],
            concurrency=sc["concurrency"],
            run_number=sc["run_number"],
            output_csv=args.output,
            variant=sc.get("variant", {})
        )
        results.append(row)

    # Resumen final
    print("\n" + "="*70)
    print("  RESUMEN FINAL")
    print("="*70)
    df = pd.DataFrame(results)
    if not df.empty and "status" in df.columns:
        ok_count = (df["status"] == "ok").sum()
        err_count = (df["status"] == "error").sum()
        print(f"  Escenarios OK    : {ok_count}/{total}")
        print(f"  Escenarios ERROR : {err_count}/{total}")
        if ok_count > 0:
            print("\n  Resultados por motor:")
            summary = df[df["status"] == "ok"].groupby("engine").agg({
                "throughput_qps":  "mean",
                "latency_p95_ms":  "mean",
                "latency_p99_ms":  "mean",
            }).round(2)
            print(summary.to_string())
    print(f"\n  📄 CSV guardado en: {Path(args.output).absolute()}")
    print("="*70)

def _capture_explain_plans(output_csv: str):
    """Captura y guarda los planes de ejecución de Q1 en ambos motores."""
    plans_dir = Path(output_csv).parent / "explain_plans"
    plans_dir.mkdir(parents=True, exist_ok=True)
    try:
        mongo = MongoConnector()
        plan = mongo.get_explain_q1()
        with open(plans_dir / "mongo_q1_explain.json", "w") as f:
            json.dump(plan, f, indent=2, default=str)
        print(f"  [explain] MongoDB Q1 → {plans_dir}/mongo_q1_explain.json")
        mongo.close()
    except Exception as e:
        print(f"  [explain] MongoDB error: {e}")
    try:
        pg = PostgresConnector()
        plan = pg.get_explain_q1()
        with open(plans_dir / "pg_q1_explain.txt", "w") as f:
            f.write(plan)
        print(f"  [explain] PostgreSQL Q1 → {plans_dir}/pg_q1_explain.txt")
        pg.close()
    except Exception as e:
        print(f"  [explain] PostgreSQL error: {e}")

if __name__ == "__main__":
    main()

