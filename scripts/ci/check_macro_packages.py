#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Hermetic stdlib-only check binding published hard-macro packages to their
source streams, schematic netlists, view digests, LEF SIZE, and signoff summary.

Checks both published hard-macro packages:
  * layout/variant-8x8/macro (8 x 8 = 64 bits, AW = 6)
  * layout/macro-32x8        (32 x 8 = 256 bits, AW = 8)
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

PACKAGES = (
    {
        "dir": "layout/variant-8x8/macro",
        "source_gds": "layout/variant-8x8/efuse_otp_array.gds",
        "source_spice": "design/variant-8x8/efuse_otp_array.spice",
        "ctrl_gds": "layout/variant-8x8/efuse_otp_ctrl.gds",
        "rows": 8,
        "cols": 8,
    },
    {
        "dir": "layout/macro-32x8",
        "source_gds": "layout/efuse_otp_array.gds",
        "source_spice": "design/efuse_otp_array.spice",
        "ctrl_gds": "layout/efuse_otp_ctrl.gds",
        "rows": 32,
        "cols": 8,
    },
)

SIZE_RE = re.compile(r"^\s*SIZE\s+([0-9.]+)\s+BY\s+([0-9.]+)\s*;", re.MULTILINE)
SIDECAR_RE = re.compile(r"^([0-9a-f]{64})\s+\*?(\S+)\n?$")


def sha256_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(root: Path, packages=PACKAGES) -> tuple[list[str], list[str]]:
    root = Path(root)
    problems: list[str] = []
    checked: list[str] = []

    for pkg in packages:
        pdir = root / pkg["dir"]
        mpath = pdir / "manifest.json"
        if not mpath.is_file():
            problems.append(f"{pkg['dir']}/manifest.json: missing")
            continue
        try:
            manifest = json.loads(mpath.read_text())
        except (OSError, ValueError) as exc:
            problems.append(f"{pkg['dir']}/manifest.json: unparseable ({exc})")
            continue

        exp_rows, exp_cols = pkg["rows"], pkg["cols"]
        if (manifest.get("rows"), manifest.get("cols")) != (exp_rows, exp_cols):
            problems.append(
                f"{pkg['dir']}/manifest.json: shape ({manifest.get('rows')}, {manifest.get('cols')}) "
                f"!= ({exp_rows}, {exp_cols})"
            )
        if manifest.get("origin_um") != [0.0, 0.0] or manifest.get("dbu_um") != 0.001:
            problems.append(f"{pkg['dir']}/manifest.json: origin_um must be [0.0, 0.0] and dbu_um 0.001")

        for key, rel in (("source_gds_sha256", pkg["source_gds"]), ("source_spice_sha256", pkg["source_spice"])):
            src = root / rel
            if not src.is_file():
                problems.append(f"{rel}: missing source referenced by {pkg['dir']}/manifest.json")
            elif sha256_bytes(src) != manifest.get(key):
                problems.append(f"{pkg['dir']}/manifest.json: {key} does not match {rel}")
            else:
                checked.append(f"{pkg['dir']}/manifest.json -> {rel}")

        views = manifest.get("views", {})
        for vkey in ("gds", "lef", "lib", "verilog", "spice"):
            vinfo = views.get(vkey)
            if not isinstance(vinfo, dict) or "file" not in vinfo or "sha256" not in vinfo:
                problems.append(f"{pkg['dir']}/manifest.json: missing views.{vkey}")
                continue
            vfile = pdir / vinfo["file"]
            if not vfile.is_file():
                problems.append(f"{pkg['dir']}/{vinfo['file']}: missing view")
                continue
            actual = sha256_bytes(vfile)
            if actual != vinfo["sha256"]:
                problems.append(
                    f"{pkg['dir']}/{vinfo['file']}: sha256 {actual} != manifest {vinfo['sha256']}"
                )
            else:
                checked.append(f"{pkg['dir']}/manifest.json -> {pkg['dir']}/{vinfo['file']}")

        sidecar = pdir / "efuse_otp_array.gds.sha256"
        gds_info = views.get("gds", {})
        if not sidecar.is_file():
            problems.append(f"{pkg['dir']}/efuse_otp_array.gds.sha256: missing sidecar")
        else:
            m = SIDECAR_RE.match(sidecar.read_text())
            if not m or m.group(2) != "efuse_otp_array.gds" or m.group(1) != gds_info.get("sha256"):
                problems.append(f"{pkg['dir']}/efuse_otp_array.gds.sha256: digest mismatch")

        lef_file = pdir / "efuse_otp_array.lef"
        if lef_file.is_file():
            sm = SIZE_RE.search(lef_file.read_text())
            if not sm:
                problems.append(f"{pkg['dir']}/efuse_otp_array.lef: missing SIZE statement")
            else:
                lw, lh = float(sm.group(1)), float(sm.group(2))
                if abs(lw - float(manifest.get("width_um", -1))) > 1e-6 or abs(lh - float(manifest.get("height_um", -1))) > 1e-6:
                    problems.append(
                        f"{pkg['dir']}/efuse_otp_array.lef: SIZE {lw} BY {lh} != manifest "
                        f"{manifest.get('width_um')} x {manifest.get('height_um')}"
                    )

        for ctrl_view in ("efuse_otp_ctrl.lef", "efuse_otp_ctrl.lib", "efuse_otp_ctrl.v"):
            cpath = pdir / ctrl_view
            if not cpath.is_file():
                problems.append(f"{pkg['dir']}/{ctrl_view}: missing controller view")
            else:
                checked.append(f"{pkg['dir']}/{ctrl_view}")

        sv = manifest.get("signoff_verification", {})
        drc_ok = sv.get("foundry_drc_gf180mcuD_11K", {}).get("status") == "clean"
        drc_zero = sv.get("foundry_drc_gf180mcuD_11K", {}).get("violations") == 0
        flvs_ok = sv.get("foundry_lvs_gf180mcu", {}).get("status") == "match"
        klvs_ok = sv.get("klt_anchored_pin_lvs", {}).get("status") == "match"
        if not (drc_ok and drc_zero and flvs_ok and klvs_ok):
            problems.append(f"{pkg['dir']}/manifest.json: incomplete signoff_verification verdict")

    return problems, checked


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    args = ap.parse_args(argv)
    problems, checked = check(Path(args.root))
    for p in problems:
        print(f"FAIL: {p}")
    if problems:
        return 1
    for item in checked:
        print(item)
    print(f"OK: {len(checked)} hard-macro package view bindings verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
