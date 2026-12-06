#!/usr/bin/env python3
"""
benchmark_runner.py  (v2, mediciones reales)
MongoDB vs PostgreSQL JSONB bajo contención (IT2iD, Bases de Datos en la Nube)

Reglas de este runner:
  * Nada se inventa: si una métrica no se pudo medir, la celda del CSV queda VACÍA (no 0, no centinela).
  * OOM, spill y límites de contenedor se DETECTAN (cgroup memory.events, docker inspect,
    pg_stat_database.temp_files, serverStatus de Mongo); no hay heurísticas por latencia ni por configuración.
  * Un timeout por consulta (QUERY_TIMEOUT_S) evita ventanas sin completar; las consultas fallidas NO cuentan como latencias.
  * Esquema CSV exacto del playbook §8.2 (14 columnas). El detalle extra va a <salida>_details.jsonl.
  * query_id conserva la variante de Q2: Q2_disk / Q2_nodisk (Mongo), Q2_4MB / Q2_64MB (PostgreSQL).
  * status: ok | spill | oom | timeout | error

Uso:
  python benchmark_runner.py --profile baseline --run-numbers 1 --output results/results_baseline_r1.csv
  python benchmark_runner.py --profile severe --engine postgresql --query Q1 --concurrency 1 --run-numbers 1 \
         --warmup 10 --measure 30 --cooldown 10 --output results/piloto.csv     # celda piloto
"""
import argparse, csv, json, os, re, subprocess, sys, threading, time
from pathlib import Path

import numpy as np
import requests
import psycopg2
from psycopg2 import errors as pg_errors
from pymongo import MongoClient
from pymongo.errors import ExecutionTimeout, OperationFailure

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/benchmark")
PG = dict(host=os.getenv("PG_HOST", "localhost"), port=int(os.getenv("PG_PORT", "5435")),
          dbname=os.getenv("PG_DB", "benchmark"), user=os.getenv("PG_USER", "benchuser"),
          password=os.getenv("PG_PASS", "benchpass"))
PROM = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
CONTAINERS = {"mongodb": "benchmark_mongo", "postgresql": "benchmark_postgres"}

WARMUP = int(os.getenv("WARMUP_SECS", "60"))
MEASURE = int(os.getenv("MEASURE_SECS", "300"))
COOLDOWN = int(os.getenv("COOLDOWN_SECS", "60"))
QUERY_TIMEOUT_S = int(os.getenv("QUERY_TIMEOUT_S", "120"))

CSV_COLUMNS = ["timestamp_epoch", "engine", "profile", "query_id", "concurrency", "run_number",
               "throughput_qps", "latency_p50_ms", "latency_p95_ms", "latency_p99_ms",
               "cpu_throttled_seconds", "max_rss_mb", "disk_spill", "status"]
PROFILES = {"baseline": dict(cpus=4.0, mem_mb=4096, name="PROFILE_A_BASELINE"),
            "medium":   dict(cpus=2.0, mem_mb=2048, name="PROFILE_B_MEDIUM"),
            "severe":   dict(cpus=1.0, mem_mb=1024, name="PROFILE_C_SEVERE")}

MONGO_Q1 = [{"$unwind": "$items"}, {"$match": {"items.price": {"$gt": 50}}},
            {"$group": {"_id": {"country": "$customer.geo.country", "category": "$items.category"},
                        "total_revenue": {"$sum": {"$multiply": ["$items.qty", "$items.price"]}},
                        "avg_revenue": {"$avg": {"$multiply": ["$items.qty", "$items.price"]}},
                        "count": {"$sum": 1}}}]
MONGO_Q2 = [{"$match": {"payment.status": "completed", "timestamp": {"$gte": "2026-01-01T00:00:00Z"}}},
            {"$sort": {"payment.totals.final_total": -1}}, {"$limit": 1000},
            {"$project": {"order_id": 1, "customer.id": 1, "payment.totals.final_total": 1}}]
# SQL tal como el playbook (sin ORDER BY en Q1; cast ::timestamptz en Q2). Ruta real: payment.totals.final_total
PG_Q1 = """SELECT data->'customer'->'geo'->>'country' AS country, item->>'category' AS category,
 SUM((item->>'qty')::numeric * (item->>'price')::numeric) AS total_revenue,
 AVG((item->>'qty')::numeric * (item->>'price')::numeric) AS avg_revenue, COUNT(*) AS count
FROM orders, jsonb_array_elements(data->'items') AS item
WHERE (item->>'price')::numeric > 50 GROUP BY 1, 2;"""
PG_Q2 = """SELECT data->>'order_id' AS order_id, data->'customer'->>'id' AS customer_id,
 (data->'payment'->'totals'->>'final_total')::numeric AS final_total
FROM orders WHERE data->'payment'->>'status' = 'completed'
 AND (data->>'timestamp')::timestamptz >= '2026-01-01 00:00:00Z'
ORDER BY (data->'payment'->'totals'->>'final_total')::numeric DESC LIMIT 1000;"""


# ----------------------------------------------------------------------------- utilidades docker / prometheus
def sh(cmd, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as e:
        return 1, "", str(e)

def docker_limits(container):
    rc, out, _ = sh(["docker", "inspect", "-f", "{{.HostConfig.NanoCpus}}|{{.HostConfig.Memory}}", container])
    if rc != 0 or "|" not in out:
        return None
    nano, mem = out.split("|")
    return dict(cpus=int(nano) / 1e9, mem_mb=int(mem) / 1024 / 1024)

def docker_state(container):
    rc, out, _ = sh(["docker", "inspect", "-f", "{{.State.OOMKilled}}|{{.RestartCount}}", container])
    if rc != 0 or "|" not in out:
        return None
    o, r = out.split("|")
    return dict(oom_flag=(o == "true"), restarts=int(r))

def cgroup_oom_kills(container):
    rc, out, _ = sh(["docker", "exec", container, "cat", "/sys/fs/cgroup/memory.events"])
    m = re.search(r"oom_kill\s+(\d+)", out) if rc == 0 else None
    return int(m.group(1)) if m else None

def flush_cache(container):
    cmds = [["docker", "exec", container, "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"],
            ["docker", "run", "--rm", "--privileged", "alpine", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"]]
    for c in cmds:
        rc, _, _ = sh(c, 60)
        if rc == 0:
            return True
    return False

def prom(q, at=None):
    try:
        p = {"query": q}
        if at:
            p["time"] = at
        d = requests.get(f"{PROM}/api/v1/query", params=p, timeout=10).json()
        if d["status"] == "success" and d["data"]["result"]:
            return float(d["data"]["result"][0]["value"][1])
    except Exception:
        pass
    return None


# ----------------------------------------------------------------------------- motores
def _spill_sum(o):
    t = 0
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, (int, float)) and "spill" in k.lower():
                t += v
            elif isinstance(v, dict):
                t += _spill_sum(v)
    return t

class MongoEng:
    name = "mongodb"
    def __init__(self, qid, variant, conc):
        self.qid, self.variant = qid, variant
        self.client = MongoClient(MONGO_URI, maxPoolSize=conc + 5, serverSelectionTimeoutMS=10000,
                                  socketTimeoutMS=(QUERY_TIMEOUT_S + 30) * 1000)
        self.col = self.client["benchmark"]["orders"]
    def ready(self):
        self.client.admin.command("ping")
    def count(self):
        return self.col.estimated_document_count()
    def settings(self):
        ss = self.client.admin.command("serverStatus")
        return {"version": self.client.server_info().get("version"),
                "wt_cache_max_bytes": ss.get("wiredTiger", {}).get("cache", {}).get("maximum bytes configured")}
    def counters(self):
        return {"spill": _spill_sum(self.client.admin.command("serverStatus").get("metrics", {}))}
    def worker_ctx(self):
        return None
    def run(self, ctx):
        pipe = MONGO_Q1 if self.qid == "Q1" else MONGO_Q2
        disk = True if self.qid == "Q1" else self.variant["allow_disk_use"]
        try:
            list(self.col.aggregate(pipe, allowDiskUse=disk, maxTimeMS=QUERY_TIMEOUT_S * 1000))
            return "ok", ""
        except ExecutionTimeout:
            return "timeout", ""
        except OperationFailure as e:
            if e.code == 292:       # QueryExceededMemoryLimitNoDiskUseAllowed
                return "memlimit", str(e)[:120]
            return "error", str(e)[:120]
    def close(self):
        self.client.close()

class PgEng:
    name = "postgresql"
    def __init__(self, qid, variant, conc):
        self.qid, self.variant = qid, variant
        opts = f"-c statement_timeout={QUERY_TIMEOUT_S * 1000}"
        if qid == "Q2":
            opts += f" -c work_mem={variant['work_mem']}"
        self.opts = opts
    def _conn(self, with_opts=True):
        c = psycopg2.connect(**PG, options=self.opts if with_opts else "")
        c.autocommit = True
        return c
    def ready(self):
        self._conn(False).close()
    def count(self):
        c = self._conn(False); cur = c.cursor(); cur.execute("SELECT count(*) FROM orders"); n = cur.fetchone()[0]; c.close(); return n
    def settings(self):
        c = self._conn(False); cur = c.cursor()
        cur.execute("SELECT name, setting FROM pg_settings WHERE name IN "
                    "('server_version','work_mem','shared_buffers','max_parallel_workers_per_gather','max_connections')")
        s = dict(cur.fetchall()); c.close(); return s
    def counters(self):
        time.sleep(2)  # las estadísticas de PG se vuelcan con retraso
        c = self._conn(False); cur = c.cursor()
        cur.execute("SELECT temp_files, temp_bytes FROM pg_stat_database WHERE datname = current_database()")
        tf, tb = cur.fetchone(); c.close()
        return {"temp_files": tf, "temp_bytes": tb}
    def worker_ctx(self):
        return {"conn": self._conn()}
    def run(self, ctx):
        sql = PG_Q1 if self.qid == "Q1" else PG_Q2
        try:
            cur = ctx["conn"].cursor(); cur.execute(sql); cur.fetchall(); cur.close()
            return "ok", ""
        except pg_errors.QueryCanceled:
            return "timeout", ""
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
            try: ctx["conn"] = self._conn()
            except Exception: pass
            return "error", "conexion: " + str(e)[:100]
        except Exception as e:
            return "error", str(e)[:120]
    def close(self):
        pass


# ----------------------------------------------------------------------------- una corrida
def wait_ready(eng, tries=90):
    for _ in range(tries):
        try:
            eng.ready(); return True
        except Exception:
            time.sleep(2)
    return False

def load_phase(eng, conc):
    """Los hilos corren de forma continua durante warmup+medición; al terminar se espera a que drenen (hay timeout por consulta)."""
    samples, stop = [], threading.Event()
    def worker():
        ctx = None
        try: ctx = eng.worker_ctx()
        except Exception as e: samples.append((time.time(), 0.0, "error", "ctx: " + str(e)[:80]))
        while not stop.is_set():
            t0 = time.perf_counter()
            try: kind, msg = eng.run(ctx)
            except Exception as e: kind, msg = "error", str(e)[:120]
            samples.append((time.time(), (time.perf_counter() - t0) * 1000, kind, msg))
            if kind == "error": time.sleep(1)
    ths = [threading.Thread(target=worker, daemon=True) for _ in range(conc)]
    for t in ths: t.start()
    time.sleep(WARMUP)
    t_ms = time.time()
    time.sleep(MEASURE)
    t_me = time.time()
    stop.set()
    deadline = time.time() + QUERY_TIMEOUT_S + 20
    for t in ths: t.join(max(0.1, deadline - time.time()))
    return samples, t_ms, t_me, sum(t.is_alive() for t in ths)

def run_cell(eng_name, profile, qid, variant, vlabel, conc, run_no, out, expected_docs, need_tel):
    P = PROFILES[profile]; cont = CONTAINERS[eng_name]
    qfull = qid + vlabel
    print(f"\n=== {eng_name} | {P['name']} | {qfull} | c={conc} | run={run_no}")
    eng = (MongoEng if eng_name == "mongodb" else PgEng)(qid, variant, conc)
    det = {"engine": eng_name, "profile": P["name"], "query_id": qfull, "concurrency": conc, "run_number": run_no,
           "timeouts_s": dict(warmup=WARMUP, measure=MEASURE, cooldown=COOLDOWN, query_timeout=QUERY_TIMEOUT_S)}
    def fail(msg, status="error"):
        print("  ✗", msg); det["error"] = msg
        write_row(out, dict(timestamp_epoch=int(time.time()), engine=eng_name, profile=P["name"], query_id=qfull,
                            concurrency=conc, run_number=run_no, throughput_qps="", latency_p50_ms="", latency_p95_ms="",
                            latency_p99_ms="", cpu_throttled_seconds="", max_rss_mb="", disk_spill="", status=status), det)
    if not wait_ready(eng): return fail("el motor no responde")
    lim = docker_limits(cont); det["docker_limits_real"] = lim
    if not lim or abs(lim["cpus"] - P["cpus"]) > 0.01 or abs(lim["mem_mb"] - P["mem_mb"]) > 1:
        return fail(f"límites reales {lim} != perfil {P['cpus']} CPU / {P['mem_mb']} MB (¿docker-compose v1 ignora 'deploy'?)")
    n = eng.count(); det["docs"] = n
    if n != expected_docs: return fail(f"dataset incompleto: {n} != {expected_docs}")
    det["settings"] = eng.settings()
    det["cache_flush_ok"] = flush_cache(cont)
    if not det["cache_flush_ok"]: print("  ! no se pudo vaciar la caché (queda registrado)")
    st0, k0, c0 = docker_state(cont), cgroup_oom_kills(cont), eng.counters()
    samples, t_ms, t_me, alive = load_phase(eng, conc)
    c1, st1, k1 = eng.counters(), docker_state(cont), cgroup_oom_kills(cont)
    print(f"  cooldown {COOLDOWN}s"); time.sleep(COOLDOWN)

    oom = bool((st1 and st0 and (st1["restarts"] > st0["restarts"] or st1["oom_flag"])) or
               (k0 is not None and k1 is not None and k1 > k0) or (k0 is not None and k1 is None))
    spill_delta = (c1["spill"] - c0["spill"]) if eng_name == "mongodb" else c1["temp_files"] - c0["temp_files"]
    win = [s for s in samples if t_ms <= s[0] <= t_me]
    lat = [s[1] for s in win if s[2] == "ok"]
    n_to = sum(s[2] == "timeout" for s in win); n_mem = sum(s[2] == "memlimit" for s in win)
    n_err = sum(s[2] == "error" for s in win)
    errs = sorted({s[3] for s in samples if s[2] in ("error", "memlimit") and s[3]})[:5]
    disk_spill = spill_delta > 0 or n_mem > 0
    # telemetría real (delta de throttling y CPU usage en la ventana; máximo de RSS en la ventana)
    thr = rss = cpu_use = None
    a, b = prom(f'container_cpu_cfs_throttled_seconds_total{{name="{cont}"}}', t_ms), \
           prom(f'container_cpu_cfs_throttled_seconds_total{{name="{cont}"}}', t_me)
    if a is not None and b is not None and b >= a: thr = round(b - a, 3)
    ca, cb = prom(f'container_cpu_usage_seconds_total{{name="{cont}"}}', t_ms), \
             prom(f'container_cpu_usage_seconds_total{{name="{cont}"}}', t_me)
    if ca is not None and cb is not None and cb >= ca: cpu_use = round(cb - ca, 3)
    r = prom(f'max_over_time(container_memory_rss{{name="{cont}"}}[{int(t_me - t_ms)}s])', t_me)
    if r is not None: rss = round(r / 1048576, 2)
    if need_tel and (thr is None or rss is None): print("  ! telemetría de Prometheus incompleta (celdas vacías)")

    n_ok = len(lat); span = t_me - t_ms
    status = "oom" if oom else ("timeout" if n_ok == 0 and (n_to or n_mem) else ("error" if n_ok == 0 else ("spill" if disk_spill else "ok")))
    fmt = lambda q: round(float(np.percentile(lat, q)), 2) if lat else ""
    det.update(dict(n_ok=n_ok, n_timeout=n_to, n_memlimit=n_mem, n_error=n_err, sample_errors=errs,
                    threads_alive_after_drain=alive, oom_kill_delta=None if (k0 is None or k1 is None) else k1 - k0,
                    spill_delta=spill_delta, cpu_usage_seconds=cpu_use, restarts=(st0, st1),
                    percentiles_reliable=n_ok >= 100, window_s=round(span, 1)))
    write_row(out, dict(timestamp_epoch=int(t_ms), engine=eng_name, profile=P["name"], query_id=qfull, concurrency=conc,
                        run_number=run_no, throughput_qps=round(n_ok / span, 3), latency_p50_ms=fmt(50),
                        latency_p95_ms=fmt(95), latency_p99_ms=fmt(99),
                        cpu_throttled_seconds="" if thr is None else thr, max_rss_mb="" if rss is None else rss,
                        disk_spill=disk_spill, status=status), det)
    print(f"  {status}: ok={n_ok} timeout={n_to} err={n_err} memlimit={n_mem} qps={n_ok/span:.3f} p95={fmt(95)} rss={rss} thr={thr} cpu={cpu_use} spill={disk_spill}")
    eng.close()
    if oom: wait_ready(eng)

def write_row(path, row, det):
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        if new: w.writeheader()
        w.writerow(row)
    with open(p.with_name(p.stem + "_details.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(det, default=str) + "\n")


# ----------------------------------------------------------------------------- planes de ejecución reales
def capture_explain(outdir):
    d = Path(outdir); d.mkdir(parents=True, exist_ok=True)
    try:
        col = MongoClient(MONGO_URI)["benchmark"]
        for q, pipe in (("q1", MONGO_Q1), ("q2", MONGO_Q2)):
            r = col.command({"explain": {"aggregate": "orders", "pipeline": pipe, "cursor": {}, "allowDiskUse": True},
                             "verbosity": "executionStats"})
            (d / f"mongo_explain_{q}.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
    except Exception as e: print("explain mongo:", e)
    try:
        c = psycopg2.connect(**PG); c.autocommit = True; cur = c.cursor()
        for name, sql, wm in (("q1", PG_Q1, None), ("q2_4MB", PG_Q2, "4MB"), ("q2_64MB", PG_Q2, "64MB")):
            if wm: cur.execute(f"SET work_mem='{wm}'")
            cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql)
            (d / f"pg_explain_{name}.txt").write_text("\n".join(r[0] for r in cur.fetchall()), encoding="utf-8")
    except Exception as e: print("explain pg:", e)


def main():
    global WARMUP, MEASURE, COOLDOWN, QUERY_TIMEOUT_S
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True, choices=PROFILES)
    ap.add_argument("--engine", choices=CONTAINERS); ap.add_argument("--query", choices=["Q1", "Q2"])
    ap.add_argument("--concurrency", type=int, nargs="+", default=[1, 10, 50])
    ap.add_argument("--runs", type=int, default=3); ap.add_argument("--run-numbers", type=int, nargs="+")
    ap.add_argument("--warmup", type=int); ap.add_argument("--measure", type=int); ap.add_argument("--cooldown", type=int)
    ap.add_argument("--timeout", type=int, help="timeout por consulta (s)")
    ap.add_argument("--expected-docs", type=int, default=500000)
    ap.add_argument("--allow-missing-telemetry", action="store_true")
    ap.add_argument("--explain-dir"); ap.add_argument("--output", default="results/measurements.csv")
    a = ap.parse_args()
    WARMUP = a.warmup if a.warmup is not None else WARMUP
    MEASURE = a.measure or MEASURE; COOLDOWN = a.cooldown if a.cooldown is not None else COOLDOWN
    QUERY_TIMEOUT_S = a.timeout or QUERY_TIMEOUT_S
    runs = a.run_numbers or list(range(1, a.runs + 1))

    if not a.allow_missing_telemetry:
        for e, c in CONTAINERS.items():
            if prom(f'container_memory_rss{{name="{c}"}}') is None:
                sys.exit(f"Prometheus/cAdvisor no devuelve métricas para name=\"{c}\". Corrige la telemetría "
                         f"(o usa --allow-missing-telemetry y declara en el reporte que faltan RSS/throttling).")
    if a.explain_dir: capture_explain(a.explain_dir)

    cells = []
    for eng in ("mongodb", "postgresql"):
        if a.engine and eng != a.engine: continue
        for qid in ("Q1", "Q2"):
            if a.query and qid != a.query: continue
            if qid == "Q1": variants = [({}, "")]
            elif eng == "mongodb": variants = [({"allow_disk_use": False}, "_nodisk"), ({"allow_disk_use": True}, "_disk")]
            else: variants = [({"work_mem": "4MB"}, "_4MB"), ({"work_mem": "64MB"}, "_64MB")]
            for v, lab in variants:
                for c in a.concurrency:
                    for r in runs: cells.append((eng, qid, v, lab, c, r))
    done = set()
    if Path(a.output).exists():
        with open(a.output, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["status"] != "error": done.add((r["engine"], r["query_id"], int(r["concurrency"]), int(r["run_number"])))
    per = WARMUP + MEASURE + COOLDOWN + 20
    print(f"{len(cells)} corridas, ~{len(cells) * per / 3600:.1f} h  (warmup {WARMUP}s, medición {MEASURE}s, cooldown {COOLDOWN}s)")
    for eng, qid, v, lab, c, r in cells:
        if (eng, qid + lab, c, r) in done: continue
        run_cell(eng, a.profile, qid, v, lab, c, r, a.output, a.expected_docs, not a.allow_missing_telemetry)

if __name__ == "__main__":
    main()
