#!/usr/bin/env python3
"""
Phase 8 plots from a phase8_collect.py results folder (PNG for slides + PDF).

Usage: ./phase8_plot.py <results_dir>     -> <results_dir>/plots/

  miss_ratio.png          deadline miss ratio per workload and system (stalled runs count as missed)
  goodput.png             goodput per workload and system, mean +- std over completed runs
  retx.png                retransmitted MB per run (eTran systems: from the eBPF counters)
  ebpf_ns.png             eBPF cost per program run (ns), both hosts
  p6_<config>.png         Phase 6 scenarios: miss ratio vs N, one line per system
  twoclass_urgent.png     two classes: share of urgent / slack flows on time vs N
  fct_cdf_<wl>.png        CDF of flow completion time
  D_cdf_<wl>.png          CDF of D = FCT - deadline (< 0: met with that much to spare)
  ts_<wl>.png             delivered rate per flow over time, one panel per system (one run)

Colors: categorical slots in fixed order, one per system, the same in every
figure (validated: adjacent CVD dE >= 11.8, normal >= 20.5 on white; four slots
are below 3:1 contrast, so bars carry value labels and every multi-series
figure has a legend; the CSVs are the table view).
"""
import csv
import os
import re
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

SYSTEMS = ["etran", "modes", "d2tcp", "hybrid", "cubic", "bbr", "dctcp"]
LABEL = {"etran": "eTran", "modes": "DeadlineTCP modes", "d2tcp": "DeadlineTCP D²TCP",
         "hybrid": "DeadlineTCP hybrid", "cubic": "Linux Cubic", "bbr": "Linux BBR", "dctcp": "Linux DCTCP"}
COLOR = dict(zip(SYSTEMS, ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]))
URGENT, SLACK = "#257de0", "#f47230"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": "#bdbdbd", "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlecolor": INK, "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.axisbelow": True, "legend.frameon": False, "legend.labelcolor": INK, "lines.linewidth": 2,
    "figure.dpi": 150, "savefig.bbox": "tight",
})


def read(path):
    return list(csv.DictReader(open(path))) if os.path.exists(path) else []


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def save(fig, out, name):
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(out, f"{name}.{ext}"))
    plt.close(fig)


def present(rows):
    s = {r["system"] for r in rows}
    return [x for x in SYSTEMS if x in s]


def wl_order(wls):
    base = [w for w in ("rpc", "web", "bulk") if w in wls]
    return base + sorted(w for w in wls if w not in base)


def grouped_bars(summary, key, title, ylabel, out, name, fmt="{:.2f}", err=None, systems=None, percent=False):
    wls = wl_order({r["workload"] for r in summary if num(r.get(key)) is not None})
    systems = systems or present(summary)
    systems = [s for s in systems if any(r["system"] == s and num(r.get(key)) is not None for r in summary)]
    if not wls or not systems:
        return
    val = {(r["workload"], r["system"]): r for r in summary}
    w = 0.8 / len(systems)
    fig, ax = plt.subplots(figsize=(max(6, 1.6 * len(wls) * len(systems) / 3), 4.2))
    for j, s in enumerate(systems):
        xs, ys, es = [], [], []
        for i, wl in enumerate(wls):
            r = val.get((wl, s))
            v = num(r.get(key)) if r else None
            if v is None:
                continue
            xs.append(i - 0.4 + w * (j + 0.5))
            ys.append(v * (100 if percent else 1))
            es.append((num(r.get(err)) or 0) * (100 if percent else 1) if err else 0)
        bars = ax.bar(xs, ys, width=w * 0.85, color=COLOR[s], label=LABEL[s], yerr=es if err else None,
                      error_kw={"elinewidth": 1, "ecolor": INK2, "capsize": 2})
        for b, y in zip(bars, ys):
            ax.annotate(fmt.format(y), (b.get_x() + b.get_width() / 2, y), xytext=(0, 2), textcoords="offset points",
                        ha="center", va="bottom", fontsize=7, color=INK2)
    ax.set_xticks(range(len(wls)))
    ax.set_xticklabels(wls)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(axis="x", visible=False)
    ax.legend(ncol=min(4, len(systems)), loc="upper center", bbox_to_anchor=(0.5, -0.1), fontsize=9)
    save(fig, out, name)


def p6_lines(summary, flows, out):
    p6 = defaultdict(dict)
    for r in summary:
        m = re.match(r"(p[68])_(\w+)_N(\d+)$", r["workload"])
        if m:
            p6[f"{m.group(1)}_{m.group(2)}"][(int(m.group(3)), r["system"])] = r
    for cfg, d in p6.items():
        ns = sorted({k[0] for k in d})
        fig, ax = plt.subplots(figsize=(6.2, 4))
        for s in present([{"system": k[1]} for k in d]):
            pts = [(n, num(d[(n, s)]["miss_ratio"]) * 100) for n in ns if (n, s) in d]
            ax.plot([p[0] for p in pts], [p[1] for p in pts], color=COLOR[s], marker="o", markersize=7,
                    markeredgecolor="white", markeredgewidth=1.5, label=LABEL[s])
        ax.set_xscale("log", base=2)
        ax.set_xticks(ns)
        ax.set_xticklabels([str(n) for n in ns])
        ax.set_ylim(-3, 103)
        ax.set_xlabel("concurrent flows (N)")
        ax.set_ylabel("deadlines missed (%)")
        ax.set_title(f"{cfg}: deadline miss ratio")
        ax.legend(fontsize=9, loc="center left", bbox_to_anchor=(1, 0.5))
        save(fig, out, cfg)

    # two classes: urgent (first half) vs slack flows on time
    tc = defaultdict(lambda: defaultdict(lambda: [0, 0, 0, 0]))
    for f in flows:
        m = re.match(r"p[68]_twoclass_N(\d+)$", f["workload"])
        if not m:
            continue
        n = int(m.group(1))
        k = 0 if int(f["flow"]) < n // 2 else 2
        tc[f["system"]][n][k] += int(f["met"])
        tc[f["system"]][n][k + 1] += 1
    if tc:
        fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
        for ax, (k, title) in zip(axes, [(0, "urgent flows on time"), (2, "slack flows on time")]):
            for s in present([{"system": x} for x in tc]):
                ns = sorted(tc[s])
                ax.plot(ns, [tc[s][n][k] / tc[s][n][k + 1] * 100 for n in ns], color=COLOR[s], marker="o",
                        markersize=7, markeredgecolor="white", markeredgewidth=1.5, label=LABEL[s])
                ax.set_xscale("log", base=2)
                ax.set_xticks(ns)
                ax.set_xticklabels([str(n) for n in ns])
            ax.set_ylim(-3, 103)
            ax.set_xlabel("concurrent flows (N)")
            ax.set_title(f"Two classes · {title}")
        axes[0].set_ylabel("flows on time (%)")
        axes[1].legend(fontsize=9, loc="center left", bbox_to_anchor=(1, 0.5))
        save(fig, out, "twoclass_urgent")


def cdfs(flows, out):
    by = defaultdict(lambda: defaultdict(list))
    for f in flows:
        if f["completed"] == "1" and f["fct_us"]:
            by[f["workload"]][f["system"]].append((int(f["fct_us"]) / 1000, int(f["D_us"]) / 1000))
    for wl, d in by.items():
        for idx, (name, xlabel, title) in enumerate([("fct_cdf", "flow completion time (ms, log)", "flow completion time"),
                                                    ("D_cdf", "D = FCT − deadline (ms)", "lateness D (< 0: met early)")]):
            fig, ax = plt.subplots(figsize=(6.4, 4))
            for s in present([{"system": x} for x in d]):
                v = sorted(p[idx] for p in d[s])
                ax.plot(v, [(i + 1) / len(v) * 100 for i in range(len(v))], color=COLOR[s], label=LABEL[s], drawstyle="steps-post")
            if idx == 0:
                ax.set_xscale("log")
            else:
                ax.set_xscale("symlog", linthresh=1)
                ax.axvline(0, color=INK2, linewidth=1, linestyle="--")
                ax.annotate("deadline", (0, 3), xytext=(4, 0), textcoords="offset points", color=INK2, fontsize=9)
            ax.set_ylim(0, 100)
            ax.set_xlabel(xlabel)
            ax.set_ylabel("flows (%)")
            ax.set_title(f"{wl} · {title}")
            ax.legend(fontsize=9, loc="center left", bbox_to_anchor=(1, 0.5))
            save(fig, out, f"{name}_{wl}")


def timeseries(ts, flows, out):
    """delivered rate per flow over time, one panel per system, first completed run; workloads <= 16 flows"""
    done = {(f["workload"], f["system"], f["run"]) for f in flows if f["completed"] == "1"}
    dl = {(f["workload"], int(f["flow"])): int(f["deadline_us"]) for f in flows}
    nfl = defaultdict(set)
    for f in flows:
        nfl[f["workload"]].add(int(f["flow"]))
    series = defaultdict(lambda: defaultdict(list))   # (wl, sys) -> flow -> [(t, rate)]
    pick = {}
    for r in ts:
        key = (r["workload"], r["system"])
        if len(nfl[r["workload"]]) > 16 or (r["workload"], r["system"], r["run"]) not in done:
            continue
        pick.setdefault(key, r["run"])
        if r["run"] != pick[key] or num(r["delivered_Gbps"]) is None:
            continue
        series[key][int(r["flow"])].append((num(r["t_ms"]), num(r["delivered_Gbps"])))
    for wl in sorted({k[0] for k in series}):
        systems = [s for s in SYSTEMS if (wl, s) in series]
        dls = sorted({dl[(wl, i)] for i in nfl[wl]})
        two = len(dls) == 2
        fig, axes = plt.subplots(len(systems), 1, figsize=(8, 1.9 * len(systems) + 0.6), sharex=True, sharey=True, squeeze=False)
        for ax, s in zip(axes[:, 0], systems):
            for fl, pts in sorted(series[(wl, s)].items()):
                pts.sort()
                # smooth over ~10 ms so pacing jitter does not hide the shares
                t = [p[0] for p in pts]
                v = [p[1] for p in pts]
                k = max(1, int(10 / max((t[-1] - t[0]) / max(len(t) - 1, 1), 0.1)))
                sm = [sum(v[max(0, i - k + 1):i + 1]) / len(v[max(0, i - k + 1):i + 1]) for i in range(len(v))]
                c = (URGENT if dl[(wl, fl)] == dls[0] else SLACK) if two else COLOR[s]
                ax.plot(t, sm, color=c, linewidth=1.2, alpha=0.9)
            for d in dls:
                ax.axvline(d / 1000, color=INK2, linewidth=0.8, linestyle="--")
            ax.set_title(LABEL[s], fontsize=11, pad=3)
            ax.set_ylabel("Gb/s")
        axes[-1, 0].set_xlabel("time since the first byte (ms) · dashed: deadlines")
        if two:
            from matplotlib.lines import Line2D
            axes[0, 0].legend([Line2D([], [], color=URGENT), Line2D([], [], color=SLACK)],
                              [f"urgent (deadline {dls[0] / 1000:.0f} ms)", f"slack (deadline {dls[1] / 1000:.0f} ms)"],
                              loc="upper right", fontsize=9)
        fig.suptitle(f"{wl} · delivered rate per flow (one run)", x=0.01, ha="left", fontweight="bold", color=INK)
        fig.tight_layout()
        save(fig, out, f"ts_{wl}")


def ebpf(runs, out):
    keys = [("tx", "xdp_egress_prog", "sender · egress"), ("tx", "xdp_sock_prog", "sender · ingress"),
            ("rx", "xdp_sock_prog", "receiver · ingress"), ("rx", "xdp_egress_prog", "receiver · egress")]
    vals = defaultdict(list)
    for r in runs:
        for host, prog, lab in keys:
            v = num(r.get(f"ebpf_{host}_{prog}_ns"))
            if v is not None and r["system"] in ("etran", "modes", "d2tcp", "hybrid"):
                vals[(lab, r["system"])].append(v)
    if not vals:
        return
    rows = [{"workload": lab, "system": s, "ns": sum(v) / len(v)} for (lab, s), v in vals.items()]
    order = [k[2] for k in keys]
    grouped = [dict(r, workload=r["workload"]) for r in rows]
    fig_rows = sorted(grouped, key=lambda r: order.index(r["workload"]))
    systems = present(fig_rows)
    w = 0.8 / len(systems)
    fig, ax = plt.subplots(figsize=(8, 4))
    for j, s in enumerate(systems):
        xs, ys = [], []
        for i, lab in enumerate(order):
            v = [r["ns"] for r in fig_rows if r["workload"] == lab and r["system"] == s]
            if v:
                xs.append(i - 0.4 + w * (j + 0.5))
                ys.append(v[0])
        bars = ax.bar(xs, ys, width=w * 0.85, color=COLOR[s], label=LABEL[s])
        for b, y in zip(bars, ys):
            ax.annotate(f"{y:.0f}", (b.get_x() + b.get_width() / 2, y), xytext=(0, 2), textcoords="offset points",
                        ha="center", va="bottom", fontsize=7, color=INK2)
    ax.set_xticks(range(len(order)))
    ax.set_xticklabels(order)
    ax.set_ylabel("ns per program run")
    ax.set_title("eBPF cost per packet (mean over runs)")
    ax.grid(axis="x", visible=False)
    ax.legend(ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.1), fontsize=9)
    save(fig, out, "ebpf_ns")


def main():
    res = sys.argv[1]
    out = os.path.join(res, "plots")
    os.makedirs(out, exist_ok=True)
    summary, flows, runs, ts = (read(os.path.join(res, f)) for f in ("summary.csv", "flows.csv", "runs.csv", "timeseries.csv"))
    grouped_bars(summary, "miss_ratio", "Deadline miss ratio (stalled runs count as missed)", "deadlines missed (%)",
                 out, "miss_ratio", fmt="{:.0f}", percent=True)
    grouped_bars(summary, "goodput_Gbps", "Goodput (completed runs, mean ± std)", "Gb/s", out, "goodput", err="goodput_std")
    grouped_bars(summary, "retx_MB_per_run", "Retransmitted data per run", "MB", out, "retx", fmt="{:.1f}",
                 systems=["etran", "modes", "d2tcp", "hybrid"])
    p6_lines(summary, flows, out)
    cdfs(flows, out)
    timeseries(ts, flows, out)
    ebpf(runs, out)
    print("plots:", " ".join(sorted(f for f in os.listdir(out) if f.endswith(".png"))))


if __name__ == "__main__":
    main()
