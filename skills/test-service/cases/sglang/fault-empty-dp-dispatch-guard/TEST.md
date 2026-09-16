# DPC empty-worker guard with concurrent HTTP requests

Applicable source: `codex/debug/ft-empty-dp-guard`, based on
`codex/debug/ft-local-ctrl-off` / `codex/dev/ft-nohca`. Requires its explicit
`SGLANG_TEST_DPC_GUARD_STATE` diagnostic hook. TP=DP=EP=4; FT pause;
local control remains overridden off. No scheduler is killed.

This is boundary injection, not a natural all-ranks failure test. Before the
unchanged production conditional, the hook feeds all-false or all-true status
through `update_active_ranks`. Tokenizer admission and four schedulers remain
healthy. The real `_reject_req` and AbortReq delivery handle every rejection.

One cold run contains two warm repetitions with strict phase barriers:

1. Start four healthy schedulers; normal routing must generate the registered
   ten-token DP0 sequence.
2. Atomically set the route status input to empty. Launch 32 independent,
   un-routed non-streaming generate requests with 32 threads and a start barrier.
   Persist each request, HTTP code/body/error and timing independently.
   Require overlapping requests, exactly one DPC entry with active=[] and ft=True
   per RID, exactly one `no active DP rank` rejection, and no dispatch per RID.
   Current AbortReq has no error status_code: expect HTTP 200 with
   meta_info.finish_reason.type=abort and message=`no active DP rank`, not 503.
3. Restore normal routes only after all responses arrive; generate the registered
   DP0 sequence again. Repeat phases 2-3 once with distinct request IDs.
4. Require four healthy schedulers and local_ctrl=False in the log; stop only the
   recorded process group, assert source clean and cleanup. No precision claim
   is made for rejected requests; baseline/recovery use the existing token oracle.

Readiness is bounded at 180s, each concurrent HTTP request at 60s, normal
generation at 180s, and the entire run at 900s. Separate cold runs require new
names. Required artifacts: provenance, dependency paths/versions, server log,
per-request JSON, burst summaries, initial/final status, precision records,
owned PGID, assertions.jsonl and result.json. Any missing RID, wrong body,
dispatch of an empty-state request, process loss or timeout fails the case.
