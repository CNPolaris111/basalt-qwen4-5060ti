"""Safe Windows NVML GDDR7 & Core clock-offset controller for Blackwell (RTX 5060 Ti).

Uses nvmlDeviceSetClockOffsets (Driver 555+/616+) on P-state 0.
Supports setting offsets, reading current offsets & live clocks, and resetting to 0.
"""
from __future__ import annotations

import ctypes
import subprocess
import sys


class nvmlClockOffset_t(ctypes.Structure):
    _fields_ = [
        ("version", ctypes.c_uint),
        ("type", ctypes.c_int),       # 0=GRAPHICS, 1=SM, 2=MEM
        ("pstate", ctypes.c_int),     # 0=P0
        ("clockOffsetMHz", ctypes.c_int),
        ("minClockOffsetMHz", ctypes.c_int),
        ("maxClockOffsetMHz", ctypes.c_int),
    ]


NVML_STRUCT_VERSION = lambda sz, ver: sz | (ver << 24)


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: win_nvml_oc.py status | reset | set <mem_mhz> <core_mhz>")
        sys.exit(1)

    nvml = ctypes.CDLL(r"C:\Windows\System32\nvml.dll")
    assert nvml.nvmlInit_v2() == 0, "nvmlInit_v2 failed"
    dev = ctypes.c_void_p()
    assert nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev)) == 0

    def get_off(ctype: int) -> tuple[int, int, int]:
        st = nvmlClockOffset_t()
        st.version = NVML_STRUCT_VERSION(ctypes.sizeof(st), 1)
        st.type = ctype
        st.pstate = 0
        rc = nvml.nvmlDeviceGetClockOffsets(dev, ctypes.byref(st))
        if rc != 0:
            raise RuntimeError(f"nvmlDeviceGetClockOffsets({ctype}) rc={rc}")
        return st.clockOffsetMHz, st.minClockOffsetMHz, st.maxClockOffsetMHz

    def set_off(ctype: int, mhz: int) -> None:
        st = nvmlClockOffset_t()
        st.version = NVML_STRUCT_VERSION(ctypes.sizeof(st), 1)
        st.type = ctype
        st.pstate = 0
        st.clockOffsetMHz = mhz
        rc = nvml.nvmlDeviceSetClockOffsets(dev, ctypes.byref(st))
        if rc != 0:
            raise RuntimeError(f"nvmlDeviceSetClockOffsets({ctype}, {mhz}) rc={rc}")

    cmd = sys.argv[1]
    if cmd == "reset":
        set_off(2, 0)
        set_off(0, 0)
        print("Reset MEM=0, GRAPHICS=0 MHz")
    elif cmd == "set":
        mem_mhz = int(sys.argv[2])
        core_mhz = int(sys.argv[3]) if len(sys.argv) > 3 else 0
        # Safety guards for RTX 5060 Ti 16GB GDDR7 (Blackwell drivers 555+/616+ report effective data-rate offsets up to +6000 MHz)
        assert -500 <= mem_mhz <= 6000, f"mem_mhz {mem_mhz} outside safe guard [-500, 6000]"
        assert -300 <= core_mhz <= 400, f"core_mhz {core_mhz} outside safe guard [-300, 400]"
        set_off(2, mem_mhz)
        set_off(0, core_mhz)
        print(f"Applied MEM=+{mem_mhz} MHz, GRAPHICS=+{core_mhz} MHz")

    m_cur, m_min, m_max = get_off(2)
    g_cur, g_min, g_max = get_off(0)
    print(f"Active NVML Offsets: MEM={m_cur} MHz [{m_min}..{m_max}], GRAPHICS={g_cur} MHz [{g_min}..{g_max}]")
    smi = subprocess.check_output(
        "nvidia-smi --query-gpu=clocks.mem,clocks.gr,temperature.gpu,power.draw,power.limit --format=csv,noheader",
        shell=True,
        text=True,
    ).strip()
    print("nvidia-smi:", smi)
    nvml.nvmlShutdown()


if __name__ == "__main__":
    main()
