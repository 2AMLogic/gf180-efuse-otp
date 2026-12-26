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
# asserts; the 32 x 8 flow's own files are never written. The five stages are
# design/lib/array_stages.sh's sequence, shared with design/variant-8x8/run.sh.
# Needs the pinned PDK tree (sim/pdk.json; PDK_ROOT, default ~/.ciel) and, for
# the native DRC, KLayout. The LVS stage comes from layout/check_fuse_lvs.py's
# own released klayout-tools pin, not the signoff pin.
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
# shellcheck source=../lib/array_stages.sh
. design/lib/array_stages.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
usage() {
  echo "usage: design/variant-2x2/run.sh [--check]" >&2
  exit 2
}
case "${1:-}" in
  "") mode="write" ;;
  --check) mode="check" ;;
  *) usage ;;
esac

# ---- netlist, layout, DRC, LVS, via2: the sequence both array variants share
array_stages 2 2 "$mode"

echo "2 x 2 array variant (${1:-write}): netlist, layout, DRC and LVS all gated"
