# Rejoin CUDA Graph writes into a freed expert recorder

## Finding

The corrupted tensor is `ElasticEPState.last_active_ranks`, not the live
`active_ranks` tensor. In fixed-topology rejoin, SGLang captured decode graphs
using the original expert distribution recorder, then replaced that recorder
in `ModelRunner.post_capture_elastic_ep_recover`. This freed GPU counters still
referenced by captured `scatter_add_` operations. A later last-mask clone reused
the counter address. Graph replay then added expert counts into that mask.

This is a SGLang CUDA Graph buffer-lifetime bug. No Mooncake membership operation
assigned the value 2, and no rank coordination mechanism is needed to repair it.

## Direct evidence: graph-mask-writer-r2

Sources: SGLang `76aba903ef1ba1072da480a0943a91a66a461ded`, original Mooncake
`d727290c86e4c821a6fc4c22848ae5c0f269f4f5` wheel, SHA-256
`2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e`.
The original CUDA Graph rejoin contract used a 400-token fault stream.

| UTC time | Replacement DP3 evidence |
| --- | --- |
| 01:45:07 | Recorder allocates `(48,256)` int32 counters, 49,152 bytes, at `133428079072256`. |
| 01:45:17 | Capture logs `scatter` to `133428079072256` with `capturing=True`. |
| 01:45:20 | Rejoin allocates a new recorder at `133408014747136`. |
| 01:45:20 | Replacing the global recorder frees the old 49,152-byte allocation. |
| 54 microseconds later | `snapshot_active_to_last -> reset -> post_capture_elastic_ep_recover` allocates a 16-byte tensor at the old address `133428079072256`. |
| 01:45:22 | Before replay and after graph input loading, last mask is `[1,1,1,1]`. Immediately after replay it is `[1,1,1,2]`, at the same pointer. Live mask remains `[1,1,1,1]`. |
| After the mutation | DP3 sees unequal EP masks and enters automatic EPLB alone. Other ranks wait in MLP sync. |

The allocation history records `free_requested` and `free_completed` at
`1789091120494929` microseconds, with the stack through
`set_global_expert_distribution_recorder`. The next allocation at the same
address is timestamped `1789091120494983`, with the last-mask clone stack.
The 16-byte request occupies an allocator-rounded 512-byte block. This is
actual address reuse, not merely similarly shaped tensors.

The captured writer is `_SelectExpertsSinglePassGatherer.on_select_experts`:
`self._data[layer_idx, :].scatter_add_(...)`. Its hook runs during graph capture
even when recording is off. Replay runs those captured writes without looking
up the new Python recorder. Thus 1 can become 2 through an integer increment;
which mask element is hit depends on selected experts and memory layout.
Clamping the mask or retaining only the mask's address would conceal corruption
of other reused allocations and is not a valid fix.

## Investigation bounds and history

- The original `graph-mlppause-400-r1` showed last `[1,2,1,1]`, live `[1,1,1,1]`.
- `graph-mask-writer-r1`, SGLang `47b7f26c420838804c131824927a4d53266c0034`,
  reproduced last `[1,1,1,2]` and captured the former 49,152-byte allocation.
  Its 60-phase log budget ended before the local DP3 request, so the next
  revision extended this budget and logged recorder pointers explicitly.
- `graph-mask-writer-r2` did complete self-pause and scale-down before rejoin.
  An intermediate commentary incorrectly treated its forward-stage delay as
  a new earlier failure; later evidence corrected this. The prepared static
  diagnosis variant under `work/` was never executed.
- The recorder replacement in this lifecycle traces to local commit
  `9eb2dccbb7`, dated 2026-07-25. Current recovery metadata is already updated
  in place by `broadcast_global_expert_location_metadata_for_recovery`
  (introduced by `5046ec383b`), so replacing the recorder is unnecessary.
- Knowledge-base searches for `last_active_ranks` and `recorder graph` did not
  find this exact bug. Issue #38 reported stale collective data with unknown
  root cause; #43 reported EP phase divergence. Neither establishes the same
  cause. The earlier rejoin hang in this session lacked mask-value evidence,
  so it cannot retrospectively be assigned this root cause with certainty.

## Minimal fix and validation

SGLang `fd74ecab2f` removes recorder reconstruction from fixed-topology
`post_capture_elastic_ep_recover`. Metadata remains updated in place, and the
original recorder and its GPU addresses survive for the lifetime of the graphs.
Scale-up's separate initialization path is unchanged. Python compilation and
`git diff --check` passed. Runtime verification is recorded below when complete.

All full run artifacts are under
`work/ft-nohca-scale-debug/artifacts/<run>/output`. The two allocation snapshots
and extracted address history are also under
`work/ft-nohca-scale-debug/memory/graph-mask-writer-r2/`.
No experience-pool update or external publication has been made.
