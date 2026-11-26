#!/usr/bin/env python3
"""
Dump the deadline_map entries of connections opened after t0 (CLOCK_MONOTONIC
ns, the bpf_ktime_get_ns clock) as JSON lines. Used by phase6_bench.sh after
each run to collect per-flow retransmissions and RTT.

Usage: sudo ./phase6_flowdump.py <t0_ns>
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deadline_stats import DeadlineMap  # noqa: E402

KEEP = ["bytes_sent", "bytes_acked", "retx_bytes", "tx_pkts", "acks", "srtt_us", "min_rtt_us",
        "pacing_max", "policy_runs", "urgent_runs", "moderate_runs", "mode", "start_ns",
        "dbg_gb_dupack", "dbg_gb_timeout", "dbg_ack_ff", "dbg_bad_ack", "dbg_bad_seq",
        "dbg_rx_trim_drop", "dbg_rx_ooo_drop", "dbg_tx_pos_drop", "dbg_tx_skip_fwd"]

t0 = int(sys.argv[1])
for idx, st in sorted(DeadlineMap().read(True).items()):
    if st["start_ns"] >= t0:
        print(json.dumps({"cc_idx": idx, **{k: st[k] for k in KEEP}}))
