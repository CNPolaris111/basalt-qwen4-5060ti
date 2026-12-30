#!/usr/bin/env python3
"""One-click Windows 11 server launcher for Basalt v0.12.0 + Qwen4-35B-A3B on RTX 5060 Ti 16GB.

Pure --kv nvfp4, 100% mathematically lossless NVFP4, 4-slot 256K context server.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import signal
import subprocess
import sys


class nvmlClockOffset_t(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint),
        ("type", ctypes.c_int),
        ("pstate", ctypes.c_int),
        ("clockOffsetMHz", ctypes.c_int),
        ("minClockOffsetMHz", ctypes.c_int),
        ("maxClockOffsetMHz", ctypes.c_int),
    ]


def set_clocks(mem_mhz: int, core_mhz: int, power_w: int = 0) -> None:
    try:
        nvml = ctypes.CDLL(r"C:\Windows\System32\nvml.dll")
        if nvml.nvmlInit_v2() != 0:
            return
        dev = ctypes.c_void_p()
        if nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev)) != 0:
            return
        if power_w > 0:
            nvml.nvmlDeviceSetPowerManagementLimit(dev, ctypes.c_uint(power_w * 1000))
        for ctype, val in [(2, mem_mhz), (0, core_mhz)]:
            st = nvmlClockOffset_t(ctypes.sizeof(nvmlClockOffset_t) | (1 << 24), ctype, 0, val, 0, 0)
            nvml.nvmlDeviceSetClockOffsets(dev, ctypes.byref(st))
        nvml.nvmlShutdown()
    except Exception:
        pass


ENGINE_ENV = {
    "BASALT_FUSED_SWIGLU": "1",
    "BASALT_DM_SM_RESERVE": "0",
    "BASALT_L2_PERSIST_MB": "16",
    "BASALT_ADAPT_GATE": "2",
    "BASALT_WIN_HIGH_PRIO": "1",
    "BASALT_WIN_X3D_OPT": "1",
    "BASALT_WDDM_FLOOR_MIB": "96",
    "BASALT_WDDM_HEADLESS_NVML": "1",
    "BASALT_WDDM_NVML_HEADROOM_MIB": "128",
    "BASALT_DF_FUSE_COMMIT": "1",
    "BASALT_UBTREE": "12",
    "BASALT_UBTREE_STOCH": "1",
    "BASALT_UBTREE_STOCH_TH": "0.32",
    "BASALT_UBTREE_OPT": "0",
    "BASALT_EARLY_DF": "1",
    "BASALT_DF_TREE_EARLY": "1",
    "BASALT_MOE_T8_GU": "1",
    "BASALT_MOE_T8_DOWN": "2",
    "BASALT_MID_TREE": "1",
    "BASALT_DM_ROUTER_FUSE": "1",
    "BASALT_ASYNC_QSA_COMPACT": "1",
    "BASALT_UBTREE_PRIO_TARGET_T": "0",
    "BASALT_CAND_ONDEMAND": "0",
    "BASALT_VERIFY_MAPPED_WAIT": "1",
    "BASALT_LAZY_WARM_GRAPHS": "1",
    "BASALT_DF_FUSE_TAIL": "1",
    "BASALT_LATE_TRIM_MIB": "64",
}


def main() -> None:
    ap = argparse.ArgumentParser(description="Launch Basalt Qwen4-35B-A3B server on Windows RTX 5060 Ti 16GB")
    ap.add_argument("--serve-dir", required=True, help="Basalt repo root containing the serve/ Python package")
    ap.add_argument("--python", default=sys.executable, help="Python executable for serve.server")
    ap.add_argument("--engine-bin", required=True, help="Path to patched basalt.exe")
    ap.add_argument("--model", required=True, help="Path to Qwen4-35B-A3B-NVFP4.basalt")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18099)
    ap.add_argument("--max-context", type=int, default=262144)
    ap.add_argument("--max-running", type=int, default=4)
    ap.add_argument("--vram-reserve-mib", type=int, default=320)
    ap.add_argument("--pool-workers", type=int, default=15)
    ap.add_argument("--draw-temp", type=float, default=0.70, help="DFlash2 stochastic draw temperature (default 0.70)")
    ap.add_argument("--no-oc", action="store_true", help="Do not apply NVML clock/power offsets")
    ap.add_argument("--mem-offset", type=int, default=6000, help="NVML mem offset (6000 -> 16801 MHz on 5060 Ti)")
    ap.add_argument("--core-offset", type=int, default=325, help="NVML core offset (325 -> 3142 MHz on 5060 Ti)")
    ap.add_argument("--power-limit", type=int, default=216, help="NVML power limit in Watts (default 216)")
    args = ap.parse_args()

    if not args.no_oc:
        set_clocks(args.mem_offset, args.core_offset, args.power_limit)

    env = os.environ.copy()
    env.update(ENGINE_ENV)

    cmd = [
        args.python, "-m", "serve.server",
        "--model", args.model,
        "--alias", "Qwen4-35B-A3B-NVFP4",
        "--engine-bin", args.engine_bin,
        "--host", args.host,
        "--port", str(args.port),
        "--kv", "nvfp4",
        "--max-context", str(args.max_context),
        "--max-running", str(args.max_running),
        "--vram-reserve-mib", str(args.vram_reserve_mib),
        "--pool-workers", str(args.pool_workers),
        "--ple-io", "ram",
        "--exp", "ple_dev=1",
        "--exp", f"df2_draw_temp={args.draw_temp:.2f}",
        "--fit-max-tokens",
    ]
    srv = subprocess.Popen(cmd, cwd=args.serve_dir, env=env)

    def cleanup(*_):
        try:
            srv.terminate()
            srv.wait(timeout=5)
        except Exception:
            try:
                srv.kill()
            except Exception:
                pass
        if not args.no_oc:
            set_clocks(0, 0)
        sys.exit(0)

    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)
    try:
        srv.wait()
    finally:
        if not args.no_oc:
            set_clocks(0, 0)


if __name__ == "__main__":
    main()
