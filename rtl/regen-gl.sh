#!/usr/bin/env bash
# Regenerate the mapped gate-level netlist rtl/efuse_otp_ctrl.gl.v with the
# pinned klt (never a host-installed one) from rtl/synth-request.json.
#   rtl/regen-gl.sh           rewrite rtl/efuse_otp_ctrl.gl.v
#   rtl/regen-gl.sh --check   regenerate to a temp file and fail if it differs
#                              beyond the compiler field of the Yosys banner
#                              (rtl/cmp_netlist.py)
#   Either mode takes --dir DIR (default rtl) to run the same gate on
#   DIR/synth-request.json and DIR/efuse_otp_ctrl.gl.v instead:
#   rtl/variant-2x2/run.sh runs the 2 x 2 request through it.
# Needs yosys on PATH and the gf180mcuD PDK (PDK_ROOT, default ~/.ciel). Fails
# unless the mapped netlist has zero latches (klt's structural count and a
# scan of the netlist for latch cell types).
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=../signoff/klt.sh
. signoff/klt.sh
usage() {
  echo "usage: rtl/regen-gl.sh [--check] [--dir DIR]" >&2
  exit 2
}
mode="write" dir=rtl
while [ $# -gt 0 ]; do
  case "$1" in
    --check) mode=check; shift ;;
    --dir) [ -n "${2:-}" ] || usage; dir=$2; shift 2 ;;
    *) usage ;;
  esac
done
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
gl="$dir/efuse_otp_ctrl.gl.v"
report=$(mktemp)
trap 'rm -f "$report" "${tmp:-}"' EXIT
klt synthesize "$dir/synth-request.json" \
  --format json > "$report"
tmp=$(mktemp)
python3 -I - "$report" "$tmp" <<'PY'
import json, shutil, sys
d = json.load(open(sys.argv[1]))
assert d["status"] == "ok", d["status"]
s = d["structural"]
for k in ("latches", "unexpected_latches", "comb_loops", "multi_driven"):
    assert s[k] == 0, f"structural.{k} = {s[k]}"
shutil.copyfile(d["netlist_path"]["path"], sys.argv[2])
PY
if grep -qiE 'latch|dlat' "$tmp"; then
  echo "latch cell in mapped netlist" >&2
  exit 1
fi
echo "Number of latches: 0 (mapped netlist)"
if [ "$mode" = check ]; then
  python3 -I rtl/cmp_netlist.py "$tmp" "$gl" || exit $?
  echo "$gl is current"
else
  cp "$tmp" "$gl"
fi
