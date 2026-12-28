# Continue after whole-node loss and rejoin

Validate `codex/dev/ft-nohca` with
four logical nodes on one four-GPU host. Kill the
complete node3 process group, retain precise service on nodes 0–2, restart node3 in rejoin
mode, and require native Mooncake recovery to restore its route and registered output.

## Applicability

- Source branches: `fault-tolerance-fix` and `codex/dev/ft-nohca` with `--elastic-ep-join-mode recover`; revalidate the selected HEAD
- TP=4, DP=4, EP=4, NNODES=4 with one profile-selected GPU per logical node
- Static EP dispatch, deterministic inference, and a profile-selected redundancy count with
  enough physical expert slots to survive one DP loss
- API ports: `PORT_BASE..PORT_BASE+3`
- Distributed bootstrap: `PORT_BASE+4`
- Repetition: one bounded cold run for branch usability

## Ordered gates

1. Start four independently owned node process groups, reach four healthy DP ranks, and
   complete one baseline inference.
2. Kill the complete node3 process group; no node3 watchdog remains.
3. Issue one survivor forward to trigger native Mooncake failure detection and require
   HTTP 200 within 180 seconds. Keep the client connected through recovery; an early
   client cancellation is a separate scenario and must not count as a successful trigger.
4. Reach `0=healthy,1=healthy,2=healthy,3=dead`; keep one scheduler in each survivor group.
5. Generate successfully on DP0, DP1 and DP2 to prove degraded survivor service.
6. Restart the complete node3 process group with `--elastic-ep-join-mode recover`; require its Scheduler
   process to exist while DP3 remains `dead` and its route remains closed with HTTP 503.
7. Route serialized survivor forwards to DP0. After each request returns, check for rank 3
   recovery; if it is not complete, wait 10 seconds before retrying within the bounded Elastic
   EP recovery timeout. Require recovery on every survivor, then execute another forward for
   forced EPLB and the native second-forward path.
8. After native join lets the Scheduler become ready, ProcessUp and native-active converge
   the continue route automatically; reach four healthy ranks and require node3
   `/health_generate`.
9. Generate on DP0..DP3 and match every registered known-sequence oracle.
10. Stop all owned process groups and leave the source worktree clean.

## Required artifacts

- provenance, container identity, dependency imports and invocation
- four initial node logs plus the node3 rejoin log
- every request, response, status and precision JSON
- every recovery-drive response, owned PGIDs, assertions and result

Check /server_info and /flush_cache before and after rejoin with three then four responses and no explicit FT recovery ID. This run drives traffic during the outage.
