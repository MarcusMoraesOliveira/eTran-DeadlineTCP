#!/bin/bash
# Phase 6 stress benchmark: N concurrent flows on the same bottleneck.
#
# Runs on the receiver (node-5). The sender is $SENDER (node-4), reached over
# passwordless ssh. Each run: one deadline_client process on the sender with
# N flows, the server stays up. Collected per run under $OUT/<config>/N<n>/<rep>:
#   client.log   deadline_client output (per-flow FCT, MET/MISSED)
#   flows.jsonl  sender deadline_map entries of the run (retx_bytes, srtt, ...)
#   nic_*.txt    NIC counters before/after on both hosts
#
# Usage: ./phase6_bench.sh start             start micro_kernels + server
#        ./phase6_bench.sh restart           stop + start, retried up to 5 times
#        ./phase6_bench.sh run <config> <N> <reps> <bytes_per_flow> <deadline_list|0>
#        ./phase6_bench.sh stop
set -u

# control network address: ssh over the experiment link breaks once XDP is attached
SENDER=${SENDER:-node-4-ctl}
IF=${IF:-ens1f1np1}
SERVER_IP=${SERVER_IP:-10.10.1.2}
CLIENT_IP=${CLIENT_IP:-10.10.1.1}
MSG=${MSG:-1000}
TIMEOUT=${TIMEOUT:-30}
OUT=${OUT:-$HOME/phase6_results}
ETRAN=$HOME/eTran-DeadlineTCP/eTran
# apps pinned away from the NIC IRQ core (NAPI runs the eBPF fast path, cpu 18)
# and the micro_kernel thread (cpu 19): sharing a core with NAPI halves throughput
APP_CPU=${APP_CPU:-2}
# -g: NIC ring length (default 2048). The receiver drops bursts (rx_out_of_buffer)
# with 2048, and eTran loss recovery often stalls after heavy loss
# -t: 64 KB send buffers, 512 KB receive buffers (default -l): in-flight data stays
# well below the receive window (sending past it was the main source of loss)
MK_ARGS=${MK_ARGS:--g 8192 -t 65536}
ENV="ETRAN_PROTO=tcp ETRAN_NR_APP_THREADS=1 ETRAN_NR_NIC_QUEUES=1 LD_PRELOAD=../shared_lib/libetran.so"

nic() { ethtool -S "$IF" | grep -E 'rx_out_of_buffer|rx_discards_phy|rx_xdp_drop|tx_xdp_err|tx_xdp_full|rx_wqe_err|tx_errors_phy|rx_packets_phy|tx_packets_phy'; }

start_mk() {  # $1 = host ("" = local)
    local run="bash -s"
    [ -n "$1" ] && run="ssh $1 bash -s"
    $run <<EOF
sudo pkill -x micro_kernel; sleep 1; sudo rm -f /tmp/micro_kernel_socket
cd $ETRAN/micro_kernel && (setsid bash -c "sleep infinity < /dev/null 2> /dev/null | sudo ./micro_kernel -i $IF -q 1 $MK_ARGS > /tmp/micro_kernel.log 2>&1" < /dev/null > /dev/null 2>&1 &)
for _ in \$(seq 100); do [ -S /tmp/micro_kernel_socket ] && break; sleep 0.1; done
if [ -S /tmp/micro_kernel_socket ]; then echo "micro_kernel up on \$(hostname -s)"; else echo micro_kernel failed; tail /tmp/micro_kernel.log; exit 1; fi
EOF
}

start_server() {
    for _ in 1 2 3; do
        sudo pkill -x epoll_server; sleep 1
        cd "$ETRAN/tcp_app" && (setsid sudo taskset -c $APP_CPU env $ENV ./epoll_server -i "$SERVER_IP" -b "$MSG" -l 4096 > /tmp/epoll_server.log 2>&1 < /dev/null &)
        sleep 2
        pgrep -x epoll_server > /dev/null && { echo "epoll_server up"; return 0; }
        cat /tmp/epoll_server.log
    done
    echo "epoll_server failed"; exit 1
}

case "$1" in
start)
    # static neighbors: ARP is unreliable once XDP is attached
    ping -c 2 -W 1 "$CLIENT_IP" > /dev/null
    sudo ip neigh replace "$CLIENT_IP" lladdr "$(ssh $SENDER cat /sys/class/net/$IF/address)" dev "$IF" nud permanent
    ssh $SENDER "sudo ip neigh replace $SERVER_IP lladdr $(cat /sys/class/net/$IF/address) dev $IF nud permanent"
    start_mk "" && start_mk "$SENDER" && start_server
    ;;
restart)
    # the server registration sometimes fails right after a micro_kernel start
    for try in 1 2 3 4 5; do
        "$0" stop > /dev/null 2>&1; sleep 2
        "$0" start && exit 0
        echo "start attempt $try failed"
    done
    exit 1
    ;;
stop)
    sudo pkill -x epoll_server; sudo pkill -x micro_kernel
    ssh $SENDER "sudo pkill -x deadline_client; sudo pkill -x micro_kernel"
    sleep 1
    # killed apps leak their RSS context (ethtool -X context new); the NIC runs out after ~15
    CL='for i in $(seq 1 64); do sudo ethtool -X '$IF' delete context $i 2>/dev/null; done'
    bash -c "$CL"; ssh $SENDER "$CL"
    # killed apps also leak their shared memory (BufferPool_/UMEM_/LRPC_, ~0.5 GB
    # per app): /dev/shm fills up and the micro_kernel dies with SIGBUS in bp_init
    SHM='sudo rm -f /dev/shm/BufferPool_* /dev/shm/UMEM_* /dev/shm/LRPC_*'
    bash -c "$SHM"; ssh $SENDER "$SHM"
    ;;
run)
    CONFIG=$2 N=$3 REPS=$4 BYTES=$5 DL=$6
    if [ "$DL" = 0 ]; then DL=$(printf '0%.0s,' $(seq "$N")); DL=${DL%,}; fi
    for rep in $(seq "$REPS"); do
        D=$OUT/$CONFIG/N$N/$rep
        mkdir -p "$D"
        echo "$DL" > "$D/deadlines"
        RX_T0=$(python3 -c 'import time; print(time.monotonic_ns())')
        nic > "$D/nic_rx_before.txt"; ssh $SENDER "$(declare -f nic); IF=$IF; nic" > "$D/nic_tx_before.txt"
        ssh $SENDER "cd $ETRAN/tcp_app
            T0=\$(python3 -c 'import time; print(time.monotonic_ns())')
            sudo timeout -s KILL $TIMEOUT taskset -c $APP_CPU env $ENV ./deadline_client -i $SERVER_IP -b $MSG -n $BYTES -f $DL
            echo EXIT=\$?
            sudo python3 phase6_flowdump.py \$T0 > /tmp/flows.jsonl" > "$D/client.log" 2>&1
        scp -q $SENDER:/tmp/flows.jsonl "$D/flows.jsonl"
        sudo python3 "$ETRAN/tcp_app/phase6_flowdump.py" "$RX_T0" > "$D/rx_flows.jsonl" 2>/dev/null
        nic > "$D/nic_rx_after.txt"; ssh $SENDER "$(declare -f nic); IF=$IF; nic" > "$D/nic_tx_after.txt"
        ex=$(grep -o 'EXIT=[0-9]*' "$D/client.log")
        echo "$CONFIG N=$N rep=$rep $ex $(grep -c MET "$D/client.log") met, $(grep -c MISSED "$D/client.log") missed"
        if [ "$ex" != EXIT=0 ]; then
            # stalled flow: restart everything so the next run starts clean
            echo "  run failed, restarting micro_kernels"
            "$0" restart > /dev/null || { echo restart failed; exit 1; }
        fi
        sleep 0.5
    done
    ;;
*) echo "usage: $0 start|stop|run ..." >&2; exit 1 ;;
esac
