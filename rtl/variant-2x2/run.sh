#!/usr/bin/env bash
# 2 x 2 demo variant of the controller flow (spec/demo-variant.md): synthesis,
# place and route, STA at the 10 MHz of decision 0006 and the functional bench,
# all at ROWS 2, COLS 2, AW 2, through the pinned klt (signoff/klt-pin.txt).
# Decision 0009 records this as a variant, not a spec-row change, so nothing
# here is cited under signoff/ (#469).
#   rtl/variant-2x2/run.sh           run every stage and publish its outputs
#   rtl/variant-2x2/run.sh --check   the mapped netlist regenerated and compared
#                                     as rtl/regen-gl.sh --check does, klt --check
#                                     on the P&R report (input and deck hashes),
#                                     the GDS sha256 and declared dbu, and the
#                                     committed STA and bench reports re-gated
#                                     from disk (neither is replayed: klt has no
#                                     --check for them)
# Each stage publishes into rtl/variant-2x2, layout/variant-2x2,
# sta/variant-2x2 and verification/variant-2x2 only, after the same gate the
# 32 x 8 flow asserts (rtl/regen-gl.sh, layout/pnr.sh, sta/run.sh); the 32 x 8
# flow's own files are never written. Needs yosys, openroad and Icarus 13.0 on
# PATH and the gf180mcuD PDK (PDK_ROOT, default ~/.ciel).
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
V=rtl/variant-2x2 L=layout/variant-2x2 S=sta/variant-2x2 F=verification/variant-2x2
SETS=2x2_min,2x2_nom,2x2_max
case "${1:-}" in
  "") mode="write" ;;
  --check) mode="check" ;;
  *) echo "usage: rtl/variant-2x2/run.sh [--check]" >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# ---- synthesis (rtl/regen-gl.sh's gate, on the 2 x 2 request)
klt synthesize "$V/synth-request.json" --format json > "$tmp/synth.json"
python3 -I - "$tmp/synth.json" "$tmp/efuse_otp_ctrl.gl.v" <<'PY'
import json, shutil, sys
d = json.load(open(sys.argv[1]))
assert d["status"] == "ok", d["status"]
s = d["structural"]
for k in ("latches", "unexpected_latches", "comb_loops", "multi_driven"):
    assert s[k] == 0, f"structural.{k} = {s[k]}"
shutil.copyfile(d["netlist_path"]["path"], sys.argv[2])
PY
if grep -qiE 'latch|dlat' "$tmp/efuse_otp_ctrl.gl.v"; then
  echo "latch cell in mapped netlist" >&2
  exit 1
fi
echo "Number of latches: 0 (mapped netlist)"
if [ "$mode" = check ]; then
  python3 -I rtl/cmp_netlist.py "$tmp/efuse_otp_ctrl.gl.v" "$V/efuse_otp_ctrl.gl.v" || exit 1
  echo "$V/efuse_otp_ctrl.gl.v is current"
else
  cp "$tmp/efuse_otp_ctrl.gl.v" "$V/efuse_otp_ctrl.gl.v"
fi

# ---- place and route (layout/pnr.sh's gate, on the 2 x 2 request)
gds=$L/efuse_otp_ctrl.gds
if [ "$mode" = check ]; then
  klt place-and-route --check "$L/pnr-report.json" "$L/pnr-request.json"
  (cd "$L" && sha256sum -c efuse_otp_ctrl.gds.sha256)
else
  out=$(mktemp -d "$L/.pnr.XXXXXXXX")
  trap 'rm -rf "$tmp" "$out"' EXIT
  klt place-and-route "$L/pnr-request.json" --format json > "$out/pnr-report.json" \
    || { cat "$out/pnr-report.json" >&2; exit 1; }
  python3 -I - "$out/pnr-report.json" "$out" <<'PY'
import json, shutil, sys
d = json.load(open(sys.argv[1]))
assert d["status"] == "ok", d["status"]
assert d["power"]["pdn"] is True, "power.pdn is not true"
assert d["stage_reached"] == "route", d["stage_reached"]
assert d["route_drc_violation_count"] == 0, d["route_drc_violation_count"]
assert d["antenna_violation_count"] == 0, d["antenna_violation_count"]
def src(v):
    return v["path"] if isinstance(v, dict) else v
shutil.copyfile(src(d["def_path"]), f"{sys.argv[2]}/efuse_otp_ctrl.def")
shutil.copyfile(src(d["gds_path"]), f"{sys.argv[2]}/intermediate.gds")
shutil.copyfile(src(d["verilog_path"]), f"{sys.argv[2]}/efuse_otp_ctrl.asbuilt.v")
PY
  # Checked final export at the foundry database unit and density fill, as
  # layout/pnr.sh does for the 32 x 8 stream (layout/README.md).
  klt_python -I layout/dbu_export.py --pin-markers "$out/intermediate.gds" "$out/routed.gds"
  klt_python -I layout/fill_partitions.py --input "$out/routed.gds" --output "$out/efuse_otp_ctrl.gds" \
    --report "$out/fill-ctrl.report.json" --top efuse_otp_ctrl
  (cd "$out" && sha256sum efuse_otp_ctrl.gds > efuse_otp_ctrl.gds.sha256)
  mv "$out/pnr-report.json" "$out/efuse_otp_ctrl.def" "$out/efuse_otp_ctrl.asbuilt.v" \
     "$out/efuse_otp_ctrl.gds" "$out/efuse_otp_ctrl.gds.sha256" "$out/fill-ctrl.report.json" "$L"/
fi
klt_python -I layout/dbu_export.py --assert-dbu "$gds"

# ---- STA (sta/run.sh's 100 ns gate, on the 2 x 2 request)
if [ "$mode" = check ]; then
  sta_report=$S/sta-100ns.report.json
else
  sta_report=$tmp/sta-100ns.report.json
  klt sta "$S/sta-100ns.json" --format json > "$sta_report"
fi
python3 -I - "$sta_report" "$S/sta-100ns.json" "$L/efuse_otp_ctrl.def" <<'PY'
import json
import math
import sys

report_path, request_path, def_path = sys.argv[1:]
with open(report_path) as stream:
    report = json.load(stream)
with open(request_path) as stream:
    request = json.load(stream)
expected = request["pdk"]["corners"]
corners = report["corners"]
ok = report["status"] == "ok" and report["geometry_source"] == "routed"
ok &= report["def_path"]["path"] == def_path
ok &= sorted(c["corner"] for c in corners) == sorted(expected)
for corner in corners:
    setup = corner["worst_slack_ns"]
    hold = corner["worst_hold_slack_ns"]
    print(f'sta-100ns {corner["corner"]} {corner["timing_status"]} setup={setup} hold={hold}')
    ok &= corner["timing_status"] == "constrained"
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (setup, hold)):
        ok = False
        continue
    ok &= setup >= 0 and hold >= 0
sys.exit(0 if ok else 1)
PY
[ "$mode" = check ] || mv "$tmp/sta-100ns.report.json" "$S/sta-100ns.report.json"

# ---- functional bench (the 2 x 2 rows of CONFIGS in verification/runner.py)
if [ "$mode" = check ]; then
  fvdir=$F
else
  fvdir=$tmp/fv
  verification/run.sh --only "$SETS" --reports "$fvdir"
fi
python3 -I - "$fvdir" "$SETS" <<'PY'
import json
import sys

fvdir, sets = sys.argv[1], sys.argv[2].split(",")
bad = 0
for name in sets:
    with open(f"{fvdir}/{name}.report.json") as stream:
        report = json.load(stream)
    tests = report["tests"]
    ok = report["status"] == "pass" and report["failed_count"] == 0
    ok &= len(tests) == report["test_count"] > 0
    ok &= all(t["status"] == "passed" for t in tests)
    print(f'{name}: {report["status"]} {report["passed_count"]}/{report["test_count"]}')
    bad += not ok
sys.exit(1 if bad else 0)
PY
if [ "$mode" = write ]; then
  mkdir -p "$F"
  mv "$tmp"/fv/2x2_*.report.json "$F"/
fi
echo "2 x 2 variant ($mode): synthesis, place and route, STA and bench all gated"
