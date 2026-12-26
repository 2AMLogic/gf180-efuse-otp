#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic LibreLane / OpenROAD hard-macro packager and signoff verifier for `efuse_otp_array`.

Packages a generated `efuse_otp_array.gds` + `efuse_otp_array.spice` (`ROWS x COLS`, e.g.
64-bit `8 x 8` statistical variant or 256-bit `32 x 8` target) into an origin-normalized
`(0, 0) -> (W, H)` GF180MCU-D (5LM, 11K Metal5) hard macro with track-aligned perimeter
pins and complete digital/mixed-signal integration views:

  - `efuse_otp_array.gds` (+ `.gds.sha256`) : Origin-normalized `(0,0)` deterministic GDSII (`dbu = 0.001 um`)
  - `efuse_otp_array.lef`                   : LEF 5.8 (`CLASS BLOCK`, perimeter `PIN` ports & exact complement `OBS`)
  - `efuse_otp_array.lib`                   : Liberty timing & power view (`gf180mcu_fd_sc_mcu7t5v0` units, `VDD`/`VSS`)
  - `efuse_otp_array.v`                     : Verilog blackbox stub (`USE_POWER_PINS`: `VDD`, `VPROG`, `VSS`)
  - `efuse_otp_array.spice`                 : CDL/SPICE hierarchical subcircuit view (`VDD`, `VPROG`, `VSS`, `efuse` + MOS + `ppolyf_u`)
  - `manifest.json`                         : Provenance, dimensions, SHA-256 digests, pin map, and DRC/LVS verification summary
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import klayout.db as kdb

MACRO = "efuse_otp_array"
CORE_CELL = "efuse_otp_array_core"
SITE_W_UM = 0.56
SITE_H_UM = 3.92
TRACK_PITCH_UM = 0.56
TRACK_OFFSET_UM = 0.28

SHIFT_X_UM = 28.000
SHIFT_Y_UM = 130.000
STEP_X_UM = 135.140  # the array's column pitch (efuse_coldrv array); check_pitches reads it back
STEP_Y_UM = 21.920  # the array's row pitch (efuse_row array)

METAL_BY_LEVEL = {1: "Metal1", 2: "Metal2", 3: "Metal3", 4: "Metal4", 5: "Metal5"}
LAYER_MAP = {
    "Metal1": (34, 0),
    "Via1": (35, 0),
    "Metal2": (36, 0),
    "Via2": (38, 0),
    "Metal3": (42, 0),
    "Via3": (40, 0),
    "Metal4": (46, 0),
    "Via4": (41, 0),
    "Metal5": (81, 0),
}
LABEL_MAP = {
    "Metal1": (34, 10),
    "Metal2": (36, 10),
    "Metal3": (42, 10),
    "Metal4": (46, 10),
    "Metal5": (81, 10),
}
DUMMY_METALS = [34, 36, 42, 46, 81]
PLFUSE_LAYER = (125, 5)
PMNDMY_LAYER = (152, 5)
PMNDMY_PAD_UM = 0.410  # 1.260 x 0.180 um PLFUSE -> 2.080 x 1.000 um PMNDMY (>= 0.800 um DE.2)
PG_PORT_WIDTH_UM = 1.600  # < 1.860 um V4.2b 4x4 threshold (<= 3 Via4 rows at 0.520 um pitch)


def snap_track(coord_um: float) -> float:
    idx = round((coord_um - TRACK_OFFSET_UM) / TRACK_PITCH_UM)
    return round(TRACK_OFFSET_UM + idx * TRACK_PITCH_UM, 3)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_array_shape(spice_path: Path) -> tuple[int, int]:
    text = spice_path.read_text()
    rows = 1 + max(int(m.group(1)) for m in re.finditer(r"\brow_sel\[(\d+)\]", text))
    cols = 1 + max(int(m.group(1)) for m in re.finditer(r"\bcol_sel\[(\d+)\]", text))
    return rows, cols


def convert_xschem_to_cdl_lvs_spice(spice_path: Path, rows: int, cols: int) -> str:
    """Convert xschem `efuse_otp_array.spice` into a clean hierarchical CDL/SPICE netlist
    for Foundry KLayout `gf180mcu.lvs` (uncommented top `.subckt efuse_otp_array`, external
    rails renamed `VDD`, `VPROG`, `VSS`, native `M...` MOSFETs, `R... ppolyf_u`, and `R... efuse`).
    """
    raw_lines = spice_path.read_text().splitlines()
    joined: list[str] = []
    for line in raw_lines:
        if line.startswith("+") and joined:
            joined[-1] += " " + line[1:].strip()
        elif line.startswith("*+") and joined:
            joined[-1] += " " + line[2:].strip()
        else:
            joined.append(line)

    out: list[str] = [
        f"* {MACRO}.spice — Hierarchical CDL/LVS reference netlist ({rows} x {cols} = {rows * cols} bits)",
        f"* Derived deterministically from {spice_path.name} (sha256: {sha256_file(spice_path)})",
        "",
    ]

    # Parse leaf `.subckt ... .ends` blocks first so leaves precede top `.subckt`
    idx = 0
    subckt_blocks: list[list[str]] = []
    top_instances: list[str] = []
    in_commented_top = False

    while idx < len(joined):
        s = joined[idx].strip()
        if s.startswith("**.subckt efuse_otp_array"):
            in_commented_top = True
            idx += 1
            continue
        if s == "**.ends":
            in_commented_top = False
            idx += 1
            continue
        if in_commented_top:
            if not s.startswith("*") and s:
                top_instances.append(s)
            idx += 1
            continue
        if s.startswith(".subckt "):
            blk = [s]
            idx += 1
            while idx < len(joined):
                s2 = joined[idx].strip()
                blk.append(s2)
                idx += 1
                if s2.startswith(".ends"):
                    break
            subckt_blocks.append(blk)
            continue
        idx += 1

    def convert_stmt(stmt: str, *, rename_top_supplies: bool = False) -> list[str]:
        if not stmt or stmt.startswith("*"):
            return []
        toks = stmt.split()
        if rename_top_supplies:
            supply_map = {"vdd33": "VDD", "vprog": "VPROG", "vss": "VSS"}
            toks = [supply_map.get(t, t) for t in toks]
        head = toks[0]

        if head.startswith("XM"):
            # XMname d g s b model L=... W=... ... m=N
            m_name = "M" + head[2:]
            d, g, s_node, b_node, model = toks[1:6]
            params = {}
            for tok in toks[6:]:
                if "=" in tok and "'" not in tok:
                    k, v = tok.split("=", 1)
                    params[k.lower()] = v
            l_val = params["l"]
            w_val = params["w"]
            mult = int(float(params.get("m", "1")))
            if mult == 1:
                return [f"{m_name} {d} {g} {s_node} {b_node} {model} L={l_val} W={w_val}"]
            return [
                f"{m_name}_{mi} {d} {g} {s_node} {b_node} {model} L={l_val} W={w_val}"
                for mi in range(mult)
            ]

        if head.startswith("XR"):
            # XRb n1 n2 bulk ppolyf_u r_width=... r_length=... m=1
            r_name = "R" + head[2:]
            n1, n2, bulk, model = toks[1:5]
            params = {}
            for tok in toks[5:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    params[k.lower()] = v
            rw = params["r_width"]
            rl = params["r_length"]
            return [f"{r_name} {n1} {n2} {bulk} {model} W={rw} L={rl}"]

        if head == "XXf":
            # XXf bl n efuse pblow=0 -> 2-terminal efuse resistor recognized by gf180mcu.lvs
            n1, n2 = toks[1], toks[2]
            return [f"Rf {n1} {n2} efuse R=200"]

        if head == "XXsel":
            d, g, s_node, b_node, model = toks[1:6]
            params = {tok.split("=", 1)[0].lower(): tok.split("=", 1)[1] for tok in toks[6:] if "=" in tok and "'" not in tok}
            return [f"Msel {d} {g} {s_node} {b_node} {model} L={params['l']} W={params['w']}"]

        return [" ".join(toks)]

    # Order leaf subcircuits before callers (efuse_ls, efuse_comp, efuse_bitcell -> rowdrv, coldrv, row, sense)
    order_key = {
        "efuse_ls": 0,
        "efuse_comp": 1,
        "efuse_bitcell": 2,
        "efuse_rowdrv": 3,
        "efuse_coldrv": 4,
        "efuse_row": 5,
        "efuse_sense": 6,
    }
    subckt_blocks.sort(key=lambda b: order_key.get(b[0].split()[1], 99))

    for blk in subckt_blocks:
        out.append(blk[0])
        for line in blk[1:-1]:
            out.extend(convert_stmt(line))
        out.append(".ends")
        out.append("")

    # Top-level `.subckt efuse_otp_array`
    row_pins = " ".join(f"row_sel[{r}]" for r in range(rows - 1, -1, -1))
    col_pins = " ".join(f"col_sel[{c}]" for c in range(cols - 1, -1, -1))
    top_pins = f"{row_pins} {col_pins} prog_strobe sense_en clk sense_out VDD VPROG VSS"
    out.append(f".subckt {MACRO} {top_pins}")
    for inst_stmt in top_instances:
        out.extend(convert_stmt(inst_stmt, rename_top_supplies=True))
    out.append(".ends")
    out.append("")
    return "\n".join(out)


def check_pitches(top: kdb.Cell, rows: int, cols: int) -> None:
    """Check the physical row and column placements against the SPICE shape
    and collar pitch. Expand both array and individual references so the
    check is independent of GDS instance encoding and order.

    Origins must form a single line at the expected +X (columns) or +Y (rows)
    step. A dimension of one still requires exactly one physical instance.
    """
    dbu = top.layout().dbu
    for name, count, step_x, step_y in (("efuse_coldrv", cols, STEP_X_UM, 0.0),
                                       ("efuse_row", rows, 0.0, STEP_Y_UM)):
        refs = [i for i in top.each_inst() if i.cell.name == name]
        actual_count = sum(i.size() for i in refs)
        if actual_count != count:
            raise ValueError(f"{name} has {actual_count} physical instances, expected {count} from SPICE")

        origins = sorted((t.disp.x, t.disp.y) for i in refs for t in i.cell_inst.each_cplx_trans())
        dx, dy = round(step_x / dbu), round(step_y / dbu)
        x0, y0 = origins[0]
        for n, (x, y) in enumerate(origins):
            if (x - x0, y - y0) != (n * dx, n * dy):
                raise ValueError(f"{name} has unexpected instance displacement at index {n}: "
                                 f"({(x - x0) * dbu:g}, {(y - y0) * dbu:g}) um from the first, "
                                 f"expected ({n * step_x:g}, {n * step_y:g}) um "
                                 f"at pitch ({step_x}, {step_y}) um")


def _insert_box(cell: kdb.Cell, li: int, dbu: float, x0: float, y0: float, x1: float, y1: float) -> None:
    cell.shapes(li).insert(kdb.DBox(round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)).to_itype(dbu))


def _insert_label(cell: kdb.Cell, li: int, dbu: float, text: str, x: float, y: float) -> None:
    pt = kdb.DPoint(round(x, 3), round(y, 3)).to_itype(dbu)
    cell.shapes(li).insert(kdb.Text(text, kdb.Trans(pt.x, pt.y)))


def _insert_via_stack(
    cell: kdb.Cell,
    ly: kdb.Layout,
    low_lvl: int,
    high_lvl: int,
    cx: float,
    cy: float,
    *,
    nx: int = 1,
    ny: int = 1,
    pitch: float = 0.64,
    existing_low: bool = False,
) -> None:
    dbu = ly.dbu
    metal_names = {1: "Metal1", 2: "Metal2", 3: "Metal3", 4: "Metal4", 5: "Metal5"}
    via_names = {1: "Via1", 2: "Via2", 3: "Via3", 4: "Via4"}
    dx = (nx - 1) * pitch / 2.0
    dy = (ny - 1) * pitch / 2.0
    for lvl in range(low_lvl, high_lvl + 1):
        if lvl == low_lvl and existing_low:
            continue
        pad_h = 0.45 if lvl == 5 else 0.25
        li = ly.layer(*LAYER_MAP[metal_names[lvl]])
        _insert_box(cell, li, dbu, cx - dx - pad_h, cy - dy - pad_h, cx + dx + pad_h, cy + dy + pad_h)
    for lvl in range(low_lvl, high_lvl):
        li_v = ly.layer(*LAYER_MAP[via_names[lvl]])
        for ix in range(nx):
            for iy in range(ny):
                vx = cx - dx + ix * pitch
                vy = cy - dy + iy * pitch
                _insert_box(cell, li_v, dbu, vx - 0.13, vy - 0.13, vx + 0.13, vy + 0.13)


VIA_CUT_UM = 0.26  # the deck's fixed via3/via4 square (gf180mcu 7.14)


def require_metal_under(cell: kdb.Cell, li: int, cx: float, cy: float, what: str) -> None:
    """Refuse a tap onto existing metal whose via would hang off that metal.
    The tap coordinates are stated for the array as routed; when a re-route
    moves a lane (#581: the col_sel lanes stepped 0.03 um west) a via set on
    the old coordinate leaves the lane by that much, which the deck reports
    far downstream as a via-rule marker with no name for its cause."""
    dbu = cell.layout().dbu
    half = VIA_CUT_UM / 2
    need = kdb.Region(kdb.DBox(cx - half, cy - half, cx + half, cy + half).to_itype(dbu))
    if (need - kdb.Region(cell.begin_shapes_rec(li)).merged()).count():
        raise ValueError(f"{what}: its tap at ({cx}, {cy}) is not wholly on the array's metal "
                         f"layer {cell.layout().get_info(li)}; the access coordinate is stale")


def build_macro_package(raw_gds: Path, raw_spice: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, cols = parse_array_shape(raw_spice)

    ly = kdb.Layout()
    ly.read(str(raw_gds))
    dbu = ly.dbu
    if abs(dbu - 0.001) > 1e-9:
        raise ValueError(f"Expected 0.001 um DBU in {raw_gds}, got {dbu}")

    top = ly.cell(MACRO)
    if top is None:
        raise ValueError(f"Top cell {MACRO} not found in {raw_gds}")
    # Assert 0 passivation / Pad (37/0) shapes, before anything is drawn on
    # the stream: a forbidden layer is refused however incomplete the rest is.
    li_pad = ly.find_layer(37, 0)
    if li_pad is not None and not kdb.Region(top.begin_shapes_rec(li_pad)).is_empty():
        raise RuntimeError("Hard macro contains forbidden Pad/passivation (37/0) shapes")
    check_pitches(top, rows, cols)

    # Disambiguate `density_fill` subcell name so multi-macro chip integration never collides
    fill_cell = ly.cell("density_fill")
    if fill_cell is not None:
        fill_cell.name = f"{MACRO}__density_fill"

    # Remove internal probe texts on `efuse_otp_array` so only true perimeter macro pins carry top-level labels
    for _, lpair in LABEL_MAP.items():
        li_lbl = ly.find_layer(*lpair)
        if li_lbl is not None:
            for s in list(top.shapes(li_lbl).each()):
                if s.is_text():
                    top.shapes(li_lbl).erase(s)

    cbb = top.dbbox()
    w_macro = round(math.ceil((cbb.right + SHIFT_X_UM + 19.0) / SITE_W_UM) * SITE_W_UM, 3)
    h_macro = round(math.ceil((cbb.top + SHIFT_Y_UM + 18.0) / SITE_H_UM) * SITE_H_UM, 3)

    # Shift top-level shapes & instance placements in-place by (+SHIFT_X_UM, +SHIFT_Y_UM),
    # preserving the exact 1-level subcircuit hierarchy (`efuse_row`, `efuse_rowdrv`, `efuse_coldrv`, `efuse_sense`)!
    top.transform(kdb.Trans(round(SHIFT_X_UM / dbu), round(SHIFT_Y_UM / dbu)))

    li_m3 = ly.layer(*LAYER_MAP["Metal3"])
    li_m4 = ly.layer(*LAYER_MAP["Metal4"])
    li_m5 = ly.layer(*LAYER_MAP["Metal5"])
    li_m3_lbl = ly.layer(*LABEL_MAP["Metal3"])
    li_m4_lbl = ly.layer(*LABEL_MAP["Metal4"])
    li_m5_lbl = ly.layer(*LABEL_MAP["Metal5"])

    # Capture pre-collar M4 geometry for overlap assertion and track pre-collar shapes for dummy pruning
    core_m4_global = kdb.Region(top.begin_shapes_rec(li_m4))
    pre_collar_metal = {mnum: kdb.Region(top.shapes(ly.layer(mnum, 0))) for mnum in DUMMY_METALS}

    # PR boundary (0/0)
    _insert_box(top, ly.layer(0, 0), dbu, 0.0, 0.0, w_macro, h_macro)

    pins: list[dict] = []

    # 1. West perimeter pins: `row_sel[0 .. rows-1]` on Metal3 (horizontal preferred routing layer)
    for r in range(rows):
        tap_x = round(SHIFT_X_UM - 17.220, 3)  # 10.780 um
        tap_y = round(SHIFT_Y_UM + 9.000 + r * STEP_Y_UM, 3)
        pin_y = snap_track(tap_y)
        require_metal_under(top, li_m3, tap_x, tap_y, f"row_sel[{r}]")
        # Rise from core M3(-17.22, 9 + r*21.92) -> M5, escape West over M4 vdd33 rail to x = 2.400
        _insert_via_stack(top, ly, 3, 5, tap_x, tap_y, nx=1, ny=1, existing_low=True)
        y_lo = min(tap_y, pin_y) - 0.600
        y_hi = max(tap_y, pin_y) + 0.600
        _insert_box(top, li_m5, dbu, 1.800, y_lo, tap_x + 0.600, y_hi)
        _insert_via_stack(top, ly, 3, 5, 2.400, pin_y, nx=1, ny=2)
        rect = (0.000, round(pin_y - 0.560, 3), 3.200, round(pin_y + 0.560, 3))
        _insert_box(top, li_m3, dbu, *rect)
        pname = f"row_sel[{r}]"
        _insert_label(top, li_m3_lbl, dbu, pname, 0.500, pin_y)
        pins.append(
            {
                "name": pname,
                "direction": "INPUT",
                "use": "SIGNAL",
                "ports": [("Metal3", rect)],
                "antenna_gate_um2": 3.640,
                "antenna_diff_um2": 0.0,
            }
        )

    # 2. South perimeter pins: `col_sel[0 .. cols-1]`, `clk`, `prog_strobe`, `sense_en`, `sense_out` on Metal4
    south_specs: list[tuple[str, str, int, float, float, float, float]] = []
    for k in range(cols):
        c = cols - 1 - k
        # the column's col_sel Metal3 lane, 0.30 um wide, centred 36.28 um east of the column origin
        south_specs.append((f"col_sel[{c}]", "INPUT", 3, round(36.280 + k * STEP_X_UM, 3), -22.000, 2.240, 0.0))
    south_specs.extend(
        [
            ("clk", "INPUT", 3, 76.200, -54.000, 1.120, 0.0),
            ("prog_strobe", "INPUT", 4, 87.000, -15.000, cols * 1.120, 0.0),
            ("sense_en", "INPUT", 4, 94.000, -18.000, cols * 1.120 + 4.760, 0.0),
            ("sense_out", "OUTPUT", 3, 138.210, -54.000, 1.400, 2.520),
        ]
    )
    south_specs.sort(key=lambda item: item[3])

    for pname, pdir, tap_lvl, lx, ly_c, gate_area, diff_area in south_specs:
        tap_x = round(SHIFT_X_UM + lx, 3)
        tap_y = round(SHIFT_Y_UM + ly_c, 3)
        pin_x = snap_track(tap_x)
        require_metal_under(top, ly.layer(*LAYER_MAP[METAL_BY_LEVEL[tap_lvl]]), tap_x, tap_y, pname)
        _insert_via_stack(top, ly, tap_lvl, 5, tap_x, tap_y, nx=1, ny=1, existing_low=True)
        x_lo = min(tap_x, pin_x) - 0.600
        x_hi = max(tap_x, pin_x) + 0.600
        _insert_box(top, li_m5, dbu, x_lo, 1.800, x_hi, tap_y + 0.600)
        _insert_via_stack(top, ly, 4, 5, pin_x, 2.400, nx=2, ny=1)
        rect = (round(pin_x - 0.560, 3), 0.000, round(pin_x + 0.560, 3), 3.200)
        _insert_box(top, li_m4, dbu, *rect)
        _insert_label(top, li_m4_lbl, dbu, pname, pin_x, 0.500)
        pins.append(
            {
                "name": pname,
                "direction": pdir,
                "use": "SIGNAL",
                "ports": [("Metal4", rect)],
                "antenna_gate_um2": round(gate_area, 3),
                "antenna_diff_um2": round(diff_area, 3),
            }
        )

    # 3. Power & High-Current Program Supply Straps (`VDD`, `VSS`, `VPROG`)
    # All three horizontal buses stay strictly on `Metal4` (zero crossing):
    #   vdd33 (`VDD`): South y=[8.000, 12.000], North y=[h_macro-13.000, h_macro-9.000]
    #   vprog (`VPROG`): South y=[14.000, 38.000] spanning full macro width x=[0.000, w_macro]
    #   vss   (`VSS`): South y=[40.000, 64.000], North y=[h_macro-6.000, h_macro-2.000]
    # East vertical `VDD` and `VSS` distribution straps run on `Metal5` in the clear East collar (`x > cbb.right + SHIFT_X_UM`).
    vdd_east_x0, vdd_east_x1 = round(w_macro - 16.000, 3), round(w_macro - 11.000, 3)
    vss_east_x0, vss_east_x1 = round(w_macro - 8.000, 3), round(w_macro - 3.000, 3)
    vdd_north_y0, vdd_north_y1 = round(h_macro - 13.000, 3), round(h_macro - 9.000, 3)
    vss_north_y0, vss_north_y1 = round(h_macro - 6.000, 3), round(h_macro - 2.000, 3)

    core_vdd_bus_x1 = round(SHIFT_X_UM + (cols - 1) * STEP_X_UM + 110.600, 3)
    core_vp_bus_x1 = round(SHIFT_X_UM + (cols - 1) * STEP_X_UM + 70.000, 3)
    core_vss_bus_x1 = round(SHIFT_X_UM + (cols - 1) * STEP_X_UM + 34.000, 3)

    for chk_name, x0, y0, x1, y1 in [
        ("VDD south ext", core_vdd_bus_x1 + 0.01, 8.0, vdd_east_x1, 12.0),
        ("VSS south ext", core_vss_bus_x1 + 0.01, 40.0, vss_east_x1, 64.0),
        ("VPROG west ext", 0.0, 14.0, SHIFT_X_UM - 10.590 - 0.01, 38.0),
        ("VPROG east ext", core_vp_bus_x1 + 0.01, 14.0, w_macro, 38.0),
    ]:
        if not (core_m4_global & kdb.Region(kdb.DBox(x0, y0, x1, y1).to_itype(dbu))).is_empty():
            raise RuntimeError(f"Unexpected core M4 overlap in {chk_name}: [{x0},{y0}]..[{x1},{y1}]")

    li_v4 = ly.layer(*LAYER_MAP["Via4"])

    def _via4_array(cx: float, cy: float, nx: int, ny: int) -> None:
        dx = (nx - 1) * 0.640 / 2.0
        dy = (ny - 1) * 0.640 / 2.0
        for ix in range(nx):
            for iy in range(ny):
                vx = round(cx - dx + ix * 0.640, 3)
                vy = round(cy - dy + iy * 0.640, 3)
                _insert_box(top, li_v4, dbu, vx - 0.130, vy - 0.130, vx + 0.130, vy + 0.130)

    # VDD: South M4 extension + North M4 bar + East full-height M5 strap (bridging over VPROG & VSS M4 cleanly)
    _insert_box(top, li_m4, dbu, core_vdd_bus_x1 - 2.000, 8.000, vdd_east_x1, 12.000)
    vdd_north_rect = (16.000, vdd_north_y0, vdd_east_x1, vdd_north_y1)
    _insert_box(top, li_m4, dbu, *vdd_north_rect)
    vdd_east_m5_rect = (vdd_east_x0, 8.000, vdd_east_x1, vdd_north_y1)
    _insert_box(top, li_m5, dbu, *vdd_east_m5_rect)
    vdd_east_cx = round((vdd_east_x0 + vdd_east_x1) / 2.0, 3)
    _via4_array(vdd_east_cx, 10.000, 6, 4)
    _via4_array(vdd_east_cx, round((vdd_north_y0 + vdd_north_y1) / 2.0, 3), 6, 4)
    _insert_label(top, li_m4_lbl, dbu, "VDD", 20.000, round((vdd_north_y0 + vdd_north_y1) / 2.0, 3))

    # VSS: South M4 extension + North M4 bar + West M4 tie + East full-height M5 strap
    _insert_box(top, li_m4, dbu, core_vss_bus_x1 - 2.000, 40.000, vss_east_x1, 64.000)
    vss_north_rect = (11.910, vss_north_y0, vss_east_x1, vss_north_y1)
    _insert_box(top, li_m4, dbu, *vss_north_rect)
    west_vss_top = round(SHIFT_Y_UM + (rows - 1) * STEP_Y_UM + 10.0, 3)
    _insert_box(top, li_m4, dbu, 11.910, west_vss_top, 13.910, vss_north_y1)
    vss_east_m5_rect = (vss_east_x0, 40.000, vss_east_x1, vss_north_y1)
    _insert_box(top, li_m5, dbu, *vss_east_m5_rect)
    vss_east_cx = round((vss_east_x0 + vss_east_x1) / 2.0, 3)
    _via4_array(vss_east_cx, 52.000, 6, 12)
    _via4_array(vss_east_cx, round((vss_north_y0 + vss_north_y1) / 2.0, 3), 6, 4)
    _insert_label(top, li_m4_lbl, dbu, "VSS", 20.000, round((vss_north_y0 + vss_north_y1) / 2.0, 3))

    # VPROG: 24 um solid M4 bus extended cleanly to BOTH West (x=0..6) and East (x=w_macro-2.5..w_macro) boundaries!
    # Note East M5 straps for VDD/VSS sit on M5 above, so M4 VPROG passes cleanly underneath to x = w_macro!
    vprog_west_rect = (0.000, 14.000, 6.000, 38.000)
    vprog_east_rect = (round(w_macro - 2.500, 3), 14.000, w_macro, 38.000)
    _insert_box(top, li_m4, dbu, 0.000, 14.000, SHIFT_X_UM + 2.000, 38.000)
    _insert_box(top, li_m4, dbu, core_vp_bus_x1 - 2.000, 14.000, w_macro, 38.000)
    _insert_label(top, li_m4_lbl, dbu, "VPROG", 1.000, 26.000)

    # Expose centered 1.600 um (< 1.860 um V4.2b 4x4 threshold) PG LEF PORT strips >= 5.0 um clear
    # of all internal corner Via4 arrays so OpenROAD pdngen connects cleanly in any orientation (N/E)
    # without generating >= 4x4 0.26 um-spaced Via4 arrays or overlapping internal corner Via4 cuts.
    pg_north_x0 = 20.000
    pg_north_x1 = round(vdd_east_x0 - 5.000, 3)
    pg_east_y0 = 64.000
    pg_east_y1 = round(vdd_north_y0 - 5.000, 3)
    m4_pg_pad = round((4.000 - PG_PORT_WIDTH_UM) / 2.0, 3)
    m5_pg_pad = round((5.000 - PG_PORT_WIDTH_UM) / 2.0, 3)
    vdd_north_port = (pg_north_x0, round(vdd_north_y0 + m4_pg_pad, 3), pg_north_x1, round(vdd_north_y1 - m4_pg_pad, 3))
    vdd_east_port = (round(vdd_east_x0 + m5_pg_pad, 3), pg_east_y0, round(vdd_east_x1 - m5_pg_pad, 3), pg_east_y1)
    vss_north_port = (pg_north_x0, round(vss_north_y0 + m4_pg_pad, 3), pg_north_x1, round(vss_north_y1 - m4_pg_pad, 3))
    vss_east_port = (round(vss_east_x0 + m5_pg_pad, 3), pg_east_y0, round(vss_east_x1 - m5_pg_pad, 3), pg_east_y1)

    pins.extend(
        [
            {
                "name": "VPROG",
                "direction": "INOUT",
                "use": "SIGNAL",
                "ports": [
                    ("Metal4", vprog_west_rect),
                    ("Metal4", vprog_east_rect),
                ],
                "antenna_gate_um2": 42.000,
                "antenna_diff_um2": round(cols * 54.0, 3),
            },
            {
                "name": "VDD",
                "direction": "INOUT",
                "use": "POWER",
                "ports": [("Metal4", vdd_north_port), ("Metal5", vdd_east_port)],
                "antenna_gate_um2": 0.0,
                "antenna_diff_um2": 0.0,
            },
            {
                "name": "VSS",
                "direction": "INOUT",
                "use": "GROUND",
                "ports": [("Metal4", vss_north_port), ("Metal5", vss_east_port)],
                "antenna_gate_um2": 0.0,
                "antenna_diff_um2": 0.0,
            },
        ]
    )

    # Emit PMNDMY (152/5) dummy-fill exclusion over every PLFUSE (125/5) link so chip-level
    # KLayout.Filler (`fill_poly2.rb` 8 um keep-out, `fill_metal.rb` 6 um keep-out even under
    # `Metal2_ignore_active: true`) never places dummy Poly2 or Metal1..Metal5 over eFuse links
    # (preventing EF.18 / EF.19 after precheck merges */4 -> */0), while keeping Magic DRC clean.
    li_plfuse = ly.find_layer(*PLFUSE_LAYER)
    pmndmy_global = kdb.Region()
    if li_plfuse is not None:
        plfuse_reg = kdb.Region(top.begin_shapes_rec(li_plfuse))
        if not plfuse_reg.is_empty():
            pmndmy_global = plfuse_reg.sized(round(PMNDMY_PAD_UM / dbu))
            pmndmy_global.merge()
            li_pmndmy = ly.layer(*PMNDMY_LAYER)
            for bb in sorted(
                (poly.bbox() for poly in pmndmy_global.each()),
                key=lambda b: (b.bottom, b.left, b.top, b.right),
            ):
                top.shapes(li_pmndmy).insert(bb)

    # Prune any inner dummy-metal tiles within 2.05 um (DM.n.3 = 2.0 um) of new collar routes
    # or within 6.05 um (DM.n.8 = 6.0 um) of PMNDMY, and any inner dummy-poly2 cover tiles
    # within 8.05 um (DPF.19 = 8.0 um) of PMNDMY.
    if fill_cell is not None:
        fill_inst = next(i for i in top.each_inst() if i.cell.name == fill_cell.name)
        to_fill_local = fill_inst.trans.inverted()
        pmndmy_local = pmndmy_global.transformed(to_fill_local)
        for mnum in DUMMY_METALS:
            collar_routes = (kdb.Region(top.shapes(ly.layer(mnum, 0))) - pre_collar_metal[mnum]).transformed(to_fill_local)
            exclude = kdb.Region()
            if not collar_routes.is_empty():
                exclude += collar_routes.sized(round(2.050 / dbu))
            if not pmndmy_local.is_empty():
                exclude += pmndmy_local.sized(round(6.050 / dbu))
            if exclude.is_empty():
                continue
            dshapes = fill_cell.shapes(ly.layer(mnum, 4))
            kept = kdb.Region(dshapes).not_interacting(exclude)
            dshapes.clear()
            dshapes.insert(kept)
        if not pmndmy_local.is_empty() and ly.find_layer(30, 4) is not None:
            p2_shapes = fill_cell.shapes(ly.layer(30, 4))
            kept_p2 = kdb.Region(p2_shapes).not_interacting(pmndmy_local.sized(round(8.050 / dbu)))
            p2_shapes.clear()
            p2_shapes.insert(kept_p2)

        # Fill expanded collar margins with 5.0 x 5.0 um COMP_Dummy (22/4) squares at 8.0 um pitch
        # (>= 4.0 um inside macro boundary, satisfying all DCF.* halos against any abutting neighbor)
        # so open_pdks 90e033b's standalone DCF.1a (20 um unfilled COMP window check) is 0 too.
        def _merged_reg(lnum: int, dt: int) -> kdb.Region:
            li_tmp = ly.find_layer(lnum, dt)
            return kdb.Region(top.begin_shapes_rec(li_tmp)).merged() if li_tmp is not None else kdb.Region()

        um = lambda val: round(val / dbu)
        nwell_r, dnwell_r, lvpwell_r, dualgate_r = (
            _merged_reg(21, 0),
            _merged_reg(12, 0),
            _merged_reg(204, 0),
            _merged_reg(55, 0),
        )
        comp_blocker = (
            _merged_reg(22, 0).sized(um(3.5))
            + _merged_reg(22, 4).sized(um(3.0))
            + _merged_reg(30, 0).sized(um(1.5))
            + _merged_reg(110, 5).sized(um(3.5))
            + _merged_reg(111, 5).sized(um(3.5))
            + _merged_reg(151, 5).sized(um(3.0))
            + _merged_reg(125, 5).sized(um(6.0))
            + _merged_reg(80, 5).sized(um(6.0))
            + (nwell_r.sized(um(1.3)) - nwell_r.sized(-um(1.3)))
            + (dnwell_r.sized(um(4.0)) - dnwell_r.sized(-um(4.0)))
            + (lvpwell_r.sized(um(1.3)) - lvpwell_r.sized(-um(1.3)))
            + (dualgate_r.sized(um(1.3)) - dualgate_r.sized(-um(1.3)))
        )
        macro_ext = kdb.Region(kdb.DBox(0.0, 0.0, w_macro, h_macro).to_itype(dbu))
        comp_free = macro_ext - comp_blocker
        cand_sq = kdb.Region()
        sd, pd, inset = um(5.0), um(8.0), um(4.0)
        mbb = macro_ext.bbox()
        cy = inset
        while cy + sd <= mbb.top - inset:
            cx = inset
            while cx + sd <= mbb.right - inset:
                cand_sq.insert(kdb.Box(cx, cy, cx + sd, cy + sd))
                cx += pd
            cy += pd
        collar_comp_local = cand_sq.inside(comp_free).transformed(to_fill_local)
        if not collar_comp_local.is_empty():
            c_shapes = fill_cell.shapes(ly.layer(22, 4))
            for bb in sorted(
                (poly.bbox() for poly in collar_comp_local.each()),
                key=lambda b: (b.bottom, b.left, b.top, b.right),
            ):
                c_shapes.insert(bb)

    # Write deterministic GDSII (timestamps disabled)
    gds_out = out_dir / f"{MACRO}.gds"
    save_opts = kdb.SaveLayoutOptions()
    save_opts.gds2_write_timestamps = False
    ly.write(str(gds_out), save_opts)
    gds_sha = sha256_file(gds_out)
    (out_dir / f"{MACRO}.gds.sha256").write_text(f"{gds_sha}  {MACRO}.gds\n")

    # Write LEF 5.8 with exact complement OBS on Metal1..Metal5 & Via1..Via4
    lef_out = out_dir / f"{MACRO}.lef"
    lef_out.write_text(render_lef(ly, top, w_macro, h_macro, pins))

    # Write Verilog blackbox stub
    v_out = out_dir / f"{MACRO}.v"
    v_out.write_text(render_verilog(rows, cols))

    # Write Liberty (.lib) timing & power model
    lib_out = out_dir / f"{MACRO}.lib"
    lib_out.write_text(render_liberty(rows, cols, w_macro * h_macro))

    # Write CDL/SPICE view for Foundry KLayout `gf180mcu.lvs`
    sp_out = out_dir / f"{MACRO}.spice"
    sp_out.write_text(convert_xschem_to_cdl_lvs_spice(raw_spice, rows, cols))

    manifest = {
        "macro": MACRO,
        "rows": rows,
        "cols": cols,
        "bits": rows * cols,
        "address_width": (rows * cols - 1).bit_length(),
        "width_um": w_macro,
        "height_um": h_macro,
        "area_mm2": round(w_macro * h_macro / 1e6, 6),
        "origin_um": [0.0, 0.0],
        "dbu_um": 0.001,
        "source_gds_sha256": sha256_file(raw_gds),
        "source_spice_sha256": sha256_file(raw_spice),
        "views": {
            "gds": {"file": f"{MACRO}.gds", "sha256": gds_sha},
            "lef": {"file": f"{MACRO}.lef", "sha256": sha256_file(lef_out)},
            "lib": {"file": f"{MACRO}.lib", "sha256": sha256_file(lib_out)},
            "verilog": {"file": f"{MACRO}.v", "sha256": sha256_file(v_out)},
            "spice": {"file": f"{MACRO}.spice", "sha256": sha256_file(sp_out)},
        },
        "pin_count": len(pins),
        "pins": pins,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def render_lef(ly: kdb.Layout, top: kdb.Cell, w_um: float, h_um: float, pins: list[dict]) -> str:
    dbu = ly.dbu
    lines = [
        "VERSION 5.8 ;",
        'BUSBITCHARS "[]" ;',
        'DIVIDERCHAR "/" ;',
        "",
        f"MACRO {MACRO}",
        "  CLASS BLOCK ;",
        f"  FOREIGN {MACRO} 0.000 0.000 ;",
        "  ORIGIN 0.000 0.000 ;",
        f"  SIZE {w_um:.3f} BY {h_um:.3f} ;",
        "  SYMMETRY X Y R90 ;",
    ]

    signal_pin_regions: dict[str, kdb.Region] = {m: kdb.Region() for m in LAYER_MAP}
    pg_pin_regions: dict[str, kdb.Region] = {m: kdb.Region() for m in LAYER_MAP}
    for p in pins:
        lines.append(f"  PIN {p['name']}")
        lines.append(f"    DIRECTION {p['direction']} ;")
        lines.append(f"    USE {p['use']} ;")
        if p["use"] == "SIGNAL":
            if p["antenna_gate_um2"] > 0:
                lines.append(f"    ANTENNAGATEAREA {p['antenna_gate_um2']:.3f} ;")
            if p["antenna_diff_um2"] > 0:
                lines.append(f"    ANTENNADIFFAREA {p['antenna_diff_um2']:.3f} ;")
        lines.append("    PORT")
        target_regions = signal_pin_regions if p["use"] == "SIGNAL" else pg_pin_regions
        for layer_name, (x0, y0, x1, y1) in p["ports"]:
            lines.append(f"      LAYER {layer_name} ;")
            lines.append(f"        RECT {x0:.3f} {y0:.3f} {x1:.3f} {y1:.3f} ;")
            target_regions[layer_name].insert(kdb.DBox(x0, y0, x1, y1).to_itype(dbu))
        lines.append("    END")
        lines.append(f"  END {p['name']}")

    # Exact complement OBS: block entire macro footprint minus exact pin rectangles
    # (+0.28 um routing-access halo on SIGNAL pins; exact 0.00 um window on POWER/GROUND pins
    # so OpenROAD pdngen never exceeds PG_PORT_WIDTH_UM < 1.860 um V4.2b 4x4 Via4 threshold).
    full_box = kdb.Region(kdb.DBox(0.0, 0.0, w_um, h_um).to_itype(dbu))
    lines.append("  OBS")
    for layer_name in ("Metal1", "Via1", "Metal2", "Via2", "Metal3", "Via3", "Metal4", "Via4", "Metal5"):
        obs_reg = full_box - signal_pin_regions[layer_name].sized(round(0.280 / dbu)) - pg_pin_regions[layer_name]
        obs_reg.merge()
        if obs_reg.is_empty():
            continue
        lines.append(f"    LAYER {layer_name} ;")
        # Decompose rectilinear region into exact non-overlapping trapezoids/rectangles
        rects: list[tuple[float, float, float, float]] = []
        for poly in obs_reg.each():
            for trap in poly.decompose_trapezoids():
                bb = trap.bbox().to_dtype(dbu)
                rects.append((round(bb.left, 3), round(bb.bottom, 3), round(bb.right, 3), round(bb.top, 3)))
        for x0, y0, x1, y1 in sorted(rects):
            lines.append(f"      RECT {x0:.3f} {y0:.3f} {x1:.3f} {y1:.3f} ;")
    lines.append("  END")
    lines.append(f"END {MACRO}")
    lines.append("")
    lines.append("END LIBRARY")
    lines.append("")
    return "\n".join(lines)


def render_verilog(rows: int, cols: int) -> str:
    return f"""// SPDX-License-Identifier: Apache-2.0
// Blackbox Verilog macro model for `{MACRO}` ({rows} rows x {cols} cols = {rows * cols} bits).
`default_nettype none
(* blackbox *)
module {MACRO} (
`ifdef USE_POWER_PINS
    inout  wire              VDD,
    inout  wire              VPROG,
    inout  wire              VSS,
`endif
    input  wire [{rows - 1}:0]       row_sel,
    input  wire [{cols - 1}:0]       col_sel,
    input  wire              prog_strobe,
    input  wire              sense_en,
    input  wire              clk,
    output wire              sense_out
);
endmodule
`default_nettype wire
"""


def render_liberty(rows: int, cols: int, area_um2: float) -> str:
    lines = [
        "/* SPDX-License-Identifier: Apache-2.0 */",
        f'library ("{MACRO}") {{',
        '  technology ("cmos");',
        '  delay_model : "table_lookup";',
        '  time_unit : "1ns";',
        '  voltage_unit : "1V";',
        '  current_unit : "1mA";',
        '  pulling_resistance_unit : "1kohm";',
        '  capacitive_load_unit (1.0, "pf");',
        "  nom_process : 1.0;",
        "  nom_temperature : 25.0;",
        "  nom_voltage : 3.30;",
        "  input_threshold_pct_rise : 50.0;",
        "  output_threshold_pct_rise : 50.0;",
        "  input_threshold_pct_fall : 50.0;",
        "  output_threshold_pct_fall : 50.0;",
        "  slew_lower_threshold_pct_rise : 30.0;",
        "  slew_upper_threshold_pct_rise : 70.0;",
        "  slew_lower_threshold_pct_fall : 30.0;",
        "  slew_upper_threshold_pct_fall : 70.0;",
        '  lu_table_template ("scalar_1x1") {',
        '    variable_1 : "total_output_net_capacitance";',
        '    index_1 ("0.050");',
        "  }",
        '  lu_table_template ("constraint_1x1") {',
        '    variable_1 : "constrained_pin_transition";',
        '    variable_2 : "related_pin_transition";',
        '    index_1 ("0.100");',
        '    index_2 ("0.100");',
        "  }",
        '  type ("row_sel_bus") {',
        '    base_type : "array";',
        '    data_type : "bit";',
        f"    bit_width : {rows};",
        f"    bit_from : {rows - 1};",
        "    bit_to : 0;",
        "    downto : true;",
        "  }",
        '  type ("col_sel_bus") {',
        '    base_type : "array";',
        '    data_type : "bit";',
        f"    bit_width : {cols};",
        f"    bit_from : {cols - 1};",
        "    bit_to : 0;",
        "    downto : true;",
        "  }",
        '  voltage_map ("VDD", 3.30);',
        '  voltage_map ("VSS", 0.00);',
        f'  cell ("{MACRO}") {{',
        "    dont_touch : true;",
        "    dont_use : true;",
        "    is_macro_cell : true;",
        f"    area : {area_um2:.3f};",
        '    pg_pin ("VDD") {',
        '      voltage_name : "VDD";',
        '      pg_type : "primary_power";',
        "    }",
        '    pg_pin ("VSS") {',
        '      voltage_name : "VSS";',
        '      pg_type : "primary_ground";',
        "    }",
        '    pin ("VPROG") {',
        '      direction : "inout";',
        "      capacitance : 0.250;",
        "    }",
        '    pin ("clk") {',
        '      direction : "input";',
        "      clock : true;",
        "      capacitance : 0.015;",
        '      related_power_pin : "VDD";',
        '      related_ground_pin : "VSS";',
        "    }",
    ]

    for bname, btype in [("row_sel", "row_sel_bus"), ("col_sel", "col_sel_bus")]:
        lines.extend(
            [
                f'    bus ("{bname}") {{',
                f'      bus_type : "{btype}";',
                '      direction : "input";',
                "      capacitance : 0.020;",
                '      related_power_pin : "VDD";',
                '      related_ground_pin : "VSS";',
                "    }",
            ]
        )

    for pname, cap in [("prog_strobe", 0.045), ("sense_en", 0.055)]:
        lines.extend(
            [
                f'    pin ("{pname}") {{',
                '      direction : "input";',
                f"      capacitance : {cap:.3f};",
                '      related_power_pin : "VDD";',
                '      related_ground_pin : "VSS";',
                "    }",
            ]
        )

    lines.extend(
        [
            '    pin ("sense_out") {',
            '      direction : "output";',
            "      max_capacitance : 0.500;",
            '      related_power_pin : "VDD";',
            '      related_ground_pin : "VSS";',
            "      timing () {",
            '        related_pin : "clk";',
            '        timing_type : "rising_edge";',
            '        cell_rise ("scalar_1x1") { values ("1.200"); }',
            '        rise_transition ("scalar_1x1") { values ("0.250"); }',
            '        cell_fall ("scalar_1x1") { values ("1.200"); }',
            '        fall_transition ("scalar_1x1") { values ("0.250"); }',
            "      }",
            "    }",
            "  }",
            "}",
            "",
        ]
    )
    return "\n".join(lines)


def _unwrap_xschem_top_for_klt_lvs(raw_spice: Path) -> str:
    """Unwrap xschem's commented `**.subckt efuse_otp_array` / `**.ends` header and map
    top-level external supply pins `vdd33/vprog/vss` -> `VDD/VPROG/VSS` while keeping
    every `XM...` / `XR...` / `XXf` leaf subcircuit untouched for `klt lvs` (`form: subckt-call`).
    """
    out: list[str] = []
    in_top = False
    for raw in raw_spice.read_text().splitlines():
        s = raw.strip()
        if s.startswith("**.subckt efuse_otp_array"):
            in_top = True
            out.append(".subckt efuse_otp_array")
            continue
        if in_top and raw.startswith("*+"):
            line = "+ " + raw[2:].replace(",", " ")
            line = re.sub(r"\bvdd33\b", "VDD", line)
            line = re.sub(r"\bvprog\b", "VPROG", line)
            line = re.sub(r"\bvss\b", "VSS", line)
            out.append(line)
            continue
        if s == "**.ends":
            in_top = False
            out.append(".ends")
            continue
        if in_top and not s.startswith("*"):
            line = re.sub(r"\bvdd33\b", "VDD", raw)
            line = re.sub(r"\bvprog\b", "VPROG", line)
            line = re.sub(r"\bvss\b", "VSS", line)
            out.append(line)
            continue
        out.append(raw)
    return "\n".join(out) + "\n"


def verify_klt_anchored_lvs(gds: Path, raw_spice: Path, bad_gds: Path, td_path: Path) -> dict:
    """Run fuse-aware `klt lvs` with `anchor_top_level_pins: true` and boundary `same_nets`
    pairs so every perimeter macro pin (`row_sel[*]`, `col_sel[*]`, `clk`, `sense_en`,
    `prog_strobe`, `sense_out`, `VDD`, `VPROG`, `VSS`) and every `efuse` device is verified
    against `.subckt efuse_otp_array`, plus top-pin swap and single-fuse short negative controls.
    """
    klt_spec = "klayout-tools @ git+https://github.com/2AMLogic/klayout-tools.git@25da22a118053b44429be544e0ff0573250f8170"
    rows, cols = parse_array_shape(raw_spice)
    fuses = rows * cols
    klt_sp = td_path / "klt_ref.spice"
    klt_sp.write_text(_unwrap_xschem_top_for_klt_lvs(raw_spice))

    pairs = [[f"in,row_sel,row_sel[{r}]", f"ROW_SEL[{r}]"] for r in range(rows)]
    pairs += [[f"col_sel,col_sel[{c}]", f"COL_SEL[{c}]"] for c in range(cols)]
    pairs += [
        ["clk", "CLK"],
        ["sense_en", "SENSE_EN"],
        ["prog_strobe", "PROG_STROBE"],
        ["sense_out", "SENSE_OUT"],
        ["VDD,vdd33", "VDD"],
        ["VPROG,vprog", "VPROG"],
        ["VSS,vss", "VSS"],
    ]

    def run_req(gds_file: Path, sp_file: Path, net_pairs: list[list[str]], expected: str) -> dict:
        req = {
            "layout": {"file": str(gds_file), "top": MACRO, "deck": "gf180mcu"},
            "reference": {"netlist": str(sp_file), "top": MACRO, "form": "subckt-call", "deck": "gf180mcu"},
            "options": {
                "anchor_top_level_pins": True,
                "flatten_reference": [MACRO],
                "combine_devices": ["nfet", "pfet"],
                "compare_parameters": {"ppolyf_u": ["R"]},
            },
            "hints": {"same_nets": net_pairs},
        }
        proc = subprocess.run(
            ["uvx", "--from", klt_spec, "--with", "klayout==0.30.14", "klt", "lvs", "-", "--format", "json"],
            input=json.dumps(req),
            capture_output=True,
            text=True,
        )
        exp_rc = 0 if expected == "match" else 3
        if proc.returncode != exp_rc:
            raise RuntimeError(
                f"klt anchored LVS exited {proc.returncode} (expected {exp_rc}):\n{proc.stderr or proc.stdout[:1000]}"
            )
        rep = json.loads(proc.stdout)
        if rep["status"] != expected:
            raise AssertionError(f"klt anchored LVS status={rep['status']} != {expected}")
        fuse = [
            m["details"]
            for m in rep["mismatches"]
            if m["category"] == "device.geometry_not_compared" and m["device"]["class"] == "efuse"
        ]
        if len(fuse) != 1 or (fuse[0]["layout_devices"], fuse[0]["reference_devices"]) != (fuses, fuses):
            raise AssertionError(f"klt anchored LVS did not identify all {fuses} layout and reference eFuses: {fuse}")
        return rep

    intact = run_req(gds, klt_sp, pairs, "match")
    for kind in ("nets", "devices"):
        c = intact["counts"][kind]
        if c["layout"] != c["reference"] or c["matched"] != c["layout"]:
            raise AssertionError(f"klt anchored LVS did not pair every {kind}: {c}")
    corr = {(n["layout"], n["reference"]) for n in intact["net_correspondence"]}
    if intact["error_count"] != 0 or any((a.replace(",", "|"), b) not in corr for a, b in pairs):
        raise AssertionError("klt anchored LVS did not confirm every named macro perimeter pin")

    # Negative control 1: swap `PROG_STROBE` and `SENSE_EN` boundary pin constraints
    swap = {"SENSE_EN": "PROG_STROBE", "PROG_STROBE": "SENSE_EN"}
    wrong = run_req(gds, klt_sp, [[a, swap.get(b, b)] for a, b in pairs], "mismatch")
    rejected = {(m["net"]["layout"], m["net"]["reference"]) for m in wrong["mismatches"] if m["category"] == "hints.rejected"}
    if rejected != {(a.lower(), b) for a, b in swap.items()}:
        raise AssertionError(f"klt anchored LVS did not reject swapped macro boundary pins: {rejected}")

    # Negative control 2: single-fuse physical Metal1 bridge
    run_req(bad_gds, klt_sp, pairs, "mismatch")

    return {
        "status": "match",
        "fuses_matched": fuses,
        "counts": intact["counts"],
        "negative_control_top_pin_swap": "mismatch_caught",
        "negative_control_single_fuse_short": "mismatch_caught",
    }


def find_klayout_and_pdk() -> tuple[str, Path]:
    kl = shutil.which("klayout")
    if not kl and Path("/Applications/KLayout/klayout.app/Contents/MacOS/klayout").is_file():
        kl = "/Applications/KLayout/klayout.app/Contents/MacOS/klayout"
    if not kl:
        raise FileNotFoundError("klayout binary not found")
    pdk_root = Path(os.environ.get("PDK_ROOT", str(Path.home() / ".ciel")))
    pdk_d = pdk_root / "gf180mcuD"
    if not (pdk_d / "libs.tech" / "klayout" / "tech" / "drc" / "gf180mcu.drc").is_file():
        raise FileNotFoundError(f"gf180mcuD KLayout tech not found under {pdk_root}")
    return kl, pdk_d


def verify_foundry_drc_and_lvs(macro_dir: Path, raw_spice: Path) -> dict:
    """Run stock `gf180mcuD` KLayout DRC (`metal_top=11K, decks=all,-cup, run_mode=deep`)
    and hierarchical Foundry KLayout `gf180mcu.lvs` (+ negative-control fault injection).
    """
    kl, pdk_d = find_klayout_and_pdk()
    gds = macro_dir / f"{MACRO}.gds"
    sp = macro_dir / f"{MACRO}.spice"
    drc_deck = pdk_d / "libs.tech" / "klayout" / "tech" / "drc" / "gf180mcu.drc"
    lvs_deck = pdk_d / "libs.tech" / "klayout" / "tech" / "lvs" / "gf180mcu.lvs"

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        drc_rpt = td_path / "drc.lyrdb"
        proc_drc = subprocess.run(
            [
                kl,
                "-b",
                "-r",
                str(drc_deck),
                "-rd",
                f"input={gds}",
                "-rd",
                f"topcell={MACRO}",
                "-rd",
                f"report={drc_rpt}",
                "-rd",
                "variant=gf180mcuD",
                "-rd",
                "metal_top=11K",
                "-rd",
                "mim_option=B",
                "-rd",
                "poly_res=1k",
                "-rd",
                "decks=all,-cup",
                "-rd",
                "run_mode=deep",
                "-rd",
                "workers=max",
            ],
            capture_output=True,
            text=True,
        )
        if proc_drc.returncode != 0:
            raise RuntimeError(f"Foundry DRC exited {proc_drc.returncode}:\n{proc_drc.stdout[-1500:]}\n{proc_drc.stderr[-1000:]}")
        tree = ET.parse(drc_rpt)
        cats = Counter(it.findtext("category") for it in tree.findall(".//items/item"))
        if sum(cats.values()) != 0:
            raise AssertionError(f"Foundry gf180mcuD DRC reported {sum(cats.values())} violations: {dict(cats)}")

        lvs_env = dict(os.environ)
        if shutil.which("pmap") is None:
            # Foundry `gf180mcu.lvs:74` calls Linux `pmap <pid> | tail -1` in its logger formatter.
            shim_dir = td_path / "bin"
            shim_dir.mkdir(exist_ok=True)
            pmap_shim = shim_dir / "pmap"
            pmap_shim.write_text("#!/bin/sh\necho 'total                  0K'\n")
            pmap_shim.chmod(0o755)
            lvs_env["PATH"] = f"{shim_dir}:{lvs_env.get('PATH', '')}"

        def run_foundry_lvs(gds_file: Path, sp_file: Path, tag: str) -> tuple[bool, str]:
            lvsdb = td_path / f"{tag}.lvsdb"
            proc_lvs = subprocess.run(
                [
                    kl,
                    "-b",
                    "-r",
                    str(lvs_deck),
                    "-rd",
                    f"input={gds_file}",
                    "-rd",
                    f"topcell={MACRO}",
                    "-rd",
                    f"schematic={sp_file}",
                    "-rd",
                    f"report={lvsdb}",
                    "-rd",
                    "run_mode=deep",
                    "-rd",
                    "metal_level=5LM",
                    "-rd",
                    "metal_top=11K",
                    "-rd",
                    "poly_res=1k",
                    "-rd",
                    "top_lvl_pins=true",
                    "-rd",
                    "simplify=true",
                    "-rd",
                    "combine=true",
                ],
                env=lvs_env,
                capture_output=True,
                text=True,
            )
            log = proc_lvs.stdout + "\n" + proc_lvs.stderr
            if proc_lvs.returncode != 0:
                raise RuntimeError(f"Foundry LVS ({tag}) crashed ({proc_lvs.returncode}):\n{log[-2000:]}")
            matched = "Congratulations! Netlists match." in log
            return matched, log

        ok_intact, log_intact = run_foundry_lvs(gds, sp, "intact")
        if not ok_intact:
            raise AssertionError(f"Foundry gf180mcu.lvs MISMATCH on intact {gds}:\n{log_intact[-2500:]}")

        # Negative control 1 (Foundry gf180mcu.lvs): swap `sense_en` and `clk` on `Xsa` in top `.subckt`
        bad_sp = td_path / "bad_sense_swap.spice"
        bad_sp.write_text(
            sp.read_text().replace(
                "Xsa sbl sense_en clk sense_out VDD VPROG VSS efuse_sense",
                "Xsa sbl clk sense_en sense_out VDD VPROG VSS efuse_sense",
            )
        )
        ok_bad_swap, _ = run_foundry_lvs(gds, bad_sp, "swap_negctl")
        if ok_bad_swap:
            raise AssertionError("Foundry gf180mcu.lvs negative control FAILED to catch swapped sense control wiring!")

        # Negative control 2 (Foundry gf180mcu.lvs): physical Metal1 bridge shorting BL and N across one single eFuse
        ly_fault = kdb.Layout()
        ly_fault.read(str(gds))
        top_fault = ly_fault.cell(MACRO)
        row_inst = next(i for i in top_fault.each_inst() if i.cell.name == "efuse_row")
        bit_inst = next(i for i in row_inst.cell.each_inst() if i.cell.name == "efuse_bitcell")
        bridge = row_inst.trans * bit_inst.trans * kdb.DBox(5.0, 2.1, 7.0, 2.3).to_itype(ly_fault.dbu)
        top_fault.shapes(ly_fault.layer(34, 0)).insert(bridge)
        bad_gds = td_path / "bad_fuse_short.gds"
        ly_fault.write(str(bad_gds))
        ok_bad_fuse, _ = run_foundry_lvs(bad_gds, sp, "fuse_short_negctl")
        if ok_bad_fuse:
            raise AssertionError("Foundry gf180mcu.lvs negative control FAILED to catch single shorted eFuse!")

        # Anchored Pin-Name + Fuse LVS via `klt lvs` (`anchor_top_level_pins: true`, exact name-to-name pin check)
        klt_lvs_res = verify_klt_anchored_lvs(gds, raw_spice, bad_gds, td_path)
    (macro_dir / f"{MACRO}_extracted.cir").unlink(missing_ok=True)

    result = {
        "foundry_drc_gf180mcuD_11K": {"status": "clean", "violations": 0, "decks": "all,-cup"},
        "foundry_lvs_gf180mcu": {
            "status": "match",
            "mode": "deep (5LM, 11K, top_lvl_pins=true, simplify=true, combine=true)",
            "negative_control_sense_swap": "mismatch_caught",
            "negative_control_single_fuse_short": "mismatch_caught",
        },
        "klt_anchored_pin_lvs": klt_lvs_res,
    }
    manifest_path = macro_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["signoff_verification"] = result
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return result


def check_package(raw_gds: Path, raw_spice: Path, out_dir: Path) -> None:
    with tempfile.TemporaryDirectory() as td:
        fresh = build_macro_package(raw_gds, raw_spice, Path(td))
        for view_info in fresh["views"].values():
            fname = view_info["file"]
            committed = out_dir / fname
            if not committed.is_file():
                raise FileNotFoundError(f"Missing committed macro view: {committed}")
            actual = sha256_file(committed)
            if actual != view_info["sha256"]:
                raise AssertionError(f"Macro view drift on {committed}: expected {view_info['sha256']}, got {actual}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gds", required=True, type=Path, help="Input raw efuse_otp_array.gds")
    ap.add_argument("--spice", required=True, type=Path, help="Input xschem/derived efuse_otp_array.spice")
    ap.add_argument("--out-dir", required=True, type=Path, help="Output macro package directory")
    ap.add_argument("--verify", action="store_true", help="Run stock gf180mcuD DRC + Foundry gf180mcu.lvs")
    ap.add_argument("--check", action="store_true", help="Check committed views match deterministic rebuild")
    args = ap.parse_args()

    if args.check:
        check_package(args.gds, args.spice, args.out_dir)
        print(f"CHECK OK: {args.out_dir} matches deterministic rebuild")
        return 0

    manifest = build_macro_package(args.gds, args.spice, args.out_dir)
    print(
        f"Built {MACRO} ({manifest['rows']}x{manifest['cols']} = {manifest['bits']} bits): "
        f"{manifest['width_um']:.3f} x {manifest['height_um']:.3f} um ({manifest['area_mm2']:.6f} mm^2), "
        f"{manifest['pin_count']} pins, gds_sha256={manifest['views']['gds']['sha256'][:16]}..."
    )
    if args.verify:
        res = verify_foundry_drc_and_lvs(args.out_dir, args.spice)
        print(f"VERIFIED {args.out_dir}: {json.dumps(res)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
