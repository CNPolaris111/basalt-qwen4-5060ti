# PR Title
`perf(cuda/sm120): add 5-blocks/SM DownBulk32Direct & GateUpT8Mid NVFP4 MoE tiles for Blackwell`

# Target Repository
`aktor-lab/basalt` (base: `v0.12.0` / `09a63c2896`)

# Patch File
`pr3-basalt-sm120-moe-down-5x.patch`

---

## Summary

Adds two SM120 (Blackwell) small-window (`rows <= 16`, `pairs <= 128`) NVFP4 MoE tile configurations in `src/kernels/cuda/moe_tile.cu` tuned for speculative-decode windows:

1. **`DownBulk32Direct`** (`CW=2, TT=8, NS=2, KS=512, PW=1, DirectA=true`):
   - Cuts per-block shared memory from `36,992 B` (`DownBulk64Direct`, 2 blocks/SM) down to **`18,560 B`** → **5 blocks/SM** occupancy and finer work-stealing granularity (**64 tiles/expert**), hiding GDDR7 latency across all 40 MoE layers.
2. **`GateUpT8Mid`** (`CW=4, TT=8, NS=2, KS=512, PW=4, DirectA=false`):
   - Reduces `TT` from 16 to 8 (`53,568 B` vs `70,272 B` SMEM) for decode windows (`rows <= 16, pairs <= 128`), avoiding wasted tile capacity on sparse speculative batches.

Both are runtime-selectable via `BASALT_MOE_T8_GU` (`0`/`1`, default `1`) and `BASALT_MOE_T8_DOWN` (`0`/`1`/`2`, default `2`) for easy A/B verification.

## Benchmark Results (Deterministic `--seed 42`, Bit-Exact)

Measured on RTX 5060 Ti 16GB (Blackwell `sm_120`, 36 SMs, `Qwen4-35B-A3B-NVFP4`, `--kv nvfp4`):

| Config | `struct` (`--seed 42`, identical 9,259 tokens) | Verify Window Delta |
| :--- | ---: | ---: |
| `DownBulk64Direct` (`BASALT_MOE_T8_DOWN=1`, 2 blks/SM) | `588.1 tok/s` | baseline |
| **`DownBulk32Direct` (`BASALT_MOE_T8_DOWN=2`, 5 blks/SM)** | **`590.0 tok/s` (`+1.9 tok/s`)** | **`-0.030 ms/window`** |

> Note: We also tested `DirectA` / `KS=256` higher-occupancy variants for `GateUp` (`2x`/`3x` blocks/SM), which regressed `+0.10–0.13 ms` on wider `struct` windows and were deliberately excluded from this PR.

## Verification
- 100% bit-exact output on `--seed 42` across `conv`, `struct`, and `prose`.
- `Largest kernel stack = 632 B <= 640 B` (unchanged).
