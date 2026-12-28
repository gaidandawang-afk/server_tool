#!/usr/bin/env bash
set -Eeuo pipefail

source "$SERVER_TOOL_INPUT_ROOT/units/test_ops.sh"
source "$SERVER_TOOL_INPUT_ROOT/units/sglang_ft_ops.sh"

readonly port="$PORT_BASE"
readonly run_dir="$SERVER_TOOL_WORK_ROOT/case"
readonly log_path="$SERVER_TOOL_OUTPUT_ROOT/server.log"
readonly trigger_file="$run_dir/recoverable-fault.trigger"
readonly done_file="$run_dir/recoverable-fault.done"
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
sg_prepare_dp4_runtime
sg_write_rank_request "$run_dir/request-dp0.json" 0 10
sg_write_rank_request "$run_dir/request-dp1.json" 1 10
cat >"$run_dir/scale-down-no-fault-request.json" <<'JSON'
{"instruction":"scale_down","params":{"removed_dp_ranks":[1]},"request_id":"scale-down-no-fault"}
JSON
cat >"$run_dir/scale-down-empty-request.json" <<'JSON'
{"instruction":"scale_down","params":{"removed_dp_ranks":[]},"request_id":"scale-down-empty"}
JSON
cat >"$run_dir/recover-request.json" <<'JSON'
{"instruction":"recover","params":{},"request_id":"recover-unsupported"}
JSON
cat >"$run_dir/scale-down-request.json" <<'JSON'
{"instruction":"scale_down","params":{"removed_dp_ranks":[1]},"request_id":"scale-down-valid"}
JSON
cat >"$run_dir/busy-retry-request.json" <<'JSON'
{"instruction":"retry","params":{},"request_id":"retry-while-busy"}
JSON

sg_launch_dp4_ft pause "$port" "$log_path" 1 "$trigger_file" "$done_file"
server_pgid="$ST_LAST_PGID"

st_wait_http_ready "$port" 180
st_http_json GET "http://127.0.0.1:${port}/fault_tolerance/status" "" \
  "$run_dir/legacy-status-response.json" 404 legacy_status_removed 60
st_http_json POST "http://127.0.0.1:${port}/fault_tolerance/apply" \
  "$run_dir/recover-request.json" "$run_dir/legacy-apply-response.json" \
  404 legacy_apply_removed 60
sg_wait_ft_status "$port" "$run_dir/status-initial.json" \
  "0=healthy,1=healthy,2=healthy,3=healthy" 120 status_initial
st_assert_process_count "$server_pgid" "sglang::scheduler" 4 schedulers_initial
st_http_json POST "http://127.0.0.1:${port}/generate" \
  "$run_dir/request-dp0.json" "$run_dir/baseline-dp0.json" 200 baseline_dp0 180
sg_assert_known_output_ids \
  "$run_dir/baseline-dp0.json" "$(sg_precision_oracle_id 0)" \
  "$run_dir/baseline-dp0-precision.json"

st_http_json POST "http://127.0.0.1:${port}/v1/fault_tolerance/apply" \
  "$run_dir/scale-down-no-fault-request.json" \
  "$run_dir/scale-down-no-fault-response.json" 202 \
  scale_down_no_fault_accepted 60
sg_assert_ft_accepted_response \
  "$run_dir/scale-down-no-fault-response.json" scale-down-no-fault \
  scale_down_no_fault_accepted_response
sg_wait_ft_error "$port" "$run_dir/status-after-no-fault-rejection.json" \
  scale-down-no-fault scale_down_requires_remaining_dp_paused \
  "0=healthy,1=healthy,2=healthy,3=healthy" 30 \
  scale_down_requires_remaining_dp_paused_reason
st_http_json POST "http://127.0.0.1:${port}/v1/fault_tolerance/apply" \
  "$run_dir/recover-request.json" "$run_dir/recover-before-disabled-response.json" \
  400 recover_before_disabled 60
sg_assert_ft_failure_message \
  "$run_dir/recover-before-disabled-response.json" \
  "Invalid instruction: 'recover'." recover_before_disabled_reason
sg_wait_ft_status "$port" "$run_dir/status-after-steady-rejections.json" \
  "0=healthy,1=healthy,2=healthy,3=healthy" 30 \
  status_unchanged_after_steady_rejections

sg_start_recoverable_fault "$trigger_file"
st_http_json POST "http://127.0.0.1:${port}/generate" \
  "$run_dir/request-dp1.json" "$run_dir/trigger-response.json" 503 \
  discard_current 180
sg_wait_recoverable_fault_done "$done_file" 1 60 recoverable_fault_done
sg_wait_ft_status "$port" "$run_dir/status-unhealthy.json" \
  "0=unhealthy,1=unhealthy,2=unhealthy,3=unhealthy" 120 status_unhealthy
st_http_json POST "http://127.0.0.1:${port}/generate" \
  "$run_dir/request-dp0.json" "$run_dir/admission-closed.json" 503 \
  admission_blocks_generate 60

st_http_json POST "http://127.0.0.1:${port}/v1/fault_tolerance/apply" \
  "$run_dir/scale-down-empty-request.json" "$run_dir/scale-down-empty-response.json" \
  202 scale_down_empty_accepted 60
sg_assert_ft_accepted_response \
  "$run_dir/scale-down-empty-response.json" scale-down-empty \
  scale_down_empty_accepted_response
sg_wait_ft_error "$port" "$run_dir/status-after-empty-rejection.json" \
  scale-down-empty scale_down_requires_ranks \
  "0=unhealthy,1=unhealthy,2=unhealthy,3=unhealthy" 30 \
  scale_down_empty_reason

st_http_json POST "http://127.0.0.1:${port}/v1/fault_tolerance/apply" \
  "$run_dir/scale-down-request.json" "$run_dir/scale-down-response.json" \
  202 scale_down_accepted 60
sg_assert_ft_accepted_response \
  "$run_dir/scale-down-response.json" scale-down-valid \
  scale_down_accepted_response
curl -fsS --max-time 5 "http://127.0.0.1:${port}/v1/fault_tolerance/status" \
  -o "$run_dir/in-progress.json"
python3 - "$run_dir/in-progress.json" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
if s.get("last_ft_request_id") != "scale-down-valid" or s.get("ft_state") != "recovering":
    sys.exit("did not observe concurrent recovery window")
PY
st_http_json POST "http://127.0.0.1:${port}/v1/fault_tolerance/apply" \
  "$run_dir/busy-retry-request.json" "$run_dir/busy-retry-response.json" \
  202 concurrent_operation_accepted 60
sg_assert_ft_accepted_response "$run_dir/busy-retry-response.json" \
  retry-while-busy concurrent_retry_response
curl -fsS --max-time 5 "http://127.0.0.1:${port}/v1/fault_tolerance/status" \
  -o "$run_dir/after-busy.json"
python3 - "$run_dir/after-busy.json" <<'PY'
import json, sys
if json.load(open(sys.argv[1])).get("last_ft_request_id") != "scale-down-valid":
    sys.exit("concurrent retry overwrote recovery ID")
PY
st_assert original_recovery_id true scale-down-valid scale-down-valid
sg_wait_ft_status "$port" "$run_dir/status-scaled-down.json" \
  "0=healthy,1=dead,2=healthy,3=healthy" \
  "$SGLANG_FT_CONTROL_WAIT_TIMEOUT_SEC" status_scaled_down \
  scale-down-valid
st_assert_process_count "$server_pgid" "sglang::scheduler" 3 \
  whole_dp1_shutdown_process_count

st_http_json POST "http://127.0.0.1:${port}/v1/fault_tolerance/apply" \
  "$run_dir/recover-request.json" "$run_dir/recover-before-rejoin-response.json" \
  400 recover_before_rejoin 60
sg_assert_ft_failure_message \
  "$run_dir/recover-before-rejoin-response.json" \
  "Invalid instruction: 'recover'." recover_before_rejoin_reason
sg_wait_ft_status "$port" "$run_dir/status-after-recover-rejection.json" \
  "0=healthy,1=dead,2=healthy,3=healthy" 30 \
  status_unchanged_after_recover_rejection
st_http_json POST "http://127.0.0.1:${port}/generate" \
  "$run_dir/request-dp1.json" "$run_dir/dead-dp1-response.json" 503 \
  dead_dp1_rejected 60
sg_assert_inactive_route_error \
  "$run_dir/dead-dp1-response.json" 1 dead_dp1_inactive_error
st_http_json POST "http://127.0.0.1:${port}/generate" \
  "$run_dir/request-dp0.json" "$run_dir/post-scale-down-dp0.json" 200 \
  post_scale_down_dp0 180
sg_assert_known_output_ids \
  "$run_dir/post-scale-down-dp0.json" "$(sg_precision_oracle_id 0)" \
  "$run_dir/post-scale-down-dp0-precision.json"

cp "$run_dir"/*.json "$SERVER_TOOL_OUTPUT_ROOT/"
cp "$trigger_file" "$done_file" "$SERVER_TOOL_OUTPUT_ROOT/"
