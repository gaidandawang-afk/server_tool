#!/usr/bin/env bash
set -Eeuo pipefail
source "$SERVER_TOOL_INPUT_ROOT/units/test_ops.sh"
source "$SERVER_TOOL_INPUT_ROOT/units/sglang_ft_ops.sh"
sg_prepare_dp4_runtime
if python3 -m sglang.launch_server --help >"$SERVER_TOOL_OUTPUT_ROOT/launch-help.txt" 2>&1 &&
   python3 -c 'from sglang.srt.managers.scheduler import Scheduler; import sglang; print(sglang.__file__, Scheduler.__module__)' >"$SERVER_TOOL_OUTPUT_ROOT/imports.txt" 2>&1; then
  st_assert historical_import true compatible compatible
else
  st_assert historical_import false compatible incompatible
fi
test -z "$(git -C "$SERVER_TOOL_PROJECT_ROOT" status --porcelain)"
st_assert source_clean true clean clean
