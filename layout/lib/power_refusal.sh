#!/usr/bin/env bash
# The power-audit refusal gate of layout/die-top.sh: the one contract its
# --verify record (step 9) and its --check replay both go through (#550). The
# record required exit 1, an empty stdout and the LVS diagnostic; the replay
# only compared stderr with the recorded file and sent stdout to /dev/null,
# so the two had drifted apart on the contract layout/die-top.md section 5
# describes. Source it: it defines one function and nothing else.
#
#   <request producer> | power_refusal_answer <scratch> <answer> <lvs command...>
#
# Runs <lvs command...> lvs - --format json in <scratch>, the directory with
# the PDK symlink the request's deck path resolves against, with the request
# on this function's stdin: stdout to <answer>.out, stderr to <answer>.err.
# The answer is the pinned klt's refusal only when the command exits 1,
# writes nothing on stdout, and its stderr is klt's error for the option:
# error.command "lvs" and a message that starts "options.power_connectivity
# is not supported by engine". Anything else puts a diagnostic naming
# layout/lvs-die-top-power.refusal.json and both captured streams on stderr
# and returns 1. On success nothing is printed and the two capture files
# stay for the caller: --verify publishes <answer>.err, --check compares it
# with the recorded refusal byte for byte.
# Self-test: layout/lib/test_power_refusal.sh.

power_refusal_answer() { # <scratch> <answer> <lvs command...>
  local scratch="$1" answer="$2" rc=0
  shift 2
  (cd "$scratch" && "$@" lvs - --format json > "$answer.out" 2> "$answer.err") || rc=$?
  if [ "$rc" != 1 ] || [ -s "$answer.out" ] || ! jq -e \
       'select(.error.command == "lvs"
                and (.error.message | startswith("options.power_connectivity is not supported by engine")))' \
       "$answer.err" > /dev/null 2>&1; then
    echo "layout/lvs-die-top-power.refusal.json: the pinned klt must refuse options.power_connectivity on the runset engine, exit 1 with nothing on stdout and its LVS diagnostic on stderr (exit $rc)" >&2
    cat "$answer.out" "$answer.err" >&2
    return 1
  fi
}
