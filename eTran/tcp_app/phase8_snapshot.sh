#!/bin/bash
# Phase 8: eBPF program stats (needs kernel.bpf_stats_enabled=1) and CPU ticks
# (utime + stime, all threads) of the eTran processes on this host, as JSON.
# Usage: ./phase8_snapshot.sh <out.json>
OUT=$1
{
    echo "{\"t_ns\": $(date +%s%N), \"clk_tck\": $(getconf CLK_TCK),"
    if [ "${P8_SNAP_BPF:-0}" = 1 ]; then echo "\"bpf\": $(sudo ./bpf_prog_stats 2>/dev/null || echo "[]"),"; else echo "\"bpf\": [],"; fi
    echo "\"cpu_ticks\": {"
    first=1
    for p in micro_kernel epoll_server; do
        pid=$(pgrep -x $p | head -1)
        [ -z "$pid" ] && continue
        [ $first = 1 ] || echo ","
        echo "\"$p\": $(sudo awk '{print $14 + $15}' /proc/$pid/stat)"
        first=0
    done
    echo "}}"
} > "$OUT"
