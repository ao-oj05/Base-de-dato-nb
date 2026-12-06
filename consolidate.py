#!/usr/bin/env python3
"""
consolidate.py — junta SOLO las pasadas completas (las 3 perfiles × 18 celdas, sin filas 'error') en results/measurements_consolidated.csv.
Las pasadas incompletas se mueven a results/parciales/ (no se descartan, pero no entran al análisis).
Escribe results/ALCANCE.txt (qué pasadas entraron) y results/measure_s.txt (ventana de medición real, para validate_csv.py).
Opciones: --is-complete N (código de salida 0 si la pasada N está completa) · --estimate-pass-hours (estima duración de una pasada)
"""
import argparse, glob, json, re, shutil, sys
from pathlib import Path
import numpy as np, pandas as pd

R = Path("results")
PROFILES = ["baseline", "medium", "severe"]
EXPECTED = {(e, q, c) for e, qs in {"mongodb": ["Q1", "Q2_disk", "Q2_nodisk"], "postgresql": ["Q1", "Q2_4MB", "Q2_64MB"]}.items()
            for q in qs for c in (1, 10, 50)}                                  # 18 celdas por perfil
KEY = ["engine", "profile", "query_id", "concurrency", "run_number"]

def pass_files():
    d = {}
    for f in glob.glob(str(R / "results_*_r*.csv")):
        m = re.search(r"results_(baseline|medium|severe)_r(\d+)\.csv$", f)
        if m: d.setdefault(int(m.group(2)), {})[m.group(1)] = Path(f)
    return d

def clean(df):
    df = df.copy(); df["_err"] = df.status.eq("error")
    return df.sort_values("_err", kind="stable").drop_duplicates(KEY, keep="first").drop(columns="_err")   # prefiere filas no-error

def complete(files):
    if set(files) != set(PROFILES): return False
    for p, f in files.items():
        df = clean(pd.read_csv(f)); df = df[df.status != "error"]
        if not EXPECTED <= set(zip(df.engine, df.query_id, df.concurrency)): return False
    return True

ap = argparse.ArgumentParser(); ap.add_argument("--is-complete", type=int); ap.add_argument("--estimate-pass-hours", action="store_true")
a = ap.parse_args(); P = pass_files()
if a.is_complete is not None: sys.exit(0 if complete(P.get(a.is_complete, {})) else 1)
if a.estimate_pass_hours:
    ts = [pd.read_csv(f).timestamp_epoch for r in sorted(P) if complete(P[r]) for f in P[r].values()]
    if not ts: print(3.0); sys.exit(0)           # sin referencia: estimación conservadora
    t = pd.concat(ts); print(round((t.max() - t.min()) / 3600 / max(1, sum(complete(P[r]) for r in P)) + 0.35, 2)); sys.exit(0)

(R / "parciales").mkdir(exist_ok=True); inc, exc, frames = [], [], []
for r in sorted(P):
    if complete(P[r]):
        inc.append(r); frames += [clean(pd.read_csv(f)) for f in P[r].values()]
    else:
        exc.append(r)
        for f in P[r].values():
            for g in (f, f.with_name(f.stem + "_details.jsonl")):
                if g.exists(): shutil.move(str(g), str(R / "parciales" / g.name))
if not frames: sys.exit("No hay ninguna pasada completa todavía.")
out = pd.concat(frames, ignore_index=True).sort_values("timestamp_epoch"); out.to_csv(R / "measurements_consolidated.csv", index=False)
w = [json.loads(l).get("window_s") for r in inc for p in PROFILES for l in open(R / f"results_{p}_r{r}_details.jsonl", encoding="utf-8") if l.strip()]
w = [x for x in w if x]; measure = int(round(np.median(w))) if w else 90
(R / "measure_s.txt").write_text(str(measure))
(R / "ALCANCE.txt").write_text(f"Pasadas completas incluidas: {inc}\nPasadas incompletas excluidas (archivos en results/parciales/): {exc}\n"
                               f"Filas consolidadas: {len(out)}\nVentana de medición real (s): {measure}\n", encoding="utf-8")
print(open(R / "ALCANCE.txt", encoding="utf-8").read())
