#!/usr/bin/env bash
# The controller variants' shared physical stage sequence: synthesis, place
# and route, and STA, the three stages rtl/variant-2x2/run.sh and
# rtl/variant-8x8/run.sh each run between parsing their arguments and their
# own bench. #482 moved the gates themselves into the stage scripts; the
# sequence above them was then copied into the 8 x 8 driver, so it lives here
# once. Source it from the repository root, after signoff/klt.sh: it defines
# one function and nothing else.
#
#   variant_stages <variant> <write|check> <scratch-dir>
#
# <variant> is the variant's directory stem (variant-2x2, variant-8x8). The
# stages run on rtl/<variant>/synth-request.json,
# layout/<variant>/pnr-request.json and sta/<variant>/sta-100ns.json through
# the 32 x 8 flow's own stage scripts (rtl/regen-gl.sh --dir, layout/pnr.sh
# --dir, sta/run.sh --request), so every gate is the one the 32 x 8 flow
# asserts, and publish into rtl/<variant>, layout/<variant> and sta/<variant>
# only, never the 32 x 8 flow's files.
#
#   write   regenerates the mapped netlist and the P&R outputs, asserts the
#           published stream's declared dbu, publishes the as-built netlist's
#           .sha256 sidecar, and times the routed DEF into <scratch-dir>,
#           moving that report into place only once its gate passed: a failed
#           STA leaves the published report as it was.
#   check   re-gates each stage from the published files and rewrites nothing;
#           scripts/ci/check_variant_outputs.py --variant <variant> binds the
#           published DEF, as-built netlist and GDS to their recorded digests.
#
# Either mode stops at the first failing stage with its exit status. The
# caller owns <scratch-dir> (its mktemp -d and EXIT trap) and runs under its
# own set -euo pipefail, PDK, PDK_ROOT and the signoff/klt.sh facets. Bench
# stages stay with each driver. Self-test:
# scripts/ci/test_check_variant_outputs.py, which runs both drivers on
# stand-ins for the stage scripts.

variant_stages() { # <variant> <write|check> <scratch-dir>
  local variant="$1" mode="$2" tmp="$3"
  local V="rtl/$variant" L="layout/$variant" S="sta/$variant"

  # ---- synthesis: rtl/regen-gl.sh's gate, on the variant's request
  if [ "$mode" = check ]; then
    rtl/regen-gl.sh --dir "$V" --check
  else
    rtl/regen-gl.sh --dir "$V"
  fi

  # ---- place and route: layout/pnr.sh's gate, on the variant's request
  if [ "$mode" = check ]; then
    layout/pnr.sh --dir "$L" --check
    python3 -I scripts/ci/check_variant_outputs.py --variant "$variant"
  else
    layout/pnr.sh --dir "$L"
    # layout/pnr.sh asserts the published stream's declared dbu only in --check
    # mode; the variant has no attestation step, so a write run asserts it here.
    klt_python -I layout/dbu_export.py --assert-dbu "$L/efuse_otp_ctrl.gds"
    (cd "$L" && sha256sum efuse_otp_ctrl.asbuilt.v > efuse_otp_ctrl.asbuilt.v.sha256)
  fi

  # ---- STA: sta/run.sh's 100 ns gate, on the variant's request
  if [ "$mode" = check ]; then
    sta/run.sh --request "$S/sta-100ns.json" --report "$S/sta-100ns.report.json" --check \
      --expect-def "$L/efuse_otp_ctrl.def"
  else
    local sta_report="$tmp/sta-100ns.report.json"
    sta/run.sh --request "$S/sta-100ns.json" --report "$sta_report" --expect-def "$L/efuse_otp_ctrl.def"
    mv "$sta_report" "$S/sta-100ns.report.json"
  fi
}
