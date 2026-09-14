# Mooncake mask ownership and coordinator review

For the complete no-forward detection/observation chain, shared-window semantics,
application-phase limits and unresolved failure, see
[the integration analysis](D:/Codex/tools/server_tool/skills/test-service/cases/sglang/ANALYSIS-2026-09-14-MOONCAKE-FT-INTEGRATION.md).
The explicit-deactivate direction below is only a candidate, not a selected fix.
Two observed windows do not mean one window is allocated to each failed rank.

## Pinned scope

Read-only source review of `D:/Codex/repos/mooncake` branch
`codex/mooncake-nohca-ft`, resolved to
`d727290c86e4c821a6fc4c22848ae5c0f269f4f5`, the same source identified by the
validated wheel. The checkout itself is on another branch, so all reviewed
Mooncake contents were obtained with `git show <requested-branch>:<path>`.
SGLang was reviewed at `c376a181992426f915a2a08bfc7509e458df5119`.
No source changes, wheel changes, GPU trials or process changes were made.

## Mask ownership: do not conflate EP state and PG membership

MooncakeBackendOptions explicitly documents that a supplied active-ranks
tensor provides storage only: its contents are populated by the Coordinator.
The backend calls it a mirror and passes its address as `activeRanksMirror`
to the core communicator. Directly changing that mirror is not a membership
proposal and cannot replace the authoritative GroupView/epoch/ACK protocol.

The SGLang operation under discussion does NOT write that PG mirror.
`ElasticEPStateManager._build_state` creates a separate tensor. The Mooncake
dispatcher obtains it through `_get_active_ranks` and passes it to EP dispatch
and combine. The low-latency EP kernels read that mask to skip inactive peers
and can clear its bits on transfer timeout. PG's tensors are independently
allocated in `parallel_state.py` and supplied through PG options.

Consequently, simply deleting `ModelRunner.update_fault_tolerance_active_ranks`
mask copies is not a justified fix. Idle scheduler kills may leave EP without
a forward that discovers the dead peer; this update also carries the requested
scale-down mask into EP/EPLB state. The same method's retry branch restores
`last_active_ranks` and must not be accidentally removed while changing shrink.

The integration gap is that installing an EP mask does not commit PG membership.
A candidate redesign is to submit the requested removals through PG's explicit
`deactivate_ranks` protocol, verify Applied status and installed views for the
relevant groups, then update EP state and run the required EPLB phase ordering.
Group-local/global rank mapping and all groups consumed by MLP/EPLB must be
accounted for. This is a design direction, not an implemented or tested fix.

## Why 30 seconds and two windows

`kDefaultCollectiveTimeoutUs` is 10 seconds;
`kDefaultFaultReconciliationWindowUs` is three times that value, 30 seconds.
The source comment says timeout-based failure reporters need time to contribute.
The coordinator opens a deadline on negative link evidence and defers pending
failure-sync responses until the deadline. An existing deadline is not extended;
fresh evidence after closure can open another window. Agent heartbeat timeout
is separately 30 seconds; it is not the reconciliation-window setting.

The worker's default auto-sync path waits for reconciliation before completing
a failed collective. That can prevent the scheduler from receiving an already
queued FT command. During the successful measured double-kill run, the first
window released the MLP collective; the EPLB pre-barrier then discovered DP2
and opened a second window. The measured path was approximately 23.5 seconds
from apply to handler, 30 seconds pre-barrier, and 7.3 seconds EPLB/reload.
Exact-baseline confirmation 02 exhibited the same two-window timing.

The control plane was introduced by Mooncake commit `1b7e90fc`
(`[PG][2/N] Introduce Control Plane`, 2026-07-28). The evidence supports attributing
the fixed waits to its failure reconciliation policy, not to slow expert-copy
computation or unexplained barrier overhead.

## What can be disabled

| Mechanism | Source-level support | Limitation |
| --- | --- | --- |
| Coordinator itself | No supported bypass in this PG implementation | PG initialization unconditionally launches it in global rank 0 and connects every context; communicator creation requires an AgentHost |
| Fixed reconciliation delay | `mooncake.pg.set_fault_reconciliation_window_us(us)`, with `us >= 0` | Zero removes the configured grace duration, not coordinator processing, heartbeat detection, collective probing, ACKs or application phase ordering; shortened windows change how failure evidence is grouped |
| Automatic failed-collective synchronization | `MooncakeBackendOptions(max_group_size, is_extension, auto_deactivate_on_failure, auto_sync_on_failure)` | Disabling auto-sync lets completion precede authoritative membership update; caller must handle failed operations and explicit synchronization |
| Automatic deactivation | Same options constructor | Auto-sync requires auto-deactivate; disabling deactivation requires explicit membership management |

In this SGLang baseline, PG options are passed explicitly using tensor-based
constructors, whose defaults set both policies true. The backend consults
`MOONCAKE_PG_AUTO_SYNC_ON_FAILURE` and `MOONCAKE_PG_AUTO_DEACTIVATE_ON_FAILURE`
only when options are absent. Setting those environment variables alone does
not change this integration's behavior. Switching constructors also requires
preserving access to PG-owned active-rank mirrors; it is not just an env edit.

Explicit `deactivate_ranks` submits a coordinator proposal and increments the
group epoch. A ViewUpdate barrier requires online members active in the old or
new view to ACK. A killed rank not yet considered Offline can therefore still
delay commitment. Proposal admission and view-update ACK budgets are 20 seconds
each. This API is the membership mechanism, but not proof of instant shrink.

## EPLB barriers

The current SGLang pre/post barriers are part of its recovery synchronization
patch (added on the consolidated baseline by c376a18199). They execute around
the actual rebalance generator. `sync_after_failure` synchronizes membership;
it is not an application-wide declaration that every scheduler has entered or
finished EPLB. Replacing membership handling does not by itself prove that the
EPLB phase barriers can be removed. Any removal must separately validate expert
movement completion, survivor routing/precision and CUDA Graph rejoin.

## Evidence

Pinned source snapshots are under
`D:/Codex/tools/server_tool/work/ft-c376-timing/coordinator-review/`, retaining
the original repository paths beneath `mooncake/` and `sglang/`.

- `mooncake/mooncake-pg/torch/include/mooncake_backend.h`: mirror ownership and policy semantics.
- `mooncake/mooncake-pg/torch/src/mooncake_backend.cpp`: options-vs-env precedence and mirror setup.
- `mooncake/mooncake-pg/torch/src/pg_py.cpp`: unconditional coordinator bootstrap, Python setters and constructor overloads.
- `mooncake/mooncake-pg/src/mooncake_communicator.cpp`: coordinator requirement, non-negative window setter and deactivate proposal.
- `mooncake/mooncake-pg/include/mooncake_communicator.h`: 10/30-second defaults.
- `mooncake/mooncake-pg/src/control_plane/coordinator.cpp`: window lifetime, proposal admission and ACK membership.
- `sglang/python/sglang/srt/elastic_ep/elastic_ep.py`: separate EP allocation and EPLB synchronization.
- `sglang/python/sglang/srt/model_executor/model_runner.py`: explicit mask update and retry restoration.
- `sglang/python/sglang/srt/distributed/parallel_state.py`: separate PG masks and explicit options.
- `sglang/python/sglang/srt/layers/moe/token_dispatcher/mooncake.py`: EP dispatch/combine mask input.

Runtime evidence and the separate unresolved 120-second failure remain in
`DEBUG-2026-09-14-C376-DOUBLE-TIMING.md`. This review does not claim to fix that
failure, establish safe zero-window behavior, or prove coordinator removal viable.
