# PR Title
`perf(windows/verify): headless WDDM NVML budgeting, lazy warm graph capture, and mapped-memory verify wait`

# Target Repository
`aktor-lab/basalt` (base: `v0.12.0` / `09a63c2896`)

# Patch File
`pr4-basalt-windows-wddm-residency-and-mapped-wait.patch`

---

## Summary

Closes the performance gap between Windows 11 WDDM and bare-metal Linux on single-GPU 16 GB cards (`Qwen4-35B-A3B-NVFP4`), bringing Windows resident experts up to **`7,402` slots** (matching/exceeding Linux ~7,400) while cutting WDDM host-wait overhead by **`-0.050 to -0.062 ms/window`**:

1. **Opt-in Headless WDDM NVML VRAM Budgeting (`src/core/gpu_mem_info.cpp`)**:
   - When a discrete GPU runs headless on Windows 11 (display driven by iGPU, `0 MiB` DWM usage), WDDM's `cudaMemGetInfo()` still deducts ~1 GiB of per-process budget, needlessly costing ~200 resident expert slots.
   - Adds opt-in `BASALT_WDDM_HEADLESS_NVML=1` (with configurable `BASALT_WDDM_NVML_HEADROOM_MIB`, default `512`, min `64`) and `BASALT_WDDM_FLOOR_MIB` so headless Windows users can safely reclaim that VRAM while keeping the existing conservative default untouched when unset.
2. **Lazy Startup Warm Graph Capture (`batch_sessions.cpp` & `late_bytes.cpp`)**:
   - `warm_graphs()` and `warm_session()` eagerly pre-captured all `T=1..solo_max_t()` 40-layer linear graphs at startup even for widths never executed, consuming ~80+ MiB VRAM.
   - Capturing only `T=1` eagerly and capturing wider widths lazily on first use (`BASALT_LAZY_WARM_GRAPHS=1`, plus `BASALT_LATE_TRIM_MIB=64` to avoid double-counting unused `sampler_wide_bytes(248320)` on `top_k=20` models) frees VRAM for +66 extra resident experts while leaving `282 MiB` free VRAM and zero `draft graph skipped`.
3. **User-Space Mapped-Memory Wait in `Verifier::run_end()` (`verify_kernels.cu`, `execution.cpp`, `record_head.cpp`, `lifecycle.cpp`)**:
   - Reuses the existing `wait_mapped_done` mechanism (already used by DFlash2) to replace blocking WDDM `cudaStreamSynchronize(cs_)` on single-card non-profiling decode windows (`BASALT_VERIFY_MAPPED_WAIT=1`), falling back cleanly to `cudaStreamSynchronize` if `mw.missing` or on multi-GPU/profiling paths.

## Benchmark Results (Deterministic `--seed 42`, RTX 5060 Ti 16GB, Windows 11)

| Optimization | Metric | Delta |
| :--- | :--- | :--- |
| Headless NVML (`HEADROOM=128`) | Resident experts `7,146 → 7,336` (+190) | `conv` verify **`-0.204 ms/window`** (`98.8% / 99.5% / 98.7%` hit) |
| `BASALT_LAZY_WARM_GRAPHS=1` | Resident experts `7,336 → 7,364` (+28) & `+82 MiB` free VRAM | `struct` verify **`-0.068 ms/window`** |
| `BASALT_LATE_TRIM_MIB=64` | Resident experts `7,364 → 7,402` (+38, `282 MiB` free) | `struct` verify down to **`12.795 ms/window`** |
| `BASALT_VERIFY_MAPPED_WAIT=1` | `--seed 42` identical 9,259 tokens (`conv / struct / prose`) | **`-0.050 to -0.062 ms/window`** across all 3 fixtures (**`+2.5 tok/s`** weighted) |

## Verification
- 100% bit-exact output on `--seed 42`.
- Tested on Windows 11 headless RTX 5060 Ti 16GB with 4-slot 256K context server and full `basalt-bench -p 16384,65536 -t conv,struct,prose -- --kv nvfp4`.
- Zero `draft graph skipped` warnings; default behavior of `BASALT_WDDM_HEADLESS_NVML` remains OFF unless opted in.
