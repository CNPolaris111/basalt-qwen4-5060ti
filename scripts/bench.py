#!/usr/bin/env python3
"""Reproducible official basalt-bench runner (pure --kv nvfp4, single standalone run)."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

from serve import ENGINE_ENV, set_clocks


def main() -> None:
    ap = argparse.ArgumentParser(description="Run official basalt-bench (pure --kv nvfp4)")
    ap.add_argument("--bench-bin", required=True, help="Path to patched basalt-bench.exe")
    ap.add_argument("--model", required=True, help="Path to Qwen4-35B-A3B-NVFP4.basalt")
    ap.add_argument("--prefill", default="16384,65536", help="Prefill prompt lengths (default: 16384,65536)")
    ap.add_argument("--tests", default="conv,struct,prose", help="Decode fixtures (default: conv,struct,prose)")
    ap.add_argument("--max-context", type=int, default=66661)
    ap.add_argument("--vram-reserve-mib", type=int, default=256)
    ap.add_argument("--pool-workers", type=int, default=15)
    ap.add_argument("--draw-temp", type=float, default=0.70)
    ap.add_argument("--seed", type=int, default=None, help="Optional fixed seed for deterministic A/B verification")
    ap.add_argument("--apply-oc", action="store_true", help="Apply NVML OC before bench and reset after")
    ap.add_argument("--mem-offset", type=int, default=6000)
    ap.add_argument("--core-offset", type=int, default=325)
    ap.add_argument("--power-limit", type=int, default=216)
    args = ap.parse_args()

    if args.apply_oc:
        set_clocks(args.mem_offset, args.core_offset, args.power_limit)

    env = os.environ.copy()
    env.update(ENGINE_ENV)

    cmd = [
        args.bench_bin,
        "--model", args.model,
        "-p", args.prefill,
        "-t", args.tests,
    ]
    if args.seed is not None:
        cmd.extend(["--seed", str(args.seed)])
    cmd.extend([
        "--",
        "--kv", "nvfp4",
        "--max-context", str(args.max_context),
        "--vram-reserve-mib", str(args.vram_reserve_mib),
        "--pool-workers", str(args.pool_workers),
        "--ple-io", "ram",
        "--exp", "ple_dev=1",
        "--exp", f"df2_draw_temp={args.draw_temp:.2f}",
    ])

    print("Running:", " ".join(cmd), flush=True)
    try:
        rc = subprocess.call(cmd, env=env)
    finally:
        if args.apply_oc:
            set_clocks(0, 0)
    sys.exit(rc)


if __name__ == "__main__":
    main()
