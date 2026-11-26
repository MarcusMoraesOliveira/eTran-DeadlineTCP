#!/bin/bash
# Phase 8: one command per experiment. Runs workloads x systems, REPS runs each,
# collects everything per run, then builds the per-flow dataset and the plots.
#
#   ./run_experiment.sh <name> "<workloads>" "<systems>" [reps]
#
#   workloads  files in phase8_workloads/ without .txt: rpc web bulk p6_<config>_N<n>
#   systems    etran                 eTran TCP, deadlines only evaluated (-D)
#              modes d2tcp hybrid    DeadlineTCP with that policy (micro_kernel -P)
#              cubic bbr dctcp       Linux kernel TCP (same client/server, no libetran)
#
# Output: $HOME/phase8_results/<name>/  (refuses to reuse a name unless RESUME=1;
# with RESUME=1 existing runs are never overwritten)
#   <workload>/<system>/<rep>/  client.log  ts.csv | ss.txt  flows_tx.jsonl  flows_rx.jsonl
#                               snap_{tx,rx}_{before,after}.json
#   meta.json, then phase8_collect.py -> flows.csv runs.csv timeseries.csv summary.csv/json
#   and phase8_plot.py -> plots/
#
# Runs on the receiver (node-5); the sender is $SENDER (control network).
set -u
cd "$(dirname "$0")"
NAME=${1:?usage: $0 <name> "<workloads>" "<systems>" [reps]}
WORKLOADS=${2:?workloads}
SYSTEMS=${3:?systems}
REPS=${4:-5}
TIMEOUT=${TIMEOUT:-30}
SENDER=${SENDER:-node-4-ctl}
SERVER_IP=${SERVER_IP:-10.10.1.2}
APP_CPU=${APP_CPU:-2}
MSG=1000
ETRAN=$HOME/eTran-DeadlineTCP/eTran
TCP_APP=$ETRAN/tcp_app
ENV="ETRAN_PROTO=tcp ETRAN_NR_APP_THREADS=1 ETRAN_NR_NIC_QUEUES=1 LD_PRELOAD=../shared_lib/libetran.so"
MK_BASE=${MK_BASE:-"-g 8192 -t 65536"}
OUT=$HOME/phase8_results/$NAME

if [ -e "$OUT" ] && [ "${RESUME:-0}" != 1 ]; then
    echo "$OUT exists: choose another name (or RESUME=1 to add missing runs)" >&2; exit 1
fi
mkdir -p "$OUT"
for wl in $WORKLOADS; do
    [ -f phase8_workloads/$wl.txt ] || { echo "no workload phase8_workloads/$wl.txt" >&2; exit 1; }
    cp -n phase8_workloads/$wl.txt "$OUT/"
done
ssh $SENDER "mkdir -p /tmp/p8wl"; scp -q phase8_workloads/*.txt $SENDER:/tmp/p8wl/
for f in phase8_sampler.py phase8_ss_sampler.sh phase8_snapshot.sh phase8_sender_run.sh phase6_flowdump.py deadline_stats.py; do
    scp -q $f $SENDER:$TCP_APP/
done
# per-program eBPF run time / count (small cost per program run, the same for all systems)
# P8_BPF_STATS=0 / P8_SAMPLER=0 turn the instrumentation off (control runs)
P8_BPF_STATS=${P8_BPF_STATS:-1}
P8_SAMPLER=${P8_SAMPLER:-1}
P8_COLLECT=${P8_COLLECT:-1}   # 0: no eBPF snapshots / per-flow dumps (bisecting)
# per-program eBPF stats in the snapshots: off by default. Opening the programs by id
# right after a client exits (its per-app egress program is being torn down) made every
# second eTran run on the same micro_kernel crash; the sender's egress program is gone
# after the client exits anyway. Measure eBPF cost separately (P8_SNAP_BPF=1 at own risk)
export P8_SNAP_BPF=${P8_SNAP_BPF:-0}
sudo sysctl -q kernel.bpf_stats_enabled=$P8_BPF_STATS; ssh $SENDER "sudo sysctl -q kernel.bpf_stats_enabled=$P8_BPF_STATS"
[ -f "$OUT/meta.json" ] || cat > "$OUT/meta.json" <<EOF
{"name": "$NAME", "date": "$(date -Iseconds)", "git": "$(git -C $ETRAN rev-parse --short HEAD)$(git -C $ETRAN diff --quiet || echo -dirty)",
 "workloads": "$WORKLOADS", "systems": "$SYSTEMS", "reps": $REPS, "mk_base": "$MK_BASE", "kernel": "$(uname -r)",
 "fresh_stack_per_run": ${P8_FRESH:-1}, "bpf_stats": $P8_BPF_STATS, "bpf_snapshots": $P8_SNAP_BPF, "sampler": $P8_SAMPLER, "receiver": "$(hostname -s)", "nic": "1 queue (ethtool -L combined 1), rx-usecs 5, set by micro_kernel; XDP detached for Linux runs", "sender": "$(ssh $SENDER hostname -s)", "timeout_s": $TIMEOUT, "app_cpu": "$APP_CPU"}
EOF

mode=""
etran_up() {  # $1 = policy
    [ "$mode" = "etran-$1" ] && return 0
    sudo pkill -x epoll_server; sleep 1
    MK_ARGS="$MK_BASE -P $1" ./phase6_bench.sh restart > /dev/null || { echo "eTran start failed"; exit 1; }
    mode=etran-$1
}
# eTran clients always use source ports 1000, 1001, ...: a run started while the
# receiver still tears down the previous run's connections reuses their 4-tuples
# and broke in loss recovery (every second run failed without the sampler's delay)
etran_wait_idle() {
    for _ in $(seq 100); do
        n=$(sudo bpftool -j map dump name bpf_tcp_conn_ma 2>/dev/null | python3 -c "import json,sys; print(len(json.load(sys.stdin)))" 2>/dev/null)
        [ "${n:-0}" = 0 ] && return 0
        sleep 0.1
    done
    echo "  warning: $n receiver connections still open after 10 s"
}
linux_up() {  # $1 = congestion control
    [ "$mode" = "linux-$1" ] && return 0
    ./phase6_bench.sh stop > /dev/null 2>&1; sleep 2
    # the micro_kernel leaves its XDP program attached when it exits: Linux
    # baselines (Phase 7) ran with eTran's XDP hook on every received packet
    sudo ip link set dev ens1f1np1 xdp off; ssh $SENDER "sudo ip link set dev ens1f1np1 xdp off"
    sudo sysctl -q net.ipv4.tcp_congestion_control=$1; ssh $SENDER "sudo sysctl -q net.ipv4.tcp_congestion_control=$1"
    sudo pkill -x epoll_server; sleep 1
    (setsid taskset -c $APP_CPU ./epoll_server -i $SERVER_IP -b $MSG -l 4096 > /tmp/epoll_server_linux.log 2>&1 < /dev/null &)
    sleep 1
    pgrep -x epoll_server > /dev/null || { echo "linux epoll_server failed"; cat /tmp/epoll_server_linux.log; exit 1; }
    mode=linux-$1
}

for wl in $WORKLOADS; do
    nflows=$(grep -vc '^#' phase8_workloads/$wl.txt)
    for sys in $SYSTEMS; do
        case $sys in
            etran) KIND=etran; CMD="sudo timeout -s KILL $TIMEOUT taskset -c $APP_CPU env $ENV ./deadline_client -D" ;;
            modes|d2tcp|hybrid) KIND=etran; CMD="sudo timeout -s KILL $TIMEOUT taskset -c $APP_CPU env $ENV ./deadline_client" ;;
            cubic|bbr|dctcp) KIND=linux; CMD="timeout -s KILL $TIMEOUT taskset -c $APP_CPU ./deadline_client -D -C $sys" ;;
            *) echo "unknown system $sys"; exit 1 ;;
        esac
        for rep in $(seq "$REPS"); do
            D=$OUT/$wl/$sys/$rep
            [ -e "$D/client.log" ] && continue
            # fresh server for Linux and for many-connection workloads: state of
            # the previous run's closed connections degraded the next runs (Phase 7)
            # P8_FRESH=1 (default): restart eTran before every run. A run on a stack
            # that already ran a client failed in loss recovery about every second time
            # (timing dependent, not found yet); the first run after a start never did
            if [ $KIND = linux ] || [ "$nflows" -gt 100 ] || [ "${P8_FRESH:-1}" = 1 ]; then mode=""; fi
            case $sys in
                etran) etran_up modes ;;
                modes|d2tcp|hybrid) etran_up $sys ;;
                *) linux_up $sys ;;
            esac
            [ $KIND = etran ] && etran_wait_idle
            sleep "${P8_GAP:-0}"
            mkdir -p "$D"
            RX_T0=$(python3 -c 'import time; print(time.monotonic_ns())')
            [[ $P8_COLLECT =~ ^(1|s)$ ]] && ./phase8_snapshot.sh "$D/snap_rx_before.json"
            ssh $SENDER "P8_SAMPLER=$P8_SAMPLER P8_COLLECT=$P8_COLLECT P8_TIME=${P8_TIME:-1} P8_SNAP_BPF=${P8_SNAP_BPF:-1} $TCP_APP/phase8_sender_run.sh $KIND $SERVER_IP $CMD -i $SERVER_IP -b $MSG -w /tmp/p8wl/$wl.txt" > "$D/client.log" 2>&1
            [[ $P8_COLLECT =~ ^(1|s)$ ]] && ./phase8_snapshot.sh "$D/snap_rx_after.json"
            [[ $P8_COLLECT =~ ^(1|d)$ ]] && [ $KIND = etran ] && sudo python3 phase6_flowdump.py "$RX_T0" > "$D/flows_rx.jsonl" 2>/dev/null
            scp -q $SENDER:/tmp/p8_snap_before.json "$D/snap_tx_before.json"
            scp -q $SENDER:/tmp/p8_snap_after.json "$D/snap_tx_after.json"
            if [ $KIND = etran ]; then
                scp -q $SENDER:/tmp/p8_ts.csv "$D/ts.csv"
                scp -q $SENDER:/tmp/p8_flows.jsonl "$D/flows_tx.jsonl"
            else
                scp -q $SENDER:/tmp/p8_ss.txt "$D/ss.txt"
            fi
            ex=$(grep -o 'EXIT=[0-9]*' "$D/client.log")
            echo "$wl $sys rep=$rep $ex $(grep -o 'deadlines_met [0-9/]*' "$D/client.log") $(grep -o 'goodput_Mbps [0-9.]*' "$D/client.log")"
            if [ "$ex" != EXIT=0 ]; then
                mode=""
                ssh $SENDER 'sudo pkill -x deadline_client' 2>/dev/null
            fi
        done
    done
done
./phase6_bench.sh stop > /dev/null 2>&1
sudo pkill -x epoll_server
sudo sysctl -q net.ipv4.tcp_congestion_control=cubic; ssh $SENDER "sudo sysctl -q net.ipv4.tcp_congestion_control=cubic"
sudo sysctl -q kernel.bpf_stats_enabled=0; ssh $SENDER "sudo sysctl -q kernel.bpf_stats_enabled=0"
python3 phase8_collect.py "$OUT" && python3 phase8_plot.py "$OUT"
echo "EXPERIMENT_DONE $OUT"
