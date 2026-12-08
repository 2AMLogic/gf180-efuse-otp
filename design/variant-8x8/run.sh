#!/usr/bin/env bash
# 8 x 8 statistical variant of the array flow (rows 8, cols 8, 64 bits):
# the 8 x 8 netlist derived from the committed 32 x 8 schematic netlist, the
# routed array stream from the committed leaf cells, curated + native DRC,
# fuse-aware LVS with physical-short and boundary-swap negative controls, via2
# landing gate, and deterministic hard-macro view export (GDS/LEF/LIB/Verilog/SPICE).
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
D=design/variant-8x8 L=layout/variant-8x8
ROWS=8 COLS=8
usage() {
  echo "usage: design/variant-8x8/run.sh [--check]" >&2
  exit 2
}
netlist_args=(-o "$D/efuse_otp_array.spice")
gds_args=(--dir "$L" --netlist "$D/efuse_otp_array.spice")
drc_args=(--dir "$L")
lvs_args=(--dir "$L" --netlist "$D/efuse_otp_array.spice")
macro_args=(--gds "$L/efuse_otp_array.gds" --spice "$D/efuse_otp_array.spice" --out-dir "$L/macro")
case "${1:-}" in
  "") lvs_args+=(--write); macro_args+=(--verify) ;;
  --check) netlist_args+=(--check); gds_args+=(--check); drc_args+=(--check --rerun); macro_args+=(--check) ;;
  *) usage ;;
esac

# ---- netlist: derived from committed 32 x 8 schematic netlist (round trip asserted)
python3 -I design/variant-2x2/gen_netlist.py --rows "$ROWS" --cols "$COLS" "${netlist_args[@]}"

# ---- layout: layout/regen-gds.sh's gates (fuse = PDK primitive, density fill, dbu)
layout/regen-gds.sh "${gds_args[@]}"

# ---- DRC: layout/drc.sh's array top, curated and native
layout/drc.sh "${drc_args[@]}"

# ---- LVS: layout/check_fuse_lvs.py's intact match and both controls
uv run --script layout/check_fuse_lvs.py "${lvs_args[@]}"

# ---- via2 landing gate
layout/check_via2_landing.sh "$L/efuse_otp_array.gds" >/dev/null

# ---- origin-normalized hard-macro package (GDS/LEF/LIB/Verilog/SPICE)
klt_python -I layout/export_macro_views.py "${macro_args[@]}"
layout/check_via2_landing.sh "$L/macro/efuse_otp_array.gds" >/dev/null

echo "8 x 8 array variant (${1:-write}): netlist, layout, DRC, LVS and hard-macro package all gated"
