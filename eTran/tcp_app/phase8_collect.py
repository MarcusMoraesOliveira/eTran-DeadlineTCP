#!/usr/bin/env python3
"""
Phase 8 collector: turn a run_experiment.sh results folder into plot-ready data.

Usage: ./phase8_collect.py <results_dir>

Writes into results_dir:
  flows.csv       one row per flow per run: size, deadline, FCT, D = FCT - deadline,
                  met, retransmitted bytes, srtt, min RTT, max pacing rate, go-backs
  runs.csv        one row per run: completed, duration, goodput, client CPU,
                  micro_kernel CPU (both hosts), eBPF ns per program run (both hosts)
  timeseries.csv  per flow over time: pacing rate, delivered rate, srtt, retx
                  (eTran: deadline/cc maps; Linux: ss, plus cwnd)
  summary.csv / summary.json   per (workload, system)

A run that stalled or crashed counts all its flows as missed (miss_ratio);
miss_ratio_completed uses completed runs only. D statistics use completed flows.
eTran flows are matched to per-connection entries by connection order (the
client connects flow 0, 1, ... in order); Linux flows by local port.
"""
import csv
import json
import os
import re
import statistics
import sys
from collections import defaultdict

FLOW = re.compile(r"^FLOW (\d+) start_us (\d+) size (\d+) deadline_us (\d+) fct_us (\d+) met (-?\d+)")
CONN = re.compile(r"^CONN (\d+) lport (\d+)")
CPU = re.compile(r"^CLIENT_CPU user ([0-9.]+) sys ([0-9.]+) elapsed ([0-9.]+)")
WLL = re.compile(r"^WORKLOAD flows \d+ bytes (\d+) duration_us (\d+) goodput_Mbps ([0-9.]+)")
SYSTEM_ORDER = ["etran", "modes", "d2tcp", "hybrid", "cubic", "bbr", "dctcp"]


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(p / 100 * len(v)))] if v else None


def rnd(x, n=3):
    return "" if x is None else round(x, n)


def load_json(path):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return None


def load_jsonl(path):
    try:
        return [json.loads(l) for l in open(path) if l.strip()]
    except OSError:
        return []


def workload(path):
    out = []
    for line in open(path):
        if line.startswith("#") or not line.strip():
            continue
        out.append(tuple(map(int, line.split())))
    return out


def bpf_delta(before, after):
    """{prog name: (runs, ns)} from two snapshots (programs of stale micro_kernels do not run)"""
    if not before or not after:
        return {}
    b = {p["id"]: p for p in before.get("bpf", [])}
    out = defaultdict(lambda: [0, 0])
    for p in after.get("bpf", []):
        q = b.get(p["id"], {})
        runs = p.get("run_cnt", 0) - q.get("run_cnt", 0)
        ns = p.get("run_time_ns", 0) - q.get("run_time_ns", 0)
        if runs > 0:
            out[p.get("name", str(p["id"]))][0] += runs
            out[p.get("name", str(p["id"]))][1] += ns
    return out


def cpu_delta(before, after, proc):
    if not before or not after or proc not in before["cpu_ticks"] or proc not in after["cpu_ticks"]:
        return None
    return (after["cpu_ticks"][proc] - before["cpu_ticks"][proc]) / after.get("clk_tck", 100)


def by_conn_order(entries, n):
    """eTran per-connection entries -> flow index (connection order); None if counts differ"""
    entries = sorted(entries, key=lambda e: e["start_ns"])
    return entries if len(entries) == n else None


def parse_ss(path, lport_flow):
    """ss -tinH blocks: 'T <us>' then per connection an address line and an info line"""
    rows, t, lport = [], None, None
    num = lambda k, s, f=float: (lambda m: f(m.group(1)) if m else None)(re.search(k, s))
    for line in open(path):
        if line.startswith("T "):
            t = int(line.split()[1]) / 1000
            continue
        if not line.startswith(("\t", " ")) and ":" in line:
            m = re.search(r":(\d+)\s+\S+:50000", line)
            lport = int(m.group(1)) if m else None
            continue
        if lport is None or lport not in lport_flow or t is None:
            continue
        rtt = num(r"\brtt:([0-9.]+)/", line)
        rate = lambda k: (lambda m: float(m.group(1)) * {"": 1e-9, "K": 1e-6, "M": 1e-3, "G": 1}[m.group(2)] if m else None)(
            re.search(k + r" ([0-9.]+)([KMG]?)bps", line))
        rows.append({"t_ms": t, "flow": lport_flow[lport], "bytes_acked": num(r"bytes_acked:(\d+)", line, int),
                     "srtt_us": rtt * 1000 if rtt is not None else None, "rate_Gbps": rate("pacing_rate"),
                     "delivery_Gbps": rate("delivery_rate"), "cwnd": num(r"\bcwnd:(\d+)", line, int),
                     "retx_bytes": None, "d": None})
        lport = None
    return rows


def main():
    res = sys.argv[1]
    wls = sorted(f[:-4] for f in os.listdir(res) if f.endswith(".txt"))
    flows_out, runs_out, ts_out = [], [], []
    for wl in wls:
        spec = workload(os.path.join(res, f"{wl}.txt"))
        n = len(spec)
        wdir = os.path.join(res, wl)
        if not os.path.isdir(wdir):
            continue
        systems = sorted(os.listdir(wdir), key=lambda s: SYSTEM_ORDER.index(s) if s in SYSTEM_ORDER else 99)
        for sysname in systems:
            for rep in sorted(os.listdir(os.path.join(wdir, sysname)), key=int):
                d = os.path.join(wdir, sysname, rep)
                log = open(os.path.join(d, "client.log")).read().splitlines()
                fct, lport_flow, cpu, wlm = {}, {}, None, None
                for line in log:
                    if (m := FLOW.match(line)):
                        fct[int(m.group(1))] = int(m.group(5))
                    elif (m := CONN.match(line)):
                        lport_flow[int(m.group(2))] = int(m.group(1))
                    elif (m := CPU.match(line)):
                        cpu = (float(m.group(1)), float(m.group(2)), float(m.group(3)))
                    elif (m := WLL.match(line)):
                        wlm = (int(m.group(1)), int(m.group(2)), float(m.group(3)))
                done = "EXIT=0" in log[-1] if log else False
                done = done and len(fct) == n
                tx = by_conn_order(load_jsonl(os.path.join(d, "flows_tx.jsonl")), n)
                rx = by_conn_order(load_jsonl(os.path.join(d, "flows_rx.jsonl")), n)
                for i, (st, size, dl) in enumerate(spec):
                    f = fct.get(i) if done else None
                    e = tx[i] if tx else {}
                    r = rx[i] if rx else {}
                    flows_out.append({
                        "workload": wl, "system": sysname, "run": rep, "flow": i, "start_us": st, "size": size,
                        "deadline_us": dl, "completed": int(done), "fct_us": "" if f is None else f,
                        "D_us": "" if f is None else f - dl, "met": int(f is not None and f <= dl),
                        "retx_bytes": e.get("retx_bytes", ""), "srtt_us": e.get("srtt_us", ""),
                        "min_rtt_us": e.get("min_rtt_us", ""),
                        "pacing_max_Gbps": rnd(e["pacing_max"] * 8 / 1e9) if e.get("pacing_max") else "",
                        "gobacks": e.get("dbg_gb_dupack", 0) + e.get("dbg_gb_timeout", 0) if e else "",
                        "rx_drops": r.get("dbg_rx_trim_drop", 0) + r.get("dbg_rx_ooo_drop", 0) + r.get("dbg_bad_seq", 0) if r else "",
                    })
                # per run: goodput, CPU, eBPF cost
                snaps = {k: load_json(os.path.join(d, f"snap_{k}.json")) for k in ("tx_before", "tx_after", "rx_before", "rx_after")}
                run = {"workload": wl, "system": sysname, "run": rep, "completed": int(done),
                       "duration_ms": rnd(wlm[1] / 1000, 1) if wlm and done else "",
                       "goodput_Gbps": rnd(wlm[2] / 1000) if wlm and done else "",
                       "client_cpu_s": rnd(cpu[0] + cpu[1]) if cpu else "",
                       "mk_cpu_tx_s": rnd(cpu_delta(snaps["tx_before"], snaps["tx_after"], "micro_kernel")),
                       "mk_cpu_rx_s": rnd(cpu_delta(snaps["rx_before"], snaps["rx_after"], "micro_kernel")),
                       "server_cpu_s": rnd(cpu_delta(snaps["rx_before"], snaps["rx_after"], "epoll_server"))}
                for host in ("tx", "rx"):
                    for prog, (runs, ns) in bpf_delta(snaps[f"{host}_before"], snaps[f"{host}_after"]).items():
                        run[f"ebpf_{host}_{prog}_runs"] = runs
                        run[f"ebpf_{host}_{prog}_ns"] = rnd(ns / runs, 1)
                runs_out.append(run)
                # time series
                tsp = os.path.join(d, "ts.csv")
                if os.path.exists(tsp) and tx:
                    flow_of = {e["cc_idx"]: i for i, e in enumerate(tx)}
                    rows = [r for r in csv.DictReader(open(tsp)) if int(r["cc_idx"]) in flow_of]
                    sent = [float(r["t_ms"]) for r in rows if int(r["bytes_sent"]) > 0]
                    t0 = min(sent) if sent else 0
                    last = {}
                    for r in rows:
                        fl, t, acked = flow_of[int(r["cc_idx"])], float(r["t_ms"]), int(r["bytes_acked"])
                        if t < t0:
                            continue
                        prev = last.get(fl)
                        dr = (acked - prev[1]) * 8 / ((t - prev[0]) * 1e6) if prev and t > prev[0] else None
                        last[fl] = (t, acked)
                        ts_out.append({"workload": wl, "system": sysname, "run": rep, "flow": fl, "t_ms": round(t - t0, 3),
                                       "bytes_acked": acked, "rate_Gbps": r["rate_Gbps"], "delivered_Gbps": rnd(dr),
                                       "srtt_us": r["srtt_us"], "retx_bytes": r["retx_bytes"], "cwnd": "",
                                       "d": int(r["d_milli"]) / 1000})
                ssp = os.path.join(d, "ss.txt")
                if os.path.exists(ssp) and lport_flow:
                    rows = parse_ss(ssp, lport_flow)
                    t0 = min((r["t_ms"] for r in rows if r["bytes_acked"]), default=0)
                    last = {}
                    for r in rows:
                        if r["t_ms"] < t0 or r["bytes_acked"] is None:
                            continue
                        prev = last.get(r["flow"])
                        dr = (r["bytes_acked"] - prev[1]) * 8 / ((r["t_ms"] - prev[0]) * 1e6) if prev and r["t_ms"] > prev[0] else None
                        last[r["flow"]] = (r["t_ms"], r["bytes_acked"])
                        ts_out.append({"workload": wl, "system": sysname, "run": rep, "flow": r["flow"],
                                       "t_ms": round(r["t_ms"] - t0, 3), "bytes_acked": r["bytes_acked"],
                                       "rate_Gbps": rnd(r["rate_Gbps"]), "delivered_Gbps": rnd(dr), "srtt_us": rnd(r["srtt_us"], 1),
                                       "retx_bytes": "", "cwnd": r["cwnd"], "d": ""})

    # summary per (workload, system)
    summary = []
    keys = sorted({(f["workload"], f["system"]) for f in flows_out},
                  key=lambda k: (k[0], SYSTEM_ORDER.index(k[1]) if k[1] in SYSTEM_ORDER else 99))
    for wl, sysname in keys:
        fl = [f for f in flows_out if f["workload"] == wl and f["system"] == sysname]
        rn = [r for r in runs_out if r["workload"] == wl and r["system"] == sysname]
        comp = [f for f in fl if f["completed"]]
        D = [f["D_us"] / 1000 for f in comp]
        F = [f["fct_us"] / 1000 for f in comp]
        gp = [r["goodput_Gbps"] for r in rn if r["goodput_Gbps"] != ""]
        retx = defaultdict(int)
        for f in fl:
            if f["retx_bytes"] != "":
                retx[f["run"]] += f["retx_bytes"]
        row = {"workload": wl, "system": sysname, "runs": len(rn), "completed": sum(r["completed"] for r in rn),
               "flows": len(fl), "miss_ratio": rnd(1 - sum(f["met"] for f in fl) / len(fl)),
               "miss_ratio_completed": rnd(1 - sum(f["met"] for f in comp) / len(comp)) if comp else "",
               "D_p50_ms": rnd(pct(D, 50)), "D_p95_ms": rnd(pct(D, 95)), "D_p99_ms": rnd(pct(D, 99)),
               "fct_p50_ms": rnd(pct(F, 50)), "fct_p95_ms": rnd(pct(F, 95)), "fct_p99_ms": rnd(pct(F, 99)),
               "goodput_Gbps": rnd(statistics.mean(gp)) if gp else "",
               "goodput_std": rnd(statistics.stdev(gp)) if len(gp) > 1 else "",
               "retx_MB_per_run": rnd(statistics.mean(retx.values()) / 1e6) if retx else "",
               "client_cpu_s": rnd(statistics.mean(r["client_cpu_s"] for r in rn if r["client_cpu_s"] != "")) if any(r["client_cpu_s"] != "" for r in rn) else ""}
        for prog in ("xdp_sock_prog", "xdp_egress_prog"):
            for host in ("tx", "rx"):
                v = [r[f"ebpf_{host}_{prog}_ns"] for r in rn if r.get(f"ebpf_{host}_{prog}_ns", "") != ""]
                row[f"ebpf_{host}_{prog}_ns"] = rnd(statistics.mean(v), 1) if v else ""
        summary.append(row)

    def write_csv(name, rows):
        if not rows:
            return
        fields = []
        for r in rows:
            fields += [k for k in r if k not in fields]
        with open(os.path.join(res, name), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)

    write_csv("flows.csv", flows_out)
    write_csv("runs.csv", runs_out)
    write_csv("timeseries.csv", ts_out)
    write_csv("summary.csv", summary)
    json.dump(summary, open(os.path.join(res, "summary.json"), "w"), indent=1)
    print(f"{len(flows_out)} flows, {len(runs_out)} runs, {len(ts_out)} time-series rows -> {res}")
    cols = ["workload", "system", "completed", "runs", "miss_ratio", "D_p50_ms", "D_p99_ms", "fct_p99_ms",
            "goodput_Gbps", "retx_MB_per_run", "ebpf_tx_xdp_egress_prog_ns", "ebpf_rx_xdp_sock_prog_ns"]
    print("| " + " | ".join(cols) + " |")
    for r in summary:
        print("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")


if __name__ == "__main__":
    main()
