#!/usr/bin/env python3
"""Valida un CSV de mediciones contra el playbook §8.2 y detecta datos no medidos. Uso: python validate_csv.py results/measurements_consolidated.csv --measure 300"""
import argparse, sys
import pandas as pd

COLS = ["timestamp_epoch","engine","profile","query_id","concurrency","run_number","throughput_qps","latency_p50_ms",
        "latency_p95_ms","latency_p99_ms","cpu_throttled_seconds","max_rss_mb","disk_spill","status"]
ap = argparse.ArgumentParser(); ap.add_argument("csv"); ap.add_argument("--measure", type=float, default=300)
a = ap.parse_args()
df = pd.read_csv(a.csv); bad = []
if list(df.columns) != COLS: bad.append(f"Encabezado distinto al playbook: {list(df.columns)}")
if not set(df.status) <= {"ok","spill","oom","timeout","error"}: bad.append(f"status no permitidos: {set(df.status)}")
if ((df.latency_p95_ms == 155000) | (df.latency_p99_ms == 180000) | (df.cpu_throttled_seconds == 285)).any():
    bad.append("Hay valores centinela (155000/180000/285): no son mediciones.")
d = df.sort_values("timestamp_epoch").timestamp_epoch.diff().dropna()
if len(d) > 5 and d.nunique() == 1: bad.append(f"Todas las separaciones de timestamp son idénticas ({d.iloc[0]} s): timestamps no medidos.")
z = df[(df.status.isin(["ok","spill"])) & ((df.latency_p95_ms == 0) | df.latency_p95_ms.isna())]
if len(z): bad.append(f"{len(z)} filas ok/spill sin latencia válida (ceros o vacíos).")
nz = df[df.status.isin(["timeout","error"]) & (df.latency_p95_ms.notna()) & (df.latency_p95_ms != 0)]
if len(nz): bad.append(f"{len(nz)} filas timeout/error con latencia (deben ir vacías).")
ok = df[df.status.isin(["ok","spill","oom"]) & (df.throughput_qps > 0) & df.latency_p50_ms.notna()].copy()
ok["n"] = ok.throughput_qps * a.measure
ok["max_n"] = 1.25 * ok.concurrency * a.measure / (ok.latency_p50_ms / 1000) + ok.concurrency
imp = ok[ok.n > ok.max_n]
if len(imp): bad.append(f"{len(imp)} filas violan la ley de Little (más consultas completadas de las posibles):\n" +
                        imp[["engine","profile","query_id","concurrency","run_number","throughput_qps","latency_p50_ms"]].to_string())
g = df.groupby(["engine","profile","query_id","concurrency"]).size()
print(f"Filas: {len(df)} | celdas: {len(g)} | repeticiones por celda (min/max): {g.min()}/{g.max()}")
print(df.status.value_counts().to_dict())
print("RESULTADO:", "VÁLIDO" if not bad else "INVÁLIDO"); [print(" -", b) for b in bad]
sys.exit(1 if bad else 0)
