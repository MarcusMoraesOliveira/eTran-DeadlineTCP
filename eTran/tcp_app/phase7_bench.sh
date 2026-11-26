#!/bin/bash
# Phase 7: workloads (phase7_workload.py) x systems, REPS runs each.
#   etran   eTran TCP without deadlines (deadlines only evaluated: -D)
#   dtcp    DeadlineTCP on eTran
#   cubic, bbr, dctcp   Linux kernel TCP, same client/server without libetran
#                       (dctcp without ECN marking at the switch: ~Reno)
# Runs on the receiver (node-5); eTran start/stop/restart via phase6_bench.sh,
# which never writes results. Output: $OUT/<workload>/<system>/<rep>/client.log
# (one FLOW line per flow). OUT must not exist yet unless RESUME=1.
#
# Usage: ./phase7_bench.sh [workloads] [systems]   e.g. "rpc web bulk" "etran dtcp cubic"
set -u
cd "$(dirname "$0")"
WORKLOADS=${1:-"rpc web bulk"}
SYSTEMS=${2:-"etran dtcp cubic bbr dctcp"}
REPS=${REPS:-5}
TIMEOUT=${TIMEOUT:-30}
OUT=${OUT:-$HOME/phase7_results}
SENDER=${SENDER:-node-4-ctl}
IF=${IF:-ens1f1np1}
SERVER_IP=${SERVER_IP:-10.10.1.2}
APP_CPU=${APP_CPU:-2}
MSG=1000
ETRAN=$HOME/eTran-DeadlineTCP/eTran
ENV="ETRAN_PROTO=tcp ETRAN_NR_APP_THREADS=1 ETRAN_NR_NIC_QUEUES=1 LD_PRELOAD=../shared_lib/libetran.so"

case "$OUT" in *phase6*) echo "refusing to write into Phase 6 results: $OUT" >&2; exit 1 ;; esac
if [ -e "$OUT" ] && [ "${RESUME:-0}" != 1 ]; then
    echo "$OUT exists: set OUT to a new directory (or RESUME=1 to add runs)" >&2; exit 1
fi
mkdir -p "$OUT"
cp -n phase7_workloads/*.txt "$OUT/" 2>/dev/null
scp -q phase7_workloads/*.txt $SENDER:/tmp/

mode=""
etran_up() {
    [ "$mode" = etran ] && return 0
    sudo pkill -x epoll_server; sleep 1
    ./phase6_bench.sh restart > /dev/null || { echo "eTran start failed"; exit 1; }
    mode=etran
}
linux_up() {  # $1 = congestion control
    [ "$mode" = "linux-$1" ] && return 0
    ./phase6_bench.sh stop > /dev/null 2>&1; sleep 2
    sudo sysctl -q net.ipv4.tcp_congestion_control=$1; ssh $SENDER "sudo sysctl -q net.ipv4.tcp_congestion_control=$1"
    sudo pkill -x epoll_server; sleep 1
    (setsid taskset -c $APP_CPU ./epoll_server -i $SERVER_IP -b $MSG -l 4096 > /tmp/epoll_server_linux.log 2>&1 < /dev/null &)
    sleep 1
    pgrep -x epoll_server > /dev/null || { echo "linux epoll_server failed"; cat /tmp/epoll_server_linux.log; exit 1; }
    mode=linux-$1
}

for wl in $WORKLOADS; do
    for sys in $SYSTEMS; do
        case $sys in
            etran) CMD="sudo timeout -s KILL $TIMEOUT taskset -c $APP_CPU env $ENV ./deadline_client -D" ;;
            dtcp) CMD="sudo timeout -s KILL $TIMEOUT taskset -c $APP_CPU env $ENV ./deadline_client" ;;
            cubic|bbr|dctcp) CMD="timeout -s KILL $TIMEOUT taskset -c $APP_CPU ./deadline_client -D -C $sys" ;;
            *) echo "unknown system $sys"; exit 1 ;;
        esac
        for rep in $(seq "$REPS"); do
            D=$OUT/$wl/$sys/$rep
            [ -e "$D/client.log" ] && continue   # RESUME: never overwrite a run
            # (re)start the stack for every run: after a failed run mode is
            # cleared and this restarts it (was outside the loop: runs after a
            # failure ran on a broken stack)
            # FRESH=1: restart the server for every run (RPC: 1000 closed connections
            # per run degraded the next runs, Linux 1000/1000 -> 0/1000 met)
            [ "${FRESH:-0}" = 1 ] && mode=""
            case $sys in etran|dtcp) etran_up ;; *) linux_up $sys ;; esac
            mkdir -p "$D"
            ssh $SENDER "cd $ETRAN/tcp_app; $CMD -i $SERVER_IP -b $MSG -w /tmp/$wl.txt; echo EXIT=\$?" > "$D/client.log" 2>&1
            ex=$(grep -o 'EXIT=[0-9]*' "$D/client.log")
            echo "$wl $sys rep=$rep $ex $(grep -o 'deadlines_met [0-9/]*' "$D/client.log") $(grep -o 'goodput_Mbps [0-9.]*' "$D/client.log")"
            if [ "$ex" != EXIT=0 ]; then
                mode=""   # restart before the next run
                ssh $SENDER 'sudo pkill -x deadline_client' 2>/dev/null
            fi
        done
    done
done
./phase6_bench.sh stop > /dev/null 2>&1
sudo pkill -x epoll_server
sudo sysctl -q net.ipv4.tcp_congestion_control=cubic; ssh $SENDER "sudo sysctl -q net.ipv4.tcp_congestion_control=cubic"
echo PHASE7_DONE
