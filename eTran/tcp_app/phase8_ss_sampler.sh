#!/bin/bash
# Phase 8 sampler for Linux TCP baselines: ss -tin of the connections to the
# server every interval until killed. Raw output, parsed by phase8_collect.py.
# Usage: ./phase8_ss_sampler.sh <out> <server_ip> <port> [interval_s=0.01]
OUT=$1 IP=$2 PORT=$3 IV=${4:-0.01}
T0=$(date +%s%N)
trap 'exit 0' TERM INT
: > "$OUT"
while true; do
    echo "T $(( ($(date +%s%N) - T0) / 1000 ))" >> "$OUT"
    ss -tinH state established dst "$IP" dport = ":$PORT" >> "$OUT" 2>/dev/null
    sleep "$IV"
done
