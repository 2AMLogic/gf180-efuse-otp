#!/usr/bin/env bash
# Regenerate the controller blackbox views shipped in the hard-macro packages
# (efuse_otp_ctrl.lef and .lib) from the committed routed DEFs, with OpenROAD:
# write_abstract_lef and write_timing_model at tt_025C_3v30, 100 ns clock
# (decision 0006), wire RC estimated on Metal2 from placement (no SPEF).
#   layout/export_ctrl_views.sh          rewrite the committed views
#   layout/export_ctrl_views.sh --check  exit 3 if a committed view differs
# Needs openroad on PATH and the gf180mcuD PDK (PDK_ROOT, default ~/.ciel).
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  "") check=0 ;;
  --check) check=1 ;;
  *) echo "usage: layout/export_ctrl_views.sh [--check]" >&2; exit 2 ;;
esac
lib="${PDK_ROOT:-$HOME/.ciel}/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
rc=0
for pair in layout:layout/macro-32x8 layout/variant-8x8:layout/variant-8x8/macro; do
  src=${pair%:*} dst=${pair#*:}
  cat > "$tmp/views.tcl" <<TCL
read_lef $lib/techlef/gf180mcu_fd_sc_mcu7t5v0__nom.tlef
read_lef $lib/lef/gf180mcu_fd_sc_mcu7t5v0.lef
read_liberty $lib/lib/gf180mcu_fd_sc_mcu7t5v0__tt_025C_3v30.lib
read_def $src/efuse_otp_ctrl.def
create_clock -name clk -period 100.0 [get_ports clk]
set_wire_rc -layer Metal2
estimate_parasitics -placement
write_abstract_lef $tmp/efuse_otp_ctrl.lef
write_timing_model -library_name efuse_otp_ctrl $tmp/efuse_otp_ctrl.lib
TCL
  openroad -no_splash -exit "$tmp/views.tcl" > "$tmp/openroad.log" 2>&1 || { cat "$tmp/openroad.log" >&2; exit 1; }
  for view in efuse_otp_ctrl.lef efuse_otp_ctrl.lib; do
    if [ "$check" = 1 ]; then
      cmp -s "$tmp/$view" "$dst/$view" || { echo "$dst/$view drifted" >&2; rc=3; }
    else
      cp "$tmp/$view" "$dst/$view"
    fi
  done
done
exit $rc
