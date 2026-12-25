#!/usr/bin/env bash
# Assemble the 2 x 2 demo-variant die top (layout/die_top.gds, .sha256,
# .report.json, .spice) and run its top-level DRC/LVS verification through the
# pinned klt (signoff/klt-pin.txt) and pinned PDK tree (sim/pdk.json). The seal
# ring is the PDK generator's own; the CoB ID cells come from the vendored
# wafer.space assets in layout/wafer-space.
#
#   layout/die-top.sh            regenerate die_top.gds, .sha256, .report.json, .spice
#   layout/die-top.sh --verify   also regenerate the top-level DRC and LVS
#                                reports and the CUP census
#   layout/die-top.sh --check    verify byte-identical GDS/report/spice, replay
#                                every report's hashes, re-assert their
#                                verdicts and the die digest each one names,
#                                re-trace the CUP census against its pin, and
#                                draw again the recorded power-audit refusal
#   layout/die-top.sh --negative-control
#                                two scratch faults must each lose the die-level
#                                match: an open in the array's vdd33 strap, and
#                                clk and rst cross-wired at their pads
#
# Producers. Five reports come from the pinned klt. Two come from the released
# klayout-tools 0.10.0 pinned below, not the signoff pin. The die-level LVS
# (lvs-die-top.report.json) abstracts every cell the die instantiates, and the
# pinned klt does not finish that extraction: its dead-metal count is
# quadratic in the clusters the abstracted pad ring leaves behind
# (2AMLogic/klayout-tools#8419, fixed in klayout-tools 0.10.0). The placed-array
# DRC (drc-die-top-array.native.report.json) runs there because the pinned klt
# does not echo --top in a report (2AMLogic/klayout-tools#7000) and that report
# must name the cell it checked. The placed-array LVS
# (lvs-die-top-array.report.json) needs the fuse-aware extractor and comes from
# the released klayout-tools layout/check_fuse_lvs.py pins. None of the three is
# the signoff pin; each report records its own version and commit.
#
# Not a report: lvs-die-top-power.refusal.json is the pinned klt's verbatim
# refusal of options.power_connectivity on the runset engine, the declaration
# the power audit asks for and this die cannot be given.
#
# CUP: step 1 leaves the cup deck out of the verdict, as the wafer.space
# precheck does, because the stock gf180mcu_fd_io bond pad is non-CUP. The
# deck is not skipped: step 10 runs it alone and layout/cup_census.py follows
# every marker to the foundry pad that draws it, into
# layout/drc-die-top.cup-census.report.json (#540). That census is pinned to
# the die: --check re-traces it on the stream and reads it against the pin.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

mode=build
case "${1:-}" in
  "") mode=build ;;
  --verify) mode=verify ;;
  --check) mode=check ;;
  --negative-control) mode=negative ;;
  *) echo "usage: layout/die-top.sh [--verify|--check|--negative-control]" >&2; exit 2 ;;
esac

# shellcheck source=../sim/lib/pdk_env.sh
. "$root/sim/lib/pdk_env.sh"
# shellcheck source=../signoff/klt.sh
. "$root/signoff/klt.sh"
# shellcheck source=lib/drc_categories.sh
. "$root/layout/lib/drc_categories.sh"
# shellcheck source=lib/power_refusal.sh
. "$root/layout/lib/power_refusal.sh"

die_klt_pin="klayout-tools==0.10.0"
die_klt() { uvx --from "$die_klt_pin" klt "$@"; }
# Step 9's refusal is a record of klt 0.9.2. klt 0.10.10, the signoff pin since
# #577, accepts options.power_connectivity on the runset engine (layout/
# die-top.md section 5, "Power audit: open").
refusal_klt_pin="klayout-tools==0.9.2"
refusal_klt() { uvx --from "$refusal_klt_pin" klt "$@"; }

io_gds="$PDK_VARIANT_DIR/libs.ref/gf180mcu_fd_io/gds/gf180mcu_fd_io.gds"
pdk_pymacros="$PDK_VARIANT_DIR/libs.tech/klayout/tech/pymacros"
pinmap="$root/layout/die_top_pinmap.json"
ws_dir="$root/layout/wafer-space"
arr_gds="$root/layout/variant-2x2/efuse_otp_array.gds"
ctrl_gds="$root/layout/variant-2x2/efuse_otp_ctrl.gds"
ctrl_verilog="$root/layout/variant-2x2/efuse_otp_ctrl.asbuilt.v"
array_netlist="$root/design/variant-2x2/efuse_otp_array.spice"
gds="$root/layout/die_top.gds"
report="$root/layout/die_top.report.json"
spice="$root/layout/die_top.spice"
die_lvs="$root/layout/lvs-die-top.report.json"
probe_lvs="$root/layout/lvs-die-top-probe.report.json"
array_drc="$root/layout/drc-die-top-array.native.report.json"
array_lvs="$root/layout/lvs-die-top-array.report.json"
power_refusal="$root/layout/lvs-die-top-power.refusal.json"
cup_census="$root/layout/drc-die-top.cup-census.report.json"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# The die-level compare (step 5): every cell a pin-only black box, against a
# reference. Absolute paths; portable_paths records them repo-relative.
die_request() {
  cat <<REQ
{
  "layout": {
    "file": "$1",
    "deck": "gf180mcu",
    "top": "die_top",
    "abstract_cells": ["gf180mcu_fd_io__*", "efuse_otp_ctrl", "efuse_otp_array"]
  },
  "reference": {"netlist": "$2", "top": "die_top"},
  "portable_paths": true
}
REQ
}

# The PDK's own runset on the whole die. $1 is the JSON that replaces the
# __OPTIONS__ line: empty for step 8's probe, $power_options for step 9, which
# asks for the power audit's own remedy and records the pinned klt's refusal.
# Needs $variant and the PDK symlink. Absolute paths; recorded repo-relative.
runset_request() {
  cat <<REQ | sed "s|__OPTIONS__|$1|"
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
  __OPTIONS__
  "portable_paths": true
}
REQ
}
power_options='  "options": {"power_connectivity": {"expected_nets": {"DVDD": "VDD33", "DVSS": "VSS", "VDD": "VDD33", "VSS": "VSS"}}},'

if [ "$mode" = negative ]; then
  # Two scratch faults must each lose step 5's die-level match: an open in
  # the array's vdd33 strap, and clk and rst cross-wired at their two pads.
  klt_python -I - "$gds" "$tmp/open.gds" "$pinmap" "$root/layout" <<'PYTHON'
import json
import sys

import klayout.db as kdb

source, target, pinmap_path, package = sys.argv[1:]
sys.path.insert(0, package)
import route_die_top as routing

origin_x, origin_y = json.load(open(pinmap_path))["macros"][routing.ARRAY]["origin_um"]
layout = kdb.Layout()
layout.read(source)
top = layout.top_cell()
metal4 = layout.layer(routing.METAL[4], 0)
x = origin_x + routing.ARRAY_BUS_TAP_X - 100
y = origin_y + routing.ARRAY_BUS_TAP_Y["vdd33"]
cut = kdb.DBox(x, y - 5, x + 2, y + 5).to_itype(layout.dbu)
drawn = kdb.Region(top.shapes(metal4))
lost = drawn & kdb.Region(cut)
slice_box = lost.bbox()
if (
    lost.count() != 1
    or slice_box.width() != cut.width()
    or slice_box.bottom <= cut.bottom
    or slice_box.top >= cut.top
):
    raise SystemExit(f"the cut at {cut} must take one slice of the strap and nothing beside it")
top.shapes(metal4).clear()
top.shapes(metal4).insert(drawn - lost)
options = kdb.SaveLayoutOptions()
options.gds2_write_timestamps = False
layout.write(target, options)
PYTHON
  python3 -I - "$spice" "$tmp/crossed.spice" <<'PYTHON'
import sys

source, target = sys.argv[1:]
with open(source) as handle:
    lines = handle.read().splitlines(keepends=True)
swapped = 0
for index, line in enumerate(lines):
    for pad, cell in (("Xsouth_0 ", "in_s"), ("Xsouth_1 ", "in_c")):
        if line.startswith(pad) and line.rstrip().endswith(f" gf180mcu_fd_io__{cell}"):
            nets = line.split()
            nets[-2] = {"clk": "rst", "rst": "clk"}[nets[-2]]
            lines[index] = " ".join(nets) + "\n"
            swapped += 1
if swapped != 2:
    raise SystemExit("the reference must carry the clk pad at south[0] and the rst pad at south[1]")
with open(target, "w") as out:
    out.writelines(lines)
PYTHON
  loses() {
    local fault="$1" layout="$2" reference="$3" verdict="$4" rc=0
    die_request "$layout" "$reference" | die_klt lvs - --format json > "$tmp/$fault.json" || rc=$?
    [ "$rc" = 3 ] || { echo "$fault: must lose the die-level match, klt exited $rc" >&2; exit 1; }
    jq -e "$verdict" "$tmp/$fault.json" > /dev/null ||
      { echo "$fault: the mismatch does not name the faulted endpoint" >&2; exit 1; }
    echo "layout/die-top.sh --negative-control: $fault loses the die-level match"
  }
  # VDD33's top-level net loses its counterpart while the controller's
  # signal nets keep theirs; the cross-wiring leaves exactly the two pads
  # without a counterpart. A mismatch report upper-cases reference names, and
  # all(...) rebinds '.', so paired() reads the report through $r. jq's $r,
  # $n and $. are its own (SC2016 is wrong here).
  # shellcheck disable=SC2016
  local_nets='
    . as $r
    | def paired($n): [$r.net_correspondence[] | select(.reference == $n and (.pin | not))] | length;
      paired("VDD33") == 0 and all("CLK", "RST", "DOUT", "BUSY"; paired(.) == 1)'
  loses "open vdd33 strap" "$tmp/open.gds" "$spice" "$local_nets"
  loses "clk and rst cross-wired at the pads" "$gds" "$tmp/crossed.spice" \
    '[.mismatches[] | select(.severity == "error" and .instance != null) | .instance.reference] | sort
     == ["SOUTH_0", "SOUTH_1"]'
  exit 0
fi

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
  --ctrl-verilog "$ctrl_verilog" \
  --array-netlist "$array_netlist" \
  -o "$tmp/raw.gds" \
  --report "$tmp/die_top.report.json" \
  --spice "$tmp/die_top.spice" >/dev/null
python3 -I "$root/layout/order_gds.py" "$tmp/raw.gds" "$tmp/die_top.gds"
sha="$(sha256sum "$tmp/die_top.gds" | cut -d' ' -f1)"
variant="$(jq -er .variant "$root/sim/pdk.json")"

if [ "$mode" = check ]; then
  cmp -s "$tmp/die_top.gds" "$gds" || { echo "die_top.gds drifted (now $sha)" >&2; exit 3; }
  cmp -s "$tmp/die_top.report.json" "$report" || { echo "die_top.report.json drifted" >&2; exit 3; }
  cmp -s "$tmp/die_top.spice" "$spice" || { echo "die_top.spice drifted" >&2; exit 3; }
  (cd "$root/layout" && sha256sum -c die_top.gds.sha256)
  ln -s "$PDK_ROOT" "$tmp/pdk"
  # Every report of layout/die-top.md section 5, replayed by the producer that
  # wrote it and with no existence guard: klt names a missing report and exits
  # nonzero itself. The DRC decks and the runset are recorded relative to the
  # PDK symlink, so those replays run from $tmp. The placed-array LVS is
  # replayed by fresh compares (layout/check_fuse_lvs.py --placed).
  die_drcs=()
  for part in native antenna density; do die_drcs+=("$root/layout/drc-die-top.$part.report.json"); done
  ctrl_lvs="$root/layout/lvs-die-top-ctrl.report.json"
  reports=("${die_drcs[@]}" "$array_drc" "$ctrl_lvs" "$die_lvs" "$array_lvs" "$probe_lvs" "$cup_census")
  (
    cd "$tmp"
    for r in "${die_drcs[@]}"; do klt drc --check "$r"; done
    klt drc --check "$cup_census"
    die_klt drc --check "$array_drc"
    klt lvs --check "$probe_lvs"
  )
  klt lvs --check "$ctrl_lvs"
  die_klt lvs --check "$die_lvs"
  uv run --script "$root/layout/check_fuse_lvs.py" --placed
  # Step 9's record, replayed through the gate that recorded it: the power
  # audit's remedy, asked of the pinned klt again, must draw the same refusal
  # -- exit 1, nothing on stdout, the LVS diagnostic -- and the same bytes.
  runset_request "$power_options" | power_refusal_answer "$tmp" "$tmp/power_refusal" refusal_klt || exit 3
  cmp -s "$tmp/power_refusal.err" "$power_refusal" || {
    echo "layout/lvs-die-top-power.refusal.json: the pinned klt no longer answers options.power_connectivity on the runset engine with the recorded refusal" >&2
    exit 3
  }
  # The CUP census, replayed: klt drc --check above read its input and deck
  # hashes. This re-traces every marker on the stream, reads the rule-deck
  # hashes against the PDK tree, and the count and digest against the pin.
  klt_python -I "$root/layout/cup_census.py" --check --pdk-root "$PDK_ROOT"

  # The replays prove the reports describe this tree. These re-assert what each
  # recorded verdict is, and that every report names this die.
  expect() {
    local file="$1" verdict="$2"
    jq -e --arg sha "$sha" "$verdict" "$file" > /dev/null ||
      { echo "${file#"$root"/}: recorded verdict is not: $verdict" >&2; exit 3; }
  }
  # Every jq program below is a single-quoted bash string, so bash leaves it
  # alone: the only $ in any of them is jq's own --arg sha (SC2016 is wrong).
  # shellcheck disable=SC2016
  named_die='(.provenance.input.content_hash | ltrimstr("sha256:")) == $sha'
  # shellcheck disable=SC2016
  same_die='and .environment.layout_sha256 == $sha'
  # klt 0.10.10 grades a run of selected native decks clean_partial: each deck
  # left out on purpose is a skipped entry with reason not_selected. Any other
  # skip reason fails.
  clean='and (.status == "clean" or (.status == "clean_partial"
           and ([.coverage.skipped[].reason] | unique) == ["not_selected"]))
         and .violation_count == 0'
  expect "${die_drcs[0]}" "$named_die $clean"
  expect "${die_drcs[1]}" "$named_die $clean"
  expect "${die_drcs[2]}" "$named_die and .status == \"coverage_unknown\" and .violation_count == 0"
  expect "$cup_census" "$named_die and .status == \"violations\" and .coverage.known == true and .coverage_assertion.satisfied == true"
  array_scope='and .top == "efuse_otp_array"'
  ef_rules='([.coverage.rules_checked[] | select(startswith("EF."))] | length) == 27'
  expect "$array_drc" "$named_die $array_scope $clean and $ef_rules"
  ctrl_power='and .status == "match" and .power_connectivity.status == "match"'
  expect "$ctrl_lvs" "$named_die $ctrl_power"
  # Both tops resolve, every reference net is paired once, the controller and
  # the array are among the compared instances, and the 5 V island, the 3.3 V
  # ring and ground are three different extracted nets (reference names as
  # the report upper-cases them). jq's $nc and $n are its own (SC2016 is
  # wrong here).
  # shellcheck disable=SC2016
  rails='
    (.net_correspondence | map(select(.pin | not)) | group_by(.reference) | all(length == 1))
    and ([.abstracted_cells[] | select(.cell == "efuse_otp_array" or .cell == "efuse_otp_ctrl")
          | .instance_count] == [1, 1])
    and (.net_correspondence as $nc
         | ["VPROG", "VDD33", "VSS"]
         | map(. as $n | first($nc[] | select(.reference == $n and (.pin | not))) | .layout_id)
         | unique | length == 3)'
  tops='and .top == "die_top" and (.reference_top | ascii_downcase) == "die_top"'
  die_match='and .status == "match" and .error_count == 0'
  expect "$die_lvs" "$named_die $same_die $tops $die_match and $rails"
  fuses='
    ([.mismatches[] | select(.category == "device.geometry_not_compared" and .device.class == "efuse")
      | .details | (.layout_devices == 4 and .reference_devices == 4)] | length == 1 and all)'
  expect "$array_lvs" "$named_die $die_match and $fuses"
  # The probe's recorded diagnostic: the runset sees the four placed fuses, and
  # its supply-pin walk finds one inconsistency, on DVDD, which reaches two
  # nets: the 3.3 V ring, and the one 5 V island instance.
  island='
    .power_connectivity.findings[0]
    | .rule == "power.inconsistent_pin_net" and .pin == "DVDD"
      and ([.nets[].instance_count] | length == 2 and min == 1 and max > 1)
      and [.nets[] | select(.instance_count == 1) | .instances[0].cell] == ["gf180mcu_fd_io__dvdd"]'
  probe_audit="$named_die and .device_census.layout.efuse == 4
    and .power_connectivity.instance_count > 0 and .power_connectivity.finding_count == 1
    and ($island)"
  expect "$probe_lvs" "$probe_audit"
  echo "layout/die-top.sh --check: ${#reports[@]} reports replayed on die $sha, the CUP census re-traced, and the power-audit refusal"
  exit 0
fi

cp "$tmp/die_top.gds" "$gds"
cp "$tmp/die_top.report.json" "$report"
cp "$tmp/die_top.spice" "$spice"
echo "$sha  die_top.gds" > "$gds.sha256"
echo "$sha"

[ "$mode" = verify ] || exit 0

ctrl_pdk="$(jq -er .provenance.pdk.name "$root/layout/variant-2x2/pnr-report.json")"

# run_drc <out> <drc command...> <args>: run one klt drc and keep its JSON. Exit
# 3 means violations, which stay in the report; any other exit is a failure.
# The command is an argument: klt drc, or die_klt drc for a report whose
# producer is not the signoff pin.
run_drc() {
  local out_file="$1"; shift
  local rc=0
  "$@" --format json > "$out_file" || rc=$?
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
          --timeout-s 2400 --min-klayout-version 0.30.9)
  klt drc "${native[@]}" --list-rule-categories > categories
  printf '%s\n' EF.{01..03} EF.04{a..d} EF.{05..15} EF.16{a,b} EF.{17..21} EF.22{a,b} >> categories
  LC_ALL=C sort -u categories > expected
  rc=0
  klt drc "${native[@]}" --top die_top "$gds" --expect-rule-categories-file expected --format json > "$root/layout/drc-die-top.native.report.json" || rc=$?
  if [ "$rc" = 4 ]; then
    # Extra rule category emitted only on a finding: merge observed rule_counts and re-run once.
    jq -r '.rule_counts | to_entries[] | select(.value > 0) | .key' "$root/layout/drc-die-top.native.report.json" >> categories
    LC_ALL=C sort -u categories > expected
    run_drc "$root/layout/drc-die-top.native.report.json" klt drc \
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
  run_drc "$root/layout/drc-die-top.antenna.report.json" klt drc \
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

# 5. Die-level LVS: every cell a pin-only black box (its in-cell labels), the
# pad ring, controller and array included, against the populated reference.
#    Producer: klayout-tools 0.10.0 (see the header), not the signoff pin.
rc=0
die_request "$gds" "$spice" | die_klt lvs - --format json > "$die_lvs" || rc=$?
[ "$rc" = 0 ] || [ "$rc" = 3 ] || { cat "$die_lvs" >&2; exit "$rc"; }
jq -r '"layout/lvs-die-top.report.json: klt \(.provenance.klt_version) status=\(.status) errors=\(.error_count) power=\(.power_connectivity.status) abstracted=\(.abstracted_cells | map(.cell) | join(","))"' \
  "$die_lvs"
jq -er 'select(.status == "match" and .error_count == 0) | "layout/lvs-die-top.report.json: match"' "$die_lvs" > /dev/null

# 6. Native DRC of the array as placed in the die (cell efuse_otp_array of
#    layout/die_top.gds), the deck and options of its standalone baseline
#    layout/variant-2x2/drc-array.native.report.json: the same deck arguments,
#    and the expected rule set from the same discovery
#    (layout/lib/drc_categories.sh). The die-level metal that lands on the
#    array belongs to die_top and is step 1's.
#    Producer: klayout-tools 0.10.0 (see the header): its report names the
#    cell it checked; the pinned klt's does not.
(
  cd "$tmp"
  array=(--engine klayout --deck gf180mcu --pdk "$variant" --pdk-root "$PDK_ROOT"
          --deck-file "pdk/$variant/libs.tech/klayout/tech/drc/gf180mcu.drc"
          --deck-var "variant=$variant" --deck-var decks=all --deck-var threads=1
          --min-klayout-version 0.30.9)
  discover_rule_categories array_expected efuse_otp_array "$gds" die_klt drc "${array[@]}"
  run_drc "$array_drc" die_klt drc "${array[@]}" --top efuse_otp_array "$gds" --expect-rule-categories-file array_expected
)
jq -er 'select(.top == "efuse_otp_array" and .status == "clean" and .violation_count == 0) |
  "layout/drc-die-top-array.native.report.json (top \(.top)): klt \(.provenance.klt_version) status=\(.status) violations=\(.violation_count) rules=\(.coverage.rules_checked | length) EF_checked=\([.coverage.rules_checked[] | select(startswith("EF."))] | length)"' \
  "$array_drc"

# 7. LVS of the placed array against its netlist, all four fuses compared,
#    with the bridge and boundary-swap controls on scratch copies of the die.
#    Producer: the released fuse-aware klayout-tools check_fuse_lvs.py pins.
uv run --script "$root/layout/check_fuse_lvs.py" --placed --write
jq -r '"layout/lvs-die-top-array.report.json: klt \(.provenance.klt_version) status=\(.status) errors=\(.error_count) fuses=\([.mismatches[] | select(.category == "device.geometry_not_compared" and .device.class == "efuse") | .details.layout_devices] | join(","))"' \
  "$array_lvs"

# 8. Die-level probe through the PDK's own runset at the pinned klt. The
#    pin-only reference cannot pair with the runset's transistor-level pad
#    circuits (2AMLogic/klayout-tools#8427), so this is a probe, not the
#    compare: it records that the runset recognizes the four placed eFuses,
#    and its power walk is the die's supply-pin audit -- the single-domain
#    finding on DVDD that no reference can clear (layout/die-top.md section 5).
(
  cd "$tmp"
  rc=0
  runset_request "" | klt lvs - --format json > "$probe_lvs" || rc=$?
  [ "$rc" = 0 ] || [ "$rc" = 3 ] || { cat "$probe_lvs" >&2; exit "$rc"; }
)
jq -r '"layout/lvs-die-top-probe.report.json: klt \(.provenance.klt_version) status=\(.status) efuse=\(.device_census.layout.efuse) power=\(.power_connectivity.status) findings=\(.power_connectivity.findings | map(.pin + ":" + ([.nets[] | (.net + " x" + (.instance_count|tostring))] | join(" "))) | join("; "))"' \
  "$probe_lvs"

# 9. The audit's own remedy, asked for and refused by klt 0.9.2. The probe's finding says to
#    declare options.power_connectivity.expected_nets; the runset engine is the
#    only one whose audit runs on this reference, and klt 0.9.2 refuses
#    the option before anything runs: exit 1, nothing on stdout. The gate
#    (layout/lib/power_refusal.sh) takes that answer and no other -- the
#    LVS diagnostic on stderr included -- and only then is the tool's stderr
#    kept verbatim (layout/die-top.md section 5, "Power audit: open"). The
#    same gate replays it in --check.
runset_request "$power_options" | power_refusal_answer "$tmp" "$tmp/power_refusal" refusal_klt
cp "$tmp/power_refusal.err" "$power_refusal"
jq -r --arg pin "$refusal_klt_pin" \
  '"layout/lvs-die-top-power.refusal.json: \($pin): \(.error.message)"' "$power_refusal"

# 10. The cup deck step 1 leaves out of the verdict: the wafer.space precheck's
#     selection excludes it because the stock gf180mcu_fd_io bond pad is
#     non-CUP (layout/die-top.md section 5, "Circuit under pad"). Not skipped:
#     run alone, every marker is followed to the foundry pad that draws it
#     (layout/cup_census.py) and the census is pinned to the die. The deck
#     declares CUP.2 and CUP.3 on an empty layout; both must be checked.
#     Attribution control: deep mode reports a notch in a cell that depends on
#     the context the die gives each instance. On a copy of the die without
#     die_top's own shapes the deck reports no marker in die_top and the same
#     notches under the pads, so the markers die_top carries are the pads'
#     geometry in the die's context, not the die's own.
(
  cd "$tmp"
  ln -s "$root/layout" layout
  # Probe and run the same native executable, including a caller's override.
  KLT_KLAYOUT_BINARY=$(type -P -- "${KLT_KLAYOUT_BINARY:-klayout}") || {
    echo "CUP census: could not locate the selected KLayout executable" >&2
    exit 1
  }
  export KLT_KLAYOUT_BINARY
  version=$("$KLT_KLAYOUT_BINARY" -v 2>&1)
  [[ "$version" =~ KLayout[[:space:]]+([0-9]+(\.[0-9]+)+) ]] || {
    echo "CUP census: unrecognized KLayout version: $version" >&2
    exit 1
  }
  native_version=${BASH_REMATCH[1]}
  cup=(klt drc --engine klayout --deck gf180mcu --pdk "$variant" --pdk-root pdk
       --deck-file "pdk/$variant/libs.tech/klayout/tech/drc/gf180mcu.drc"
       --deck-var "variant=$variant" --deck-var decks=cup
       --deck-var run_mode=deep --deck-var workers=2 --deck-var threads=1
       --timeout-s 600 --min-klayout-version 0.30.9)
  "${cup[@]}" --list-rule-categories | LC_ALL=C sort -u > cup_exp
  diff -u layout/cup-rules.txt cup_exp
  cup_run() {
    local rc=0
    local -a command=("${cup[@]}" --top die_top "$1"
                      --expect-rule-categories-file layout/cup-rules.txt --format json)
    "${command[@]}" > cup.json || rc=$?
    [ "$rc" = 3 ] || { cat cup.json >&2; return 1; }
    klt_python -I "$root/layout/cup_census.py" --write cup.json --gds "$1" \
      --pdk-root pdk --klayout-version "$native_version" -o "$2" -- "${command[@]}"
  }
  cup_run layout/die_top.gds "$cup_census"
  klt_python -I - "$gds" "$tmp/nodie.gds" <<'PYTHON'
import sys

import klayout.db as kdb

source, target = sys.argv[1:]
layout = kdb.Layout()
layout.read(source)
top = layout.top_cell()
for layer in layout.layer_indexes():
    top.shapes(layer).clear()
options = kdb.SaveLayoutOptions()
options.gds2_write_timestamps = False
layout.write(target, options)
PYTHON
  cup_run nodie.gds "$tmp/nodie-census.json" > /dev/null
  if ! jq -e -n --slurpfile a "$cup_census" --slurpfile b "$tmp/nodie-census.json" '
       ($b[0].cup_census.summary.per_cell | has("die_top")) | not
       and $b[0].cup_census.summary.placed_per_metal == $a[0].cup_census.summary.placed_per_metal' > /dev/null
  then
    echo "CUP attribution control: without die_top's own shapes the deck must report no marker in die_top and the same notches under the pads" >&2
    jq -c '.cup_census.summary | {per_cell, placed_per_metal}' "$tmp/nodie-census.json" >&2
    exit 1
  fi
  echo "CUP attribution control: without die_top's own shapes the deck reports $(jq -c '.cup_census.summary.per_cell' "$tmp/nodie-census.json"), the same $(jq '.cup_census.summary.placed_count' "$tmp/nodie-census.json") notches under the pads"
)
# The census just written must read the figures pinned for this die: an
# unchanged die with a moved count or digest stops here.
klt_python -I "$root/layout/cup_census.py" --check --pdk-root "$PDK_ROOT"
jq -r '"layout/drc-die-top.cup-census.report.json: \(.violation_count) CUP.3 markers (CUP.2: \(.rule_counts["CUP.2"] // 0)), digest \(.cup_census.marker_digest), per cell \(.cup_census.summary.per_cell | to_entries | map("\(.key)=\(.value)") | join(", ")); \(.cup_census.summary.placed_count) placed notches, all inside a Bondpad_5LM opening: \(.cup_census.summary.all_inside_bond_opening)"' \
  "$cup_census"
