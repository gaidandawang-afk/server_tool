# Continuous scale-down to one surviving DP

The fault-injection stream requests 400 output tokens to keep decode active
through the kill gate; completion of this stream is not required.

Validate three bounded kill/self-pause/scale-down rounds in one service lifetime. DP1, DP2
and DP3 are removed sequentially; DP0 must resume and retain deterministic output after every
round.
The default Qwen configuration uses 384 redundant experts and `mem_fraction_static=0.45`,
matching the historical condition that retains the complete expert set on the final survivor.
Use a separate flat profile with explicit
`SGLANG_FT_EP_NUM_REDUNDANT_EXPERTS=384` and
`SGLANG_FT_MEM_FRACTION_STATIC=0.45`, plus its own task root, source worktree,
port range and artifact root. For this campaign use
`profiles/ft-dev-qwen-r384.local.env`; the ordinary
`profiles/ft-dev-qwen.local.env` selects 128 and is not applicable. Script defaults
do not override values already supplied by a profile.

The selected model configuration must allocate at least one physical slot for every logical
expert on a single surviving DP. With EP4 this requires
`logical_experts + redundant_experts >= 4 * logical_experts`. DeepSeek-V2-Lite has 64 logical
experts and therefore requires at least 192 redundant experts; an r64 profile is not
applicable to this single-survivor case.

## Applicability

- Source branch: `codex/dev/ft-nohca`; revalidate its exact selected HEAD
- TP=4, DP=4, EP=4 on four profile-selected GPUs
- Repetition for branch-usability validation: three independent cold runs; all three must pass

## Ordered gates

1. Start TP=4, DP=4, EP=4 with all ranks healthy, then complete a deterministic DP0
   baseline before injecting the first fault.
2. For each target rank 1, 2 and 3:
   - start a DP0 streaming request and prove it has entered decode;
   - kill only that owned scheduler;
   - wait until the cumulative dead set is visible and **every survivor is `unhealthy`**;
     a central HTTP 503 or process-DOWN observation is not a substitute for this Scheduler
     self-pause barrier;
   - prove the incident admission gate returns HTTP 503;
   - submit whole-DP scale-down only for the newly dead rank and require HTTP 202 with the
     matching request ID;
   - poll the full engine topology to the cumulative dead set with every survivor healthy;
   - confirm the scheduler count decreased by exactly one;
   - route a request to DP0 and match its registered ten-token oracle.
3. Finish at `0=healthy,1=dead,2=dead,3=dead` with one scheduler.
4. Clean the owned process group and source worktree.

Every phase is causally ordered and independently bounded. Because the v7 failure is a
survivor-boundary race that has both passed and failed under identical parameters, a single
cold PASS is not sufficient; branch-usability acceptance requires three independent cold
PASS runs with separate run names and artifact directories.

## Required artifacts

Preserve per-round in-flight stream output/error, incident/final status, blocked admission and
apply responses, DP0 generation and precision files, process counts, server log, provenance,
assertions, result and cleanup evidence.
