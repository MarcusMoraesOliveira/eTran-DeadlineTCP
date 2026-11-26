#!/usr/bin/env python3
"""
Summarize a phase6_matrix.sh run: one row per (config, N).

Usage: ./phase6_report.py [results_dir]   (default ~/phase6_results)
Writes <results_dir>/flows.csv (one row per flow per run) and
<results_dir>/summary.csv, and prints the summary as a Markdown table.

A run that stalled or crashed (no per-flow result) counts every flow as missed.
The baseline sets no deadlines; it is scored against the deadlines of the
staggered and tight configs with the same N ("baseline vs staggered", ...).
"""
import csv
import json
import os
import re
import statistics
import sys

RES = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/phase6_results")
FLOW_RE = re.compile(r"^flow (\d+) \((?:deadline (\d+) us|no deadline)\): (\d+) bytes in (\d+) us")


def load_run(d):
    log = open(os.path.join(d, "client.log")).read()
    ok = "EXIT=0" in log
    fct, nbytes = {}, 0
    for line in log.splitlines():
        m = FLOW_RE.match(line)
        if m:
            fct[int(m.group(1))] = int(m.group(4))
            nbytes += int(m.group(3))
    deadlines = [int(x) for x in open(os.path.join(d, "deadlines")).read().strip().split(",")]
    tx = [json.loads(l) for l in open(os.path.join(d, "flows.jsonl"))] if os.path.exists(os.path.join(d, "flows.jsonl")) else []
    rx = [json.loads(l) for l in open(os.path.join(d, "rx_flows.jsonl"))] if os.path.exists(os.path.join(d, "rx_flows.jsonl")) else []
    ok = ok and len(fct) == len(deadlines)
    return {"ok": ok, "fct": fct, "bytes": nbytes, "deadlines": deadlines, "tx": tx, "rx": rx}


def runs_of(config, n):
    base = os.path.join(RES, config, f"N{n}")
    if not os.path.isdir(base):
        return []
    return [load_run(os.path.join(base, r)) for r in sorted(os.listdir(base), key=int)]


def miss_stats(runs, deadlines):
    """(missed flows / all flows incl. failed runs, missed / flows of completed runs)"""
    total = missed = ok_total = ok_missed = 0
    for r in runs:
        for i, dl in enumerate(deadlines):
            total += 1
            m = not r["ok"] or r["fct"].get(i, 1 << 62) > dl
            missed += m
            if r["ok"]:
                ok_total += 1
                ok_missed += m
    return (missed / total if total else float("nan"), ok_missed / ok_total if ok_total else float("nan"))


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(p / 100 * len(v)))] if v else float("nan")


def main():
    configs = ["baseline", "staggered", "tight", "twoclass"]
    ns = sorted({int(n[1:]) for c in configs if os.path.isdir(os.path.join(RES, c))
                 for n in os.listdir(os.path.join(RES, c))})
    rows, flow_rows = [], []
    for n in ns:
        dl_of = {}
        for c in ("staggered", "tight", "twoclass"):
            rs = runs_of(c, n)
            if rs:
                dl_of[c] = rs[0]["deadlines"]
        for c in configs:
            runs = runs_of(c, n)
            if not runs:
                continue
            okr = [r for r in runs if r["ok"]]
            fct_all = [f for r in okr for f in r["fct"].values()]
            makespan = [max(r["fct"].values()) for r in okr]
            retx = [sum(x["retx_bytes"] for x in r["tx"]) / 1e6 for r in runs]
            gb = [sum(x["dbg_gb_dupack"] + x["dbg_gb_timeout"] for x in r["tx"] + r["rx"]) for r in runs if r["tx"]]
            evals = [(c, runs[0]["deadlines"])] if c != "baseline" else [(f"vs {k}", v) for k, v in dl_of.items()]
            for label, dls in evals:
                miss_all, miss_ok = miss_stats(runs, dls)
                f0 = [r["fct"][0] for r in okr if 0 in r["fct"]]
                rows.append({
                    "N": n, "config": c if c != "baseline" else f"baseline {label}",
                    "runs": len(runs), "completed": len(okr),
                    "miss_ratio": round(miss_all, 3), "miss_ratio_completed": round(miss_ok, 3),
                    "flow0_fct_ms": round(statistics.mean(f0) / 1000, 1) if f0 else "",
                    "flow0_deadline_ms": round(dls[0] / 1000, 1),
                    "fct_p50_ms": round(pct(fct_all, 50) / 1000, 1) if fct_all else "",
                    "fct_p99_ms": round(pct(fct_all, 99) / 1000, 1) if fct_all else "",
                    "makespan_ms": round(statistics.mean(makespan) / 1000, 1) if makespan else "",
                    "goodput_Gbps": round(statistics.mean(r["bytes"] * 8 / max(r["fct"].values()) / 1000 for r in okr), 2) if okr else "",
                    "retx_MB_mean": round(statistics.mean(retx), 1) if retx else "",
                    "gobacks_mean": round(statistics.mean(gb), 1) if gb else "",
                })
            for ri, r in enumerate(runs, 1):
                for i, dl in enumerate(r["deadlines"]):
                    flow_rows.append({"config": c, "N": n, "run": ri, "flow": i, "deadline_us": dl,
                                      "completed": int(r["ok"]), "fct_us": r["fct"].get(i, ""),
                                      "met": "" if not dl else int(r["ok"] and r["fct"].get(i, 1 << 62) <= dl)})
    for name, data in (("summary.csv", rows), ("flows.csv", flow_rows)):
        if data:
            with open(os.path.join(RES, name), "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(data[0]))
                w.writeheader()
                w.writerows(data)
    if rows:
        keys = list(rows[0])
        print("| " + " | ".join(keys) + " |")
        print("|" + "---|" * len(keys))
        for r in rows:
            print("| " + " | ".join(str(r[k]) for k in keys) + " |")


if __name__ == "__main__":
    main()
