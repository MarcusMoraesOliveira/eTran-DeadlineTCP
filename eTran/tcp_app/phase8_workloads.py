#!/usr/bin/env python3
"""
Phase 8: every experiment as a workload file for deadline_client -w
("start_us size_bytes deadline_us" per line), so one runner and one per-flow
schema cover Phases 6 and 7.

  rpc, web, bulk                 Phase 7 workloads (phase7_workload.py, same seeds)
  p6_<config>_N<n>               Phase 6 scenarios: N flows start together, 400 MB split evenly
      twoclass   first half 0.85 T_B, second half 1.7 T_B      (T_B = 650 ms, baseline makespan)
      tight      every flow 0.75 T                              (T = 400 MB at 5.3 Gb/s = 604 ms)
      staggered  flow i: 1.25 T (i + 1) / N

  p8_<config>_N<n>               the same scenarios recalibrated for the -w client: T = measured
                                 eTran makespan of 400 MB (phase8_calib, 3 runs: N=4 446-541 ms,
                                 N=16 549-559 ms) -> T_N4 = 500 ms, T_N16 = 553 ms; twoclass
                                 0.85 T / 1.7 T, tight 0.75 T

Note: Phase 6 itself ran these with deadline_client -f (1000 B writes, round
robin); with -w the client writes up to 64 KB per call, so numbers differ.

Usage: ./phase8_workloads.py [outdir]   (default phase8_workloads)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import phase7_workload as p7  # noqa: E402

TOTAL = 400_000_000
T_US = TOTAL * 8 * 1_000_000 // 5_300_000_000     # 603773, as phase6_matrix.sh
T_B_US = 650_000


def p6(config, n):
    size = TOTAL // n // 1000 * 1000
    out = []
    for i in range(n):
        if config == "twoclass":
            dl = T_B_US * 85 // 100 if i < n // 2 else T_B_US * 170 // 100
        elif config == "tight":
            dl = T_US * 75 // 100
        else:
            dl = T_US * 125 * (i + 1) // (100 * n)
        out.append((0, size, dl))
    return out


T_P8_US = {4: 500_000, 16: 553_000}


def p8(config, n):
    size = TOTAL // n // 1000 * 1000
    t = T_P8_US[n]
    if config == "twoclass":
        return [(0, size, t * 85 // 100 if i < n // 2 else t * 170 // 100) for i in range(n)]
    return [(0, size, t * 75 // 100) for _ in range(n)]


def write(path, header, lines):
    with open(path, "w") as f:
        f.write(f"# {header}\n# start_us size_bytes deadline_us\n")
        for l in lines:
            f.write("%d %d %d\n" % l)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "phase8_workloads"
    os.makedirs(out, exist_ok=True)
    for name, spec in p7.SPECS.items():
        lines, mean = p7.generate(name, spec)
        write(os.path.join(out, f"{name}.txt"),
              f"{name}: {len(lines)} flows, mean {mean / 1e3:.1f} KB, load {spec['load']} of {p7.C_BPS / 1e9:.0f} Gb/s", lines)
    for config in ("twoclass", "tight", "staggered"):
        for n in (2, 4, 8, 16):
            write(os.path.join(out, f"p6_{config}_N{n}.txt"), f"Phase 6 {config}, N = {n}, 400 MB total", p6(config, n))
    for config, n in (("twoclass", 4), ("twoclass", 16), ("tight", 16)):
        write(os.path.join(out, f"p8_{config}_N{n}.txt"), f"Phase 8 {config}, N = {n}, 400 MB total, T = {T_P8_US[n] // 1000} ms", p8(config, n))
    print("\n".join(sorted(os.listdir(out))))


if __name__ == "__main__":
    main()
