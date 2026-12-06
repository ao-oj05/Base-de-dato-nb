#!/usr/bin/env python3
"""
analysis/make_spill_oom_log.py
Genera results/logs/spill_oom_evidence.log exclusivamente con datos reales
leídos de results/results_*_details.jsonl y results/measurements_consolidated.csv.
"""
import glob, json
from pathlib import Path
import pandas as pd

base = Path(__file__).resolve().parent.parent
res_dir = base / "results"
out_log = res_dir / "logs" / "spill_oom_evidence.log"
out_log.parent.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(res_dir / "measurements_consolidated.csv")
status_counts = df["status"].value_counts().to_dict()

events = []
total_details = 0
for f in sorted(glob.glob(str(res_dir / "results_*_details.jsonl"))):
    with open(f, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            total_details += 1
            r = json.loads(line)
            spill = r.get("spill_delta") or 0
            oom = r.get("oom_kill_delta")
            memlim = r.get("n_memlimit") or 0
            if spill > 0 or (oom is not None and oom != 0) or memlim > 0:
                events.append((Path(f).name, r))

lines = [
    "=== EVIDENCIA REAL DE SPILL / OOM (desde results/*_details.jsonl y measurements_consolidated.csv) ===",
    f"Registros *_details.jsonl analizados: {total_details}",
    f"Filas en measurements_consolidated.csv: {len(df)}",
    f"Conteo por status en measurements_consolidated.csv: {status_counts}",
    f"Eventos con spill_delta > 0, oom_kill_delta != 0 o n_memlimit > 0: {len(events)}",
    "",
]
for fname, r in events:
    lines.append(
        f"[{fname}] {r['engine']} | {r['profile']} | {r['query_id']} | c={r['concurrency']} | run={r['run_number']} | "
        f"n_ok={r.get('n_ok')} | spill_delta={r.get('spill_delta')} | oom_kill_delta={r.get('oom_kill_delta')} | "
        f"n_memlimit={r.get('n_memlimit')} | restarts={r.get('restarts')}"
    )

out_log.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"[OK] Generado {out_log} ({len(events)} eventos)")
