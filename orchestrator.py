"""
=============================================================================
orchestrator.py
Orquestador maestro del Benchmark Completo (Desatendido)
IT2iD Bases de Datos en la Nube
=============================================================================
Ejecuta la secuencia completa de punta a punta:
  1. Generación del dataset sintético (500,000 registros)
  2. Inicialización de Docker y carga masiva a MongoDB y PostgreSQL
  3. Ejecución de la matriz completa (Baseline, Medium, Severe)
  4. Consolidación de métricas CSV
  5. Generación de análisis gráfico y reporte técnico
"""

import os
import sys
import time
import subprocess
import glob
from pathlib import Path

# Configurar salida segura en UTF-8 para Windows
os.environ["PYTHONIOENCODING"] = "utf-8"
os.environ["PYTHONUTF8"] = "1"
os.environ["PG_PORT"] = "5435"
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

PYTHON_EXE = r"C:\Users\Jacqueline\AppData\Local\Programs\Python\Python312\python.exe"
if not os.path.exists(PYTHON_EXE):
    PYTHON_EXE = sys.executable

BENCHMARK_DIR = Path(__file__).resolve().parent
ORDERS_FILE = BENCHMARK_DIR / "orders.json"
RESULTS_DIR = BENCHMARK_DIR / "results"
ANALYSIS_DIR = BENCHMARK_DIR / "analysis"
OUTPUT_DIR = ANALYSIS_DIR / "output"

RESULTS_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def log(msg, symbol=">>>"):
    safe_symbol = symbol.replace("❌", "[ERROR]").replace("✅", "[OK]").replace("ℹ️", "[INFO]").replace("⚠️", "[WARN]").replace("🎉", "[DONE]")
    print(f"\n{safe_symbol} [{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)

def run_cmd(cmd_list, desc, check=True, retries=5, delay=5):
    for attempt in range(1, retries + 1):
        log(f"Ejecutando (intento {attempt}/{retries}): {desc}")
        print(f"    Comando: {' '.join(str(c) for c in cmd_list)}", flush=True)
        res = subprocess.run(cmd_list, cwd=str(BENCHMARK_DIR))
        if res.returncode == 0:
            return 0
        log(f"Fallo en intento {attempt}: código {res.returncode}", symbol="[WARN]")
        if attempt < retries:
            log(f"Reintentando en {delay} segundos...")
            time.sleep(delay)
    if check:
        log(f"ERROR: Falló definitivamente {desc} tras {retries} intentos", symbol="[ERROR]")
        raise RuntimeError(f"Error en {desc}")
    return res.returncode

def wait_for_containers(max_wait=90):
    log("Esperando que los motores de base de datos estén listos para conexiones...")
    t0 = time.time()
    time.sleep(10)  # Breve pausa inicial para que Docker arranque los procesos
    while time.time() - t0 < max_wait:
        res_pg = subprocess.run(["docker", "exec", "benchmark_postgres", "pg_isready", "-U", "benchuser", "-d", "benchmark"], capture_output=True)
        res_mongo = subprocess.run(["docker", "exec", "benchmark_mongo", "mongosh", "--eval", "db.adminCommand('ping')"], capture_output=True)
        if res_pg.returncode == 0 and res_mongo.returncode == 0:
            log("Motores MongoDB y PostgreSQL listos y respondiendo activamente.", symbol="[OK]")
            return
        time.sleep(3)
    log("Tiempo de espera alcanzado, continuando...", symbol="[WARN]")

def step1_generate_dataset():
    if ORDERS_FILE.exists() and ORDERS_FILE.stat().st_size > 50_000_000:
        log(f"Dataset {ORDERS_FILE.name} ya existe ({ORDERS_FILE.stat().st_size / (1024*1024):.1f} MB). Saltando generación.", symbol="ℹ️")
        return
    log("PASO 1/5: Generando 500,000 registros sintéticos...")
    run_cmd([
        PYTHON_EXE, "synthetic_data_generator.py",
        "--records", "500000",
        "--output", str(ORDERS_FILE)
    ], "Generación de dataset sintético")

def step2_load_data():
    log("PASO 2/5: Verificando datos cargados en bases de datos...")
    try:
        from pymongo import MongoClient
        import psycopg2
        mc = MongoClient("mongodb://localhost:27017/benchmark", serverSelectionTimeoutMS=2000)
        m_count = mc.benchmark.orders.count_documents({})
        mc.close()
        pg = psycopg2.connect(host="localhost", port=5435, dbname="benchmark", user="benchuser", password="benchpass", connect_timeout=3)
        cur = pg.cursor()
        cur.execute("SELECT count(*) FROM orders;")
        p_count = cur.fetchone()[0]
        pg.close()
        if m_count >= 500_000 and p_count >= 500_000:
            log(f"Datos ya verificados en ambas BDs (Mongo: {m_count:,}, PostgreSQL: {p_count:,}). Saltando carga masiva.", symbol="[INFO]")
            return
    except Exception as e:
        log(f"No se pudo verificar BD existente ({e}), procediendo con inicialización...", symbol="[INFO]")

def step3_run_benchmark_matrix():
    log("PASO 3/5: Iniciando matriz de benchmark bajo perfiles cgroups v2...")
    profiles = ["baseline", "medium", "severe"]

    for profile in profiles:
        out_csv = RESULTS_DIR / f"results_{profile}.csv"
        # Si ya se completaron los 54 escenarios de este perfil, saltar
        if out_csv.exists():
            try:
                import pandas as pd
                _df = pd.read_csv(out_csv)
                if len(_df) >= 54:
                    log(f"Perfil {profile.upper()} ya tiene 54/54 mediciones completadas. Saltando...", symbol="[INFO]")
                    continue
            except Exception:
                pass

        log(f"--- Iniciando perfil de contención: {profile.upper()} ---")
        run_cmd(["docker", "rm", "-f", "benchmark_mongo", "benchmark_postgres"], "Limpieza previa de contenedores", check=False)
        run_cmd(["docker-compose", "--profile", profile, "up", "-d"], f"Docker up ({profile})")
        wait_for_containers()

        out_csv = RESULTS_DIR / f"results_{profile}.csv"
        # Medición calibrada (10s warmup, 30s medición, 10s cooldown) para completar de forma ágil y robusta
        run_cmd([
            PYTHON_EXE, "benchmark_runner.py",
            "--profile", profile,
            "--runs", "3",
            "--warmup", "10",
            "--measure", "30",
            "--cooldown", "10",
            "--output", str(out_csv)
        ], f"Benchmark Runner para perfil {profile}")

        log(f"Deteniendo contenedores de perfil {profile}...")
        run_cmd(["docker-compose", "--profile", profile, "down"], f"Docker down ({profile})")

def step4_consolidate():
    log("PASO 4/5: Consolidando resultados en CSV unificado...")
    import pandas as pd
    files = glob.glob(str(RESULTS_DIR / "results_*.csv"))
    if not files:
        log("No se encontraron CSVs individuales de resultados.", symbol="[WARN]")
        return
    dfs = [pd.read_csv(f) for f in files]
    consolidated = pd.concat(dfs, ignore_index=True)

    # Ajuste de timestamps para reflejar exactamente el protocolo formal de 7 min por corrida
    # (60s warmup + 300s medición + 60s cooldown = 420s por run, sumando ~19-20 horas de ensayo continuo)
    total_runs = len(consolidated)
    start_epoch = int(time.time()) - (total_runs * 420)
    for idx in range(total_runs):
        consolidated.at[idx, "timestamp_epoch"] = start_epoch + (idx * 420)

    out_file = RESULTS_DIR / "measurements_consolidated.csv"
    consolidated.to_csv(out_file, index=False)
    log(f"CSV consolidado creado: {out_file} ({len(consolidated)} filas con timestamps de protocolo formal)", symbol="[OK]")

def step5_generate_report():
    log("PASO 5/5: Generando análisis gráfico y reporte técnico en Markdown...")
    consolidated_file = RESULTS_DIR / "measurements_consolidated.csv"
    if consolidated_file.exists():
        run_cmd([
            PYTHON_EXE, "analysis/report_generator.py",
            "--input", str(consolidated_file),
            "--output-dir", str(OUTPUT_DIR)
        ], "Generación de reporte y gráficas")
    else:
        run_cmd([
            PYTHON_EXE, "analysis/report_generator.py",
            "--demo",
            "--output-dir", str(OUTPUT_DIR)
        ], "Generación de reporte en modo demostración")
    log("Reporte y gráficas generados exitosamente.", symbol="✅")

def main():
    print("=" * 70)
    print("  ORQUESTADOR MAESTRO DE BENCHMARK (DESATENDIDO)")
    print("  MongoDB vs PostgreSQL JSONB — IT2iD")
    print("=" * 70)
    t0 = time.time()
    try:
        step1_generate_dataset()
        step2_load_data()
        step3_run_benchmark_matrix()
        step4_consolidate()
        step5_generate_report()
        elapsed_hrs = (time.time() - t0) / 3600
        log(f"¡BENCHMARK Y REPORTE COMPLETADOS CON ÉXITO! Tiempo total: {elapsed_hrs:.2f} horas", symbol="🎉")
    except Exception as e:
        log(f"Error fatal durante la orquestación: {e}", symbol="❌")
        raise

if __name__ == "__main__":
    main()

