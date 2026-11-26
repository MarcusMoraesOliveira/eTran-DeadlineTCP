#!/usr/bin/env python3
"""
Phase 7 workloads for deadline_client -w: one flow per line, sorted by start,
"start_us size_bytes deadline_us". Poisson arrivals at a given load of the
bottleneck C; sizes are multiples of the message size (1000 B).

  rpc   1000 flows, 2-32 KB uniform,                   load 0.6, D = 1 ms  + ideal x U(2, 8)
  web    300 flows, web search CDF (DCTCP paper),      load 0.7, D = 2 ms  + ideal x U(2, 6)
  bulk    20 flows, 10-50 MB uniform,                  load 0.8, D = 10 ms + ideal x U(2, 4)

ideal = size / C, C = 5 Gb/s (eTran bottleneck in this testbed: one receiver thread).

Usage: ./phase7_workload.py <outdir>   (fixed seeds: same files every time)
"""
import os
import random
import sys

C_BPS = 5e9
MSG = 1000

# web search flow sizes (KB, CDF), Alizadeh et al., DCTCP, SIGCOMM 2010
WEB_CDF = [(6, 0.15), (13, 0.2), (19, 0.3), (33, 0.4), (53, 0.53), (133, 0.6), (667, 0.7),
           (1333, 0.8), (3333, 0.9), (6667, 0.97), (20000, 1.0)]


def web_size(rng):
    u = rng.random()
    lo_s, lo_c = 1, 0.0
    for s, c in WEB_CDF:
        if u <= c:
            return lo_s + (s - lo_s) * (u - lo_c) / (c - lo_c)
        lo_s, lo_c = s, c
    return WEB_CDF[-1][0]


SPECS = {
    "rpc": dict(n=1000, load=0.6, base_us=1000, slack=(2, 8), seed=71, size=lambda r: r.randint(2, 32) * 1000),
    "web": dict(n=300, load=0.7, base_us=2000, slack=(2, 6), seed=72, size=lambda r: web_size(r) * 1000),
    "bulk": dict(n=20, load=0.8, base_us=10000, slack=(2, 4), seed=73, size=lambda r: r.uniform(10, 50) * 1e6),
}


def generate(name, spec):
    rng = random.Random(spec["seed"])
    sizes = [max(MSG, int(round(spec["size"](rng) / MSG)) * MSG) for _ in range(spec["n"])]
    mean = sum(sizes) / len(sizes)
    rate = spec["load"] * C_BPS / 8 / mean          # flows per second
    t, lines = 0.0, []
    for size in sizes:
        ideal_us = size * 8 / C_BPS * 1e6
        deadline = int(spec["base_us"] + ideal_us * rng.uniform(*spec["slack"]))
        lines.append((int(t * 1e6), size, deadline))
        t += rng.expovariate(rate)
    return lines, mean


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "phase7_workloads"
    os.makedirs(out, exist_ok=True)
    for name, spec in SPECS.items():
        lines, mean = generate(name, spec)
        with open(os.path.join(out, f"{name}.txt"), "w") as f:
            f.write(f"# {name}: {len(lines)} flows, mean {mean / 1e3:.1f} KB, load {spec['load']} of {C_BPS / 1e9:.0f} Gb/s\n")
            f.write("# start_us size_bytes deadline_us\n")
            for l in lines:
                f.write("%d %d %d\n" % l)
        total = sum(l[1] for l in lines)
        print(f"{name}: {len(lines)} flows, {total / 1e6:.0f} MB, arrivals over {lines[-1][0] / 1e3:.0f} ms, "
              f"sizes {min(l[1] for l in lines) / 1e3:.0f} KB..{max(l[1] for l in lines) / 1e6:.1f} MB, "
              f"deadlines {min(l[2] for l in lines) / 1e3:.1f}..{max(l[2] for l in lines) / 1e3:.0f} ms")


if __name__ == "__main__":
    main()
