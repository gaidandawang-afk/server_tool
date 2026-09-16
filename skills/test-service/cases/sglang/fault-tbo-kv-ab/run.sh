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
unset SGLANG_TEST_FT_POP_BEFORE
case "$SERVER_TOOL_RUN_ID" in
  *-a.*) export SGLANG_TEST_FT_KV_RELEASE=fixed; expected=clean ;;
  *-b.*) export SGLANG_TEST_FT_KV_RELEASE=historical; expected=leak ;;
  *) st_assert mode false a_or_b invalid_run_name ;;
esac
export SGLANG_FT_OVERLAP_SCHEDULE=1
export SGLANG_FT_TWO_BATCH_OVERLAP=1
export SGLANG_TBO_DEBUG=1
sg_prepare_dp4_runtime
export SGLANG_TEST_FT_RECOVERABLE_FAULT_RANK=1
export SGLANG_TEST_FT_RECOVERABLE_FAULT_FILE="$run_dir/fault.trigger"
export SGLANG_TEST_FT_RECOVERABLE_FAULT_DONE_FILE="$run_dir/fault.done"
export PYTHONPATH="$SERVER_TOOL_INPUT_ROOT/assets/historical_tbo:$SERVER_TOOL_INPUT_ROOT/assets/recoverable_inject:$PYTHONPATH"
sg_launch_dp4_ft continue "$port" "$log_path"
server_pgid="$ST_LAST_PGID"
st_wait_http_ready "$port" 240
sg_wait_ft_status "$port" "$run_dir/status-initial.json" \
  "0=healthy,1=healthy,2=healthy,3=healthy" 60 initial_healthy
st_assert_process_count "$server_pgid" "sglang::scheduler" 4 schedulers_initial
if python3 "$SERVER_TOOL_INPUT_ROOT/assets/historical_tbo/drive.py" \
  "$port" "$SERVER_TOOL_OUTPUT_ROOT" "$SGLANG_TEST_FT_RECOVERABLE_FAULT_FILE" "$expected"; then
  st_assert "kv_ab_${expected}" true "$expected" "$expected"
else
  st_assert "kv_ab_${expected}" false "$expected" failed
fi
st_assert_process_count "$server_pgid" "sglang::scheduler" 4 schedulers_after_fault
