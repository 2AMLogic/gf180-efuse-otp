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
import itertools
import json
import re
import sys
from pathlib import Path

import klayout.db as kdb

# die-top.sh invokes Python in isolated mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import route_die_top as routing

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
BREAKER_WIDTH = {"gf180mcu_fd_io__brk2": 2_000, "gf180mcu_fd_io__brk5": 5_000}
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
            if (edge, idx) != ("north", 5) and (
                "breaker_before" in entry or "breaker_after" in entry
            ):
                raise ValueError(f"unexpected breaker at {edge}[{idx}]")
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

    island = ring_slots["north"][5]
    if slot_lookup.get("analog[0].pad") != (
        "north",
        5,
        "gf180mcu_fd_io__dvdd",
    ) or not any(
        p["net"] == "vprog"
        and p["ring_slot"] == island["slot"]
        and p["pad_pin"] == "DVDD"
        for p in assigned
    ):
        raise ValueError("vprog requires the DVDD power pad at North[5]")
    for key in ("breaker_before", "breaker_after"):
        if island.get(key) not in BREAKER_WIDTH:
            raise ValueError(f"missing foundry {key} at North[5]")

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


def _dbbox_tuple(bb):
    """Return a dbbox() as (left, bottom, right, top) in um, rounded to 4 dp."""
    return (
        round(bb.left, 4),
        round(bb.bottom, 4),
        round(bb.right, 4),
        round(bb.top, 4),
    )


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


def _place_ring_edge(
    entries,
    span_start,
    span_end,
    pad_start,
    pad_pitch,
    pad_w_dbu,
    place_fn,
    io_cells,
):
    """Fill one pad-ring edge: leading fillers, each pad, then trailing fillers."""
    pos = span_start
    filler_count = 0
    for i, entry in enumerate(entries):
        c0 = _dbu(pad_start + i * pad_pitch)
        before = entry.get("breaker_before")
        start = c0 - BREAKER_WIDTH[before] if before else c0
        filler_count += _fill_span(pos, start, place_fn, io_cells)
        if before:
            place_fn(start, BREAKER_WIDTH[before], io_cells[before].cell_index())
        place_fn(c0, pad_w_dbu, io_cells[entry["cell"]].cell_index())
        pos = c0 + pad_w_dbu
        after = entry.get("breaker_after")
        if after:
            place_fn(pos, BREAKER_WIDTH[after], io_cells[after].cell_index())
            pos += BREAKER_WIDTH[after]
    filler_count += _fill_span(pos, span_end, place_fn, io_cells)
    return filler_count


def extract_metal(top):
    ly = top.layout()
    tracer = kdb.LayoutToNetlist(kdb.RecursiveShapeIterator(ly, top, []))
    # M1, Via1, M2, Via2, M3, Via3, M4, Via4, M5. Exclude all text labels.
    stack = [
        tracer.make_polygon_layer(ly.layer(layer, 0), str(layer))
        for layer in (34, 35, 36, 38, 42, 40, 46, 41, 81)
    ]
    for metal in stack[::2]:
        tracer.connect(metal)
    for lower, upper in itertools.pairwise(stack):
        tracer.connect(lower, upper)
    tracer.extract_netlist()

    return tracer, stack


def check_routes(top, pinmap, extraction=None):
    tracer, stack = extraction if extraction is not None else extract_metal(top)
    expected = routing.endpoints(pinmap, routing.instances(top, pinmap))
    groups = {}
    owners = {}
    for net, ports in expected.items():
        cluster = None
        groups[net] = {}
        for port, (metal, point) in ports.items():
            found = tracer.probe_net(stack[2 * (metal - 1)], point)
            if found is None or found.circuit().name != top.name:
                raise ValueError(f"{net}: disconnected {port} at {point}")
            key = found.cluster_id
            if key in owners and owners[key] != net:
                raise ValueError(f"short between {owners[key]} and {net} at {port}")
            if cluster is not None and key != cluster:
                raise ValueError(f"{net}: disconnected {port} at {point}")
            owners[key] = net
            cluster = key
            groups[net][port] = {
                "metal": metal,
                "xy_um": [round(point.x, 4), round(point.y, 4)],
            }
    return groups


def check_island_connectivity(top, pinmap, extraction=None):
    """Trace unlabeled metal and vias in the placed layout, including the bond return."""
    ly = top.layout()
    geom = pinmap["geometry_um"]
    pad_width = geom["pad_size"][0]
    north_y = geom["die_area"][3] - geom["pad_edge_spacing"]

    def north(slot, x, y):
        # Transform foundry-local pin coordinates through the north pad's R180.
        right = (
            geom["horizontal_pad_start"]
            + slot * geom["horizontal_pad_pitch"]
            + pad_width
        )
        return kdb.DPoint(right - x, north_y - y)

    island = pinmap["ring_slots"]["north"][5]
    cuts = []
    for key, side in (("breaker_before", 1), ("breaker_after", -1)):
        width = BREAKER_WIDTH[island[key]] * ly.dbu
        mid = north(5, (pad_width if side == 1 else 0) + side * width / 2, 0)
        centre = mid.to_itype(ly.dbu)
        x, y = centre.x, centre.y
        cut = kdb.Box(x, y - _dbu(350), x + 1, y)
        # The LEF's two VSS stripes are the only M3-M5 metal through each cut.
        vss = kdb.Region()
        for lo, hi in ((246, 253), (318, 325)):
            vss.insert(kdb.Box(x, y - _dbu(hi), x + 1, y - _dbu(lo)))
        for layer in (42, 46, 81):
            shapes = top.begin_shapes_rec_touching(ly.layer(layer, 0), cut)
            if not ((kdb.Region(shapes) & kdb.Region(cut)) ^ vss).is_empty():
                raise ValueError(f"{key} fails rail isolation on GDS layer {layer}/0")

        cuts.append({"cell": island[key], "x_mid_um": mid.x})

    tracer, stack = extraction if extraction is not None else extract_metal(top)

    def probe(slot, x, y, layer=-1):
        point = north(slot, x, y)
        net = tracer.probe_net(stack[layer], point)
        if net is None:
            raise ValueError(f"missing conductor at North[{slot}] {point}")
        return net.circuit().name, net.cluster_id

    program = probe(5, 37.5, 30)
    ground = probe(2, 37.5, 30)
    logic = probe(3, 37.5, 30)
    if program == logic or program == ground or ground == logic:
        raise ValueError("short between program, 3.3 V or ground bonds")
    if (
        any(probe(5, 0.5, y) != program for y in (121, 257))
        or probe(5, 6, 348, 2) != program
    ):
        raise ValueError("program bond disconnected from island rails or Metal2 exit")
    for slot in (4, 6):
        if any(probe(slot, 0.5, y) != logic for y in (121, 257)):
            raise ValueError(
                f"DVDD/VDD at North[{slot}] disconnected from the 3.3 V bond"
            )
    for slot in (4, 5, 6):
        if any(probe(slot, 0.5, y) != ground for y in (77, 249, 321)):
            raise ValueError(
                f"open DVSS/VSS return from North[{slot}] to the ground bond"
            )

    return {
        "breaker_sections": cuts,
        "through_rails_m3_m4_m5": ["VSS"],
        "program_bond": island["slot"],
        "return_bond": pinmap["ring_slots"]["north"][2]["slot"],
        "logic_bond": pinmap["ring_slots"]["north"][3]["slot"],
        "distinct_bond_nets": 3,
    }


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
    island = pinmap["ring_slots"]["north"][5]
    needed_io = sorted(
        ALLOWED_PAD_CELLS
        | {island["breaker_before"], island["breaker_after"]}
        | {CORNER_CELL}
        | {name for _, name in FILLER_CELLS}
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
    def place_south(p, w, ci):
        top.insert(
            kdb.CellInstArray(ci, kdb.Trans(0, False, kdb.Point(p, _dbu(edge_sp))))
        )

    # North (R180, y = ry1, origin at x_left + width)
    def place_north(p, w, ci):
        top.insert(
            kdb.CellInstArray(ci, kdb.Trans(2, False, kdb.Point(p + w, _dbu(ry1))))
        )

    # East (R90, x = rx1, increasing y)
    def place_east(p, w, ci):
        top.insert(kdb.CellInstArray(ci, kdb.Trans(1, False, kdb.Point(_dbu(rx1), p))))

    # West (R270, x = edge_sp, origin at y_bottom + width)
    def place_west(p, w, ci):
        top.insert(
            kdb.CellInstArray(ci, kdb.Trans(3, False, kdb.Point(_dbu(edge_sp), p + w)))
        )

    ring_edges = (
        ("south", h_span_start, h_span_end, h_start, h_pitch, place_south),
        ("north", h_span_start, h_span_end, h_start, h_pitch, place_north),
        ("east", v_span_start, v_span_end, v_start, v_pitch, place_east),
        ("west", v_span_start, v_span_end, v_start, v_pitch, place_west),
    )
    for edge, span_start, span_end, pad_start, pad_pitch, place_fn in ring_edges:
        filler_count += _place_ring_edge(
            ring_slots[edge],
            span_start,
            span_end,
            pad_start,
            pad_pitch,
            pad_w_dbu,
            place_fn,
            io_cells,
        )

    # Connect the clamp return to the VSS bus inside the R180 power pad.
    island_origin = kdb.Point(_dbu(h_start + 5 * h_pitch) + pad_w_dbu, _dbu(ry1))
    island_trans = kdb.Trans(2, False, island_origin)
    strap = pinmap["vprog_path_analysis"]["voltage_domain_check"][
        "return_m5_pad_local_um"
    ]
    top.shapes(ly.layer(81, 0)).insert(island_trans * kdb.Box(*map(_dbu, strap)))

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
        box = _dbbox_tuple(ibb)
        check_box_contained(box, core_area, macro_name)
        macro_boxes.append((macro_name, box))
        placed_macros[macro_name] = {
            "origin_um": [ox, oy],
            "bbox_um": list(box),
            "size_um": [round(ibb.width(), 4), round(ibb.height(), 4)],
        }
    check_boxes_disjoint(macro_boxes)

    routing.route_die(top, pinmap)

    # Validate top-level outline containment across all placed instances
    top_box = _dbbox_tuple(top.dbbox())
    if top_box != die_area:
        raise ValueError(
            f"die_top bbox {top_box} does not match slot outline {die_area}"
        )
    for inst in top.each_inst():
        box = _dbbox_tuple(inst.dbbox())
        check_box_contained(box, die_area, inst.cell.name)

    if len(list(ly.top_cells())) != 1:
        raise ValueError(
            f"expected 1 top cell, found {[c.name for c in ly.top_cells()]}"
        )

    opts = kdb.SaveLayoutOptions()
    opts.gds2_write_timestamps = False
    Path(out_gds).parent.mkdir(parents=True, exist_ok=True)
    ly.write(str(out_gds), opts)

    # Probe the serialized geometry with labels excluded from connectivity.
    routed = kdb.Layout()
    routed.read(str(out_gds))
    physical = routed.top_cell()
    extraction = extract_metal(physical)
    connectivity = check_routes(physical, pinmap, extraction)
    island_connectivity = check_island_connectivity(physical, pinmap, extraction)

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
            "ring_breakers": 2,
            "core_macros": len(placed_macros),
            "top_instances": top.child_instances(),
            "pad_openings_layer_37_0": pad_opening_count,
        },
        "macros": placed_macros,
        "island_connectivity": island_connectivity,
        "route_endpoints": connectivity,
        "program_sections": routing.program_sections(physical, pinmap),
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


def write_top_spice(pinmap, out_spice, io_spice):
    """Write a structural top-level SPICE netlist for die_top."""
    validate_pinmap(pinmap)
    pins = [p["net"] for p in pinmap["assigned_pads"]]
    lines = [
        "* Structural die-level reference netlist for the 2 x 2 demo variant.",
        "* Generated by layout/gen_die_top.py from layout/die_top_pinmap.json.",
        "* Template: wafer-space/gf180mcu-project-template @ 01a69b1d (slot 0p5x0p5).",
        "* Island reference. Core routing and the remaining ring are outside this subcircuit.",
        "* Xprog ports in foundry order: DVDD (bond), DVSS (clamp return), VSS.",
        "",
        f".subckt {pinmap['top_cell']} {' '.join(pins)}",
    ]
    island = pinmap["ring_slots"]["north"][5]
    instances = [
        ("Xwest", "vss", island["breaker_before"]),
        ("Xprog", "vprog vss vss", island["cell"]),
        ("Xeast", "vss", island["breaker_after"]),
    ]
    lines.extend(f"{name} {nets} {cell}" for name, nets, cell in instances)
    lines.extend([".ends", ""])

    # Keep the reference self-contained and byte-reproducible across PDK roots.
    library = Path(io_spice).read_text()
    lines.append(library.split(".SUBCKT", 1)[0].rstrip())
    for cell in dict.fromkeys(cell for _, _, cell in instances):
        match = re.search(
            rf"^\.SUBCKT {re.escape(cell)} .*?^\.ENDS\b[^\n]*",
            library,
            flags=re.MULTILINE | re.DOTALL | re.IGNORECASE,
        )
        if match is None:
            raise ValueError(f"missing foundry subcircuit {cell}")
        lines.extend(["", match[0], ""])
    Path(out_spice).write_text("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--pinmap", required=True, help="Path to layout/die_top_pinmap.json"
    )
    ap.add_argument("--io-gds", required=True, help="Path to PDK gf180mcu_fd_io.gds")
    ap.add_argument("--io-spice", help="Foundry IO library for the island reference")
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
        library = args.io_spice or (
            Path(args.io_gds).parent.parent / "spice" / "gf180mcu_fd_io.spice"
        )
        write_top_spice(pinmap, args.spice, library)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
