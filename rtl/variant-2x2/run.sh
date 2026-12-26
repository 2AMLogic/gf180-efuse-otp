#!/usr/bin/env bash
# 2 x 2 demo variant of the controller flow (spec/demo-variant.md): synthesis,
# place and route, STA at the 10 MHz of decision 0006 and the functional bench,
# all at ROWS 2, COLS 2, AW 2, through the pinned klt (signoff/klt-pin.txt).
# Decision 0009 records this as a variant, not a spec-row change, so nothing
# here is cited under signoff/ (#469).
#   rtl/variant-2x2/run.sh           run every stage and publish its outputs, the
#                                     as-built netlist with a .sha256 sidecar
#   rtl/variant-2x2/run.sh --check   the mapped netlist regenerated and compared
#                                     as rtl/regen-gl.sh --check does, klt --check
#                                     on the P&R report (input and deck hashes),
#                                     the GDS sha256 and declared dbu, the
#                                     published DEF, as-built netlist and GDS
#                                     hashed against their recorded digests
#                                     (scripts/ci/check_variant_outputs.py, the
#                                     check:ci term; nothing is rewritten), and
#                                     the committed STA and bench reports re-gated
#                                     from disk (neither is replayed: klt has no
#                                     --check for them)
# Each stage publishes into rtl/variant-2x2, layout/variant-2x2,
# sta/variant-2x2 and verification/variant-2x2 only, through the 32 x 8 flow's
# own stage scripts pointed at those directories (rtl/regen-gl.sh --dir,
# layout/pnr.sh --dir, sta/run.sh --request) and verification/run.sh --only,
# so every gate is the one the 32 x 8 flow asserts; the 32 x 8 flow's own files
# are never written. Synthesis, place and route and STA are
# rtl/lib/variant_stages.sh's sequence, shared with rtl/variant-8x8/run.sh.
# Needs yosys, openroad and Icarus 13.0 on PATH and the gf180mcuD PDK
# (PDK_ROOT, default ~/.ciel).
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
# shellcheck source=../lib/variant_stages.sh
. rtl/lib/variant_stages.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
F=verification/variant-2x2
SETS=2x2_min,2x2_nom,2x2_max
case "${1:-}" in
  "") mode="write" ;;
  --check) mode="check" ;;
  *) echo "usage: rtl/variant-2x2/run.sh [--check]" >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# ---- synthesis, place and route, STA: the sequence both variants share
variant_stages variant-2x2 "$mode" "$tmp"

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
