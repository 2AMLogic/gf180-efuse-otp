#!/usr/bin/env bash
# 8 x 8 statistical variant of the controller flow (ROWS 8, COLS 8, AW 6):
# synthesis, place and route, 5-corner STA at 10 MHz, and 13-test cocotb functional
# + 5-mutant RTL mutation verification.
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=../../signoff/klt.sh
. signoff/klt.sh
export PDK="${PDK:-gf180mcuD}" PDK_ROOT="${PDK_ROOT:-$HOME/.ciel}"
V=rtl/variant-8x8 L=layout/variant-8x8 S=sta/variant-8x8 F=verification/variant-8x8
case "${1:-}" in
  "") mode="write" ;;
  --check) mode="check" ;;
  *) echo "usage: rtl/variant-8x8/run.sh [--check]" >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# OpenROAD 26Q4+ replaced `define_corners` + `read_liberty -corner <c> <f>` with
# `read_liberty <f>; define_scene <c> -liberty <f>`. Shim in-memory when running write mode on 26Q4+.
REAL_OR="$(command -v openroad || true)"
if [ -n "$REAL_OR" ] && [ "$mode" = write ]; then
  export KLT_REAL_OPENROAD="$REAL_OR"
  mkdir -p "$tmp/bin"
  cat > "$tmp/bin/openroad" <<'EOF'
#!/usr/bin/env python3
import os, subprocess, sys, tempfile
real_or = os.environ["KLT_REAL_OPENROAD"]
args = sys.argv[1:]
if args and args[-1].endswith(".tcl") and os.path.isfile(args[-1]):
    tcl_file = args[-1]
    shim = """if {[info commands define_corners] eq "" && [info commands define_scene] ne ""} {
  proc define_corners {args} {}
  rename read_liberty __klt_orig_read_liberty
  proc read_liberty {args} {
    set corner ""
    set rest {}
    for {set i 0} {$i < [llength $args]} {incr i} {
      set a [lindex $args $i]
      if {$a eq "-corner"} {
        incr i
        set corner [lindex $args $i]
      } else {
        lappend rest $a
      }
    }
    uplevel 1 [list __klt_orig_read_liberty {*}$rest]
    if {$corner ne ""} {
      set lib_file [lindex $rest end]
      uplevel 1 [list define_scene $corner -liberty [list $lib_file]]
    }
  }
}
"""
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as tf:
        tf.write(shim + f"source [list {tcl_file}]\n")
        shim_path = tf.name
    try:
        rc = subprocess.call([real_or, *args[:-1], shim_path])
    finally:
        os.unlink(shim_path)
    sys.exit(rc)
os.execv(real_or, [real_or, *args])
EOF
  chmod +x "$tmp/bin/openroad"
  export PATH="$tmp/bin:$PATH"
fi

# ---- synthesis
if [ "$mode" = check ]; then
  rtl/regen-gl.sh --dir "$V" --check
else
  rtl/regen-gl.sh --dir "$V"
fi

# ---- place and route
if [ "$mode" = check ]; then
  layout/pnr.sh --dir "$L" --check
  python3 -I scripts/ci/check_variant_outputs.py --variant variant-8x8
else
  layout/pnr.sh --dir "$L"
  klt_python -I layout/dbu_export.py --assert-dbu "$L/efuse_otp_ctrl.gds"
  (cd "$L" && sha256sum efuse_otp_ctrl.asbuilt.v > efuse_otp_ctrl.asbuilt.v.sha256)
fi

# ---- STA (100 ns across 5 GF180D corners)
if [ "$mode" = check ]; then
  sta/run.sh --request "$S/sta-100ns.json" --report "$S/sta-100ns.report.json" --check \
    --expect-def "$L/efuse_otp_ctrl.def"
else
  sta_report=$tmp/sta-100ns.report.json
  sta/run.sh --request "$S/sta-100ns.json" --report "$sta_report" --expect-def "$L/efuse_otp_ctrl.def"
  mv "$sta_report" "$S/sta-100ns.report.json"
fi

# ---- functional & mutation bench
if [ "$mode" = check ]; then
  python3 -I "$F/verify_8x8.py" --check
else
  python3 -I "$F/verify_8x8.py"
fi

echo "8 x 8 controller variant ($mode): synthesis, place and route, STA, functional and mutation all gated"
