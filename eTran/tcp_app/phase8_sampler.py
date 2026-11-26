#!/usr/bin/env python3
"""
Phase 8 time-series sampler for eTran connections (run as root on a host running
micro_kernel). Maps deadline_map and bpf_cc_map (both BPF_F_MMAPABLE) as numpy
views and samples, every interval, every connection opened after t0:

  t_ms, cc_idx, bytes_sent, bytes_acked, retx_bytes, srtt_us, rate_Gbps
  (bpf_cc.rate: what the pacer applies), delivery_Gbps, mode, d (urgency x1000)

Cheap enough for ms intervals (the old per-entry Python loop over 65536 entries
took ~1 s and slowed the experiment down). Stops on SIGTERM/SIGINT or after
max_s, then writes the CSV.

Usage: sudo ./phase8_sampler.py <out.csv> <t0_ns> [interval_ms=2] [max_s=60]
"""
import ctypes
import json
import mmap
import os
import signal
import struct
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deadline_stats import FMT, FIELDS, MAX_TCP_FLOWS  # noqa: E402

BPF_SYSCALL, BPF_MAP_GET_FD_BY_ID = 321, 14
RESCAN_NS = 100_000_000
STRUCT_NP = {"Q": "<u8", "q": "<i8", "I": "<u4", "H": "<u2"}


def dtype_from_struct(fmt, fields):
    """numpy dtype with the offsets of a packed struct format ('<' + codes, 'Nx' padding)."""
    names, formats, offsets = [], [], []
    off, i, k = 0, 1, 0
    while i < len(fmt):
        num = ""
        while fmt[i].isdigit():
            num += fmt[i]
            i += 1
        code = fmt[i]
        i += 1
        if code == "x":
            off += int(num or 1)
            continue
        for _ in range(int(num or 1)):
            names.append(fields[k])
            formats.append(STRUCT_NP[code])
            offsets.append(off)
            off += struct.calcsize("<" + code)
            k += 1
    return np.dtype({"names": names, "formats": formats, "offsets": offsets, "itemsize": struct.calcsize(fmt)})


DL_DTYPE = dtype_from_struct(FMT, FIELDS)
CC_DTYPE = np.dtype({"names": ["prev_desired_tx_ts", "rate", "cnt_tx_drops", "cnt_rx_acks", "cnt_rx_ack_bytes",
                               "cnt_rx_ecn_bytes", "rtt_est", "txp"],
                     "formats": ["<u8", "<u4", "<u2", "<u2", "<u4", "<u4", "<u4", "<u4"],
                     "offsets": [0, 8, 12, 14, 16, 20, 24, 28], "itemsize": 32})


def map_view(name, dtype):
    out = subprocess.run(["bpftool", "-j", "map", "show", "name", name], check=True, capture_output=True, text=True).stdout
    maps = json.loads(out) if out.strip() else []
    maps = maps if isinstance(maps, list) else [maps]
    if not maps:
        raise SystemExit(f"{name} not found: is micro_kernel running?")
    map_id = max(m["id"] for m in maps)   # newest = current micro_kernel
    libc = ctypes.CDLL(None, use_errno=True)
    attr = ctypes.create_string_buffer(struct.pack("<I", map_id), 128)
    fd = libc.syscall(BPF_SYSCALL, BPF_MAP_GET_FD_BY_ID, attr, 128)
    if fd < 0:
        raise SystemExit(f"BPF_MAP_GET_FD_BY_ID {name}: {os.strerror(ctypes.get_errno())}")
    size = (dtype.itemsize * MAX_TCP_FLOWS + mmap.PAGESIZE - 1) // mmap.PAGESIZE * mmap.PAGESIZE
    mem = mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ)
    os.close(fd)
    return mem, np.frombuffer(mem, dtype=dtype, count=MAX_TCP_FLOWS)


def main():
    out, t0 = sys.argv[1], int(sys.argv[2])
    interval = float(sys.argv[3]) / 1000 if len(sys.argv) > 3 else 0.002
    max_s = float(sys.argv[4]) if len(sys.argv) > 4 else 60
    _m1, dl = map_view("deadline_map", DL_DTYPE)
    _m2, cc = map_view("bpf_cc_map", CC_DTYPE)
    open(out + ".ready", "w").close()   # phase8_sender_run.sh waits for this before starting the client
    stop = [False]
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.__setitem__(0, True))
    rows = []
    t_end = time.monotonic() + max_s
    idx, last_scan = np.empty(0, dtype=np.int64), 0
    while not stop[0] and time.monotonic() < t_end:
        now = time.monotonic_ns()
        # full scan for new connections only every RESCAN_NS: scanning all 65536
        # entries (21 MB) every 2 ms perturbed the experiment (Bulk deadlines missed
        # only with the sampler on); per sample only the active entries are read
        if now - last_scan >= RESCAN_NS:
            idx = np.nonzero(dl["start_ns"] >= t0)[0]
            last_scan = now
        if idx.size:
            d = dl[idx]
            c = cc[idx]
            rows.append(np.column_stack([
                np.full(idx.size, (now - t0) / 1e6), idx, d["bytes_sent"], d["bytes_acked"], d["retx_bytes"],
                d["srtt_us"], c["rate"] * 8 / 1e9, d["delivery_rate"] * 8 / 1e9, d["mode"], d["urgency_milli"]]))
        time.sleep(interval)
    with open(out, "w") as f:
        f.write("t_ms,cc_idx,bytes_sent,bytes_acked,retx_bytes,srtt_us,rate_Gbps,delivery_Gbps,mode,d_milli\n")
        if rows:
            np.savetxt(f, np.vstack(rows), delimiter=",", fmt=["%.3f", "%d", "%d", "%d", "%d", "%d", "%.4f", "%.4f", "%d", "%d"])
    print(f"{len(rows)} samples -> {out}")


if __name__ == "__main__":
    main()
