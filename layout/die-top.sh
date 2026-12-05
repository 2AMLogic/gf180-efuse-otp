#!/usr/bin/env bash
# Assemble the 2 x 2 demo-variant die top (layout/die_top.gds, .sha256,
# .report.json, .spice) and run its top-level DRC/LVS verification through the
# pinned klt (signoff/klt-pin.txt) and pinned PDK tree (sim/pdk.json). The seal
# ring is the PDK generator's own; the CoB ID cells come from the vendored
# wafer.space assets in layout/wafer-space.
#
#   layout/die-top.sh            regenerate die_top.gds, .sha256, .report.json, .spice
#   layout/die-top.sh --verify   also regenerate the top-level DRC and LVS reports
#   layout/die-top.sh --check    verify byte-identical GDS/report/spice + report hashes
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

mode=build
case "${1:-}" in
  "") mode=build ;;
  --verify) mode=verify ;;
  --check) mode=check ;;
  *) echo "usage: layout/die-top.sh [--verify|--check]" >&2; exit 2 ;;
esac

# shellcheck source=../sim/lib/pdk_env.sh
. "$root/sim/lib/pdk_env.sh"
# shellcheck source=../signoff/klt.sh
. "$root/signoff/klt.sh"

io_gds="$PDK_VARIANT_DIR/libs.ref/gf180mcu_fd_io/gds/gf180mcu_fd_io.gds"
pdk_pymacros="$PDK_VARIANT_DIR/libs.tech/klayout/tech/pymacros"
pinmap="$root/layout/die_top_pinmap.json"
ws_dir="$root/layout/wafer-space"
arr_gds="$root/layout/variant-2x2/efuse_otp_array.gds"
ctrl_gds="$root/layout/variant-2x2/efuse_otp_ctrl.gds"
gds="$root/layout/die_top.gds"
report="$root/layout/die_top.report.json"
spice="$root/layout/die_top.spice"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# The seal ring LibreLane's KLayout.SealRing step inserts: the pinned PDK's
# own generator, drawn for this slot.
klt_python -I "$root/layout/gen_die_top.py" --write-sealring \
  --pinmap "$pinmap" \
  --pdk-pymacros "$pdk_pymacros" \
  -o "$tmp/sealring.gds"

klt_python -I "$root/layout/gen_die_top.py" \
  --pinmap "$pinmap" \
  --io-spice "$PDK_VARIANT_DIR/libs.ref/gf180mcu_fd_io/spice/gf180mcu_fd_io.spice" \
  --io-gds "$io_gds" \
  --sealring-gds "$tmp/sealring.gds" \
  --ws-dir "$ws_dir" \
  --array-gds "$arr_gds" \
  --ctrl-gds "$ctrl_gds" \
  -o "$tmp/raw.gds" \
  --report "$tmp/die_top.report.json" \
  --spice "$tmp/die_top.spice" >/dev/null
python3 -I "$root/layout/order_gds.py" "$tmp/raw.gds" "$tmp/die_top.gds"
sha="$(sha256sum "$tmp/die_top.gds" | cut -d' ' -f1)"

if [ "$mode" = check ]; then
  cmp -s "$tmp/die_top.gds" "$gds" || { echo "die_top.gds drifted (now $sha)" >&2; exit 3; }
  cmp -s "$tmp/die_top.report.json" "$report" || { echo "die_top.report.json drifted" >&2; exit 3; }
  cmp -s "$tmp/die_top.spice" "$spice" || { echo "die_top.spice drifted" >&2; exit 3; }
  (cd "$root/layout" && sha256sum -c die_top.gds.sha256)
  ln -s "$PDK_ROOT" "$tmp/pdk"
  (
    cd "$tmp"
    for r in "$root/layout/drc-die-top.native.report.json" \
             "$root/layout/drc-die-top.antenna.report.json" \
             "$root/layout/drc-die-top.density.report.json"; do
      [ -f "$r" ] && klt drc --check "$r"
    done
    [ -f "$root/layout/lvs-die-top.report.json" ] && klt lvs --check "$root/layout/lvs-die-top.report.json"
  )
  [ -f "$root/layout/lvs-die-top-ctrl.report.json" ] && klt lvs --check "$root/layout/lvs-die-top-ctrl.report.json"
  exit 0
fi

cp "$tmp/die_top.gds" "$gds"
cp "$tmp/die_top.report.json" "$report"
cp "$tmp/die_top.spice" "$spice"
echo "$sha  die_top.gds" > "$gds.sha256"
echo "$sha"

[ "$mode" = verify ] || exit 0

variant="$(jq -er .variant "$root/sim/pdk.json")"
ctrl_pdk="$(jq -er .provenance.pdk.name "$root/layout/variant-2x2/pnr-report.json")"

run_drc() {
  local out_file="$1"; shift
  local rc=0
  klt drc "$@" --format json > "$out_file" || rc=$?
  case "$rc" in
    0|3) ;;
    *) cat "$out_file" >&2; return "$rc" ;;
  esac
}

ln -s "$PDK_ROOT" "$tmp/pdk"

# 1. Native KLayout DRC (all geometry + EF.* rules; density/antenna run separately)
(
  cd "$tmp"
  native=(--engine klayout --deck gf180mcu --pdk "$variant" --pdk-root "$PDK_ROOT"
          --deck-file "pdk/$variant/libs.tech/klayout/tech/drc/gf180mcu.drc"
          --deck-var "variant=$variant"
          --deck-var "decks=all,-density,-antenna,-cup"
          --deck-var run_mode=deep --deck-var workers=2 --deck-var threads=1
          --timeout-s 600 --min-klayout-version 0.30.9)
  klt drc "${native[@]}" --list-rule-categories > categories
  printf '%s\n' EF.{01..03} EF.04{a..d} EF.{05..15} EF.16{a,b} EF.{17..21} EF.22{a,b} >> categories
  LC_ALL=C sort -u categories > expected
  rc=0
  klt drc "${native[@]}" --top die_top "$gds" --expect-rule-categories-file expected --format json > "$root/layout/drc-die-top.native.report.json" || rc=$?
  if [ "$rc" = 4 ]; then
    # Extra rule category emitted only on a finding: merge observed rule_counts and re-run once.
    jq -r '.rule_counts | to_entries[] | select(.value > 0) | .key' "$root/layout/drc-die-top.native.report.json" >> categories
    LC_ALL=C sort -u categories > expected
    run_drc "$root/layout/drc-die-top.native.report.json" \
      "${native[@]}" --top die_top "$gds" --expect-rule-categories-file expected
  elif [ "$rc" != 0 ] && [ "$rc" != 3 ]; then
    cat "$root/layout/drc-die-top.native.report.json" >&2
    exit "$rc"
  fi
)
jq -r '"layout/drc-die-top.native.report.json: status=\(.status) violations=\(.violation_count) EF_checked=\([.coverage.rules_checked[] | select(startswith("EF."))] | length)"' \
  "$root/layout/drc-die-top.native.report.json"

# 2. Native KLayout Antenna check
(
  cd "$tmp"
  ant=(--engine klayout --deck gf180mcu --pdk "$variant" --pdk-root "$PDK_ROOT"
       --deck-file "pdk/$variant/libs.tech/klayout/tech/drc/gf180mcu.drc"
       --deck-var "variant=$variant" --deck-var decks=antenna
       --deck-var run_mode=deep --deck-var workers=2 --deck-var threads=1
       --timeout-s 300 --min-klayout-version 0.30.9)
  klt drc "${ant[@]}" --list-rule-categories > ant_cat
  LC_ALL=C sort -u ant_cat > ant_exp
  run_drc "$root/layout/drc-die-top.antenna.report.json" \
    "${ant[@]}" --top die_top "$gds" --expect-rule-categories-file ant_exp
)
jq -r '"layout/drc-die-top.antenna.report.json: status=\(.status) violations=\(.violation_count)"' \
  "$root/layout/drc-die-top.antenna.report.json"

# 3. Native KLayout Density check. klt cannot call this deck clean (tracked as
# 2AMLogic/klayout-tools#8979): density.rb declares a rule category only when
# it fires, so a finding-free run is coverage_unknown (exit 4), not clean. A
# negative control proves the rules executed -- the stream without its seal
# ring and die fill is the #523 baseline and must draw M1.4, M2.4 and PL.8 --
# and the real run is gated on zero findings.
(
  cd "$tmp"
  dens=(--engine klayout --deck gf180mcu --pdk "$variant" --pdk-root "$PDK_ROOT"
        --deck-file "pdk/$variant/libs.tech/klayout/tech/drc/gf180mcu.drc"
        --deck-var "variant=$variant" --deck-var decks=density
        --deck-var run_mode=deep --deck-var workers=2 --deck-var threads=1
        --timeout-s 300 --min-klayout-version 0.30.9)
  klt_python -I - "$gds" "$tmp/baseline.gds" \
    "$(jq -r '.seal_ring.cell' "$pinmap")" "$(jq -r '.die_fill.cell' "$pinmap")" <<'PYTHON'
import sys

import klayout.db as kdb

source, target, *removed = sys.argv[1:]
ly = kdb.Layout()
ly.read(source)
top = ly.top_cell()
for name in removed:
    (inst,) = [i for i in top.each_inst() if i.cell.name == name]
    cell = inst.cell_index
    top.erase(inst)
    ly.prune_cell(cell, -1)
opts = kdb.SaveLayoutOptions()
opts.gds2_write_timestamps = False
ly.write(target, opts)
PYTHON
  rc=0
  klt drc "${dens[@]}" --top die_top "$tmp/baseline.gds" --format json > baseline.json || rc=$?
  if [ "$rc" != 3 ] || ! jq -e '.rule_counts == {"M1.4": 1, "M2.4": 1, "PL.8": 1}' baseline.json > /dev/null; then
    echo "density negative control: without the seal ring and die fill the deck must draw M1.4, M2.4 and PL.8" >&2
    jq -c '{status, violation_count, rule_counts}' baseline.json >&2
    exit 1
  fi
  echo "density negative control: without the seal ring and die fill the deck draws $(jq -c '.rule_counts' baseline.json)"
  rc=0
  klt drc "${dens[@]}" --top die_top "$gds" --format json \
    > "$root/layout/drc-die-top.density.report.json" || rc=$?
  case "$rc" in
    0|3|4) ;;
    *) cat "$root/layout/drc-die-top.density.report.json" >&2; exit "$rc" ;;
  esac
)
jq -er 'select(.violation_count == 0) | "layout/drc-die-top.density.report.json: status=\(.status) violations=\(.violation_count)"' \
  "$root/layout/drc-die-top.density.report.json"

# 4. In-die LVS of placed efuse_otp_ctrl inside layout/die_top.gds
rc=0
klt lvs - --format json > "$root/layout/lvs-die-top-ctrl.report.json" <<REQ || rc=$?
{
  "layout": {
    "file": "layout/die_top.gds",
    "top": "efuse_otp_ctrl",
    "deck": "gf180mcu",
    "abstract_cells": "gf180mcu_fd_sc_mcu7t5v0__*"
  },
  "reference": {
    "netlist": "layout/variant-2x2/efuse_otp_ctrl.asbuilt.v",
    "form": "gate-level-verilog",
    "library": "gf180mcu_fd_sc_mcu7t5v0",
    "pdk": "${ctrl_pdk}",
    "pdk_root": "${PDK_ROOT}",
    "top": "efuse_otp_ctrl"
  },
  "options": {
    "power_connectivity": {
      "expected_nets": { "VDD": "VDD", "VNW": "VDD", "VPW": "VSS", "VSS": "VSS" }
    }
  },
  "portable_paths": true
}
REQ
[ "$rc" = 0 ] || [ "$rc" = 3 ] || { cat "$root/layout/lvs-die-top-ctrl.report.json" >&2; exit "$rc"; }
jq -r '"layout/lvs-die-top-ctrl.report.json: status=\(.status) power=\(.power_connectivity.status) mismatches=\(.mismatch_count)"' \
  "$root/layout/lvs-die-top-ctrl.report.json"

# 5. Top-level die_top LVS probe via native gf180mcu.lvs (klayout-runset)
(
  cd "$tmp"
  rc=0
  klt lvs - --format json > "$root/layout/lvs-die-top.report.json" <<REQ || rc=$?
{
  "engine": "klayout-runset",
  "deck_file": "pdk/${variant}/libs.tech/klayout/tech/lvs/gf180mcu.lvs",
  "deck_vars": {
    "metal_level": "5LM",
    "metal_top": "9K",
    "run_mode": "deep",
    "simplify": "true",
    "combine": "true",
    "thr": "2"
  },
  "layout": {
    "file": "${gds}",
    "top": "die_top"
  },
  "reference": {
    "netlist": "${spice}",
    "top": "die_top"
  },
  "portable_paths": true
}
REQ
  [ "$rc" = 0 ] || [ "$rc" = 3 ] || { cat "$root/layout/lvs-die-top.report.json" >&2; exit "$rc"; }
)
jq -r '"layout/lvs-die-top.report.json: status=\(.status) devices_checked=\(.coverage.checked | join(","))"' \
  "$root/layout/lvs-die-top.report.json"
