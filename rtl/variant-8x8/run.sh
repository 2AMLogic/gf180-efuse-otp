#!/usr/bin/env bash
# 8 x 8 statistical variant of the controller flow (ROWS 8, COLS 8, AW 6):
# synthesis, place and route, 5-corner STA at 10 MHz, and 13-test cocotb functional
# + 5-mutant RTL mutation verification. The first three are
# rtl/lib/variant_stages.sh's sequence, shared with rtl/variant-2x2/run.sh.
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
# shellcheck source=../lib/variant_stages.sh
. rtl/lib/variant_stages.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
F=verification/variant-8x8
case "${1:-}" in
  "") mode="write" ;;
  --check) mode="check" ;;
  *) echo "usage: rtl/variant-8x8/run.sh [--check]" >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# ---- synthesis, place and route, STA: the sequence both variants share
variant_stages variant-8x8 "$mode" "$tmp"

# ---- functional & mutation bench
if [ "$mode" = check ]; then
  python3 -I "$F/verify_8x8.py" --check
else
  python3 -I "$F/verify_8x8.py"
fi

echo "8 x 8 controller variant ($mode): synthesis, place and route, STA, functional and mutation all gated"
