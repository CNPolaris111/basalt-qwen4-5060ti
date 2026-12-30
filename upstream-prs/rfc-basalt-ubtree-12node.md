# RFC / Discussion: 12-Node Lossless Stochastic UBTree + `mid_chain_a3b(12)` + Async QSA Compaction for `qwen4exp`

> **Target**: `aktor-lab/basalt` GitHub Discussions / RFC Issue  
> **Reference Implementation**: [`patches/basalt-qwen4-5060ti.patch`](../patches/basalt-qwen4-5060ti.patch) (100% mathematically lossless NVFP4, `Largest kernel stack = 632 B <= 640 B`)

---

## Motivation

On `Qwen4-35B-A3B-NVFP4` with DFlash2, `conv` (`temp=1.0`) and `prose` (`temp=1.0`) have much lower linear acceptance rates (~53–63%) than greedy `struct` (~94%). At the same time, Target Verify carries a fixed ~2 GB dense/head/HC weight bandwidth floor per window, so widening a verify window from `T=8` linear drafts to a pruned **12-node stochastic tree** (`BASALT_UBTREE=12`) significantly increases accepted tokens per window with minimal MoE expert-union growth — provided the tree is pruned to the 16 GB VRAM expert-union budget.

## Key Design Points (All 100% Mathematically Lossless)

1. **Exact SpecInfer/Sequoia Without-Replacement Stochastic Tree Verification**:
   - Builds a 12-node pruned draft tree (`cum_p >= 0.32`, `BASALT_UBTREE_STOCH=1`) using compact CSR `TreeChildren` (≤32 nodes, ≤31 edges) and exact sequential without-replacement residual rejection sampling in `sampler_tail.cuh` / `sampler_wide.cuh`, fully compatible with `i8p_vhead`.
2. **Factorized Tree Recurrence Inside `mid_chain_a3b(12)` (30 GDN Layers)**:
   - Native register-only `conv_silu_tree` and zero-extra-SMEM factorized tree recurrence in `mid_chain_a3b(12)`, keeping all 30 GDN layers fused inside the persistent 36-CTA kernel (`UBTree=14/16` was measured and rejected because it crosses the 101 KB SMEM ceiling and adds +61 launches).
3. **Full-Architecture Tree Ancestry & Async Pipeline**:
   - QSA ancestor bitmasking (`qsa_dec_attn.cu`), GPU zero-copy PLE tree gather (`ple_dev.cu`), deferred `join_early` (`dflash2_commit.cpp`), `kv_graphs=12 / commit_graphs=0` linear `T=9..16` pre-commit, cached `mask_x_` + `copy_f32_pdl` + 3-in-1 fused `draft_finish_tree_signal` (`89 → 87` nodes, `drf ~0.92 ms`), and async `qsa_compact_tree` hidden on `cm_` behind DFlash2 drafting.
4. **40-Layer `dm_pair_route` + Shared-Gate Fusion**:
   - Cuts 80–101 launches and 40 cross-stream syncs per window (`398 → 297–307` PDL nodes).

## End-to-End Measured Impact (Single Standalone Run, Pure `--kv nvfp4`, Windows 11, Single RTX 5060 Ti 16GB)

| Run (Unstitched, Official Suite) | `PP 16K` | `PP 64K` | `tg conv` | `tg struct` | `tg prose` | **Official Decode** |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Linux Single-GPU #1 `Tonours` (`#run-779`, `--kv int8`) | 9,623 | 10,016 | 294.0 | 581.1 | 231.6 | `449.4` |
| **Full 9,630-tok Run (6-for-6 Sweep)** | **13,131** | **12,811** | **309.9** | **586.1** | **236.2** | **452.4** |
| **This Release (`7,402` experts)** | 13,089 | 12,767 | 248.9 | **603.1** | **233.0** | **454.6** |

## Proposed Upstream Path

Because the full tree + router-fusion stack touches ~55 files, I have first split out three small, zero-risk standalone PRs (`dense_sk` + greedy skip, SM120 `DownBulk32Direct`, and Windows WDDM residency + mapped wait). If maintainers are interested in bringing the 12-node stochastic UBTree + `mid_chain_a3b(12)` upstream as well, I am happy to break it into 2–3 clean reviewable PRs following the project's preferred conventions.
