# Compare overlap dequeue ordering with real scheduler references

Applicable branch: `codex/debug/ft-overlap-pop-proof`, based on
`codex/dev/ft-nohca`. Requires its diagnostic hooks. This isolates dequeue timing;
it does not revert the historical expansion of the FT cleanup window.

TP=DP=EP=4, native overlap enabled, FT continue, existing Mooncake environment.
Use separate cold runs ending `-old` / `-new` on the same committed source.
The suffix selects pop-before-processing or pop-after-success respectively.

1. Require four healthy schedulers. Submit eight concurrent DP1 requests with
   different output lengths (1,2,4,8,16,32,48,64), ignore_eos enabled. Require
   HTTP200, requested output lengths and non-abort finishes. Snapshot real
   result-queue batch membership and request KV ownership before each processing
   call; no batch/Req references are edited by instrumentation.
2. After all warm responses, send a distinct DP1 request `probe-fault` for 64
   tokens. Inside real `process_batch_result`, after load publication and before
   decode processing, inject once when R already has >=4 output tokens. The
   diagnostic drains launched GPU work before throwing a host exception so the
   cleanup audit does not race those writes; it does not alter membership.
3. Save R's actual presence in cur_batch_for_debug, last_batch, running_batch,
   chunked_req and result_queue. Require an injected exception and HTTP503 abort.
   Run the production abort and discard path. Audit one abort notification and
   one release for R, holds_kv false, row=None, unique free-page and row lists,
   no pending free group, and free+evictable+protected equal allocator capacity.
   These gates test cleanup in this scenario, not universal necessity.
4. Stop only the owned PGID and preserve logs, HTTP request/response JSON,
   parsed probe events, structured assertions, dependency and source provenance.

Readiness<=180s, HTTP<=180s, cleanup observation<=30s, outer<=900s. No accuracy
oracle comparison across overlap modes is claimed; warm checks validate explicit
token count and termination. One old/new cold pair, each independent run directory.
Report any queue-exclusive KV owner found, and whether old/new cleanup differs.
If neither is found, report necessity unproven, not proven redundancy.
