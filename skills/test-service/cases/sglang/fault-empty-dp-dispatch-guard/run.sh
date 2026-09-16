#!/usr/bin/env bash
set -Eeuo pipefail
source "$SERVER_TOOL_INPUT_ROOT/units/test_ops.sh"
source "$SERVER_TOOL_INPUT_ROOT/units/sglang_ft_ops.sh"
readonly port="$PORT_BASE"
readonly run_dir="$SERVER_TOOL_WORK_ROOT/case"
readonly log_path="$SERVER_TOOL_OUTPUT_ROOT/server.log"
server_pgid=""
cleanup() {
  local original_code="$?"
  trap - EXIT
  set +e
  st_preserve_run_dir_files "$run_dir"
  if [[ -n "$server_pgid" ]]; then
    st_stop_owned_pgid "$server_pgid" server_process_group_cleanup
  fi
  if [[ -z "$(git -C "$SERVER_TOOL_PROJECT_ROOT" status --porcelain)" ]]; then
    st_assert source_clean true clean clean
  else
    st_assert source_clean false clean dirty
  fi
  if [[ "$original_code" -eq 0 ]]; then
    st_assert case_result true pass pass
  else
    st_assert case_result false pass "exit_$original_code"
  fi
  exit "$original_code"
}
trap cleanup EXIT
mkdir -p "$run_dir"
export SGLANG_TEST_DPC_GUARD_STATE="$run_dir/guard-state"
printf 'normal\n' > "$SGLANG_TEST_DPC_GUARD_STATE"
sg_prepare_dp4_runtime
sg_write_rank_request "$run_dir/baseline-request.json" 0 10
sg_launch_dp4_ft pause "$port" "$log_path"
server_pgid="$ST_LAST_PGID"
st_wait_http_ready "$port" 180
sg_wait_ft_status "$port" "$run_dir/status-initial.json" \
  "0=healthy,1=healthy,2=healthy,3=healthy" 120 status_initial
st_assert_process_count "$server_pgid" "sglang::scheduler" 4 schedulers_initial
st_http_json POST "http://127.0.0.1:${port}/generate" \
  "$run_dir/baseline-request.json" "$run_dir/baseline.json" 200 baseline 180
sg_assert_known_output_ids "$run_dir/baseline.json" "$(sg_precision_oracle_id 0)" \
  "$run_dir/baseline-precision.json"

for round in 1 2; do
  printf 'empty\n' > "$run_dir/state-next"
  mv "$run_dir/state-next" "$SGLANG_TEST_DPC_GUARD_STATE"
  if python3 - "$port" "$SERVER_TOOL_OUTPUT_ROOT" "$round" <<'PY'
import concurrent.futures
import json
from pathlib import Path
import sys
import threading
import time
import urllib.error
import urllib.request

port, output, repetition = sys.argv[1:]
output = Path(output)
barrier = threading.Barrier(32, timeout=30)

def request(index):
    rid = f"empty-{repetition}-{index:02d}"
    payload = {"rid": rid, "text": "Count upward slowly, writing one integer per line.",
               "sampling_params": {"max_new_tokens": 10, "temperature": 0.0}}
    record = {"rid": rid, "request": payload}
    try:
        barrier.wait()
        record["start"] = time.monotonic()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/generate",
            data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        try:
            response = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            record["http_status"] = response.status
            record["body"] = response.read().decode()
        body = json.loads(record["body"])
        reason = body.get("meta_info", {}).get("finish_reason", {})
        record["ok"] = (record["http_status"] == 200 and
            body.get("meta_info", {}).get("id") == rid and
            reason.get("type") == "abort" and reason.get("message") == "no active DP rank")
    except Exception as error:
        record.update(ok=False, error=repr(error))
    record["end"] = time.monotonic()
    (output / f"{rid}.json").write_text(json.dumps(record, indent=2))
    return record

with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
    records = list(pool.map(request, range(32)))
events = sorted([(r["start"], 1) for r in records if "start" in r] +
                [(r["end"], -1) for r in records])
active = peak = 0
for _, delta in events:
    active += delta
    peak = max(peak, active)
summary = {"requests": len(records), "passed": sum(r["ok"] for r in records),
           "peak_inflight": peak}
(output / f"burst-{repetition}.json").write_text(json.dumps(summary, indent=2))
print(summary, flush=True)
assert summary["passed"] == 32 and peak >= 2, summary
PY
  then
    st_assert "burst_${round}_responses" true 32_aborted 32_aborted
  else
    st_assert "burst_${round}_responses" false 32_aborted mismatch
  fi
  printf 'normal\n' > "$run_dir/state-next"
  mv "$run_dir/state-next" "$SGLANG_TEST_DPC_GUARD_STATE"
  st_http_json POST "http://127.0.0.1:${port}/generate" \
    "$run_dir/baseline-request.json" "$run_dir/restored-${round}.json" 200 "restored_${round}" 180
  sg_assert_known_output_ids "$run_dir/restored-${round}.json" "$(sg_precision_oracle_id 0)" \
    "$run_dir/restored-${round}-precision.json"
done

if python3 - "$log_path" <<'PY'
from pathlib import Path
import sys
log = Path(sys.argv[1]).read_text()
assert "FT control ablation: local_ctrl=False" in log
for repetition in (1, 2):
    for index in range(32):
        rid = f"empty-{repetition}-{index:02d}"
        assert log.count(f"DPC_GUARD_ENTRY rid={rid} mode=empty active=[] ft=True") == 1, rid
        assert log.count(f"Rejecting DP request {rid}: no active DP rank") == 1, rid
        assert f"DPC_GUARD_DISPATCH rid={rid}" not in log, rid
assert log.count("DPC_GUARD_DISPATCH rid=") >= 3
PY
then
  st_assert exact_guard_and_no_dispatch true 64_reject_0_dispatch 64_reject_0_dispatch
else
  st_assert exact_guard_and_no_dispatch false 64_reject_0_dispatch mismatch
fi
sg_wait_ft_status "$port" "$run_dir/status-final.json" \
  "0=healthy,1=healthy,2=healthy,3=healthy" 60 status_final
st_assert_process_count "$server_pgid" "sglang::scheduler" 4 schedulers_final
