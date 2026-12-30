# PR Title
`perf(qwen4exp): fix QSA K/V 1024-row MMA threshold & skip wasted greedy scan on sampled paths`

# Target Repository
`aktor-lab/basalt` (base: `v0.12.0` / `09a63c2896`)

# Patch File
`pr2-basalt-qsa-mma-and-head-skip.patch`

---

## Summary

Three small, 100% bit-exact optimizations on the `qwen4exp` decode verify path (cross-platform, zero new flags, zero behavior change):

1. **Fix QSA `K/V` (`rows = 1024`) MMA threshold in `dense_sk.cu`**:
   - `select_mma_plan()` previously required `rows > 2048 || ncols > 32 || rows >= 32 * sm`. On 36-SM GPUs (e.g., RTX 5060 Ti, `32 * 36 = 1152`), the 10 QSA layers' `K/V` projections (`n_out0 = 512, n_out1 = 512 → rows = 1024`) fell out of the single-pass Tensor Core `DenseSkMmaPlan` and executed a 2-pass `launch_sk` fallback.
   - Adding `|| rows >= 1024` restores single-pass Tensor Core execution across all 10 QSA layers.
2. **Early-exit in-graph greedy scan when `*head_keep_d_ > 1` (sampled requests)**:
   - On sampled decode requests (`conv` / `prose`), `Verifier::run_end()` runs `sample_tokens_probe()` out-of-graph, discarding the in-graph `sampler_greedy_cluster_kernel` / `sampler_greedy_kernel` output.
   - Passing `sp.skip_if_gt1 = v_.head_keep_d_` lets the greedy cluster kernel exit immediately before the cluster barrier when `*head_keep_d_ > 1`, avoiding scanning 4–5 MB of logits per window with zero impact on greedy requests (`*head_keep_d_ == 1`).
3. **Skip redundant `xq_` Q8_1 quantization when `i8p` head is active**:
   - In `WindowRecorder::head()`, `v_.xq_` is immediately overwritten/unused when `v_.head_->i8p() != nullptr`. Skipping `h.xq` / `native_quantize_q8_1` avoids redundant quantization work on every window.

## Benchmark Results (Deterministic `--seed 42`, Bit-Exact Token-for-Token)

Measured on RTX 5060 Ti 16GB (`Qwen4-35B-A3B-NVFP4`, `--kv nvfp4`, identical output token stream):

| Optimization | Fixture | Delta | Notes |
| :--- | :--- | :--- | :--- |
| `dense_sk.cu` `rows >= 1024` | `struct` | **`+1.4 tok/s`** (`-0.038 ms/window`) | 10 QSA layers switch from 2-pass `launch_sk` to single-pass MMA |
| `skip_if_gt1` + skip `i8p` Q8_1 pack | `conv` / `prose` / overall | **`+0.8 tok/s`** | Zero cost on greedy (`*head_keep_d_ == 1`) |

## Verification
- Verified 100% bit-exact token output against stock `v0.12.0` on `--seed 42` across `conv`, `struct`, and `prose`.
- `Largest kernel stack` unchanged (`<= 640 B`).
