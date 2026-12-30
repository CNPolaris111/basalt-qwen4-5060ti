# basalt-qwen4-5060ti

100% lossless pure `--kv nvfp4` CUDA & Windows 11 WDDM optimizations for **[Basalt](https://github.com/aktor-lab/basalt) `v0.12.0`** running **Qwen4-35B-A3B-NVFP4** on a single **RTX 5060 Ti 16GB** — beating Linux single-GPU #1 (`449.4 tok/s`) across all 6 metrics on bare-metal Windows 11.

## Real-World Demos (Live 4-Slot 256K Server)

Measured live on Windows 11 RTX 5060 Ti 16GB (`scripts/serve.py`, 4 slots × 256K context, pure `--kv nvfp4`, every run completed naturally with `finish=stop`):

| Real-World Scenario & Output | Tokens | Decode Time | Avg Speed | Draft Accept | Verification |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **Code Refactoring (362-line Python)** — [`refactored_orchestrator.py`](./demos/refactored_orchestrator.py) | 3,263 | 4.23 s | **772.2 tok/s** | 98.1% | 3/3 edits, `sim=1.000` |
| **OpenAPI 3.1 JSON Spec** — [`openapi_llm_server.json`](./demos/openapi_llm_server.json) | 2,230 | 4.69 s | **475.6 tok/s** | 74.8% | Valid JSON |
| **High-Reasoning Hard Algo (LC 407)** — [`reasoning_trap_rain_water_2d.md`](./demos/reasoning_trap_rain_water_2d.md) | 1,478 | 3.61 s | **409.8 tok/s** | 74.6% | 104/104 tests PASS |
| **Python Async Rate Limiter + Pytest** — [`async_rate_limiter.py`](./demos/async_rate_limiter.py) | 1,433 | 3.52 s | **406.9 tok/s** | 67.5% | `py_compile` PASS |
| **HTML5 Neon Brick Breaker Game** — [`neon_brick_breaker.html`](./demos/neon_brick_breaker.html) | 1,950 | 5.20 s | **375.0 tok/s** | 65.6% | Standalone HTML5 |
| **SVG: Pelican Riding a Bicycle** — [`pelican_bicycle.svg`](./demos/pelican_bicycle.svg) | 13,304 | 43.00 s | **309.4 tok/s** | 78.2% | 15.2 KB SVG (`high`-detail) |
| **32K Long-Context Bug Audit (33K in)** — [`long_context_32k_debug.md`](./demos/long_context_32k_debug.md) | 514 | 1.81 s | **284.5 tok/s** *(PP 12,086)* | 63.5% | 50%-depth needle PASS |
| **Chinese Tech Explainer (Prose)** — [`moe_roofline_explainer_zh.md`](./demos/moe_roofline_explainer_zh.md) | 916 | 4.76 s | **192.4 tok/s** | 35.5% | Natural prose |

<p align="center">
  <img src="./demos/pelican_bicycle.png" alt="Pelican Riding a Bicycle SVG generated at 309.4 tok/s on RTX 5060 Ti 16GB" width="760">
  <br>
  <em>Generated live by Qwen4-35B-A3B-NVFP4 on Windows 11 RTX 5060 Ti 16GB — 13,304 tokens (15.2 KB SVG) in 43.0s (309.4 tok/s)</em>
</p>

## Official Benchmark (`basalt-bench`, Single Unstitched Run)

Hardware: Windows 11 Pro (headless RTX 5060 Ti 16GB, `VBS=0`), Ryzen 9 7950X3D, 48 GB DDR5-6000 (`54.8 GB/s`), PCIe 5.0 x8, GPU `216W / 16,801 MHz mem / 3,142 MHz core`. Pure `--kv nvfp4`, zero relaxed drafting, `Largest kernel stack = 632 B <= 640 B`.

| Single Standalone Run | OS / KV | Resident Experts | `PP 16K` | `PP 64K` | `conv` | `struct` | `prose` | **Decode** |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Linux #1 (`Tonours`, `#run-779`) | Linux / `int8` | ~7,400 | 9,623 | 10,016 | 294.0 | 581.1 | 231.6 | `449.4` |
| **This Release (`v1.0.0`)** | **Win11 / `nvfp4`** | **7,402** | **13,089** | **12,767** | 248.9 | **603.1** | **233.0** | **454.6** |
| **Full 9,630-tok Run (6-for-6 Sweep)** | **Win11 / `nvfp4`** | 7,364 | **13,131** | **12,811** | **309.9** | **586.1** | **236.2** | **452.4** |

> Full architecture details & 10 reverted negative results: [`docs/deepdive.md`](./docs/deepdive.md).

## Quickstart

**1. Apply Patch & Build (`aktor-lab/basalt` `v0.12.0`):**
```powershell
git clone https://github.com/aktor-lab/basalt.git && cd basalt
git checkout 09a63c2896
git apply ..\patches\basalt-qwen4-5060ti.patch
cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build --target basalt basalt-bench
```

**2. Run Official Pure-`--kv nvfp4` Benchmark:**
```powershell
# Stock clocks by default; add --apply-oc for 216W / +6000 mem / +325 core
python ..\scripts\bench.py `
  --bench-bin .\build\bin\basalt-bench.exe `
  --model D:\basalt\Qwen4-35B-A3B-NVFP4.basalt
```

**3. Launch 4-Slot 256K Server:**
```powershell
python ..\scripts\serve.py `
  --serve-dir . --engine-bin .\build\bin\basalt.exe `
  --model D:\basalt\Qwen4-35B-A3B-NVFP4.basalt --no-oc
```

> **Windows Tip**: Plug display into iGPU (headless 5060 Ti) + disable Memory Integrity (`VBS=0`) for `7,402` resident experts & AVX-512 fallback.

## Key Optimizations ([`patches/basalt-qwen4-5060ti.patch`](./patches/basalt-qwen4-5060ti.patch))

- **Windows 11 Residency (`7,402` experts)**: Headless NVML WDDM headroom fix, lazy startup graph capture (~80+ MiB freed), and late-byte trim (`282 MiB` free, `98.8% / 99.5% / 98.7%` hit rates).
- **Zero-Interrupt Verify Wait**: User-space `wait_mapped_done` replacing blocking `cudaStreamSynchronize` (`-0.050–0.062 ms/window`).
- **Blackwell `sm_120` Kernels**: 5-blocks/SM `DownBulk32Direct` (`18.5 KB` SMEM), `GateUpT8Mid`, QSA `K/V` `rows >= 1024` single-pass MMA fix, early-exit wasted greedy cluster scan, 40-layer router fusion (`398 → 297` PDL nodes), 16 MiB L2 persistence.
- **12-Node Lossless Stochastic UBTree**: Exact SpecInfer/Sequoia without-replacement tree sampling (`TH=0.32`), `mid_chain_a3b(12)` tree recurrence, async `qsa_compact_tree`, and fused DFlash2 tail (`drf ~0.92 ms`).

## Upstream PRs (`aktor-lab/basalt`)

- [**#5**](https://github.com/aktor-lab/basalt/pull/5) — QSA `K/V` 1024-row MMA fix + skip wasted greedy scan / `i8p` Q8_1 pack (`+2.2 tok/s`)
- [**#6**](https://github.com/aktor-lab/basalt/pull/6) — SM120 `DownBulk32Direct` (5 blocks/SM) & `GateUpT8Mid` MoE tiles (`+1.9 tok/s struct`)
- [**#7**](https://github.com/aktor-lab/basalt/pull/7) — Lazy solo verify graph capture + mapped-memory verify wait (`-0.05–0.06 ms/win`)

## License

**[MIT-NC (MIT Non-Commercial)](./LICENSE)** — free for personal, academic, and non-commercial use; commercial use requires written permission. Upstream [`aktor-lab/basalt`](https://github.com/aktor-lab/basalt) retains its MIT License.
