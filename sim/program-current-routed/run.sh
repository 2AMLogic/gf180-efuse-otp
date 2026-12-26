#!/usr/bin/env bash
# Routed program-current replay (#407): the selected program path of the
# committed layout/efuse_otp_array.gds with the gate drivers fed from their
# routed local supply taps, from extraction to layout/program-current.json.
#
#   run.sh [--dry-run]
#
# 1. extract.py: reduced multiport resistance networks from the GDS -- the
#    refined worst address (networks/worst.json) and every address
#    (networks/all.json); deterministic, local, no SPICE.
# 2. bench.py: the archived selected-state bench (sim/corner-verification
#    record 20261123T205019Z-f6eeac7) with those networks, rendered as deck
#    lists: all 256 addresses at both interconnect corners and both body
#    connections, the worst address over the 135-point PVT/fuse grid, the
#    driver-supply and 4 um select controls, and the 20 ohm schematic control.
# 3. klt sim --batch-set: the decks run on the batch fleet only (never a local
#    grid); one envelope per group goes to <record>/set-report*.json.
# 4. summarize.py: every current read from the fleet's deck logs into
#    <record>/record.json and layout/program-current.json.
#
# Writes a new append-only record under sim/program-current-routed/records/.
# Pass/fail against 10 mA is data in the record, not a script error. A failed
# batch submit exits non-zero and does not fall back to local ngspice.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
cd "$repo"
source "$here/../lib/pdk_env.sh"        # refuses a tree that is not the pin

dry=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) dry=1; shift ;;
    *) echo "usage: run.sh [--dry-run]" >&2; exit 2 ;;
  esac
done
pdk_fleet_check || exit 1

WORST_ROW=31 WORST_COL=7                # physical column, west 0 (issue #407)
REFINED_CELL_UM=0.5                     # <= 0.25 um^2 triangles at the worst address
SWEEP_CELL_UM=1.0                       # <= 1 um^2 triangles for all 256 addresses
GDS=layout/efuse_otp_array.gds
GDS_SHA="$(sha256sum "$GDS" | cut -d' ' -f1)"
[[ "$GDS_SHA" = "$(cut -d' ' -f1 "$GDS.sha256")" ]] || { echo "run.sh: $GDS does not match its .sha256" >&2; exit 1; }

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
if [[ $dry -eq 1 ]]; then rec="$(mktemp -d)"; else
  mkdir -p "$here/records"
  rec="$here/records/$stamp-${PDK_REVISION:0:7}"
  mkdir "$rec"                         # fails if it exists: no overwrite
fi
echo "record: $rec (GDS $GDS_SHA)"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
uv run --script "$here/extract.py" --gds "$GDS" --mode address --row $WORST_ROW --col $WORST_COL \
    --cell $REFINED_CELL_UM --out "$rec/networks/worst" >/dev/null
uv run --script "$here/extract.py" --gds "$GDS" --mode all --cell $SWEEP_CELL_UM \
    --out "$rec/networks/all" >/dev/null
python3 -I "$here/bench.py" --networks "$rec/networks/all.json" --worst "$rec/networks/worst.json" \
    --worst-address "$WORST_ROW,$WORST_COL" --out "$rec"

if [[ $dry -eq 1 ]]; then
  bench_dry_run_exit "$rec"/*/*.request.json
fi

# rc: 0 = all pass, 3 = a measurement failed, 4 = a request errored or was
# refused (partial set); summarize.py refuses a partial set.
set +e
klt sim --batch-set "$rec"/*/*.request.json --max-in-flight 4 --capacity-retries 3 \
    --wait-for-capacity 600 -o "$rec/sets" --format json > "$rec/set-report.json" 2> "$rec/klt.err"
rc=$?
set -e
if [[ $rc -ne 0 && $rc -ne 3 ]]; then
  echo "klt sim --batch-set failed (rc=$rc); see $rec/klt.err" >&2
  exit "$rc"
fi

python3 -I "$here/summarize.py" "$rec" --root "$repo" --write "$repo/layout/program-current.json" \
    --pdk-rev "$PDK_REVISION" --stamp "$stamp" --klt "$(klt --version)"
echo "record: $rec"
