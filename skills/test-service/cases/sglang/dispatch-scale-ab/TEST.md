# EPLB default and dispatch comparison around single-node shrink

Applicable source: codex/debug/ft-dispatch-ab, unchanged codex/dev/ft-nohca.
Run three independent cold launches: names containing explicit-static,
omit-static, or explicit-dynamic. Only these two command-line choices differ.
TP=DP=EP=4, Mooncake, deterministic inference, overlap/graphs disabled.

Check resolved EPLB=elasticity_aware and dispatch matches the requested mode.
Require initial four healthy schedulers. Collect three fixed prompts on each
surviving rank 0,2,3, twice sequentially, before and after scale_down(1).
Use FT pause: after the pre-fault measurements, kill only the owned DP1
scheduler and require 0/2/3 unhealthy, 1 dead before scale-down. The initial
healthy-shrink attempt was rejected by the FT incident precondition and remains
a failed artifact; it is not a dispatch failure.
Use greedy 16-token completions and preserve token logprobs and top-5 candidates.
Require HTTP 200, finite scores, no aborted generations. Require control HTTP
202, matching request id, survivor health, three schedulers, and forced EPLB.
Preserve each response before validation, all status/control JSON and logs.

These are numerical sensitivity measurements, not model-quality accuracy gates.
Compare repeats, before/after, and matched runs after collection. Token equality
is reported, not asserted as model correctness. Divergence warrants examination
of common-prefix logprobs; no native no-FT attribution is claimed.
Each run cleans its recorded PGID and asserts source cleanliness. Readiness
240s, each request 180s, control observation 210s, overall 1800s.
