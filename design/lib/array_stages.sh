#!/usr/bin/env bash
# The array variants' shared physical stage sequence: the derived netlist,
# the routed stream, array DRC (curated and native), the fuse-aware LVS with
# its controls, and the via2 landing gate, the five stages
# design/variant-2x2/run.sh and design/variant-8x8/run.sh each run between
# parsing their arguments and their last line. 0d5bbe56 copied the sequence
# into the 8 x 8 driver when it added that variant; #588 moved it here once,
# as #585 did for the controller variants (rtl/lib/variant_stages.sh).
# Source it from the repository root, after signoff/klt.sh: it defines one
# function and nothing else.
#
#   array_stages <rows> <cols> <write|check>
#
# The variant is <rows> x <cols>: design/variant-<rows>x<cols> holds its
# netlist, layout/variant-<rows>x<cols> its stream and reports. The stages
# run the 32 x 8 flow's own stage programs pointed at those directories
# (layout/regen-gds.sh --dir, layout/drc.sh --dir,
# layout/check_via2_landing.sh on the variant's stream), the one generator
# design/variant-2x2/gen_netlist.py at that shape, and the fuse-aware LVS of
# layout/check_fuse_lvs.py --dir, so every gate is the one the 32 x 8 flow
# asserts, and they publish into the variant's two directories only, never
# the 32 x 8 flow's files.
#
#   write   regenerates the variant netlist and the stream with its report,
#           fill report and sha256 sidecar, re-runs both DRC decks, and
#           refreshes the three LVS reports and the bridge fixture (--write).
#   check   regenerates the netlist and the stream and compares them (the
#           stream's report, fill report and sha256 sidecar too), replays
#           both DRC reports against fresh runs (--rerun), and replays the
#           three LVS reports against fresh compares.
#
# Either mode stops at the first failing stage with its exit status. The
# caller owns argument parsing, the PDK and PDK_ROOT defaults, the
# signoff/klt.sh facets and its own last line; the 8 x 8 driver's hard-macro
# export and its separate via2 gate follow this sequence in that driver.
# Self-test: scripts/ci/test_array_variant_drivers.py, which runs both
# drivers on stand-ins for the stage programs.

array_stages() { # <rows> <cols> <write|check>
  local rows="$1" cols="$2" mode="$3"
  local D="design/variant-${rows}x${cols}" L="layout/variant-${rows}x${cols}"

  local netlist_args=(-o "$D/efuse_otp_array.spice")
  local gds_args=(--dir "$L" --netlist "$D/efuse_otp_array.spice")
  local drc_args=(--dir "$L")
  local lvs_args=(--dir "$L" --netlist "$D/efuse_otp_array.spice")
  if [ "$mode" = check ]; then
    netlist_args+=(--check); gds_args+=(--check); drc_args+=(--check --rerun)
  else
    lvs_args+=(--write)
  fi

  # ---- netlist: the committed 32 x 8 one re-sized (its 32 x 8 round trip is asserted)
  python3 -I design/variant-2x2/gen_netlist.py --rows "$rows" --cols "$cols" "${netlist_args[@]}"

  # ---- layout: layout/regen-gds.sh's gates (fuse = PDK primitive, density fill, dbu)
  layout/regen-gds.sh "${gds_args[@]}"

  # ---- DRC: layout/drc.sh's array top, curated and native
  layout/drc.sh "${drc_args[@]}"

  # ---- LVS: layout/check_fuse_lvs.py's intact match and both controls
  uv run --script layout/check_fuse_lvs.py "${lvs_args[@]}"

  # ---- via2 landing gate (the 32 x 8 streams' gate, on the variant's stream)
  layout/check_via2_landing.sh "$L/efuse_otp_array.gds" >/dev/null
}
