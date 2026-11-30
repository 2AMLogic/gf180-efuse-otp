#!/usr/bin/env bash
# Standalone multi-corner STA of the routed controller with the pinned klt.
#   sta/run.sh [outdir]   reports go to outdir (default sim/controller-sta)
#   sta/run.sh --request REQ --report REP [--check] [--expect-def DEF]
#                         one request through the 100 ns gate below: run klt
#                         sta on REQ into REP, or with --check re-gate the REP
#                         already on disk (klt has no --check for STA), with
#                         nonnegative setup and hold at every requested corner.
#                         --expect-def DEF also requires the report's def_path
#                         to be DEF. rtl/variant-2x2/run.sh runs the 2 x 2
#                         request through this mode.
# Uses the retained controller DEF and OpenROAD on PATH. The 100 ns target requires nonnegative setup and hold at every
# available library corner. The 10 ns headroom run reports slack of either
# sign. The 1 ns negative control must violate setup at every corner.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=../signoff/klt.sh
. signoff/klt.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
usage() {
  echo "usage: sta/run.sh [outdir] | sta/run.sh --request REQ --report REP [--check] [--expect-def DEF]" >&2
  exit 2
}

# gate REPORT REQUEST LABEL RULE [EXPECTED_DEF]: exit 0 when the report at
# REPORT answers REQUEST at every requested corner with status ok, routed
# geometry and a constrained, finite setup and hold, and RULE holds on every
# corner: nonnegative (setup >= 0 and hold >= 0), negative-setup (setup < 0)
# or report (either sign). An EXPECTED_DEF also requires the report's def_path.
gate() {
  python3 -I - "$@" <<'PY' || return 1
import json
import math
import sys

path, request_path, name, rule, expected_def = sys.argv[1:]
with open(path) as stream:
    report = json.load(stream)
with open(request_path) as stream:
    expected = json.load(stream)["pdk"]["corners"]
corners = report["corners"]
ok = report["status"] == "ok" and report["geometry_source"] == "routed"
if expected_def:
    ok &= report["def_path"]["path"] == expected_def
ok &= sorted(c["corner"] for c in corners) == sorted(expected)
for corner in corners:
    setup = corner["worst_slack_ns"]
    hold = corner["worst_hold_slack_ns"]
    print(f'{name} {corner["corner"]} {corner["timing_status"]} setup={setup} hold={hold}')
    ok &= corner["timing_status"] == "constrained"
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (setup, hold)):
        ok = False
        continue
    if rule == "nonnegative":
        ok &= setup >= 0 and hold >= 0
    elif rule == "negative-setup":
        ok &= setup < 0
    else:
        assert rule == "report", rule
sys.exit(0 if ok else 1)
PY
}

out=""
case "${1:-}" in
  -*) ;;
  *) [ $# -le 1 ] || usage; out="${1:-sim/controller-sta}" ;;
esac
if [ -n "$out" ]; then
  mkdir -p "$out"
  python3 -I sta/check_route.py
  rc=0
  for n in sta-100ns sta-10ns sta-negative-control-1ns; do
    case "$n" in
      sta-100ns) rule=nonnegative ;;
      sta-negative-control-1ns) rule=negative-setup ;;
      *) rule=report ;;
    esac
    klt sta "sta/$n.json" --format json > "$out/$n.report.json"
    gate "$out/$n.report.json" "sta/$n.json" "$n" "$rule" "" || rc=1
  done
  exit $rc
fi

request="" report="" expect_def="" check=0
while [ $# -gt 0 ]; do
  case "$1" in
    --request|--report|--expect-def)
      [ -n "${2:-}" ] || usage
      case "$1" in --request) request=$2 ;; --report) report=$2 ;; --expect-def) expect_def=$2 ;; esac
      shift 2 ;;
    --check) check=1; shift ;;
    *) usage ;;
  esac
done
[[ -n "$request" && -n "$report" ]] || usage
if [ "$check" = 0 ]; then
  klt sta "$request" --format json > "$report"
fi
gate "$report" "$request" "$(basename "$request" .json)" nonnegative "$expect_def"
