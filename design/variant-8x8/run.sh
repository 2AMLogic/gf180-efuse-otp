#!/usr/bin/env bash
# 8 x 8 statistical variant of the array flow (rows 8, cols 8, 64 bits):
# the 8 x 8 netlist derived from the committed 32 x 8 schematic netlist, the
# routed array stream from the committed leaf cells, curated + native DRC,
# fuse-aware LVS with physical-short and boundary-swap negative controls, via2
# landing gate, and deterministic hard-macro view export (GDS/LEF/LIB/Verilog/SPICE).
# The first five are design/lib/array_stages.sh's sequence, shared with
# design/variant-2x2/run.sh; the export and its own via2 gate follow it.
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
# shellcheck source=../lib/array_stages.sh
. design/lib/array_stages.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
D=design/variant-8x8 L=layout/variant-8x8
usage() {
  echo "usage: design/variant-8x8/run.sh [--check]" >&2
  exit 2
}
macro_args=(--gds "$L/efuse_otp_array.gds" --spice "$D/efuse_otp_array.spice" --out-dir "$L/macro")
case "${1:-}" in
  "") mode="write"; macro_args+=(--verify) ;;
  --check) mode="check"; macro_args+=(--check) ;;
  *) usage ;;
esac

# ---- netlist, layout, DRC, LVS, via2: the sequence both array variants share
array_stages 8 8 "$mode"

# ---- origin-normalized hard-macro package (GDS/LEF/LIB/Verilog/SPICE)
klt_python -I layout/export_macro_views.py "${macro_args[@]}"
layout/check_via2_landing.sh "$L/macro/efuse_otp_array.gds" >/dev/null

echo "8 x 8 array variant (${1:-write}): netlist, layout, DRC, LVS and hard-macro package all gated"
