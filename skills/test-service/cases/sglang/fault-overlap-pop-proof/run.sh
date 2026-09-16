#!/usr/bin/env bash
set -Eeuo pipefail
source "$SERVER_TOOL_INPUT_ROOT/units/test_ops.sh"
source "$SERVER_TOOL_INPUT_ROOT/units/sglang_ft_ops.sh"
readonly port="$PORT_BASE"
readonly run_dir="$SERVER_TOOL_WORK_ROOT/case"
readonly log_path="$SERVER_TOOL_OUTPUT_ROOT/server.log"
server_pgid=""
cleanup() {
  local code="$?"
  trap - EXIT
  set +e
  st_preserve_run_dir_files "$run_dir"
  if [[ -n "$server_pgid" ]]; then st_stop_owned_pgid "$server_pgid" server_cleanup; fi
  if [[ -z "$(git -C "$SERVER_TOOL_PROJECT_ROOT" status --porcelain)" ]]; then
    st_assert source_clean true clean clean
  else st_assert source_clean false clean dirty; fi
  if [[ "$code" == 0 ]]; then st_assert case_result true pass pass
  else st_assert case_result false pass "exit_$code"; fi
  exit "$code"
}
trap cleanup EXIT
mkdir -p "$run_dir"
case "$SERVER_TOOL_RUN_ID" in
  *-old.*) export SGLANG_TEST_OVERLAP_POP=old ;;
  *-new.*) export SGLANG_TEST_OVERLAP_POP=new ;;
  *) st_assert mode false old_or_new invalid_run_name ;;
esac
export SGLANG_FT_OVERLAP_SCHEDULE=1
sg_prepare_dp4_runtime
sg_launch_dp4_ft continue "$port" "$log_path"
server_pgid="$ST_LAST_PGID"
st_wait_http_ready "$port" 180
sg_wait_ft_status "$port" "$run_dir/initial-status.json" \
  "0=healthy,1=healthy,2=healthy,3=healthy" 120 status_initial
st_assert_process_count "$server_pgid" "sglang::scheduler" 4 schedulers_initial
if python3 - "$port" "$SERVER_TOOL_OUTPUT_ROOT" <<'PY'
import concurrent.futures
import json
from pathlib import Path
import sys
import urllib.error
import urllib.request

port, root = sys.argv[1:]
root = Path(root)

def send(rid, tokens):
    request = dict(rid=rid, text="Count upward slowly, writing one integer per line.",
                   routed_dp_rank=1,
                   sampling_params=dict(max_new_tokens=tokens, temperature=0.0, ignore_eos=True))
    record = dict(request=request)
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/generate",
            data=json.dumps(request).encode(), headers={"Content-Type": "application/json"})
        try:
            response = urllib.request.urlopen(req, timeout=180)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            record.update(status=response.status, body=response.read().decode())
    except Exception as error:
        record["error"] = repr(error)
    (root / f"{rid}.json").write_text(json.dumps(record, indent=2))
    return record

with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    records = list(pool.map(lambda pair: send(f"probe-warm-{pair[0]}", pair[1]),
                           enumerate([1, 2, 4, 8, 16, 32, 48, 64])))
for record in records:
    assert record.get("status") == 200, record
    body = json.loads(record["body"])
    assert len(body["output_ids"]) == record["request"]["sampling_params"]["max_new_tokens"]
    assert body["meta_info"]["finish_reason"]["type"] != "abort"
record = send("probe-fault", 64)
assert record.get("status") == 503, record
assert "fault" in record["body"].lower(), record
PY
then st_assert warm_and_fault_http true correct correct
else st_assert warm_and_fault_http false correct failed; fi

if python3 - "$log_path" "$SERVER_TOOL_OUTPUT_ROOT" <<'PY'
import json
from pathlib import Path
import sys
import time
log, root = map(Path, sys.argv[1:])
events = []
deadline = time.monotonic() + 30
while time.monotonic() < deadline:
    events = [json.loads(line.split("OVERLAP_POP_PROBE ", 1)[1])
              for line in log.read_text().splitlines() if "OVERLAP_POP_PROBE " in line]
    if any(e["event"] == "cleanup_after" for e in events): break
    time.sleep(0.2)
(root / "probe-events.json").write_text(json.dumps(events, indent=2))
faults = [e for e in events if e["event"] == "fault"]
assert len(faults) == 1, faults
fault = faults[0]
target = next(r for r in fault["processing"] if r["rid"] == "probe-fault")
assert target["holds_kv"] and target["row"] is not None and target["outputs"] >= 4
aborts = [e for e in events if e["event"] == "abort_sent" and e["rid"] == "probe-fault"]
releases = [e for e in events if e["event"] == "released" and e["request"]["rid"] == "probe-fault"]
assert len(aborts) == len(releases) == 1, (aborts, releases)
assert not releases[0]["request"]["holds_kv"] and releases[0]["request"]["row"] is None
after = next(e for e in events if e["event"] == "cleanup_after")
p = after["pool"]
assert after["success"] and p["free_pages_unique"] and p["rows_unique"]
assert not p["pending_free_group"]
assert p["free_tokens"] + p["evictable"] + p["protected"] == p["capacity"], p
exclusive = []
exclusive_live = []
for e in events:
    if e["event"] != "before_pop": continue
    other = set().union(*(set(v) for k, v in e["locations"].items() if k != "result_queue"))
    for r in e["processing"]:
        if r["rid"] not in other:
            exclusive.append(r)
            if r["holds_kv"]: exclusive_live.append(r)
summary = dict(mode=fault["mode"], fault=fault, pool_after=p,
               processing_snapshots=sum(e["event"] == "before_pop" for e in events),
               queue_exclusive=exclusive, queue_exclusive_kv_owners=exclusive_live,
               target_abort_count=len(aborts), target_release_count=len(releases))
(root / "probe-summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary), flush=True)
PY
then st_assert real_overlap_cleanup_audit true pass pass
else st_assert real_overlap_cleanup_audit false pass failed; fi
