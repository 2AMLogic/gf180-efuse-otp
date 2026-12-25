#!/usr/bin/env bash
# 8 x 8 statistical variant of the controller flow (ROWS 8, COLS 8, AW 6):
# synthesis, place and route, 5-corner STA at 10 MHz, and 13-test cocotb functional
# + 5-mutant RTL mutation verification.
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
V=rtl/variant-8x8 L=layout/variant-8x8 S=sta/variant-8x8 F=verification/variant-8x8
case "${1:-}" in
  "") mode="write" ;;
  --check) mode="check" ;;
  *) echo "usage: rtl/variant-8x8/run.sh [--check]" >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# ---- synthesis
if [ "$mode" = check ]; then
  rtl/regen-gl.sh --dir "$V" --check
else
  rtl/regen-gl.sh --dir "$V"
fi

# ---- place and route
if [ "$mode" = check ]; then
  layout/pnr.sh --dir "$L" --check
  python3 -I scripts/ci/check_variant_outputs.py --variant variant-8x8
else
  layout/pnr.sh --dir "$L"
  klt_python -I layout/dbu_export.py --assert-dbu "$L/efuse_otp_ctrl.gds"
  (cd "$L" && sha256sum efuse_otp_ctrl.asbuilt.v > efuse_otp_ctrl.asbuilt.v.sha256)
fi

# ---- STA (100 ns across 5 GF180D corners)
if [ "$mode" = check ]; then
  sta/run.sh --request "$S/sta-100ns.json" --report "$S/sta-100ns.report.json" --check \
    --expect-def "$L/efuse_otp_ctrl.def"
else
  sta_report=$tmp/sta-100ns.report.json
  sta/run.sh --request "$S/sta-100ns.json" --report "$sta_report" --expect-def "$L/efuse_otp_ctrl.def"
  mv "$sta_report" "$S/sta-100ns.report.json"
fi

# ---- functional & mutation bench
if [ "$mode" = check ]; then
  python3 -I "$F/verify_8x8.py" --check
else
  python3 -I "$F/verify_8x8.py"
fi

echo "8 x 8 controller variant ($mode): synthesis, place and route, STA, functional and mutation all gated"
