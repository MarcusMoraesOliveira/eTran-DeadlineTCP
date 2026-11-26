#!/usr/bin/env python3
"""
Paper-style figures for the DeadlineTCP deck (Phases 6-8), from the result
tables in the repo (no in-figure titles: the slide header is the caption).

  fig_policies.png   Phase 6 two classes: (a) urgent flows on time vs N, (b) goodput vs N
  fig_workloads.png  Phase 7/8 workloads: deadline miss ratio, 7 systems (phase8_v2)
  fig_web_cdf.png    Web workload: CDF of flow completion time, eTran vs Linux (phase8_v2)
  fig_timeline.png   two classes N = 4: delivered rate per flow over time (phase8_v2, run 1)

Sources: eTran/tcp_app/phase6{,_d2tcp,_hybrid}_results, eTran/tcp_app/phase8_results,
slides/data/ts_p8_twoclass_N4_run1.csv (extracted from ~/phase8_results/phase8_v2).
Colors: one fixed categorical slot per system (palette validated for CVD / normal vision;
bars carry value labels, every figure has a legend).
"""
import csv
import os
import re
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
APP = os.path.join(REPO, "eTran", "tcp_app")
OUT = os.path.join(HERE, "figures")

SYSTEMS = ["etran", "modes", "d2tcp", "hybrid", "cubic", "bbr", "dctcp"]
LABEL = {"etran": "eTran (sem prazo)", "modes": "DeadlineTCP modos", "d2tcp": "DeadlineTCP D²TCP",
         "hybrid": "DeadlineTCP híbrido", "cubic": "Linux Cubic", "bbr": "Linux BBR", "dctcp": "Linux DCTCP"}
COLOR = dict(zip(SYSTEMS, ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]))
INK, INK2, GRID = "#191919", "#555555", "#e6e6e6"
URGENT, SLACK = "#257de0", "#f47230"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 12, "axes.labelsize": 12, "xtick.labelsize": 11, "ytick.labelsize": 11,
    "axes.edgecolor": "#9e9e9e", "axes.linewidth": 0.8, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.7,
    "axes.axisbelow": True, "legend.frameon": False, "legend.fontsize": 10.5, "lines.linewidth": 2,
    "savefig.dpi": 220, "savefig.bbox": "tight", "savefig.pad_inches": 0.05,
})


def rows(path):
    return list(csv.DictReader(open(path)))


def panel(ax, letter):
    ax.text(-0.02, 1.04, f"({letter})", transform=ax.transAxes, fontsize=13, fontweight="bold", color=INK, ha="right")


def save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    fig.savefig(os.path.join(OUT, f"{name}.png"))
    plt.close(fig)
    print("wrote", name)


def fig_policies():
    """Phase 6 two classes: urgent flows on time and goodput vs N, per policy"""
    src = {"etran": ("baseline", f"{APP}/phase6_results"), "modes": ("twoclass", f"{APP}/phase6_results"),
           "d2tcp": ("twoclass", f"{APP}/phase6_d2tcp_results"), "hybrid": ("twoclass", f"{APP}/phase6_hybrid_results")}
    deadlines = {(int(r["N"]), int(r["flow"])): int(r["deadline_us"])
                 for r in rows(f"{APP}/phase6_results/flows.csv") if r["config"] == "twoclass"}
    ns = [2, 4, 8, 16]
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 3.9))
    for s, (cfg, d) in src.items():
        fl = rows(f"{d}/flows.csv")
        on_time = []
        for n in ns:
            u = [r for r in fl if r["config"] == cfg and int(r["N"]) == n and int(r["flow"]) < n // 2]
            met = sum(r["completed"] == "1" and r["fct_us"] != "" and int(r["fct_us"]) <= deadlines[(n, int(r["flow"]))] for r in u)
            on_time.append(100 * met / len(u))
        a.plot(ns, on_time, color=COLOR[s], marker="o", markersize=8, markeredgecolor="white", markeredgewidth=1.5, label=LABEL[s])
        sm = {int(r["N"]): r for r in rows(f"{d}/summary.csv")
              if r["config"] == ("baseline vs twoclass" if cfg == "baseline" else "twoclass")}
        b.plot(ns, [float(sm[n]["goodput_Gbps"]) for n in ns], color=COLOR[s], marker="o", markersize=8,
               markeredgecolor="white", markeredgewidth=1.5, label=LABEL[s])
    for ax in (a, b):
        ax.set_xscale("log", base=2)
        ax.set_xticks(ns)
        ax.set_xticklabels([str(n) for n in ns])
        ax.set_xlabel("fluxos concorrentes (N)")
        ax.minorticks_off()
    a.set_ylim(-4, 104)
    a.set_ylabel("fluxos urgentes no prazo (%)")
    b.set_ylim(0, 6.5)
    b.set_ylabel("goodput (Gb/s)")
    panel(a, "a")
    panel(b, "b")
    b.legend(loc="center left", bbox_to_anchor=(1.02, 0.5))
    fig.tight_layout()
    save(fig, "fig_policies")


def fig_workloads():
    sm = {(r["workload"], r["system"]): r for r in rows(f"{APP}/phase8_results/summary.csv")}
    wls = ["rpc", "web", "bulk"]
    names = {"rpc": "RPC\n1000 fluxos, 2–32 KB", "web": "Web\n300 fluxos, 6 KB–20 MB", "bulk": "Bulk\n20 fluxos, 11–48 MB"}
    w = 0.8 / len(SYSTEMS)
    fig, ax = plt.subplots(figsize=(11, 3.9))
    for j, s in enumerate(SYSTEMS):
        xs = [i - 0.4 + w * (j + 0.5) for i in range(len(wls))]
        ys = [100 * float(sm[(wl, s)]["miss_ratio"]) for wl in wls]
        bars = ax.bar(xs, ys, width=w * 0.86, color=COLOR[s], label=LABEL[s])
        for bar, y in zip(bars, ys):
            ax.annotate(f"{y:.0f}", (bar.get_x() + bar.get_width() / 2, y), xytext=(0, 2), textcoords="offset points",
                        ha="center", va="bottom", fontsize=8.5, color=INK2)
    ax.set_xticks(range(len(wls)))
    ax.set_xticklabels([names[w_] for w_ in wls])
    ax.set_ylabel("prazos perdidos (%)")
    ax.set_ylim(0, 100)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    fig.tight_layout()
    save(fig, "fig_workloads")


def fig_web_cdf():
    fl = [r for r in rows(f"{APP}/phase8_results/flows.csv") if r["workload"] == "web" and r["completed"] == "1"]
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 3.9), sharey=True)
    for s in ["etran", "hybrid", "cubic", "bbr", "dctcp"]:
        v = sorted(int(r["fct_us"]) / 1000 for r in fl if r["system"] == s)
        small = sorted(int(r["fct_us"]) / 1000 for r in fl if r["system"] == s and int(r["size"]) < 100_000)
        for ax, data in ((a, v), (b, small)):
            ax.plot(data, [100 * (i + 1) / len(data) for i in range(len(data))], color=COLOR[s], label=LABEL[s],
                    drawstyle="steps-post")
    for ax, t in ((a, "todos os fluxos"), (b, "fluxos < 100 KB")):
        ax.set_xscale("log")
        ax.set_xlabel(f"tempo de conclusão (ms, log) · {t}")
        ax.set_ylim(0, 100)
    a.set_ylabel("fluxos (%)")
    panel(a, "a")
    panel(b, "b")
    b.legend(loc="center left", bbox_to_anchor=(1.02, 0.5))
    fig.tight_layout()
    save(fig, "fig_web_cdf")


def fig_timeline():
    ts = rows(os.path.join(HERE, "data", "ts_p8_twoclass_N4_run1.csv"))
    dl = {int(r["flow"]): int(r["deadline_us"]) for r in rows(f"{APP}/phase8_results/flows.csv")
          if r["workload"] == "p8_twoclass_N4" and r["system"] == "etran" and r["run"] == "1"}
    systems = ["etran", "modes", "hybrid"]
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4), sharey=True)
    for ax, s, letter in zip(axes, systems, "abc"):
        series = defaultdict(list)
        for r in ts:
            if r["system"] == s and r["delivered_Gbps"] not in ("", None):
                series[int(r["flow"])].append((float(r["t_ms"]), float(r["delivered_Gbps"])))
        for fl, pts in sorted(series.items()):
            pts.sort()
            t = [p[0] for p in pts]
            v = [p[1] for p in pts]
            k = 5   # ~10 ms moving average
            sm = [sum(v[max(0, i - k + 1):i + 1]) / len(v[max(0, i - k + 1):i + 1]) for i in range(len(v))]
            ax.plot(t, sm, color=URGENT if fl < 2 else SLACK, linewidth=1.6)
        ax.axvline(dl[0] / 1000, color=INK2, linewidth=1, linestyle="--")
        ax.text(dl[0] / 1000 + 8, 7.6, "prazo\nurgente", fontsize=9, color=INK2, va="top")
        ax.set_xlim(0, 900)
        ax.set_ylim(0, 8)
        ax.set_xlabel("tempo (ms)")
        ax.set_title(f"({letter}) {LABEL[s]}", fontsize=12, color=INK, loc="left", fontweight="bold")
    axes[0].set_ylabel("Gb/s por fluxo")
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.legend([Line2D([], [], color=URGENT), Line2D([], [], color=SLACK)],
               [f"2 fluxos urgentes (prazo {dl[0] / 1000:.0f} ms)", f"2 fluxos com folga (prazo {dl[2] / 1000:.0f} ms)"],
               loc="lower center", ncol=2, fontsize=10.5)
    save(fig, "fig_timeline")


if __name__ == "__main__":
    fig_policies()
    fig_workloads()
    fig_web_cdf()
    fig_timeline()
