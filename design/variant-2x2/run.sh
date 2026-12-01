#!/usr/bin/env bash
# 2 x 2 demo variant of the array flow (spec/demo-variant.md): the 2 x 2 netlist
# derived from the committed 32 x 8 one, the routed stream from the committed
# cells, array DRC (curated and native) and the fuse-aware LVS candidate with
# its boundary-swap and bridge controls, all at rows 2, cols 2, through the
# pinned klt (signoff/klt-pin.txt) and the 32 x 8 flow's own stage scripts.
# Decision 0009 is proposed, so nothing here is cited under signoff/ (#469).
#   design/variant-2x2/run.sh           run every stage and publish its outputs
#   design/variant-2x2/run.sh --check   the netlist regenerated and compared;
#                                       the stream, its report and the fill
#                                       report regenerated and compared (and the
#                                       GDS sha256); both DRC reports replayed
#                                       and compared; the three LVS reports
#                                       replayed against fresh compares and
#                                       the bridge fixture re-derived
# Each stage publishes into design/variant-2x2 and layout/variant-2x2 only,
# through the 32 x 8 flow's own stage scripts pointed at those directories
# (gen_netlist.py, layout/regen-gds.sh --dir, layout/drc.sh --dir,
# layout/check_fuse_lvs.py --dir), so every gate is the one the 32 x 8 flow
# asserts; the 32 x 8 flow's own files are never written. Needs the pinned
# PDK tree (sim/pdk.json; PDK_ROOT, default ~/.ciel) and, for the native DRC,
# KLayout. The LVS stage is candidate evidence: layout/check_fuse_lvs.py pins
# its own klayout-tools commit, not the signoff pin.
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
D=design/variant-2x2 L=layout/variant-2x2
ROWS=2 COLS=2
usage() {
  echo "usage: design/variant-2x2/run.sh [--check]" >&2
  exit 2
}
netlist_args=(-o "$D/efuse_otp_array.spice")
gds_args=(--dir "$L" --netlist "$D/efuse_otp_array.spice")
drc_args=(--dir "$L")
lvs_args=(--dir "$L" --netlist "$D/efuse_otp_array.spice")
case "${1:-}" in
  "") lvs_args+=(--write) ;;
  --check) netlist_args+=(--check); gds_args+=(--check); drc_args+=(--check --rerun) ;;
  *) usage ;;
esac

# ---- netlist: the committed 32 x 8 one re-sized (its 32 x 8 round trip is asserted)
python3 -I "$D/gen_netlist.py" --rows "$ROWS" --cols "$COLS" "${netlist_args[@]}"

# ---- layout: layout/regen-gds.sh's gates (fuse = PDK primitive, density fill, dbu)
layout/regen-gds.sh "${gds_args[@]}"

# ---- DRC: layout/drc.sh's array top, curated and native
layout/drc.sh "${drc_args[@]}"

# ---- LVS: layout/check_fuse_lvs.py's intact match and both controls
uv run --script layout/check_fuse_lvs.py "${lvs_args[@]}"

# every via2 landed (the gate layout/check_via2_landing.sh runs on the 32 x 8 streams)
layout/check_via2_landing.sh "$L/efuse_otp_array.gds" >/dev/null

echo "2 x 2 array variant (${1:-write}): netlist, layout, DRC and LVS all gated"
