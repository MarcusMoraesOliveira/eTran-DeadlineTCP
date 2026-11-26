#!/usr/bin/env python3
"""
Summarize phase7_bench.sh results: one row per (workload, system).

Usage: ./phase7_report.py [results_dir]   (default ~/phase7_results)
Writes summary.csv and flows.csv into results_dir and prints a Markdown table.
A run that stalled or crashed counts every flow as a missed deadline.
D = FCT - deadline (Phase plan section 17), reported for missed flows.
"""
import csv
import os
import re
import statistics
import sys

RES = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/phase7_results")
FLOW = re.compile(r"^FLOW (\d+) start_us (\d+) size (\d+) deadline_us (\d+) fct_us (\d+) met (-?\d+)")
WL = re.compile(r"^WORKLOAD .* goodput_Mbps ([0-9.]+)")
SYSTEMS = ["etran", "dtcp", "cubic", "bbr", "dctcp"]


def workload_flows(wl):
    out = []
    for line in open(os.path.join(RES, f"{wl}.txt")):
        if line.startswith("#") or not line.strip():
            continue
        st, size, dl = map(int, line.split())
        out.append((st, size, dl))
    return out


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(p / 100 * len(v)))] if v else None


def ms(v):
    return "" if v is None else round(v / 1000, 2)


def main():
    rows, flow_rows = [], []
    wls = [w for w in ("rpc", "web", "bulk") if os.path.isdir(os.path.join(RES, w))]
    for wl in wls:
        spec = workload_flows(wl)
        for sysname in SYSTEMS:
            d = os.path.join(RES, wl, sysname)
            if not os.path.isdir(d):
                continue
            runs = ok = missed = total = 0
            fcts, lateness, goodput = [], [], []
            cls = {"small": [0, 0], "large": [0, 0]}   # [missed, total]
            for rep in sorted(os.listdir(d), key=int):
                log = open(os.path.join(d, rep, "client.log")).read()
                runs += 1
                res = {}
                for line in log.splitlines():
                    m = FLOW.match(line)
                    if m:
                        res[int(m.group(1))] = int(m.group(5))
                    m = WL.match(line)
                    if m:
                        goodput.append(float(m.group(1)) / 1000)
                done = "EXIT=0" in log and len(res) == len(spec)
                ok += done
                for i, (st, size, dl) in enumerate(spec):
                    fct = res.get(i) if done else None
                    miss = fct is None or fct > dl
                    total += 1
                    missed += miss
                    if fct is not None:
                        fcts.append(fct)
                        if miss:
                            lateness.append(fct - dl)
                    c = "small" if size < 100_000 else "large" if size > 1_000_000 else None
                    if c:
                        cls[c][0] += miss
                        cls[c][1] += 1
                    flow_rows.append({"workload": wl, "system": sysname, "run": rep, "flow": i, "size": size,
                                      "deadline_us": dl, "completed": int(done), "fct_us": "" if fct is None else fct,
                                      "met": int(not miss)})
            rows.append({
                "workload": wl, "system": sysname, "runs": runs, "completed": ok,
                "miss_ratio": round(missed / total, 3),
                "miss_small": round(cls["small"][0] / cls["small"][1], 3) if cls["small"][1] else "",
                "miss_large": round(cls["large"][0] / cls["large"][1], 3) if cls["large"][1] else "",
                "fct_p50_ms": ms(pct(fcts, 50)), "fct_p99_ms": ms(pct(fcts, 99)),
                "late_p50_ms": ms(pct(lateness, 50)), "late_p99_ms": ms(pct(lateness, 99)),
                "goodput_Gbps": round(statistics.mean(goodput), 2) if goodput else "",
            })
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
