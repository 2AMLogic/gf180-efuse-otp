#!/usr/bin/env bash
# Place and route the mapped controller netlist rtl/efuse_otp_ctrl.gl.v with the
# pinned klt (never a host-installed one) from layout/pnr-request.json.
#   layout/pnr.sh           publish the P&R report, routed DEF, as-built netlist, filled
#                           controller GDS, GDS checksum and fill-ctrl.report.json.
#                           Requires status ok, route reached, PDN present,
#                           and zero route DRC and antenna violations. Keep
#                           the verbatim response for the 0.0005 um P&R stream.
#                           Export at 0.001 um (#311) and check density (#310)
#                           before replacing the published files. With
#                           post_route_spef / post_route_sdf requested, also
#                           publish the extracted SPEF and the SDF written in
#                           the same post-route STA session, each with a
#                           sha256 sidecar, and require the design-side SPEF
#                           annotation to be complete and constrained.
#   layout/pnr.sh --check   cheap klt --check (input/deck hashes), the
#                           committed GDS sha256, its declared dbu, and the
#                           committed SDF/SPEF sidecars when the request asks
#                           for them
#   layout/pnr.sh --check --rerun   full klt --check (re-runs the flow)
#   Every mode takes --dir DIR (default layout) to run on DIR/pnr-request.json
#                           and publish into DIR instead: rtl/variant-2x2/run.sh
#                           runs the 2 x 2 request through it.
# Needs openroad on PATH and the gf180mcuD PDK (PDK_ROOT, default ~/.ciel).
set -euo pipefail
cd "$(dirname "$0")/.."
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
# shellcheck source=../signoff/klt.sh
. signoff/klt.sh
usage() {
  echo "usage: layout/pnr.sh [--dir DIR] [--check [--rerun]]" >&2
  exit 2
}
dir=layout mode="write" rerun=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) [ -n "${2:-}" ] || usage; dir=$2; shift 2 ;;
    --check) mode=check; shift ;;
    --rerun) rerun=1; shift ;;
    *) usage ;;
  esac
done
[ "$mode" = check ] || [ "$rerun" = 0 ] || usage
req="$dir/pnr-request.json" report="$dir/pnr-report.json"
gds="$dir/efuse_otp_ctrl.gds"
# Read the timing-output flags as JSON, so the request's formatting cannot
# switch their checks off.
flags=$(python3 -I - "$req" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
flags = [d.get(k, False) for k in ("post_route_spef", "post_route_sdf")]
if not all(isinstance(f, bool) for f in flags):
    sys.exit("post_route_spef / post_route_sdf must be JSON booleans")
print(*map(int, flags))
PY
)
read -r spef sdf <<<"$flags"
timing=()
[ "$spef" = 0 ] || timing+=(efuse_otp_ctrl.spef)
[ "$sdf" = 0 ] || timing+=(efuse_otp_ctrl.sdf)
if [ "$mode" = check ]; then
  check_args=("$report")
  [ "$rerun" = 0 ] || check_args+=(--rerun)
  klt place-and-route --check "${check_args[@]}" "$req"
  (cd "$dir" && sha256sum -c efuse_otp_ctrl.gds.sha256)
  klt_python -I layout/dbu_export.py --assert-dbu "$gds"
  # Require the exact filename after the 64-character digest and check
  # the sidecar syntax and contents with sha256sum.
  for f in "${timing[@]}"; do
    (
      cd "$dir"
      cut -c 65- "$f.sha256" | grep -Fx -e "  $f" -e " *$f" >/dev/null || {
        echo "$f.sha256: no checksum entry for $f" >&2
        exit 1
      }
      sha256sum --strict -c "$f.sha256"
    )
  done
  exit 0
fi
out=$(mktemp -d "$dir/.pnr.XXXXXXXX")
trap 'rm -rf "$out"' EXIT
klt place-and-route "$req" --format json > "$out/pnr-report.json" || { cat "$out/pnr-report.json" >&2; exit 1; }
python3 -I - "$out/pnr-report.json" "$out" "$spef" "$sdf" <<'PY'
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
spef, sdf = (a == "1" for a in sys.argv[3:5])
if spef or sdf:
    sta = d["spef_sta"]
    assert isinstance(sta, dict), "spef_sta is null: the post-route SPEF pass did not run"
    assert sta["annotation_complete"] is True, (
        sta.get("annotation_warning") or "post-route SPEF annotation is incomplete"
    )
    assert sta["design_nets_annotated"] == sta["design_nets_total"] != 0, sta
    assert sta["timing_status"] == "constrained", sta["timing_status"]
if spef:
    shutil.copyfile(src(sta["spef_path"]), f"{sys.argv[2]}/efuse_otp_ctrl.spef")
if sdf:
    assert sta["sdf_path"] is not None, "spef_sta.sdf_path is null: the SDF was not written"
    shutil.copyfile(src(sta["sdf_path"]), f"{sys.argv[2]}/efuse_otp_ctrl.sdf")
PY
# Checked final export at the foundry database unit: klt 0.9.2 emits 0.0005 um
# and its output_dbu_um refines only (2AMLogic/klayout-tools#4482), so the 2:1
# coarsening runs here -- exact for every even coordinate, with the property-1
# single-pin net markers re-drawn on the 0.001 um grid inside their pin metal.
# Any other odd coordinate fails with its cell and layer and nothing below is
# written: no report, no stream, no sidecar.
klt_python -I layout/dbu_export.py --pin-markers "$out/intermediate.gds" "$out/routed.gds"
klt_python -I layout/fill_partitions.py --input "$out/routed.gds" --output "$out/efuse_otp_ctrl.gds" \
  --report "$out/fill-ctrl.report.json" --top efuse_otp_ctrl >/dev/null
(cd "$out" && sha256sum efuse_otp_ctrl.gds > efuse_otp_ctrl.gds.sha256)
published=("$out/pnr-report.json" "$out/efuse_otp_ctrl.def" "$out/efuse_otp_ctrl.asbuilt.v" "$out/efuse_otp_ctrl.gds" \
  "$out/efuse_otp_ctrl.gds.sha256" "$out/fill-ctrl.report.json")
for f in "${timing[@]}"; do
  (cd "$out" && sha256sum "$f" > "$f.sha256")
  published+=("$out/$f" "$out/$f.sha256")
done

# All producer checks passed. Each staged file is on the destination filesystem.
mv "${published[@]}" "$dir"/
