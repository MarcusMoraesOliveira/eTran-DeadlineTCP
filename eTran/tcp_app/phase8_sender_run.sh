#!/bin/bash
# Phase 8, on the sender for one run: t0, snapshot, sampler, client, snapshot,
# per-flow eBPF counters. Output in /tmp/p8_* (fetched by run_experiment.sh).
# Usage: ./phase8_sender_run.sh <etran|linux> <server_ip> <client command...>
cd "$(dirname "$0")"
KIND=$1 SERVER_IP=$2; shift 2
SAMPLER_CPU=${SAMPLER_CPU:-10}
rm -f /tmp/p8_ts.csv /tmp/p8_ss.txt /tmp/p8_flows.jsonl /tmp/p8_snap_*.json
T0=$(python3 -c 'import time; print(time.monotonic_ns())')
echo "T0 $T0"
./phase8_snapshot.sh /tmp/p8_snap_before.json
if [ "$KIND" = etran ]; then
    sudo rm -f /tmp/p8_ts.csv.ready
    (sudo taskset -c $SAMPLER_CPU python3 phase8_sampler.py /tmp/p8_ts.csv $T0 2 120 > /tmp/p8_sampler.log 2>&1 &)
    for _ in $(seq 100); do [ -e /tmp/p8_ts.csv.ready ] && break; sleep 0.05; done
else
    (taskset -c $SAMPLER_CPU ./phase8_ss_sampler.sh /tmp/p8_ss.txt $SERVER_IP 50000 0.01 > /dev/null 2>&1 &)
fi
sleep 0.5
/usr/bin/time -f "CLIENT_CPU user %U sys %S elapsed %e" "$@"
echo "EXIT=$?"
sudo pkill -TERM -f '^python3 phase8_sampler.py'; pkill -TERM -f phase8_ss_sampler.sh
for _ in $(seq 50); do pgrep -f '^python3 phase8_sampler.py' > /dev/null || break; sleep 0.1; done
./phase8_snapshot.sh /tmp/p8_snap_after.json
[ "$KIND" = etran ] && sudo python3 phase6_flowdump.py $T0 > /tmp/p8_flows.jsonl
true
