# Phase 8 results

- top level: `phase8_v2` (2026-11-26), 6 workloads x 7 systems x 3 runs, all 126 runs completed.
  Tooling: light sampler (active entries only), eTran stack restarted before every run,
  bash `time`, no per-run eBPF program snapshots. Full data incl. time series: ~/phase8_results/phase8_v2
- `v1_sampler_perturbed/`: the first Phase 8 run. Its time-series sampler scanned the whole
  eBPF map every 2 ms (~10 GB/s memory traffic) and perturbed eTran: lower goodput (~6 vs
  ~8 Gb/s), extra misses (Bulk 20% vs 0%) and an apparent pacer failure (slack flows
  delivering 5x their pacing rate) that does not occur with the fixed sampler. Kept for
  reference only; do not use its eTran numbers. Its calibration (T = 500 / 553 ms) is also
  affected, so the p8_* deadlines are loose for the unperturbed stack (eTran ~8.2 Gb/s).
- control runs that found the causes: ~/phase8_results/ctl*
