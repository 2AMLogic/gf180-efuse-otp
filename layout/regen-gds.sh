#!/usr/bin/env bash
# Regenerate layout/efuse_otp_array.gds (and .report.json, .sha256,
# fill-array.report.json) from design/efuse_otp_array.spice with the pinned
# klt (signoff/klt-pin.txt, reached through signoff/klt.sh; never a
# host-installed one) and the pinned PDK tree. The generator
# writes the placed/routed hierarchy; layout/fill_partitions.py then adds
# the density fill (#310) and refuses (exit 5) if any of the eight density
# rules would still fail.
#   layout/regen-gds.sh           rewrite the committed files
#   layout/regen-gds.sh --check   exit 0 if they match, 3 if they have drifted
#   Either mode takes --dir DIR (default layout) and --netlist PATH (default
#   design/efuse_otp_array.spice) to generate DIR/efuse_otp_array.gds,
#   DIR/efuse_otp_array.report.json, DIR/efuse_otp_array.gds.sha256 and
#   DIR/fill-array.report.json from PATH instead: design/variant-2x2/run.sh
#   runs the 2 x 2 netlist through it. The array's shape is the netlist's
#   (gen_efuse_otp.array_shape); the routers and the fill are the same.
# The routers fit the leaf devices as klt gen draws them from 0.10.x (#581):
# their floorplan anchors and cursors are taken on each cell's extent without
# the layers the generator sizes to the deck's enclosure rules (Builder.extent,
# layout/analog_core.py), so the wider Dualgate and the wider salicide block
# overhang the extent instead of moving it.
# The generator also checks the fuse cell against the PDK primitive (exit 4),
# reads the emitted stream back to re-run that comparison on what ships, and
# coarsens it to the foundry 0.001 um database unit (issue #311) at the final
# write -- fatal on any coordinate the 2:1 conversion cannot represent exactly.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
dir=layout netlist="$root/design/efuse_otp_array.spice"
usage() {
  echo "usage: layout/regen-gds.sh [--dir DIR] [--netlist PATH] [--check]" >&2
  exit 2
}
check=0
while [ $# -gt 0 ]; do
  case "$1" in
    --check) check=1; shift ;;
    --dir) [ -n "${2:-}" ] || usage; dir=$2; shift 2 ;;
    --netlist) [ -n "${2:-}" ] || usage; netlist=$2; shift 2 ;;
    *) usage ;;
  esac
done
# shellcheck source=../sim/lib/pdk_env.sh
. "$root/sim/lib/pdk_env.sh"
# shellcheck source=../signoff/klt.sh
. "$root/signoff/klt.sh"
fuse="$PDK_VARIANT_DIR/libs.ref/gf180mcu_fd_pr/gds/efuse.gds"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
out="$root/$dir"
gds="$out/efuse_otp_array.gds" report="$out/efuse_otp_array.report.json" fill="$out/fill-array.report.json"

klt_python -I "$root/layout/gen_efuse_otp.py" \
  --klt "$KLT_ARGV" --netlist "$netlist" \
  --pdk "$(jq -er .variant "$root/sim/pdk.json")" --pdk-root "$PDK_ROOT" \
  --fuse-gds "$fuse" -o "$tmp/efuse_otp_array.gds" --report "$tmp/report.json" >/dev/null
klt_python -I "$root/layout/fill_partitions.py" \
  --input "$tmp/efuse_otp_array.gds" --output "$tmp/filled.gds" \
  --report "$tmp/fill.json" --top efuse_otp_array >/dev/null
python3 -I "$root/layout/order_gds.py" "$tmp/filled.gds" "$tmp/efuse_otp_array.gds"
sha="$(sha256sum "$tmp/efuse_otp_array.gds" | cut -d' ' -f1)"

if [ "$check" = 1 ]; then
  cmp -s "$tmp/efuse_otp_array.gds" "$gds" || { echo "GDS drifted (now $sha)" >&2; exit 3; }
  cmp -s "$tmp/report.json" "$report" || { echo "report drifted" >&2; exit 3; }
  cmp -s "$tmp/fill.json" "$fill" || { echo "fill report drifted" >&2; exit 3; }
  (cd "$out" && sha256sum -c efuse_otp_array.gds.sha256)
  exit 0
fi
mkdir -p "$out"
cp "$tmp/efuse_otp_array.gds" "$gds"
cp "$tmp/report.json" "$report"
cp "$tmp/fill.json" "$fill"
echo "$sha  efuse_otp_array.gds" > "$gds.sha256"
echo "$sha"
