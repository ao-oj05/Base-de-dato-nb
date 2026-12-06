#!/usr/bin/env python3
"""
analysis/report_generator.py
Generador de tablas por celda (mediana y min-max) y análisis gráfico (5 figuras PNG)
siguiendo las reglas de HANDOFF_PARA_IA.md.
"""
import argparse, glob, json, os, sys
from pathlib import Path

os.environ["PYTHONIOENCODING"] = "utf-8"
os.environ["PYTHONUTF8"] = "1"
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

COLORS = {"mongodb": "#13AA52", "postgresql": "#336791"}
PROFILE_ORDER = ["PROFILE_A_BASELINE", "PROFILE_B_MEDIUM", "PROFILE_C_SEVERE"]
PROFILE_SHORT = {"PROFILE_A_BASELINE": "baseline", "PROFILE_B_MEDIUM": "medium", "PROFILE_C_SEVERE": "severe"}
QUERY_LABELS = {"Q1": "Q1 – Unwind/Filter/Group", "Q2": "Q2 – Massive Sort Top-K"}

sns.set_theme(style="whitegrid", palette="muted", font_scale=1.05)
plt.rcParams.update({"figure.dpi": 150, "savefig.dpi": 150, "figure.facecolor": "white", "axes.facecolor": "#f8f9fa"})


def load_details_map(csv_path: Path) -> pd.DataFrame:
    rows = []
    for f in sorted(glob.glob(str(csv_path.parent / "*_details.jsonl"))):
        if "piloto" in Path(f).name:
            continue
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    rows.append(json.loads(line))
    if not rows:
        return pd.DataFrame()
    det = pd.DataFrame(rows)
    key = ["engine", "profile", "query_id", "concurrency", "run_number"]
    return det.drop_duplicates(subset=key, keep="last")


def load_data(csv_path: str) -> pd.DataFrame:
    p = Path(csv_path)
    df = pd.read_csv(p)
    df.columns = df.columns.str.strip().str.lower()
    df["profile_short"] = df["profile"].map(PROFILE_SHORT).fillna(df["profile"])
    df["query_base"] = df["query_id"].str[:2]
    # Solo corridas con consultas completadas entran a métricas de latencia/QPS
    df["valid_perf"] = df["status"].isin(["ok", "spill"]) & df["latency_p95_ms"].notna() & (df["throughput_qps"] > 0)
    for col in ["throughput_qps", "latency_p50_ms", "latency_p95_ms", "latency_p99_ms"]:
        df[f"{col}_valid"] = np.where(df["valid_perf"], df[col], np.nan)

    det = load_details_map(p)
    if not det.empty:
        key = ["engine", "profile", "query_id", "concurrency", "run_number"]
        cols = [c for c in ["n_ok", "n_timeout", "n_memlimit", "n_error", "spill_delta", "oom_kill_delta", "percentiles_reliable", "cpu_usage_seconds"] if c in det.columns]
        df = df.merge(det[key + cols], on=key, how="left")
        # Si cpu_usage_seconds == 0.0 en una corrida activa, hubo fallo de telemetría (no medir 0.00 como throttling real)
        tel_fail = df["cpu_usage_seconds"].notna() & (df["cpu_usage_seconds"] == 0.0)
        df["cpu_throttled_valid"] = np.where(tel_fail, np.nan, df["cpu_throttled_seconds"])
    else:
        df["n_ok"] = np.nan
        df["percentiles_reliable"] = np.nan
        df["cpu_throttled_valid"] = df["cpu_throttled_seconds"]
    return df


def export_tables(df: pd.DataFrame, out_dir: Path):
    def fmt_med_minmax(s):
        v = s.dropna()
        if v.empty:
            return "—"
        return f"{v.median():.2f} ({v.min():.2f}–{v.max():.2f})"

    rows = []
    for (eng, prof, qid, conc), g in df.groupby(["engine", "profile", "query_id", "concurrency"], sort=True):
        n_ok_total = int(g["n_ok"].fillna(0).sum()) if "n_ok" in g else 0
        rel = "Sí" if (n_ok_total >= 100) else "No (P99≈max)"
        rows.append({
            "Motor": eng,
            "Perfil": prof,
            "Query": qid,
            "Conc": conc,
            "Runs": len(g),
            "OK/Spill": int(g["valid_perf"].sum()),
            "QPS med (min-max)": fmt_med_minmax(g["throughput_qps_valid"]),
            "P50 ms med (min-max)": fmt_med_minmax(g["latency_p50_ms_valid"]),
            "P95 ms med (min-max)": fmt_med_minmax(g["latency_p95_ms_valid"]),
            "P99 ms med (min-max)": fmt_med_minmax(g["latency_p99_ms_valid"]),
            "Δ Throttling s med": fmt_med_minmax(g["cpu_throttled_valid"]),
            "Max RSS MB med": fmt_med_minmax(g["max_rss_mb"]),
            "P99 fiable": rel,
        })
    t_perf = pd.DataFrame(rows)
    (out_dir / "tabla_resultados_por_celda.md").write_text(t_perf.to_markdown(index=False) + "\n", encoding="utf-8")

    fail_rows = []
    for (eng, prof, qid, conc), g in df.groupby(["engine", "profile", "query_id", "concurrency"], sort=True):
        vc = g["status"].value_counts().to_dict()
        n = len(g)
        n_fail = vc.get("oom", 0) + vc.get("timeout", 0) + vc.get("error", 0)
        fail_rows.append({
            "Motor": eng,
            "Perfil": prof,
            "Query": qid,
            "Conc": conc,
            "Runs": n,
            "ok": vc.get("ok", 0),
            "spill": vc.get("spill", 0),
            "oom": vc.get("oom", 0),
            "timeout": vc.get("timeout", 0),
            "error": vc.get("error", 0),
            "Sin completar 90s (%)": round(100.0 * n_fail / n, 1),
            "spill_delta sum": int(g["spill_delta"].fillna(0).sum()) if "spill_delta" in g else 0,
            "oom_kill_delta sum": int(g["oom_kill_delta"].fillna(0).sum()) if "oom_kill_delta" in g else 0,
        })
    t_fail = pd.DataFrame(fail_rows)
    (out_dir / "tabla_fallos_spill_oom.md").write_text(t_fail.to_markdown(index=False) + "\n", encoding="utf-8")


def plot_p99_vs_concurrency(df: pd.DataFrame, out_dir: Path):
    fig, axes = plt.subplots(1, 3, figsize=(18, 6), sharey=False)
    fig.suptitle("Latencia P99 vs Concurrencia (Mediana y Min–Max; solo corridas completadas)", fontsize=15, fontweight="bold", y=1.02)
    for ax, prof, title in zip(axes, ["baseline", "medium", "severe"], ["Baseline (4 CPU / 4GB)", "Medium (2 CPU / 2GB)", "Severe (1 CPU / 1GB)"]):
        sub = df[df["profile_short"] == prof]
        for eng, color in COLORS.items():
            ed = sub[sub["engine"] == eng].dropna(subset=["latency_p99_ms_valid"])
            if ed.empty:
                continue
            agg = ed.groupby("concurrency")["latency_p99_ms_valid"].agg(med="median", mn="min", mx="max").reset_index()
            ax.errorbar(agg["concurrency"], agg["med"], yerr=[agg["med"] - agg["mn"], agg["mx"] - agg["med"]],
                        marker="o", linewidth=2, markersize=8, color=color, label=eng.capitalize(), capsize=5)
        ax.set_title(title, fontweight="bold")
        ax.set_xlabel("Concurrencia (clientes)")
        ax.set_ylabel("Latencia P99 (ms)")
        ax.set_xticks([1, 10, 50])
        ax.set_ylim(bottom=0)
        ax.legend()
        ax.grid(True, alpha=0.5)
    plt.tight_layout()
    plt.savefig(out_dir / "01_p99_vs_concurrency.png", bbox_inches="tight")
    plt.close()


def plot_throttling_vs_qps(df: pd.DataFrame, out_dir: Path):
    fig, ax = plt.subplots(figsize=(11, 6.5))
    fig.suptitle("CPU Throttling (Delta por Ventana) vs Throughput (QPS)", fontsize=14, fontweight="bold")
    markers = {"baseline": "o", "medium": "s", "severe": "^"}
    valid = df.dropna(subset=["cpu_throttled_valid", "throughput_qps_valid"])
    for eng, color in COLORS.items():
        for prof, marker in markers.items():
            sub = valid[(valid["engine"] == eng) & (valid["profile_short"] == prof)]
            if not sub.empty:
                ax.scatter(sub["throughput_qps_valid"], sub["cpu_throttled_valid"], c=color, marker=marker, s=80, alpha=0.8,
                           label=f"{eng.capitalize()} – {prof.capitalize()}")
    ax.set_xlabel("Throughput (QPS)")
    ax.set_ylabel("CPU Throttled (s / ventana)")
    ax.set_ylim(bottom=0)
    ax.legend(bbox_to_anchor=(1.02, 1), loc="upper left", fontsize=9)
    ax.grid(True, alpha=0.4)
    plt.tight_layout()
    plt.savefig(out_dir / "02_throttling_vs_qps.png", bbox_inches="tight")
    plt.close()


def plot_rss_curve(df: pd.DataFrame, out_dir: Path):
    fig, axes = plt.subplots(1, 2, figsize=(16, 6.5))
    fig.suptitle("Curva de Memoria RSS Máxima vs Concurrencia (WiredTiger vs PG RSS)", fontsize=14, fontweight="bold")
    linestyles = {"baseline": "-", "medium": "--", "severe": ":"}
    markers = {"baseline": "o", "medium": "s", "severe": "^"}
    for ax, q in zip(axes, ["Q1", "Q2"]):
        q_df = df[(df["query_base"] == q) & df["max_rss_mb"].notna()]
        for eng, color in COLORS.items():
            for prof in ["baseline", "medium", "severe"]:
                sub = q_df[(q_df["engine"] == eng) & (q_df["profile_short"] == prof)]
                if sub.empty:
                    continue
                agg = sub.groupby("concurrency")["max_rss_mb"].median().reset_index()
                ax.plot(agg["concurrency"], agg["max_rss_mb"], color=color, linestyle=linestyles[prof], marker=markers[prof],
                        linewidth=2, label=f"{eng.capitalize()} – {prof.capitalize()}")
        ax.set_title(QUERY_LABELS.get(q, q), fontweight="bold")
        ax.set_xticks([1, 10, 50])
        ax.set_xlabel("Concurrencia")
        ax.set_ylabel("Max RSS (MB)")
        ax.set_ylim(bottom=0)
        ax.legend(fontsize=8.5, ncol=2)
        ax.grid(True, alpha=0.4)
    plt.tight_layout()
    plt.savefig(out_dir / "03_rss_memory_curve.png", bbox_inches="tight")
    plt.close()


def plot_heatmap_p95(df: pd.DataFrame, out_dir: Path):
    fig, axes = plt.subplots(1, 2, figsize=(16, 6.5))
    fig.suptitle("Heatmap de Mediana P95 (ms) por Perfil × Concurrencia (sin mezclar fallos)", fontsize=14, fontweight="bold")
    for ax, q in zip(axes, ["Q1", "Q2"]):
        q_df = df[df["query_base"] == q].dropna(subset=["latency_p95_ms_valid"])
        if q_df.empty:
            continue
        piv = q_df.groupby(["profile_short", "concurrency", "engine"])["latency_p95_ms_valid"].median().unstack("engine")
        idx = [(p, c) for p in ["baseline", "medium", "severe"] for c in [1, 10, 50] if (p, c) in piv.index]
        piv = piv.reindex(idx)
        piv.index = [f"{p} c={c}" for p, c in piv.index]
        sns.heatmap(piv, ax=ax, annot=True, fmt=".0f", cmap="YlOrRd", linewidths=0.5, cbar_kws={"label": "P95 ms (mediana)"})
        ax.set_title(QUERY_LABELS.get(q, q), fontweight="bold")
        ax.set_xlabel("Motor")
        ax.set_ylabel("Perfil × Concurrencia")
    plt.tight_layout()
    plt.savefig(out_dir / "04_heatmap_p95_latency.png", bbox_inches="tight")
    plt.close()


def plot_spill_oom(df: pd.DataFrame, out_dir: Path):
    fig, axes = plt.subplots(1, 2, figsize=(16, 6), sharey=True)
    fig.suptitle("Separación de Eventos: Disk Spill Real vs Corridas Sin Completar (90 s)", fontsize=14, fontweight="bold")
    df_ev = df.copy()
    df_ev["es_spill"] = (df_ev["status"] == "spill").astype(int) * 100.0
    df_ev["es_incompleta"] = df_ev["status"].isin(["oom", "timeout", "error"]).astype(int) * 100.0
    for ax, col, title in zip(axes, ["es_spill", "es_incompleta"], ["% de corridas con Disk Spill (status=spill)", "% de corridas sin completar en 90 s (error/timeout/oom)"]):
        piv = df_ev.groupby(["profile_short", "concurrency", "engine"])[col].mean().unstack("engine").fillna(0)
        idx = [(p, c) for p in ["baseline", "medium", "severe"] for c in [1, 10, 50] if (p, c) in piv.index]
        piv = piv.reindex(idx)
        labels = [f"{p.capitalize()}\nc={c}" for p, c in piv.index]
        x = np.arange(len(labels))
        w = 0.36
        for i, eng in enumerate([e for e in ["mongodb", "postgresql"] if e in piv.columns]):
            bars = ax.bar(x + (i - 0.5) * w, piv[eng], w, label=eng.capitalize(), color=COLORS[eng], alpha=0.85)
            ax.bar_label(bars, fmt="%.0f%%", padding=2, fontsize=7.5)
        ax.set_title(title, fontweight="bold")
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=8.5)
        ax.set_ylim(0, 115)
        ax.legend()
        ax.grid(True, axis="y", alpha=0.4)
    axes[0].set_ylabel("% de corridas")
    plt.tight_layout()
    plt.savefig(out_dir / "05_disk_spill_detection.png", bbox_inches="tight")
    plt.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="results/measurements_consolidated.csv")
    ap.add_argument("--output-dir", default="analysis/output")
    a = ap.parse_args()
    out_dir = Path(a.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    df = load_data(a.input)
    export_tables(df, out_dir)
    plot_p99_vs_concurrency(df, out_dir)
    plot_throttling_vs_qps(df, out_dir)
    plot_rss_curve(df, out_dir)
    plot_heatmap_p95(df, out_dir)
    plot_spill_oom(df, out_dir)
    print(f"[OK] Tablas y 5 figuras generadas en {out_dir}")

if __name__ == "__main__":
    main()
