#!/usr/bin/env python3
"""
compute_m3.py — Cálculo de la métrica M3: huella de CPU y memoria por cada 1,000 documentos procesados.
Reglas (HANDOFF_PARA_IA.md):
  * CPU = container_cpu_usage_seconds_total (delta en *_details.jsonl) / (n_ok * docs_escaneados / 1000)
  * Memoria = max_rss_mb (solo con c=1) / (docs_escaneados / 1000), aclarando que RSS de WiredTiger vs PG no es comparable.
  * Nunca divide throttling ni RSS constante entre 500.
"""
import argparse, glob, json
from pathlib import Path
import numpy as np
import pandas as pd

def load_details(pattern: str) -> pd.DataFrame:
    rows = []
    for f in sorted(glob.glob(pattern)):
        if "piloto" in Path(f).name:
            continue
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    rows.append(json.loads(line))
    return pd.DataFrame(rows)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="results/measurements_consolidated.csv")
    ap.add_argument("--details-glob", default="results/*_details.jsonl")
    ap.add_argument("--output-dir", default="analysis/output")
    ap.add_argument("--docs-q1", type=int, default=500000, help="Documentos escaneados en Q1 (COLLSCAN / Parallel Seq Scan)")
    ap.add_argument("--docs-q2-mongo", type=int, default=250353, help="Documentos examinados en Q2 MongoDB (IXSCAN timestamp >= 2026-01-01)")
    ap.add_argument("--docs-q2-pg", type=int, default=500000, help="Documentos escaneados en Q2 PostgreSQL (Parallel Seq Scan)")
    a = ap.parse_args()

    out_dir = Path(a.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(a.csv)
    det = load_details(a.details_glob)
    if det.empty:
        raise SystemExit("No se encontraron archivos *_details.jsonl para calcular M3.")

    key = ["engine", "profile", "query_id", "concurrency", "run_number"]
    det = det.drop_duplicates(subset=key, keep="last")
    m = df.merge(det[key + ["n_ok", "cpu_usage_seconds", "percentiles_reliable"]], on=key, how="left")

    def docs_scanned(row):
        if str(row["query_id"]).startswith("Q1"):
            return a.docs_q1
        return a.docs_q2_mongo if row["engine"] == "mongodb" else a.docs_q2_pg

    m["docs_per_query"] = m.apply(docs_scanned, axis=1)
    m["docs_processed"] = m["n_ok"].fillna(0) * m["docs_per_query"]
    valid_cpu = (m["n_ok"] >= 3) & m["cpu_usage_seconds"].notna() & (m["cpu_usage_seconds"] > 0)
    m["cpu_s_per_1k_docs"] = np.where(valid_cpu, m["cpu_usage_seconds"] / (m["docs_processed"] / 1000.0), np.nan)
    m["cpu_s_per_query"] = np.where(valid_cpu, m["cpu_usage_seconds"] / m["n_ok"], np.nan)
    m["rss_mb_per_1k_docs_c1"] = np.where(
        (m["concurrency"] == 1) & m["max_rss_mb"].notna(),
        m["max_rss_mb"] / (m["docs_per_query"] / 1000.0),
        np.nan,
    )

    m.to_csv(out_dir / "m3_huella_detalle.csv", index=False)

    agg = m.groupby(["engine", "profile", "query_id", "concurrency"]).agg(
        runs=("run_number", "count"),
        n_ok_med=("n_ok", "median"),
        docs_per_query=("docs_per_query", "first"),
        cpu_s_query_med=("cpu_s_per_query", "median"),
        cpu_s_1k_med=("cpu_s_per_1k_docs", "median"),
        cpu_s_1k_min=("cpu_s_per_1k_docs", "min"),
        cpu_s_1k_max=("cpu_s_per_1k_docs", "max"),
        rss_1k_c1_med=("rss_mb_per_1k_docs_c1", "median"),
    ).round(4).reset_index()

    agg.to_csv(out_dir / "m3_huella.csv", index=False)
    md = agg.to_markdown(index=False)
    (out_dir / "m3_huella.md").write_text(md + "\n", encoding="utf-8")
    print(f"[OK] M3 guardado en {out_dir / 'm3_huella.csv'} y {out_dir / 'm3_huella.md'}")

if __name__ == "__main__":
    main()
