#!/usr/bin/env python3
"""Assemble the 2 x 2 demo-variant die top (pad ring, array, and controller).

Composes the committed 2 x 2 array GDS (layout/variant-2x2/efuse_otp_array.gds),
the committed 2 x 2 controller GDS (layout/variant-2x2/efuse_otp_ctrl.gds), and
the foundry gf180mcu_fd_io pad ring for the wafer.space 0.5 x 0.5 slot
(wafer-space/gf180mcu-project-template @ 01a69b1d, librelane/slots/slot_0p5x0p5.yaml)
into a single deterministic 0.001 um DBU GDSII stream inside the 1936 x 2531 um
slot outline.

Inputs are driven by layout/die_top_pinmap.json. Disambiguates the shared
`density_fill` cell name between the array and controller streams before
importing so neither partition's fill leaks into the other.
"""

import argparse
import json
import sys
from pathlib import Path

import klayout.db as kdb

EXPECTED_ASSIGNED_NETS = frozenset(
    (
        "vdd33",
        "vss",
        "vprog",
        "clk",
        "rst",
        "prog_en",
        "rd_en",
        "addr[0]",
        "addr[1]",
        "dout",
        "busy",
    )
)
EXPECTED_EDGE_COUNTS = {"south": 11, "east": 17, "north": 11, "west": 17}
ALLOWED_PAD_CELLS = frozenset(
    (
        "gf180mcu_fd_io__in_s",
        "gf180mcu_fd_io__in_c",
        "gf180mcu_fd_io__bi_24t",
        "gf180mcu_fd_io__asig_5p0",
        "gf180mcu_fd_io__dvdd",
        "gf180mcu_fd_io__dvss",
    )
)
FILLER_CELLS = (
    (10_000, "gf180mcu_fd_io__fill10"),
    (5_000, "gf180mcu_fd_io__fill5"),
    (1_000, "gf180mcu_fd_io__fill1"),
    (100, "gf180mcu_fd_io__fillnc"),
)
CORNER_CELL = "gf180mcu_fd_io__cor"
ALLOWED_PRECHECK_STATUSES = frozenset(("met", "not met", "not checked"))


def load_pinmap(path):
    """Read and parse the machine-readable die-top pin map JSON."""
    return json.loads(Path(path).read_text())


def validate_pinmap(pinmap):
    """Validate pin-map invariants: 11 functional pads, 56 unique ring slots."""
    ring_slots = pinmap.get("ring_slots")
    if not isinstance(ring_slots, dict):
        raise TypeError("pinmap missing ring_slots object")

    slot_lookup = {}
    edge_counts = {}
    for edge, expected_count in EXPECTED_EDGE_COUNTS.items():
        entries = ring_slots.get(edge)
        if not isinstance(entries, list) or len(entries) != expected_count:
            got = len(entries) if isinstance(entries, list) else None
            raise ValueError(
                f"ring_slots[{edge!r}] must have {expected_count} entries, got {got}"
            )
        edge_counts[edge] = len(entries)
        for idx, entry in enumerate(entries):
            slot = entry.get("slot")
            cell = entry.get("cell")
            if not slot or slot in slot_lookup:
                raise ValueError(
                    f"duplicate or empty ring slot {slot!r} on {edge}[{idx}]"
                )
            if cell not in ALLOWED_PAD_CELLS:
                raise ValueError(f"unexpected pad cell {cell!r} at {edge}[{idx}]")
            slot_lookup[slot] = (edge, idx, cell)

    assigned = pinmap.get("assigned_pads")
    if not isinstance(assigned, list) or len(assigned) != len(EXPECTED_ASSIGNED_NETS):
        got = len(assigned) if isinstance(assigned, list) else None
        raise ValueError(
            f"assigned_pads must have {len(EXPECTED_ASSIGNED_NETS)} entries, got {got}"
        )

    seen_nets = set()
    seen_slots = set()
    for entry in assigned:
        net = entry.get("net")
        slot = entry.get("ring_slot")
        edge = entry.get("edge")
        idx = entry.get("edge_index")
        cell = entry.get("pad_cell")
        if net in seen_nets:
            raise ValueError(f"duplicate assigned net {net!r}")
        seen_nets.add(net)
        if slot in seen_slots:
            raise ValueError(f"duplicate assigned ring slot {slot!r}")
        seen_slots.add(slot)
        if slot not in slot_lookup:
            raise ValueError(f"assigned ring slot {slot!r} not found in ring_slots")
        exp_edge, exp_idx, exp_cell = slot_lookup[slot]
        if (edge, idx, cell) != (exp_edge, exp_idx, exp_cell):
            raise ValueError(
                f"assigned pad {net!r} slot {slot!r} mismatch: "
                f"got {(edge, idx, cell)}, expected {(exp_edge, exp_idx, exp_cell)}"
            )

    if seen_nets != EXPECTED_ASSIGNED_NETS:
        missing = sorted(EXPECTED_ASSIGNED_NETS - seen_nets)
        extra = sorted(seen_nets - EXPECTED_ASSIGNED_NETS)
        raise ValueError(f"assigned nets mismatch: missing={missing}, extra={extra}")

    checklist = pinmap.get("precheck_checklist", [])
    for item in checklist:
        if item.get("status") not in ALLOWED_PRECHECK_STATUSES:
            raise ValueError(
                f"invalid precheck status {item.get('status')!r} on {item.get('id')}"
            )

    return {
        "assigned_pad_count": len(assigned),
        "ring_slot_count": len(slot_lookup),
        "edge_counts": edge_counts,
    }


def check_box_contained(box, container, name, tol=1e-6):
    """Raise ValueError if box (x0, y0, x1, y1) extends outside container."""
    bx0, by0, bx1, by1 = box
    cx0, cy0, cx1, cy1 = container
    if bx0 < cx0 - tol or by0 < cy0 - tol or bx1 > cx1 + tol or by1 > cy1 + tol:
        raise ValueError(f"{name} bbox {box} lies outside container {container}")


def check_boxes_disjoint(named_boxes):
    """Raise ValueError if any pair of boxes (name, (x0, y0, x1, y1)) overlaps."""
    for i in range(len(named_boxes)):
        n1, (a0, b0, a1, b1) = named_boxes[i]
        for j in range(i + 1, len(named_boxes)):
            n2, (c0, d0, c1, d1) = named_boxes[j]
            if a0 < c1 and c0 < a1 and b0 < d1 and d0 < b1:
                raise ValueError(
                    f"{n1} {(a0, b0, a1, b1)} overlaps {n2} {(c0, d0, c1, d1)}"
                )


def _dbu(um):
    return round(um * 1000)


def import_cell_tree(dst_ly, src_ly, src_cell_name, rename_map=None):
    """Copy src_cell_name and its hierarchy into dst_ly with optional renaming."""
    rename_map = rename_map or {}
    src_cell = src_ly.cell(src_cell_name)
    if src_cell is None:
        raise ValueError(f"cell {src_cell_name!r} not found in source layout")
    if abs(src_ly.dbu - dst_ly.dbu) > 1e-12:
        raise ValueError(f"DBU mismatch: source={src_ly.dbu} vs target={dst_ly.dbu}")

    mapping = {}

    def ensure(sc):
        idx = sc.cell_index()
        if idx in mapping:
            return mapping[idx]
        target_name = rename_map.get(sc.name, sc.name)
        dc = dst_ly.cell(target_name)
        if dc is None:
            dc = dst_ly.create_cell(target_name)
            mapping[idx] = dc
            for li in src_ly.layer_indexes():
                info = src_ly.get_info(li)
                dli = dst_ly.layer(info)
                for shape in sc.shapes(li).each():
                    dc.shapes(dli).insert(shape)
            for inst in sc.each_inst():
                child = ensure(inst.cell)
                if inst.is_regular_array():
                    new_inst = kdb.CellInstArray(
                        child.cell_index(), inst.trans, inst.a, inst.b, inst.na, inst.nb
                    )
                else:
                    new_inst = kdb.CellInstArray(child.cell_index(), inst.trans)
                dc.insert(new_inst)
        else:
            mapping[idx] = dc
        return dc

    return ensure(src_cell)


def _fill_span(start_dbu, end_dbu, place_fn, cells):
    """Fill [start_dbu, end_dbu) greedily using foundry IO filler cells."""
    rem = end_dbu - start_dbu
    if rem < 0 or rem % 100 != 0:
        raise ValueError(f"invalid pad-ring filler span [{start_dbu}, {end_dbu})")
    pos = start_dbu
    count = 0
    for width_dbu, cell_name in FILLER_CELLS:
        ci = cells[cell_name].cell_index()
        while rem >= width_dbu:
            place_fn(pos, width_dbu, ci)
            pos += width_dbu
            rem -= width_dbu
            count += 1
    if rem != 0:
        raise ValueError(f"residual {rem} DBU after filling [{start_dbu}, {end_dbu})")
    return count


def assemble_die_top(pinmap, io_gds, array_gds, ctrl_gds, out_gds):
    """Build the die-level GDS stream and return its placement report dict."""
    summary = validate_pinmap(pinmap)
    geom = pinmap["geometry_um"]
    die_x0, die_y0, die_x1, die_y1 = geom["die_area"]
    core_area = tuple(geom["core_area"])
    die_area = (die_x0, die_y0, die_x1, die_y1)
    edge_sp = geom["pad_edge_spacing"]
    cor_w, cor_h = geom["corner_size"]
    pad_w, _pad_h = geom["pad_size"]
    h_start = geom["horizontal_pad_start"]
    h_pitch = geom["horizontal_pad_pitch"]
    v_start = geom["vertical_pad_start"]
    v_pitch = geom["vertical_pad_pitch"]
    top_name = pinmap["top_cell"]

    ly = kdb.Layout()
    ly.dbu = geom["dbu_um"]
    top = ly.create_cell(top_name)

    io_ly = kdb.Layout()
    io_ly.read(str(io_gds))
    arr_ly = kdb.Layout()
    arr_ly.read(str(array_gds))
    ctrl_ly = kdb.Layout()
    ctrl_ly.read(str(ctrl_gds))

    io_cells = {}
    needed_io = sorted(
        ALLOWED_PAD_CELLS | {CORNER_CELL} | {name for _, name in FILLER_CELLS}
    )
    for cname in needed_io:
        io_cells[cname] = import_cell_tree(ly, io_ly, cname)

    # Disambiguate `density_fill` shared by both array and controller streams.
    c_arr = import_cell_tree(
        ly, arr_ly, "efuse_otp_array", {"density_fill": "efuse_otp_array__density_fill"}
    )
    c_ctrl = import_cell_tree(
        ly, ctrl_ly, "efuse_otp_ctrl", {"density_fill": "efuse_otp_ctrl__density_fill"}
    )

    # Die outline PR_bndry (0, 0) from (0, 0) to (1936, 2531) um
    top.shapes(ly.layer(0, 0)).insert(
        kdb.Box(_dbu(die_x0), _dbu(die_y0), _dbu(die_x1), _dbu(die_y1))
    )

    # Four corner cells inset by pad_edge_spacing (26 um)
    cor_ci = io_cells[CORNER_CELL].cell_index()
    rx1 = die_x1 - edge_sp
    ry1 = die_y1 - edge_sp
    top.insert(
        kdb.CellInstArray(
            cor_ci, kdb.Trans(0, False, kdb.Point(_dbu(edge_sp), _dbu(edge_sp)))
        )
    )
    top.insert(
        kdb.CellInstArray(
            cor_ci, kdb.Trans(1, False, kdb.Point(_dbu(rx1), _dbu(edge_sp)))
        )
    )
    top.insert(
        kdb.CellInstArray(cor_ci, kdb.Trans(2, False, kdb.Point(_dbu(rx1), _dbu(ry1))))
    )
    top.insert(
        kdb.CellInstArray(
            cor_ci, kdb.Trans(3, False, kdb.Point(_dbu(edge_sp), _dbu(ry1)))
        )
    )

    h_span_start = _dbu(edge_sp + cor_w)
    h_span_end = _dbu(rx1 - cor_w)
    v_span_start = _dbu(edge_sp + cor_h)
    v_span_end = _dbu(ry1 - cor_h)
    pad_w_dbu = _dbu(pad_w)

    filler_count = 0
    ring_slots = pinmap["ring_slots"]

    # South (R0, y = edge_sp, increasing x)
    pos = h_span_start
    for i, entry in enumerate(ring_slots["south"]):
        x0 = _dbu(h_start + i * h_pitch)
        filler_count += _fill_span(
            pos,
            x0,
            lambda p, w, ci: top.insert(
                kdb.CellInstArray(ci, kdb.Trans(0, False, kdb.Point(p, _dbu(edge_sp))))
            ),
            io_cells,
        )
        top.insert(
            kdb.CellInstArray(
                io_cells[entry["cell"]].cell_index(),
                kdb.Trans(0, False, kdb.Point(x0, _dbu(edge_sp))),
            )
        )
        pos = x0 + pad_w_dbu
    filler_count += _fill_span(
        pos,
        h_span_end,
        lambda p, w, ci: top.insert(
            kdb.CellInstArray(ci, kdb.Trans(0, False, kdb.Point(p, _dbu(edge_sp))))
        ),
        io_cells,
    )

    # North (R180, y = ry1, origin at x_left + width)
    pos = h_span_start
    for i, entry in enumerate(ring_slots["north"]):
        x0 = _dbu(h_start + i * h_pitch)
        filler_count += _fill_span(
            pos,
            x0,
            lambda p, w, ci: top.insert(
                kdb.CellInstArray(ci, kdb.Trans(2, False, kdb.Point(p + w, _dbu(ry1))))
            ),
            io_cells,
        )
        top.insert(
            kdb.CellInstArray(
                io_cells[entry["cell"]].cell_index(),
                kdb.Trans(2, False, kdb.Point(x0 + pad_w_dbu, _dbu(ry1))),
            )
        )
        pos = x0 + pad_w_dbu
    filler_count += _fill_span(
        pos,
        h_span_end,
        lambda p, w, ci: top.insert(
            kdb.CellInstArray(ci, kdb.Trans(2, False, kdb.Point(p + w, _dbu(ry1))))
        ),
        io_cells,
    )

    # East (R90, x = rx1, increasing y)
    pos = v_span_start
    for i, entry in enumerate(ring_slots["east"]):
        y0 = _dbu(v_start + i * v_pitch)
        filler_count += _fill_span(
            pos,
            y0,
            lambda p, w, ci: top.insert(
                kdb.CellInstArray(ci, kdb.Trans(1, False, kdb.Point(_dbu(rx1), p)))
            ),
            io_cells,
        )
        top.insert(
            kdb.CellInstArray(
                io_cells[entry["cell"]].cell_index(),
                kdb.Trans(1, False, kdb.Point(_dbu(rx1), y0)),
            )
        )
        pos = y0 + pad_w_dbu
    filler_count += _fill_span(
        pos,
        v_span_end,
        lambda p, w, ci: top.insert(
            kdb.CellInstArray(ci, kdb.Trans(1, False, kdb.Point(_dbu(rx1), p)))
        ),
        io_cells,
    )

    # West (R270, x = edge_sp, origin at y_bottom + width)
    pos = v_span_start
    for i, entry in enumerate(ring_slots["west"]):
        y0 = _dbu(v_start + i * v_pitch)
        filler_count += _fill_span(
            pos,
            y0,
            lambda p, w, ci: top.insert(
                kdb.CellInstArray(
                    ci, kdb.Trans(3, False, kdb.Point(_dbu(edge_sp), p + w))
                )
            ),
            io_cells,
        )
        top.insert(
            kdb.CellInstArray(
                io_cells[entry["cell"]].cell_index(),
                kdb.Trans(3, False, kdb.Point(_dbu(edge_sp), y0 + pad_w_dbu)),
            )
        )
        pos = y0 + pad_w_dbu
    filler_count += _fill_span(
        pos,
        v_span_end,
        lambda p, w, ci: top.insert(
            kdb.CellInstArray(ci, kdb.Trans(3, False, kdb.Point(_dbu(edge_sp), p + w)))
        ),
        io_cells,
    )

    # Place core macros strictly inside CORE_AREA and check disjointness
    macros_cfg = pinmap["macros"]
    placed_macros = {}
    macro_boxes = []
    for macro_name, cell in (("efuse_otp_array", c_arr), ("efuse_otp_ctrl", c_ctrl)):
        ox, oy = macros_cfg[macro_name]["origin_um"]
        inst = top.insert(
            kdb.CellInstArray(
                cell.cell_index(), kdb.Trans(0, False, kdb.Point(_dbu(ox), _dbu(oy)))
            )
        )
        ibb = inst.dbbox()
        box = (
            round(ibb.left, 4),
            round(ibb.bottom, 4),
            round(ibb.right, 4),
            round(ibb.top, 4),
        )
        check_box_contained(box, core_area, macro_name)
        macro_boxes.append((macro_name, box))
        placed_macros[macro_name] = {
            "origin_um": [ox, oy],
            "bbox_um": list(box),
            "size_um": [round(ibb.width(), 4), round(ibb.height(), 4)],
        }
    check_boxes_disjoint(macro_boxes)

    # Validate top-level outline containment across all placed instances
    top_bb = top.dbbox()
    top_box = (
        round(top_bb.left, 4),
        round(top_bb.bottom, 4),
        round(top_bb.right, 4),
        round(top_bb.top, 4),
    )
    if top_box != die_area:
        raise ValueError(
            f"die_top bbox {top_box} does not match slot outline {die_area}"
        )
    for inst in top.each_inst():
        ibb = inst.dbbox()
        box = (
            round(ibb.left, 4),
            round(ibb.bottom, 4),
            round(ibb.right, 4),
            round(ibb.top, 4),
        )
        check_box_contained(box, die_area, inst.cell.name)

    if len(list(ly.top_cells())) != 1:
        raise ValueError(
            f"expected 1 top cell, found {[c.name for c in ly.top_cells()]}"
        )

    opts = kdb.SaveLayoutOptions()
    opts.gds2_write_timestamps = False
    Path(out_gds).parent.mkdir(parents=True, exist_ok=True)
    ly.write(str(out_gds), opts)

    pad_opening_count = kdb.Region(top.begin_shapes_rec(ly.layer(37, 0))).count()
    return {
        "top_cell": top_name,
        "dbu_um": ly.dbu,
        "bbox_um": list(top_box),
        "core_area_um": list(core_area),
        "pad_edge_spacing_um": edge_sp,
        "template": pinmap["template"],
        "counts": {
            "assigned_pads": summary["assigned_pad_count"],
            "ring_pads": summary["ring_slot_count"],
            "corners": 4,
            "ring_fillers": filler_count,
            "core_macros": len(placed_macros),
            "top_instances": top.child_instances(),
            "pad_openings_layer_37_0": pad_opening_count,
        },
        "macros": placed_macros,
        "vprog_dv3_verdict": pinmap["vprog_path_analysis"]["voltage_domain_check"][
            "verdict"
        ],
        "section8_status": {
            k: v["status"]
            for k, v in pinmap["section8_status"].items()
            if isinstance(v, dict)
        },
        "precheck_counts": {
            st: sum(1 for item in pinmap["precheck_checklist"] if item["status"] == st)
            for st in ("met", "not met", "not checked")
        },
    }


def write_top_spice(pinmap, out_spice):
    """Write a structural top-level SPICE netlist for die_top."""
    validate_pinmap(pinmap)
    pins = [p["net"] for p in pinmap["assigned_pads"]]
    lines = [
        "* Structural die-level reference netlist for the 2 x 2 demo variant.",
        "* Generated by layout/gen_die_top.py from layout/die_top_pinmap.json.",
        "* Template: wafer-space/gf180mcu-project-template @ 01a69b1d (slot 0p5x0p5).",
        "* Note: die_top.gds is a placement assembly; core-to-pad interconnect and",
        "* the vprog 5 V domain isolation (DV3 finding) are not yet routed.",
        "",
        f".subckt {pinmap['top_cell']} {' '.join(pins)}",
        ".ends",
        "",
    ]
    Path(out_spice).write_text("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--pinmap", required=True, help="Path to layout/die_top_pinmap.json"
    )
    ap.add_argument("--io-gds", required=True, help="Path to PDK gf180mcu_fd_io.gds")
    ap.add_argument(
        "--array-gds", required=True, help="Path to 2x2 efuse_otp_array.gds"
    )
    ap.add_argument("--ctrl-gds", required=True, help="Path to 2x2 efuse_otp_ctrl.gds")
    ap.add_argument("-o", "--output", required=True, help="Output GDS path")
    ap.add_argument("--report", help="Optional JSON placement report output path")
    ap.add_argument("--spice", help="Optional structural top-level SPICE output path")
    args = ap.parse_args(argv)

    pinmap = load_pinmap(args.pinmap)
    report = assemble_die_top(
        pinmap, args.io_gds, args.array_gds, args.ctrl_gds, args.output
    )
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    if args.spice:
        write_top_spice(pinmap, args.spice)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
