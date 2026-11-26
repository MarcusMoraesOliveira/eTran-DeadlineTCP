#!/usr/bin/env python3
"""
Side by side comparison of the deadline policies (read only: uses the
flows.csv / summary.csv written by phase6_report.py and phase7_report.py).

  modes   ~/phase6_results, ~/phase7_results (system dtcp)       (Phases 4-6 policy)
  d2tcp   ~/phase6_d2tcp_results, ~/phase7_d2tcp_results
  hybrid  ~/phase6_hybrid_results, ~/phase7_hybrid_results
  Phase 6 baseline (no deadlines) and the Phase 7 eTran/Linux systems come from
  the modes directories (same code path without deadlines).

Usage: ./compare_policies.py
"""
import csv
import os

H = os.path.expanduser("~")
P6 = {"modes": f"{H}/phase6_results", "d2tcp": f"{H}/phase6_d2tcp_results", "hybrid": f"{H}/phase6_hybrid_results"}
P7 = {"modes": f"{H}/phase7_results", "d2tcp": f"{H}/phase7_d2tcp_results", "hybrid": f"{H}/phase7_hybrid_results"}


def rows(path):
    return list(csv.DictReader(open(path))) if os.path.exists(path) else []


def table(head, data):
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for r in data:
        print("| " + " | ".join(str(x) for x in r) + " |")
    print()


def twoclass():
    print("### Phase 6 · two classes: deadlines met (urgent | slack), runs completed")
    src = {"no deadlines": ("baseline", P6["modes"])}
    src.update({k: ("twoclass", v) for k, v in P6.items()})
    deadlines = {}
    for r in rows(f"{P6['modes']}/flows.csv"):
        if r["config"] == "twoclass":
            deadlines[(int(r["N"]), int(r["flow"]))] = int(r["deadline_us"])
    data = []
    for N in (2, 4, 8, 16):
        line = [N]
        for name, (cfg, d) in src.items():
            fl = [r for r in rows(f"{d}/flows.csv") if r["config"] == cfg and int(r["N"]) == N]
            if not fl:
                line.append("-")
                continue
            def met(r):
                return r["completed"] == "1" and r["fct_us"] != "" and int(r["fct_us"]) <= deadlines[(N, int(r["flow"]))]
            u = [r for r in fl if int(r["flow"]) < N // 2]
            s = [r for r in fl if int(r["flow"]) >= N // 2]
            runs = {r["run"] for r in fl}
            ok = {r["run"] for r in fl if r["completed"] == "1"}
            line.append(f"{sum(map(met, u))}/{len(u)} \\| {sum(map(met, s))}/{len(s)} · {len(ok)}/{len(runs)}")
        data.append(line)
    table(["N"] + list(src), data)


def phase6_metric(cfg, col, title):
    print(f"### Phase 6 · {cfg}: {title}")
    data = []
    for N in ("2", "4", "8", "16"):
        line = [N]
        base = [r for r in rows(f"{P6['modes']}/summary.csv") if r["N"] == N and r["config"] == f"baseline vs {cfg}"]
        line.append(base[0][col] if base else "-")
        for k, d in P6.items():
            x = [r for r in rows(f"{d}/summary.csv") if r["N"] == N and r["config"] == cfg]
            line.append(x[0][col] if x else "-")
        data.append(line)
    table(["N", "no deadlines"] + list(P6), data)


def phase7():
    print("### Phase 7 · deadline miss ratio (runs completed) · goodput Gb/s")
    data = []
    for wl in ("rpc", "web", "bulk"):
        line = [wl]
        sm = {r["system"]: r for r in rows(f"{P7['modes']}/summary.csv") if r["workload"] == wl}
        cols = [("eTran", sm.get("etran"))]
        for k, d in P7.items():
            x = [r for r in rows(f"{d}/summary.csv") if r["workload"] == wl and r["system"] == "dtcp"]
            cols.append((k, x[0] if x else None))
        for lx in ("cubic", "bbr", "dctcp"):
            cols.append((lx, sm.get(lx)))
        for _, r in cols:
            line.append(f"{r['miss_ratio']} ({r['completed']}/{r['runs']}) · {r['goodput_Gbps']}" if r else "-")
        data.append(line)
    table(["workload", "eTran", "modes", "d2tcp", "hybrid", "cubic", "bbr", "dctcp"], data)


if __name__ == "__main__":
    twoclass()
    phase6_metric("tight", "completed", "runs completed (collapse test)")
    phase6_metric("tight", "retx_MB_mean", "retransmitted MB per run")
    phase6_metric("tight", "goodput_Gbps", "goodput Gb/s")
    phase6_metric("staggered", "miss_ratio", "miss ratio")
    phase7()
