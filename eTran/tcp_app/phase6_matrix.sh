#!/bin/bash
# Phase 6 matrix: N in {2,4,8,16} x {baseline, staggered, tight}, REPS runs each,
# TOTAL bytes split evenly across the N flows. Failed runs (stall/crash) are kept
# as results. T = TOTAL at the measured capacity (~5.3 Gb/s, baseline FCTs).
#   staggered: flow i deadline = 1.25 * T * (i+1) / N  (feasible in EDF order)
#   tight:     every flow deadline = 0.75 * T           (infeasible in aggregate)
#   twoclass:  first half 0.85 * T_B, second half 1.7 * T_B, T_B = measured baseline
#              makespan (~650 ms): Phase 5 (one urgent flow, one with slack) with N flows
# CONFIGS selects which configs to run (default: all)
cd "$(dirname "$0")"
REPS=${REPS:-10}
TOTAL=${TOTAL:-400000000}
CAP_BPS=${CAP_BPS:-5300000000}
T_US=$((TOTAL * 8 * 1000000 / CAP_BPS))
T_B_US=${T_B_US:-650000}
CONFIGS=${CONFIGS:-"baseline staggered tight twoclass"}
export TIMEOUT=${TIMEOUT:-10}

./phase6_bench.sh restart || exit 1
for N in 2 4 8 16; do
    BYTES=$((TOTAL / N / 1000 * 1000))
    STAG=$(for i in $(seq 0 $((N - 1))); do echo $((T_US * 125 * (i + 1) / (100 * N))); done | paste -sd,)
    TIGHT=$(for i in $(seq $N); do echo $((T_US * 75 / 100)); done | paste -sd,)
    TWO=$(for i in $(seq 0 $((N - 1))); do [ $i -lt $((N / 2)) ] && echo $((T_B_US * 85 / 100)) || echo $((T_B_US * 170 / 100)); done | paste -sd,)
    for c in $CONFIGS; do
        case $c in
            baseline) ./phase6_bench.sh run baseline $N $REPS $BYTES 0 ;;
            staggered) ./phase6_bench.sh run staggered $N $REPS $BYTES $STAG ;;
            tight) ./phase6_bench.sh run tight $N $REPS $BYTES $TIGHT ;;
            twoclass) ./phase6_bench.sh run twoclass $N $REPS $BYTES $TWO ;;
        esac
    done
done
./phase6_bench.sh stop > /dev/null 2>&1
echo MATRIX_DONE
