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
`git diff --check` passed.

The original full CUDA Graph contract is rerun with a 400-token fault stream,
the unchanged original Mooncake wheel, and SGLang `fd74ecab2f`. Each repetition
uses a separate cold launch and artifact directory.

| Run | Result | Recorder and mask evidence |
| --- | --- | --- |
| `graph-recorder-keep-r1` | PASS, 78/78 assertions; 01:48:56–01:52:25 UTC | Exactly one replacement-DP3 recorder allocation; captured counter address retained; 187 observed phases have live and last masks all ones. |
| `graph-recorder-keep-r2` | FAIL, 48/50 assertions; 01:54:17–01:56:50 UTC | Failed before replacement DP3 was started, so did not exercise the recorder fix. |

The first run also passed both recovered-DP3 and recovered-DP0 precision
oracles, the original graph capture/replay assertions, all five cleanup/source
checks, and killed-original-DP3 ownership checks. Ports 6290–6299 were clear
afterward. A separate `recorder-lifetime-verification.json` checks recorder
allocation/capture pointers and mask values; `final-resources.json` preserves
the post-run GPU/process inventory. Other users' compute processes were retained.

The second run completed scale-down at 01:56:30 UTC (all three scheduler ACKs;
10.575 seconds). All survivors then logged PG/EP/last masks `[1,1,1,0]`.
The status endpoint confirmed the expected three healthy ranks at 01:56:31.
At 01:56:41, the post-shrink DP0 request returned HTTP 503 with
`Request discarded during fault tolerance recovery.`, and the manager logged
`Elastic EP membership loss detected before EPLB` on rank 0. The test stopped
before rejoin. This separate earlier failure is not evidence of recorder-fix
regression or a second successful validation; its exact trigger remains open.
All four applicable cleanup/source assertions passed, the killed original DP3
was confirmed gone, and the final port/GPU checks passed. No third blind retry
was run. The buffer-lifetime root cause is confirmed; bounded repeat success
of the complete fixed contract has not yet been established.

All full run artifacts are under
`work/ft-nohca-scale-debug/artifacts/<run>/output`. The two allocation snapshots
and extracted address history are also under
`work/ft-nohca-scale-debug/memory/graph-mask-writer-r2/`.
No experience-pool update or external publication has been made.

## Follow-up semantic audit: recorder ownership and 5046ec38

This audit leaves product commit `fd74ecab2f` unchanged. It does not claim that
one successful recovery validates every recorder mode or all scale-up paths.

### Why the recorder replacement existed

- `9a53ab3d6d` (#15771, April 28) recovered after initialization/capture,
  synchronized metadata in place, and did not reconstruct the recorder there.
- `77d23a796e` (#30164, July 17 author date) shared initialization between scale
  and recovery. Its broadcast rebuilt `ExpertLocationMetadata` from the physical
  mapping and installed a new global object. Reconstructing the recorder then
  rebound the recorder, accumulator, and gatherers to that object and its sizes.
  This purpose is inferred from the actual object-reference flow.
- `9eb2dccbb7` (#31744, July 25) moved recovery admission and that reconstruction
  after capture. The PR explicitly says local memory pools, attention setup,
  warmup, and capture must precede process-group admission. It moved the existing
  reconstruction with the recovery block; the PR does not document a separate
  requirement to replace recorder counters after capture.
- `5046ec383b` (September 7) restored in-place fixed-topology metadata updates,
  but left the post-capture recorder replacement behind. The replacement no
  longer serves the metadata-rebinding purpose and still invalidates captured
  counter addresses. It predates 5046ec38; that commit did not itself introduce
  the captured-counter write or a write of 2 into membership state.

PR source: https://github.com/sgl-project/sglang/pull/31744

### Scope of preserving the recorder

The initial recorder already owns the fixed-topology metadata object. Its
accumulator and gatherers hold that same object, so all see in-place broadcasts.
Layer count, physical capacity, EP size and local capacity do not change during
fixed-topology recovery. Recover mode forbids a nonzero join-rank offset; the
tested Mooncake EP=TP layout therefore does not require a recorder rank change.
Scale expansion still reconstructs size-dependent state on its separate path.

The objects also contain recording flags, gathered counters, accumulators and
metrics history. Deletion is not byte-for-byte equivalent to reconstruction:
it preserves these states. For the tested stat recorder, capture calls model
forward directly; the next recorded ModelRunner forward resets gatherer data
in place before replay. EPLBManager starts recording during initialization.
Reconstructing a recorder with balancedness reporting disabled creates one with
`recording=False`, whereas keeping it retains that initialization state. Thus
blindly recreating the old flag reset is not a justified recovery requirement.
If an explicit statistics-epoch reset is wanted, reset its content in place;
do not release graph-owned storage. CPU checks below do not validate every
metrics/per-token mode or repeated live recovery.

### 5046ec38: necessary direction, incomplete semantic coverage

**Superseded recommendation:** the later direct comparison against #30164's
parent below establishes that broadcasting the source rank's static dispatch
map was already the old recovery behavior. The rank-local recomputation proposal
in this section is withdrawn for this restoration task; it was a proposed policy
change, not a missing part of restoring the pre-#30164 contract.

The elasticity-aware algorithm pads failed ranks' physical slots with zeros in
`physical_to_logical_map`, while its logical candidate map excludes those slots.
Rebuilding from physical-to-logical alone loses that exclusion and can dispatch
to a recovered rank before its expert weights have been installed. Synchronizing
the full valid routing state and preserving captured addresses is justified.
Refreshing both CPU mirrors in place is also consistent with existing holders.

However, `logical_to_rank_dispatch_physical_map` is computed using `ep_rank`.
Broadcasting the source rank's instance to everyone preserves valid destinations
but overwrites receiver-specific locality/fair choices. A CPU example using the
actual functions produced rank 2 choices `[4,5,2,3]` before broadcast and
`[0,1,2,3]` afterward. Both exclude failed rank 3, but they are not equivalent
dispatch policies. This can alter traffic and load distribution; this audit
does not establish an accuracy failure from that policy change.

A fuller design should preserve the synchronized valid candidate set, derive
each rank's dispatch choices from that set, and copy them into the existing
graph-visible tensor. It must not derive validity again from physical-to-logical
alone. Rank-local candidate collapsing also warrants care if the broadcast source
can carry an already narrowed candidate list. No such routing change was made
as part of this audit.

The existing 5046ec38 CPU tests mock broadcast with uniform fill values; they do
not test failed-slot exclusion, cross-rank dispatch choices, or recorder lifetime.
Their pointer assertion reuses a previously collected tensor list, rather than
reading metadata fields again, so it alone would not catch field replacement.

### Additional validation

Executed `python work/ft-nohca-scale-debug/audit_recovery_semantics.py` against
the committed remote source with CPU tensors and `CUDA_VISIBLE_DEVICES=`. The
script selects exact product classes/functions through AST and supplies minimal
configuration/broadcast stubs; it does not initialize a distributed model.
Output: `work/ft-nohca-scale-debug/recovery-semantics-cpu.txt`.

- In-place broadcast retained current metadata field addresses and excluded
  failed slots 6/7 in a four-rank, eight-slot example.
- Physical-map-only reconstruction instead selected slot 6 for logical expert 0.
- Receiver rank-specific static choices changed as described above.
- Recorder, accumulator and gatherer retained the same metadata reference.
- A recorded forward cleared prior counter content without changing its address.
- Keeping the initialized recorder retained `recording=True`; reconstruction
  yielded `False` with balancedness reporting disabled.

The two prior static-kill cold passes remain evidence for the post-MLP self-pause
fix on the debug branch (35/35 each). These changes have not been merged into
`codex/dev/ft-nohca` by this task.

## Direct baseline comparison requested by the user

Exact baseline: `77d23a796e^` =
`d28e35b1a1c71d9be28e958503de5d044c207864`, the parent of #30164.
This comparison supersedes treating rank-local routing recomputation as a
required recovery fix. No additional product change was made in this review.

The baseline joiner recovery block was exactly these three operations:

```python
join_process_groups()
broadcast_global_expert_location_metadata(
    src_rank=get_healthy_expert_location_src_rank(
        invoked_in_elastic_ep_rejoin_path=True
    )
)
ElasticEPStateManager.instance().reset()
```

It did not reconstruct the recorder, reset its statistics, or recompute a local
static dispatch table. Baseline recorder initialization used `self.ps.tp_rank`;
current fixed-topology Mooncake EP=TP initialization has the same rank value.

| Behavior | Exact pre-#30164 baseline | Current 5046ec38 + fd74ecab2f |
| --- | --- | --- |
| Metadata object | Retained | Retained |
| GPU fields | Broadcast physical map, logical candidates, valid counts, then optional static dispatch map | Same four fields in the same order |
| Static dispatch | Source rank's map copied to peers | Same; do not add rank-local rebuilding |
| Recorder on rejoin | Keep initialized recorder | Keep initialized recorder |
| EP membership reset | After metadata broadcast | Same |
| Contiguous GPU tensors | `.contiguous()` preserves existing objects | Require contiguous; broadcast existing objects |
| Non-contiguous input | May allocate replacement storage | Raises instead of invalidating captured addresses |
| CPU mirrors | Replace with `.cpu()` result | Copy into existing mirrors; same values |
| Function return | Implicit None | Metadata object; recovery callers ignore it |

The GPU contiguity guard and CPU mirror identity preservation are bounded
differences in 5046ec38. They are not routing-policy changes. For contiguous
metadata created by the current constructors, the broadcast behavior matches
the old helper. The complete system is not claimed bit-for-bit identical.

There is an important ordering distinction: in this exact parent, recovery was
still in ModelRunner construction, but Scheduler already initialized pools,
attention and graphs later. Thus copying the parent's call location literally
would reintroduce the lifecycle ordering problem that #31744 fixes. Retain
#31744's post-capture admission location, while restoring the three-operation
recovery body above. The earlier April #15771 implementation placed recovery
after its then-current initialization; that is not proof that the later July
parent still captured before constructor return.

On survivors the baseline sequence was `try_recover_ranks`, reset EPLB generator,
metadata broadcast, EP state reset, then a random-seed object broadcast. The
current recovery retains the first four operations. #31744 separately switched
joiners to their configured seed and removed the unmatched recovery seed
broadcast; this difference is not introduced by either 5046ec38 or fd74ecab2f.
Do not restore only one side of that collective while restoring metadata logic.

Validation command:
`python work/ft-nohca-scale-debug/compare_pre30164_recovery.py`.
It executed the exact old and current helper function bodies on CPU, with a
mocked collective, for static-map-present and static-map-absent cases. Both
versions used the same broadcast order, source/group, resulting field values,
and preserved GPU-field tensor objects on contiguous inputs. The non-contiguous
behavior difference was also explicitly checked. Output is preserved at
`work/ft-nohca-scale-debug/pre30164-comparison.txt`. This establishes helper
equivalence within those conditions, not another full distributed GPU pass.

Final scope: retain 5046ec38's fixed-topology broadcast and fd74ecab2f's removal
of post-capture recorder reconstruction; retain the separate scale path and
#31744's necessary ordering correction. Do not add new recorder reset APIs,
rank-local routing recomputation, or coordination mechanisms for this issue.

## Reopened review of 5046ec38 and upstream coverage

The feature branch remains `codex/dev/ft-nohca`; its HEAD is still `898e5d677c`.
The user requested reconsidering 5046ec38 rather than accepting it as a premise
for recorder cleanup. No feature-branch edits were made during this review.

Read the #31744 description, comments, review comments and the exact manual
test at `9eb2dccb`. The author explicitly retained CUDA graph capture and added
an eight-GPU 4+4 recovery test. That test enables EPLB, which automatically
selects static EP dispatch when unspecified in this revision. Thus neither
"the author did not test graphs" nor "the author used dynamic dispatch" is a
supported explanation. The test checks HTTP 200 and a four-token response
containing `paris`; the recovery requests do not explicitly route to the new
rank. Its topology/model differ from our 4-rank Qwen campaign. These are
coverage differences, not proof of why the upstream test passed.

The PR describes moving admission after local setup/capture, but contains no
review discussion establishing the safety of rebuilding captured metadata or
recorder tensors. Absence of such a discussion does not establish an author
mistake. Existing CPU evidence supports the physical-map reconstruction and
storage-lifetime concerns, but does not replace a matched distributed A/B of
the current feature branch with 5046ec38 reverted versus retained. The later
five static and five inflight shrink passes do not enter rejoin and cannot
validate 5046ec38's necessity.

Alternative implementations remain unverified: reconstruct temporary metadata
while preserving the authoritative valid candidate set and copying values into
existing graph-visible storage; or rebuild metadata/recorder and explicitly
recapture all affected graphs after correcting routing validity. Rebuilding
from the physical map alone and merely preserving recorder storage does not
address lost failed-slot exclusions. Recapture alone does not restore those
exclusions either. None of these alternatives was implemented in this audit.
The earlier final-scope recommendation is not evidence that 5046ec38 is the
only correct design or that its complete distributed behavior has been proven.
