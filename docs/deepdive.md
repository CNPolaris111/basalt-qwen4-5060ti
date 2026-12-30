# Architecture & Benchmark Deep Dive (`v1.0.0`)

> **Target**: `aktor-lab/basalt` `v0.12.0` (`09a63c2896`) · **Patch**: [`../patches/basalt-qwen4-5060ti.patch`](../patches/basalt-qwen4-5060ti.patch) (`70 files, +3,613 / -391`, `Largest kernel stack = 632 B <= 640 B`)
> **Hardware**: Windows 11 Pro (headless RTX 5060 Ti 16GB, `VBS=0`, AVX-512 on) · Ryzen 9 7950X3D · 48 GB DDR5-6000 (`54.8 GB/s` RAM read) · PCIe 5.0 x8 (`28.8 GB/s` H2D) · GPU clocks `216W / 16,801 MHz mem / 3,142 MHz core`
> **Strict Rules**: **100% mathematically lossless NVFP4** · **Pure `--kv nvfp4`** · **Single standalone unstitched `basalt-bench` run** (no `--seed` cherry-picking, no stitching across runs, no relaxed drafting, no lossy activation quantization).

---

## 1. Benchmark Summary vs. Linux Single-GPU World #1

Reference: `basaltllm.com/community/#run-779` (`Tonours`, Linux, single RTX 5060 Ti 16GB, stock Basalt `v0.12.0`, `+350/+6000 OC`, `--kv int8`, Dec 29, 2026).

| Single Standalone Run (Unstitched, Official Suite) | OS / KV | Resident Experts | `PP 16K` | `PP 64K` | `tg conv` | `tg struct` | `tg prose` | **Official Decode** | **Full-9,630 Fair** |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Linux Single-GPU #1 (`Tonours`, `#run-779`) | Linux / `--kv int8` | ~7,400 | 9,623 | 10,016 | 294.0 | 581.1 | 231.6 | `449.4` | `449.4` |
| **This Release (`v1.0.0`, 7,402 Experts)** | **Windows 11 / `--kv nvfp4`** | **7,402** | 13,089 | 12,767 | 248.9 | **603.1** (+22.0) | **233.0** (+1.4) | **454.6** (+5.2) | — |
| **Full 9,630-tok 6-for-6 Sweep** | **Windows 11 / `--kv nvfp4`** | 7,364 | **13,131** (+36.5%) | **12,811** (+27.9%) | **309.9** (+15.9) | **586.1** (+5.0) | **236.2** (+4.6) | **452.4** (+3.0) | **452.4** |
| **Lowest `struct` Verify Latency (`12.795 ms`)** | **Windows 11 / `--kv nvfp4`** | **7,402** | 13,079 | 12,764 | 292.6 | **599.3** (+18.2) | 220.1 | `446.7` | `445.5` |
| **Peak `struct` Single Run** | **Windows 11 / `--kv nvfp4`** | 7,364 | 13,100 | 12,774 | 256.2 | **606.6** (+25.5) | 222.0 | `439.8` | `437.6` |

> Same-setup standalone official decode peak reached **`458.4 tok/s`** (`9,261 tok / 20.20s`, `PP16K 13,089 / PP64K 12,759 / conv 286.5 / struct 588.2 / prose 223.2`).

---

## 1.5 Real-World Live Server Benchmarks (4-Slot 256K Server, Pure `--kv nvfp4`)

Every workload below was run live on the 4-slot 256K context server (`scripts/serve.py`), finished naturally (`finish=stop`), and passed automated verification:

| Real-World Scenario & Saved Artifact | Tokens | Decode Time | Avg Speed | Draft Accept | Verification |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **Code Refactoring (362-line Python)** — [`demos/refactored_orchestrator.py`](../demos/refactored_orchestrator.py) | 3,263 | 4.23 s | **772.2 tok/s** | 98.1% | 3/3 edits, `sim=1.000` |
| **OpenAPI 3.1 JSON Spec** — [`demos/openapi_llm_server.json`](../demos/openapi_llm_server.json) | 2,230 | 4.69 s | **475.6 tok/s** | 74.8% | Valid JSON |
| **High-Reasoning Hard Algo (LC 407)** — [`demos/reasoning_trap_rain_water_2d.md`](../demos/reasoning_trap_rain_water_2d.md) | 1,478 | 3.61 s | **409.8 tok/s** | 74.6% | 104/104 tests PASS |
| **Python Async Rate Limiter + Pytest** — [`demos/async_rate_limiter.py`](../demos/async_rate_limiter.py) | 1,433 | 3.52 s | **406.9 tok/s** | 67.5% | `py_compile` PASS |
| **HTML5 Neon Brick Breaker Game** — [`demos/neon_brick_breaker.html`](../demos/neon_brick_breaker.html) | 1,950 | 5.20 s | **375.0 tok/s** | 65.6% | Standalone HTML5 |
| **SVG: Pelican Riding a Bicycle** — [`demos/pelican_bicycle.svg`](../demos/pelican_bicycle.svg) | 13,304 | 43.00 s | **309.4 tok/s** | 78.2% | 15.2 KB SVG (Rendered PNG) |
| **32K Long-Context Bug Audit (33K in)** — [`demos/long_context_32k_debug.md`](../demos/long_context_32k_debug.md) | 514 | 1.81 s | **284.5 tok/s** *(PP 12,086)* | 63.5% | 50%-depth needle PASS |
| **Chinese Tech Explainer (Prose)** — [`demos/moe_roofline_explainer_zh.md`](../demos/moe_roofline_explainer_zh.md) | 916 | 4.76 s | **192.4 tok/s** | 35.5% | Natural prose |

---

## 2. Core Optimization Stack (All 100% Lossless)

### A. VRAM Residency & Windows WDDM Overhead Elimination
1. **Headless WDDM Double-Deduction Fix** (`src/core/gpu_mem_info.cpp`, `BASALT_WDDM_HEADLESS_NVML=1`, `BASALT_WDDM_NVML_HEADROOM_MIB=128`, `BASALT_WDDM_FLOOR_MIB=96`):
   - On Windows WDDM with a headless RTX 5060 Ti (display moved to iGPU), `cudaMemGetInfo()` still deducts ~1 GiB of WDDM budget even at `0 MiB` actual GPU usage. Querying NVML free memory with a safe configurable headroom (`128 MiB`) recovers **+190 expert slots** (`7,146 → 7,336`), pushing hit rates to **`98.8% / 99.5% / 98.7%`** (`conv` verify `-0.204 ms/window`).
2. **Lazy Startup Linear Graph Capture** (`src/models/qwen4exp/decode/verify/batch_sessions.cpp`, `late_bytes.cpp`, `BASALT_LAZY_WARM_GRAPHS=1`):
   - Eliminates eager startup capture of 22 unused `T=2..12` 40-layer linear verify graphs on `home_ss_` and `slot 0`. Frees **`~80+ MiB` VRAM** (`7,336 → 7,364` experts AND `+82 MiB` more free VRAM; `--seed 42` `struct ver -0.068 ms/window`).
3. **Late-Byte Reservation Trim** (`src/models/qwen4exp/load/late_bytes.cpp`, `BASALT_LATE_TRIM_MIB=64`):
   - Reclaims unused `sampler_wide_bytes(248320)` (~45 MiB, unused on Qwen4 `top_k=20`) plus excess `solo_graphs` estimates. Pushes residency to **`7,402` experts** with **`282 MiB` free VRAM** and zero `draft graph skipped`.
4. **User-Space Mapped-Memory Spin Wait in `Verifier::run_end()`** (`verify_kernels.cu`, `record_head.cpp`, `execution.cpp`, `BASALT_VERIFY_MAPPED_WAIT=1`):
   - Replaces WDDM kernel-mode blocking `cudaStreamSynchronize(cs_)` with a zero-interrupt mapped-memory signal + spin wait, cutting **`-0.050 to -0.062 ms/window`** across all three fixtures (`--seed 42` `+2.5 tok/s`).
5. **Windows 11 Scheduler & Ryzen 9 7950X3D Topology** (`platform/cpu.cpp`, `platform/system.cpp`, `BASALT_WIN_HIGH_PRIO=1`, `BASALT_WIN_X3D_OPT=1`):
   - `HIGH_PRIORITY_CLASS`, 1 ms multimedia timer resolution, and X3D CCD0/CCD1 affinity pinning.

### B. 12-Node Mathematically Lossless Stochastic UBTree & Async Pipeline
1. **12-Node Stochastic UBTree (`BASALT_UBTREE=12`, `BASALT_UBTREE_STOCH=1`, `BASALT_UBTREE_STOCH_TH=0.32`)** (`dense_ops_candidates_entry.cuh`, `sampler_tail.cuh`, `sampler_sort.cuh`, `sampler_wide.cuh`, `dflash2_solo.cpp`, `solo.cpp`):
   - Exact SpecInfer/Sequoia sequential without-replacement draft tree + residual rejection sampling compatible with `i8p_vhead`, with marginal cumulative-probability pruning (`TH=0.32`) tuned to the 16 GB MoE expert-union budget.
2. **Factorized Tree Recurrence in `mid_chain_a3b(12)` + Full-Architecture Tree Support** (`mid_chain.cu`, `qsa_dec_attn.cu`, `native_ple_postops_body.inc`, `ple_dev.cu`, `BASALT_MID_TREE=1`):
   - Native register-only `conv_silu_tree` & zero-extra-SMEM factorized tree recurrence in 30-layer GDN `mid_chain_a3b(12)`, QSA ancestor bitmasking, and GPU zero-copy PLE tree gather (`ple_dev=1`).
3. **Deferred `join_early`, Linear `T=9..16` Pre-Commit, and Async `qsa_compact_tree`** (`dflash2_commit.cpp`, `solo.cpp`, `execution.cpp`, `commit.cpp`, `BASALT_EARLY_DF=1`, `BASALT_DF_TREE_EARLY=1`, `BASALT_DF_FUSE_COMMIT=1`, `BASALT_ASYNC_QSA_COMPACT=1`):
   - Moves `early_done_` wait after `ver.run()`/`run_tree()` so Head Sampling & Readback are never stalled; keeps `kv_graphs=12, commit_graphs=0` (zero unoverlapped fallback); fuses `compact_pre_kv` into `compact_tree_rec_kernel`; and hides `qsa_compact_tree` on `cm_` in parallel with `0.92 ms` DFlash2 drafting.
4. **DFlash2 Draft Graph Optimization** (`dflash2_solo.cpp`, `verify_kernels.cu`, `BASALT_DF_FUSE_TAIL=1`):
   - Caches 7× `mask_x_` (56 KB) in GDDR7 instead of re-reading over PCIe every window, replaces `cudaMemcpyAsync` with vectorized `uint4` PDL kernel `copy_f32_pdl`, and fuses tail `tree + tree_prio + draft_finish_signal` into 1 `draft_finish_tree_signal` kernel (`kv(12)+tree` `89 → 87` nodes, `drf` down to `~0.92 ms`).

### C. Blackwell `sm_120` CUDA Kernel Craft
1. **SM120 NVFP4 MoE Down 5× Occupancy (`DownBulk32Direct`, `BASALT_MOE_T8_DOWN=2`)** (`src/kernels/cuda/moe_tile.cu`):
   - `CW=2, TT=8, NS=2, KS=512, PW=1, DirectA=true` (`18,560 B` SMEM → **5 blocks/SM**, 64 tiles/expert). `--seed 42` bit-exact `struct +1.9 tok/s` (`ver -0.030 ms`).
2. **SM120 MoE Gate+Up `GateUpT8Mid(16)` + Fused `Gate+Up+SwiGLU+q8_1`** (`moe_tile.cu`, `dec_moe_rows.cuh`, `BASALT_MOE_T8_GU=1`, `BASALT_FUSED_SWIGLU=1`).
3. **QSA `K/V` (`1,024` Rows) Single-Pass Tensor Core Fix** (`src/models/qwen4exp/kernels/dense_sk.cu`):
   - Relaxes `select_mma_plan` from `rows > 2048` / `rows >= 32 * sm` to also cover `rows >= 1024`, eliminating a 2× weight-read cliff on all 10 QSA layers for `T=9..12` (`--seed 42` `struct +1.4 tok/s`, `-0.038 ms/window`).
4. **40-Layer `dm_pair_route` + Shared-Gate Fusion** (`native_router.cu`, `hc_fused_kernel.cuh`, `record_layer.cpp`, `BASALT_DM_ROUTER_FUSE=1`):
   - Cuts 80–101 kernel launches and 40 cross-stream synchronizations per window (`398 → 297–307` PDL nodes).
5. **Skip Wasted In-Graph Greedy Scan + Redundant Head Q8_1 Pack** (`sampler_greedy.cuh`, `record_head.cpp`):
   - Early-exits `sampler_greedy_cluster_kernel` before cluster barrier when `*head_keep_d_ > 1` (sampled requests) and skips Q8_1 pack when `i8p` head is active (`--seed 42` `+0.8 tok/s`).
6. **Blackwell 16 MiB L2 Persistence + 36-SM Unlock + Two-Phase Adaptive Tiering Gate** (`lifecycle.cpp`, `dec_moe_glue.cuh`, `batch.cpp`, `BASALT_L2_PERSIST_MB=16`, `BASALT_DM_SM_RESERVE=0`, `BASALT_ADAPT_GATE=2`).

---

## 3. Honest Negative Results (Disproven & Reverted Experiments)

Every candidate was A/B tested on deterministic `--seed 42` and warm-GPU runs; anything without clear net gain was reverted:

| Experiment | Measured Outcome | Decision |
| :--- | :--- | :--- |
| `BASALT_UBTREE=14 / 16` | Exceeds `mid_chain_a3b(12)` 101 KB SMEM limit (+61 launches/window); slower than `UBTree=12` | Kept `UBTree=12` default |
| SM120 Gate+Up `DirectA` / `KS=256` 2×/3× occupancy (`GU=2..5`, Hybrid) | `+0.10–0.13 ms` slower on wide `struct`; Hybrid also lost `+0.03 ms` on `conv`/`prose` | **Reverted** |
| In-graph `sample_tokens_sort_mapped` (`BASALT_GRAPH_SAMPLE=1`) | 732-CTA dead launch overhead (`+0.018 ms`) on greedy `struct` + PCIe `SamplerParams` + 2 MiB VRAM | **Reverted** |
| `BASALT_I8P_SCREEN_2X` (LM Head 1→2 blks/SM) | Bit-exact, **`0.000 ms` delta** (`446.0 vs 446.0`) — GDDR7 bandwidth already saturated at 1 blk/SM | **Reverted** |
| `BASALT_CAND_ONDEMAND=1` (1-CTA on-demand tree kernel) | Bit-exact, but single-SM serial expand was `+0.014 ms` slower (`drf 0.940 → 0.954 ms`) | Default `0` (opt-in only) |
| `BASALT_UBTREE_PRIO_TARGET_T=1` (`T=0.6` tree priority) | Weaker than `T=1.0` priority across `TH=0.42..0.68` (`432–438` vs `448.8` Fair) | Default `0` (opt-in only) |
| `BASALT_LATE_TRIM_MIB=120` | Reached `7,435` experts, but left `92 MiB < 96 MiB` free → triggered `draft graph skipped` | Locked safe default `64 MiB` (`282 MiB` free) |
| `BASALT_HC_STREAM_M4` & `BASALT_MOE_FUSE_XH16` | Violated `kStreamKernelColumns=2` layout / PDL IMA edge case on 12-tok prompt | **Reverted** |
