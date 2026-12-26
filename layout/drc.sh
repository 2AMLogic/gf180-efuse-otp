#!/usr/bin/env bash
# layout/drc.sh                  regenerate the curated and native DRC reports
# layout/drc.sh --check          verify their input and deck hashes
# layout/drc.sh --check --rerun  also reproduce their verdicts
# Every mode takes --dir DIR first (default layout): the array top of
# DIR/efuse_otp_array.gds only, curated and native, published as
# DIR/drc-array{,.native}.report.json. design/variant-2x2/run.sh runs the
# 2 x 2 stream through it this way; the per-cell reports and the controller
# stay with the committed 32 x 8 stream.
# Native runs need the pinned Ciel tree (CIEL_ROOT, default ~/.ciel) and KLayout.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
dir=layout
if [[ ${1:-} == --dir ]]; then
  [[ -n ${2:-} ]] || { echo "usage: layout/drc.sh [--dir DIR] [--check [--rerun]]" >&2; exit 2; }
  dir=$2; shift 2
fi
# shellcheck source=../signoff/klt.sh
. signoff/klt.sh
# shellcheck source=lib/drc_categories.sh
. layout/lib/drc_categories.sh
check=false
rerun=false
native_check_args=()
if [[ ${1:-} == --check ]]; then
  check=true
  shift
  for arg in "$@"; do
    if [[ $arg == --rerun ]]; then rerun=true; else native_check_args+=("$arg"); fi
  done
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Exit 3 from a fresh run means violations. Preserve them in the report.
run_drc() {
  local rc=0
  klt drc "$@" --format json > "$tmp/report.json" || rc=$?
  case "$rc" in
    0|3) ;;
    *) cat "$tmp/report.json" >&2; return "$rc" ;;
  esac
}

parts=(array:efuse_otp_array ctrl:efuse_otp_ctrl ls:efuse_ls:efuse_otp_array
       rowdrv:efuse_rowdrv:efuse_otp_array coldrv:efuse_coldrv:efuse_otp_array
       comp:efuse_comp:efuse_otp_array sense:efuse_sense:efuse_otp_array
       bitcell:efuse_bitcell:efuse_otp_array row:efuse_row:efuse_otp_array)
[[ $dir == layout ]] || parts=(array:efuse_otp_array)
for p in "${parts[@]}"; do
  IFS=: read -r part top file <<< "$p"
  report="$dir/drc-$part.report.json"
  if "$check"; then
    if [ -n "${file:-}" ]; then
      # Per-cell report. klt's own --rerun is top-less (klayout-tools#7000:
      # the report records no --top, so the replay checks every top cell, and
      # a cell-scoped coverage set drifts when the stream's other tops change
      # the deck's applicable rules -- e.g. a voltage-domain marker under one
      # cell beside a cell without one). The hash gate stays klt's; the full
      # replay re-runs the recorded scoped invocation and byte-compares, the
      # same contract the native loop below already uses.
      klt drc --check "$report"
      "$rerun" || continue
      run_drc --deck gf180mcu --top "$top" "$dir/$file.gds"
      cmp "$tmp/report.json" "$report" || exit 3
    else
      klt drc --check "$report" "$@"
    fi
  else
    run_drc --deck gf180mcu --top "$top" "$dir/${file:-$top}.gds"
    cp "$tmp/report.json" "$report"
    jq -r --arg file "$report" '"\($file): status=\(.status) violations=\(.violation_count) deck=\(.provenance.deck.content_hash)"' "$report"
  fi
done

# Keep a relative deck path in klt's JSON so --check works on another host.
# shellcheck source=../sim/lib/pdk_env.sh
. sim/lib/pdk_env.sh
array_variant=$(jq -er .variant sim/pdk.json)
ctrl_variant=$(jq -er .provenance.pdk.name layout/pnr-report.json)
cd "$tmp"
ln -s "$PDK_ROOT" pdk
for part in array ctrl; do
  [[ $dir == layout || $part == array ]] || continue
  variant=$array_variant
  if [[ $part == ctrl ]]; then variant=$ctrl_variant; fi
  top=efuse_otp_$part
  gds="$root/$dir/$top.gds"
  report="$root/$dir/drc-$part.native.report.json"
  if "$check"; then
    klt drc --check "$report" "${native_check_args[@]}"
    "$rerun" || continue
  fi

  native=(--engine klayout --deck gf180mcu --pdk "$variant" --pdk-root "$PDK_ROOT"
          --deck-file "pdk/$variant/libs.tech/klayout/tech/drc/gf180mcu.drc"
          --deck-var "variant=$variant" --deck-var decks=all --deck-var threads=1
          --min-klayout-version 0.30.9)
  # The exact rule set klt needs to count zero-marker rules as checked, from
  # the discovery the placed-array check shares (layout/lib/drc_categories.sh).
  discover_rule_categories expected "$top" "$gds" klt drc "${native[@]}"
  run_drc "${native[@]}" --top "$top" "$gds" --expect-rule-categories-file expected
  if "$check"; then
    # klt 0.9.2's native --rerun omits the original deck variables.
    # The deck log carries wall-clock times and memory use (klayout-tools#11117).
    # The PDK install's sync timestamp depends on the host (klayout-tools#11286).
    # Exclude those two fields from replay equality; retain them in the written
    # reports and require all other JSON values to match. Use files so a jq
    # failure (or an empty report, -e) fails the check.
    jq -e -S -f "$root/layout/lib/native_drc_replay.jq" "$report" > "$tmp/committed.json" || exit 3
    jq -e -S -f "$root/layout/lib/native_drc_replay.jq" "$tmp/report.json" > "$tmp/fresh.json" || exit 3
    cmp "$tmp/committed.json" "$tmp/fresh.json" || exit 3
  else
    cp "$tmp/report.json" "$report"
  fi
  jq -r --arg file "$dir/drc-$part.native.report.json" \
    '"\($file): status=\(.status) violations=\(.violation_count) EF rules checked=\([.coverage.rules_checked[] | select(startswith("EF."))] | length)"' "$report"
done
