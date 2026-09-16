# Current-baseline A/B reproduction of uncommitted KV tail leakage

Applicable branch: codex/debug/ft-tbo-kv-replay, based on codex/dev/ft-nohca.
This is current-source ablation, not an execution of the July historical tree.
TP=DP=EP=4, overlap and two-batch-overlap enabled, FT continue, CUDA graphs off.

Two independent cold runs use identical source, inputs and environment. Names
ending `-a` select current fixed cleanup; names ending `-b` select the historical
release call without committed-length clamping or permission to release the
non-speculative tail. Dequeue order stays pop-after-success in both runs.

1. Validate imports, four schedulers and healthy FT status. Generate a 10-token
   baseline. Start exactly two concurrent DP1 streams with 256-token limits.
2. Require each stream to produce >=2 tokens and a genuine TBO decode log with
   bs=2 and split=1. Only then create the trigger for the coordinated
   ModelRunner.forward exception, after scheduler KV preparation and before
   a new result is committed. The standard fault injector propagates the flag
   through the TP CPU group so all participating ranks throw coherently.
3. Require each stream to receive exactly one SchedulerFault/503 terminal.
   Instrumentation wraps the real cleanup without altering its request sets,
   records the two requests' actual/committed/allocated lengths and pool counts.
   Before cleanup committed must exceed actual token count for both requests.
4. A must have zero unaccounted KV and no pool leak logs. B must reproduce two
   unaccounted KV slots plus pool leak logs. Reproduction success in B is not a
   healthy-service pass. Require returned request rows and unique free pages.
5. Generate a fresh DP1 request and compare its complete ten-token output with
   the baseline, require all four schedulers alive, and clean the owned group.

Readiness<=240s, requests<=180s, TBO readiness<=120s, cleanup audit<=20s,
outer<=900s. No cold result may overwrite another run. Required evidence:
source/dependency/container/GPU provenance, server log, each stream's SSE and
JSON, trigger evidence, kv-audit.json, summary.json, assertions and run status.
The historical import check's dependency failures are separate evidence and
must not be counted as a behavioral reproduction.
