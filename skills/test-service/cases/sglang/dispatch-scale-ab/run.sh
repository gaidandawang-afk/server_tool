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
export SGLANG_FT_EPLB_ALGORITHM=elasticity_aware
export SGLANG_FT_EP_DISPATCH_ALGORITHM=static
case "$SERVER_TOOL_RUN_ID" in
  *explicit-static*) ;;
  *omit-static*) export SGLANG_FT_EPLB_ALGORITHM=omit ;;
  *explicit-dynamic*) export SGLANG_FT_EP_DISPATCH_ALGORITHM=dynamic ;;
  *) st_assert mode false known invalid ;;
esac
export SGLANG_FT_OVERLAP_SCHEDULE=0
export SGLANG_FT_CONTROL_PHASE_TIMEOUT_SEC=180
export SGLANG_FT_CONTROL_WAIT_TIMEOUT_SEC=210
sg_prepare_dp4_runtime
sg_launch_dp4_ft pause "$port" "$log_path"
server_pgid="$ST_LAST_PGID"
st_wait_http_ready "$port" 240
sg_wait_ft_status "$port" "$run_dir/initial.json" "0=healthy,1=healthy,2=healthy,3=healthy" 60 initial
st_assert_process_count "$server_pgid" "sglang::scheduler" 4 schedulers_initial
if python3 "$SERVER_TOOL_INPUT_ROOT/assets/dispatch_scale.py" "$port" "$SERVER_TOOL_OUTPUT_ROOT" before; then
  st_assert before_requests true valid valid
else st_assert before_requests false valid failed; fi
eplb_before="$(sg_log_count "$log_path" '\[EPLBManager\] rebalance end')"
st_kill_owned_process "$server_pgid" "_TP1_EP" KILL kill_dp1
sg_wait_ft_status "$port" "$run_dir/incident.json" \
  "0=unhealthy,1=dead,2=unhealthy,3=unhealthy" 120 incident
sg_apply_scale_down "$port" 1 "$run_dir/scale-request.json" "$run_dir/scale-response.json" \
  "$run_dir/scaled.json" "0=healthy,1=dead,2=healthy,3=healthy" 210 shrink
sg_assert_log_count_increased "$log_path" '\[EPLBManager\] rebalance end' "$eplb_before" forced_eplb
st_assert_process_count "$server_pgid" "sglang::scheduler" 3 schedulers_after
if python3 "$SERVER_TOOL_INPUT_ROOT/assets/dispatch_scale.py" "$port" "$SERVER_TOOL_OUTPUT_ROOT" after; then
  st_assert after_requests true valid valid
else st_assert after_requests false valid failed; fi
