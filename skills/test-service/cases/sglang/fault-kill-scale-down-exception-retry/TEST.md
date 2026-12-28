# Retry on the committed 4-to-3 topology

## Applicability

- Source branches: `fault-tolerance-fix` and `codex/dev/ft-nohca` with MLP membership-loss self-pause; revalidate the selected HEAD
- TP=4, DP=4, EP=4 on the four profile-selected GPUs
- Fault tolerance strategy: `pause`
- Repetition: one bounded cold run for branch usability

## Test-only injection mode

After DP1 exits, the original injector cannot all-reduce on the launch-time CPU process group:
that group still contains the dead rank. This case opts into
`SGLANG_TEST_FT_RECOVERABLE_FAULT_LOCAL_ONLY=1` and injects only survivor DP0. The default
coordinated injector remains unchanged for the four-rank exception cases. This is a test
mechanism boundary, not a product recovery mechanism. In local-only mode, DP0 first completes
the same model/EP forward as the other survivors and raises only after that forward returns;
the injector must not strand DP2/3 inside a collective.

## Ordered phases and barriers

1. Verify provenance, reach four healthy schedulers, and complete a registered DP0 baseline.
2. Kill DP1, require MLP membership-loss self-pause at `unhealthy,dead,unhealthy,unhealthy`,
   prove admission returns HTTP 503, then
   submit `scale_down([1])`, require HTTP 202 with the matching request ID, and poll until the
   full engine topology commits.
3. Remain `healthy,dead,healthy,healthy` with exactly three schedulers; require DP1 HTTP 503
   and DP0 HTTP 200 before arming the next fault.
4. Pause all survivors explicitly, then retry. Verify the matching ID completes without EPLB.
5. Require DP1 to stay closed and DP0/2/3 to return their registered outputs.
6. Inject only DP0 after this positive check. Require HTTP 503 for the trigger, one injection record
   and unhealthy/dead/healthy/healthy. Retry must return 202 then fail with
   retry_requires_all_expected_dp_paused. End this run here without expecting the blocked peers to progress.
7. Stop the owned process group and require a clean checkout.

## Required artifacts

Keep source/container/GPU provenance, baseline and all request/response JSON, scale-down and
retry payloads/responses, injection trigger/completion files, every status snapshot,
no-EPLB evidence, process counts, per-survivor precision JSON, server log, owned PGID,
`assertions.jsonl`, and `result.json`.
