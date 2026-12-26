#!/usr/bin/env bash
# Routed program-current replay (#407). The survey and PVT grids run only on
# the batch fleet. Standalone control probes are an explicit diagnostic mode.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
cd "$repo"
source "$here/../lib/pdk_env.sh"

dry=0
controls_only=0
probe=0
replace=0
for option in "$@"; do
  case "$option" in
    --dry-run) dry=1 ;;
    --controls-only) controls_only=1 ;;
    --probe-controls) probe=1 ;;
    --replace-diagnostic) replace=1 ;;
    *) echo "usage: run.sh [--dry-run] [--controls-only] [--probe-controls] [--replace-diagnostic]" >&2; exit 2 ;;
  esac
done
pdk_fleet_check
GDS=layout/efuse_otp_array.gds
GDS_SHA="$(sha256sum "$GDS" | cut -d' ' -f1)"
[[ "$GDS_SHA" = "$(cut -d' ' -f1 "$GDS.sha256")" ]] || { echo "run.sh: GDS hash mismatch" >&2; exit 1; }

bench_new_record_dir "$here/records" "$dry"
echo "record: $rec (GDS $GDS_SHA)"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
extract=(uv run --script "$here/extract.py" --gds "$GDS")
bench=(python3 -I "$here/bench.py" --out "$rec")
summary=(python3 -I "$here/summarize.py" "$rec" --root "$repo" --pdk-rev "$PDK_REVISION" --stamp "$stamp")

if (( controls_only )); then summary+=(--controls-only); fi
if (( replace )); then summary+=(--replace-diagnostic); fi

# The reference address is the fixed comparison point for the controls only.
reference="$(python3 -I "$here/current_spec.py")"
read -r ref_row ref_col <<< "$reference"
"${extract[@]}" --mode address --row "$ref_row" --col "$ref_col" --cell 0.5 --out "$rec/networks/worst"
"${bench[@]}" --only controls --worst "$rec/networks/worst.json"
if (( ! controls_only )); then
  "${extract[@]}" --mode all --cell 1.0 --out "$rec/networks/all"
  "${bench[@]}" --only all --networks "$rec/networks/all.json"
fi
if (( dry )); then
  bench_dry_run_exit "$rec"/*/*.request.json
fi

if (( probe )); then
  # Explicit single-stimulus controls, never a retry of a failed submission.
  python3 -I "$here/probe.py" "$rec" --gds "$GDS" --pdk-root "$PDK_ROOT" --pdk-rev "$PDK_REVISION"
  exec "${summary[@]}" --probe --write "$repo/layout/program-current.json"
fi

submit() {
  local stage="$1"
  shift
  rc=0
  klt sim --batch-set "$@" --max-in-flight 4 --capacity-retries 3 --wait-for-capacity 600 \
    -o "$rec/sets/$stage" --format json > "$rec/set-report-$stage.json" 2> "$rec/klt-$stage.err" || rc=$?
  # Preflight or transport failure can leave empty/non-JSON stdout. Keep it as
  # a raw log. The reader recovers collected reports from the stage manifest.
  if ! jq -e -s 'length == 1 and (.[0] | type == "object" and (.requests | type == "array")
      and all(.requests[]; type == "object" and (.request | type == "string")
          and (.status | type == "string") and (.report | type == "null" or type == "string")))' \
      "$rec/set-report-$stage.json" >/dev/null 2>&1; then
    mv "$rec/set-report-$stage.json" "$rec/klt-$stage.stdout"
    if (( rc == 0 )); then rc=4; fi
  fi
  printf '%s\n' "$rc" > "$rec/klt-$stage.exit-code"
  if [[ $rc != 0 && $rc != 3 && $rc != 4 ]]; then
    echo "klt sim --batch-set failed (rc=$rc), see $rec/klt-$stage.err" >&2
  fi
}

prepare_pvt() {
  local selection="$1" addresses row col
  # Capture jq's status as well as the extractor's. A failed process
  # substitution could otherwise look like an empty list of winners.
  addresses=$(jq -er '[.[]] | unique[]' "$selection") || return $?
  while IFS=, read -r row col; do
    "${extract[@]}" --mode address --row "$row" --col "$col" --cell 0.5 \
      --out "$rec/networks/refined-$row,$col" || return $?
  done <<< "$addresses"
  "${bench[@]}" --only pvt --selection "$selection" --networks "$rec/networks/all.json"
}

summary+=(--klt "$(klt --version)")
submit survey "$rec"/*/*.request.json
if (( ! controls_only && rc == 0 )); then
  selection="$rec/networks/selection.json"
  if "${summary[@]}" --select "$selection"; then
    if prepare_pvt "$selection" > "$rec/prepare-pvt.stdout" 2> "$rec/prepare-pvt.stderr"; then
      submit pvt "$rec"/pvt/*.request.json
    else
      rc=$?
      printf '%s\n' "$rc" > "$rec/prepare-pvt.exit-code"
      echo "PVT preparation failed (rc=$rc), see $rec/prepare-pvt.stderr" >&2
    fi
  else
    rc=4
  fi
fi
# Preserve successful groups even if the fleet refused some members.
summary_rc=0
"${summary[@]}" --write "$repo/layout/program-current.json" || summary_rc=$?
if (( rc )); then exit "$rc"; fi
exit "$summary_rc"
