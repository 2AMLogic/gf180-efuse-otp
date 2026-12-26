"""Pad escapes, channel wiring and power distribution for the fixed 2 × 2 floorplan."""

import itertools

import klayout.db as kdb

METAL = {1: 34, 2: 36, 3: 42, 4: 46, 5: 81}
VIA = {1: 35, 2: 38, 3: 40, 4: 41}
CTRL = "efuse_otp_ctrl"
ARRAY = "efuse_otp_array"
# Where the core ring meets the array's south Metal4 supply buses (route_array):
# 14 um west of the array origin, at each bus's own y.
ARRAY_BUS_TAP_X = -14.0
ARRAY_BUS_TAP_Y = {"vss": -78.0, "vdd33": -120.0}


def instances(top, pinmap):
    """Index actual placed instances. Edges increase in slot order in die coordinates."""
    result = {}
    edges = {edge: [] for edge in pinmap["ring_slots"]}
    pad_cells = {p["cell"] for slots in pinmap["ring_slots"].values() for p in slots}
    for inst in top.each_inst():
        if inst.cell.name in pinmap["macros"]:
            result[inst.cell.name] = inst
        elif inst.cell.name in pad_cells:
            edge = ("south", "east", "north", "west")[inst.trans.angle]
            edges[edge].append(inst)
    for edge, pads in edges.items():
        pads.sort(
            key=lambda i: (
                i.trans.disp.x if edge in ("south", "north") else i.trans.disp.y
            )
        )
        for slot, inst in zip(pinmap["ring_slots"][edge], pads, strict=True):
            if inst.cell.name != slot["cell"]:
                raise ValueError(f"wrong IO cell at {slot['slot']}")
            result[slot["slot"]] = inst
    return result


def pin_points(inst, name, level):
    """Read the GDS pin texts for their positions only, in die coordinates."""
    cell = inst.cell
    li = cell.layout().layer(METAL[level], 10)
    return sorted(
        (inst.dtrans * s.dtext.trans.disp.to_p())
        for s in cell.shapes(li).each()
        if s.is_text() and s.text.string == name
    )


def pin_point(inst, name, level):
    points = pin_points(inst, name, level)
    if len(points) != 1:
        raise ValueError(
            f"expected one Metal{level} pin {inst.cell.name}/{name}, found {len(points)}"
        )
    return points[0]


def bond(inst):
    cell = inst.cell
    glass = kdb.Region(cell.begin_shapes_rec(cell.layout().layer(37, 0))).merged()
    if glass.count() != 1:
        raise ValueError(f"expected one bond opening in {cell.name}")
    return inst.dtrans * glass.bbox().center().to_dtype(cell.layout().dbu)


def endpoints(pinmap, placed):
    """Intended port groups. The checker probes conductors at these coordinates."""
    nets = {}

    def add(net, path, level, point):
        nets.setdefault(net, {})[path] = (level, point)

    def macro_pin(net, path):
        macro, name = path.split("/")
        level = 1 if macro == ARRAY else 5 if name in ("VDD", "VSS") else 2
        add(net, path, level, pin_point(placed[macro], name, level))

    for pad in pinmap["assigned_pads"]:
        net, slot, pin = pad["net"], pad["ring_slot"], pad["core_pin"]
        if pad["group"] == "supply":
            for shared in [slot, *pad.get("shared_ring_slots", [])]:
                add(net, f"{shared}/bond", 5, bond(placed[shared]))
        else:
            p = pin_point(placed[slot], pin, 2)
            add(net, f"{slot}/{pin}", 2, p)
        for pin, rail in pad.get("tie_offs", {}).items():
            p = pin_point(placed[slot], pin, 2)
            add({"VDD": "vdd33", "VSS": "vss"}[rail], f"{slot}/{pin}", 2, p)
        for path in pad["core_targets"]:
            macro_pin(net, path)
    for net, targets in pinmap["macro_interconnect"].items():
        for path in targets:
            macro_pin(net, path)
    return nets


class Wiring:
    """Manhattan wires and 0.26 µm GF180 via cuts. Geometry arguments are in µm."""

    def __init__(self, top):
        self.top = top
        self.ly = top.layout()

    def box(self, layer, x0, y0, x1, y1):
        self.top.shapes(self.ly.layer(layer, 0)).insert(
            kdb.DBox(x0, y0, x1, y1).to_itype(self.ly.dbu)
        )

    def wire(self, level, width, *points):
        half = width / 2
        for (x0, y0), (x1, y1) in itertools.pairwise(points):
            if x0 != x1 and y0 != y1:
                raise ValueError(f"non-Manhattan segment {(x0, y0), (x1, y1)}")
            self.box(
                METAL[level],
                min(x0, x1) - half,
                min(y0, y1) - half,
                max(x0, x1) + half,
                max(y0, y1) + half,
            )

    def stack(self, low, high, x, y, *, cols=1, rows=1, existing_low=False):
        # 0.64 pitch also clears the 0.36 spacing rule for large arrays.
        dx, dy = (cols - 1) * 0.32, (rows - 1) * 0.32
        for level in range(low, high + 1):
            if level != low or not existing_low:
                half = 0.4 if level == 5 else 0.25
                self.box(
                    METAL[level],
                    x - dx - half,
                    y - dy - half,
                    x + dx + half,
                    y + dy + half,
                )
        for level in range(low, high):
            for i in range(cols):
                for j in range(rows):
                    cx, cy = x - dx + i * 0.64, y - dy + j * 0.64
                    self.box(VIA[level], cx - 0.13, cy - 0.13, cx + 0.13, cy + 0.13)


def route_power(w, pinmap, placed, ports):
    x0, y0, x1, y1 = pinmap["geometry_um"]["core_area"]
    ring = {}
    for net, inset, width in (("vss", 10, 16), ("vdd33", 36, 6)):
        left, bottom, right, top = x0 + inset, y0 + inset, x1 - inset, y1 - inset
        ring[net] = (left, bottom, right, top)
        w.wire(
            3,
            width,
            (left, bottom),
            (right, bottom),
            (right, top),
            (left, top),
            (left, bottom),
        )
        pad = next(p for p in pinmap["assigned_pads"] if p["net"] == net)
        for p in pin_points(placed[pad["ring_slot"]], pad["core_pin"], 2):
            w.wire(2, 5, (p.x, p.y), (p.x, bottom))
            w.stack(2, 3, p.x, bottom, cols=6, rows=4)

        ctrl_pin = "VSS" if net == "vss" else "VDD"
        p = ports[net][f"{CTRL}/{ctrl_pin}"][1]
        w.wire(5, 4, (left, p.y), (p.x, p.y))
        w.stack(3, 5, left, p.y, cols=5, rows=5)
        # Array south M4 buses from route_array: contact their west ends,
        # independently checked at the sense macro's labeled M1 supply pins.
        tap = placed[ARRAY].dtrans * kdb.DPoint(ARRAY_BUS_TAP_X, ARRAY_BUS_TAP_Y[net])
        w.wire(4, width if net == "vss" else 4, (left, tap.y), (tap.x, tap.y))
        w.stack(
            3,
            4,
            left,
            tap.y,
            cols=8 if net == "vss" else 4,
            rows=8 if net == "vss" else 4,
        )

    pad = next(p for p in pinmap["assigned_pads"] if p["net"] == "vprog")
    island = placed[pad["ring_slot"]]
    rating = pinmap["vprog_path_analysis"]["current_rating_check"]
    exits = pin_points(island, pad["core_pin"], 2)
    widths = rating["core_m2_port_widths_um"]
    header_y = island.dtrans.disp.y - 375
    # End each finger flat, inside the LEF port; avoid widening inside the IO.
    for p, width in zip(exits, widths, strict=True):
        w.box(METAL[2], p.x - width / 2, header_y - 9, p.x + width / 2, p.y)
    cx = (exits[0].x + exits[-1].x) / 2
    w.box(
        METAL[2],
        exits[0].x - widths[0] / 2,
        header_y - 9,
        exits[-1].x + widths[-1] / 2,
        header_y + 9,
    )
    w.stack(2, 4, cx, header_y, cols=26, rows=26)
    tap = placed[ARRAY].dtrans * kdb.DPoint(185, -104)
    # Run east of both macros before entering the 24 µm M4 program bus.
    east = placed[ARRAY].dbbox().right + 40
    above = placed[ARRAY].dbbox().top + 60
    w.wire(
        4, 18, (cx, header_y), (cx, above), (east, above), (east, tap.y), (tap.x, tap.y)
    )
    return ring


def program_comb(top, island, pin, expected_widths):
    """Prove full-width Metal2 coverage from each placed DVDD port to the header."""
    ly = top.layout()
    layer = ly.layer(METAL[2], 0)
    m2 = kdb.Region(top.shapes(layer))
    pad_m2 = kdb.Region(island.cell.begin_shapes_rec(layer)).transformed(island.trans)
    x, edge = bond(island).x, island.dbbox().bottom
    # Measure the die/pad overlap just inside the core-facing port edge.
    face = kdb.DBox(island.dbbox().left, edge, island.dbbox().right, edge + ly.dbu)
    contacts = (m2 & pad_m2 & kdb.Region(face.to_itype(ly.dbu))).merged()
    fingers = sorted((p.bbox() for p in contacts.each()), key=lambda b: b.left)
    widths = [round(f.width() * ly.dbu, 3) for f in fingers]
    if widths != expected_widths:
        raise ValueError(f"program Metal2 feed widths differ from LEF: {widths}")
    # Sample the header height in the gap between the two central fingers.
    sample = kdb.DBox(x - 0.5, edge - 45, x + 0.5, edge).to_itype(ly.dbu)
    cross_section = (m2 & kdb.Region(sample)).merged()
    if not cross_section.is_box():
        raise ValueError("program Metal2 header is missing or split")
    span = cross_section.bbox()
    feeds = kdb.Region()
    for p, finger in zip(pin_points(island, pin, 2), fingers, strict=True):
        # One DBU inside the port, both pad metal and die metal must cover
        # the full credited width. Check every DBU down to the header as well.
        point = p.to_itype(ly.dbu)
        port = kdb.Box(finger.left, point.y - 1, finger.right, point.y)
        if not port.contains(point) or not (kdb.Region(port) - pad_m2).is_empty():
            raise ValueError(f"program Metal2 feed misses pad port at {p}")
        feeds.insert(kdb.Box(port.left, span.top, port.right, port.top))
    if not (feeds - m2).is_empty():
        raise ValueError("program Metal2 feed opens or narrows before the header")
    # Verify the measured height across the whole comb, including its outer feeds.
    header = kdb.Box(feeds.bbox().left, span.bottom, feeds.bbox().right, span.top)
    if not (kdb.Region(header) - m2).is_empty():
        raise ValueError("program Metal2 header opens or narrows between feeds")
    return widths, header


def program_m4_path_width(array, layer, trunk, trunk_width):
    """Measure the narrowest Metal4 section through the array bus, in DBU."""
    # Probe the interior of route_array's south vprog bus in macro coordinates,
    # independently of where the die-level tap lands.
    probe = kdb.DBox(0, -105, 1, -103).to_itype(array.cell.layout().dbu)
    metal = kdb.Region(array.cell.begin_shapes_rec(layer)).merged()
    bus = metal.interacting(kdb.Region(probe))
    # Minimum coherence keeps a corner-only contact as two polygons.
    path = (trunk + bus.transformed(array.trans)).merged(True, 0)
    if bus.count() != 1 or path.count() != 1:
        raise ValueError("program Metal4 trunk does not join the array program bus")
    narrower = path.width_check(trunk_width)
    return min((pair.distance() for pair in narrower.each()), default=trunk_width)


def program_sections(top, pinmap):
    """Measure the die-added program metal and via banks on the streamed GDS."""
    ly = top.layout()
    pad = next(p for p in pinmap["assigned_pads"] if p["net"] == "vprog")
    placed = instances(top, pinmap)
    island = placed[pad["ring_slot"]]
    rating = pinmap["vprog_path_analysis"]["current_rating_check"]
    widths, header = program_comb(
        top, island, pad["core_pin"], rating["core_m2_port_widths_um"]
    )

    x, edge = bond(island).x, island.dbbox().bottom

    def window(y0, y1):
        return kdb.Region(kdb.DBox(x - 38, y0, x + 38, y1).to_itype(ly.dbu))

    stack = window(edge - 45, edge)
    plate = (kdb.Region(top.shapes(ly.layer(METAL[3], 0))) & stack).merged()
    if not plate.is_box():
        raise ValueError("program Metal3 landing must be one solid rectangle")

    # Identify the outgoing trunk below the stack, so a separate Metal4
    # patch over some cuts cannot contribute to its current rating.
    m4_layer = ly.layer(METAL[4], 0)
    m4 = kdb.Region(top.shapes(m4_layer)).merged()
    straight = (m4 & window(edge - 55, edge - 54)).merged()
    if not straight.is_box():
        raise ValueError("program trunk has no single straight section below the stack")
    trunk = m4.interacting(straight)
    trunk_width = straight.bbox().width()
    if not trunk.width_check(trunk_width).is_empty():
        raise ValueError("program trunk narrows below its straight section")
    path_width = program_m4_path_width(placed[ARRAY], m4_layer, trunk, trunk_width)

    cuts = {}
    cut_size = round(0.26 / ly.dbu)
    for i, conductor in ((2, kdb.Region(header)), (3, trunk)):
        bank = kdb.Region(top.shapes(ly.layer(VIA[i], 0))).interacting(stack)
        if not (bank - plate).is_empty():
            raise ValueError(f"Via{i} outside program landing")
        cuts[f"via{i}"] = sum(
            p.is_box() and p.bbox().width() == p.bbox().height() == cut_size
            for p in bank.inside(plate & conductor).each()
        )
    sections = {
        "m2_parallel_exit_widths_um": sorted(widths),
        "m2_header_width_um": round(header.height() * ly.dbu, 3),
        "m3_landing_side_um": round(
            min(plate.bbox().width(), plate.bbox().height()) * ly.dbu, 3
        ),
        "m4_trunk_width_um": round(trunk_width * ly.dbu, 3),
        "m4_trunk_to_array_min_width_um": round(path_width * ly.dbu, 3),
        "cuts_per_level": cuts,
    }
    min_metal = min(
        sum(widths),
        sections["m2_header_width_um"],
        sections["m3_landing_side_um"],
        sections["m4_trunk_to_array_min_width_um"],
    )
    metal_ma = min_metal * rating["m2_dc_limit_ma_per_um"]
    via_ma = min(cuts.values()) * rating["via_dc_limit_ma_per_cut"]
    sections["limiting_metal_ma"] = round(metal_ma, 5)
    sections["limiting_via_bank_ma"] = round(via_ma, 3)
    target = pinmap["vprog_path_analysis"]["program_current"]["min_ma"]
    if min(metal_ma, via_ma) < target:
        raise ValueError(f"program trunk below {target} mA: {sections}")
    return sections


# Access existing array conductors away from the dense M1 device metal.
# Coordinates are LOCAL to efuse_otp_array. The checker probes its M1 pins.
# The two col_sel taps sit on the centre of the column's 0.30 um col_sel
# Metal3 lane, 36.28 um east of the column origin and one column pitch
# (135.14 um) further: the pitch and lane the array is routed at (#581 moved
# them from 135.71 and 36.31). route_array_pin refuses a tap that is not
# wholly on the array's metal.
ARRAY_ACCESS = {
    "row_sel[0]": (3, -17.22, 9),
    "row_sel[1]": (3, -17.22, 31),
    "col_sel[0]": (3, 171.42, -22),
    "col_sel[1]": (3, 36.28, -22),
    "prog_strobe": (4, 87, -15),
    "sense_en": (4, 94, -18),
    "sense_out": (3, 138.21, -54),
    "clk": (3, 76.20, -54),
}


def route_pad(w, pad, ports, ring, track, channel_y):
    """Tie the IO controls and bring its core port to the channel on Metal2."""
    slot = pad["ring_slot"]
    south = pad["edge"] == "south"
    for pin, rail in pad["tie_offs"].items():
        supply = "vss" if rail == "VSS" else "vdd33"
        p = ports[supply][f"{slot}/{pin}"][1]
        left, bottom, right, upper = ring[supply]
        target = (p.x, bottom) if south else (left, p.y)
        w.wire(2, 0.32, (p.x, p.y), target)
        w.stack(2, 3, *target)
        # The first/last edge pads extend past the core ring corners.
        landing = (
            (max(left, min(p.x, right)), bottom)
            if south
            else (left, max(bottom, min(p.y, upper)))
        )
        w.wire(3, 0.5, target, landing)
    p = ports[pad["net"]][f"{slot}/{pad['core_pin']}"][1]
    lane = 680 + 6 * track
    x0, y0 = (p.x, 900 + 5 * track) if south else (400, p.y)
    w.wire(2, 0.32, (p.x, p.y), (x0, y0))
    w.stack(2, 4, x0, y0)
    w.wire(4, 0.5, (x0, y0), (lane, y0))
    w.stack(2, 4, lane, y0)
    w.wire(2, 0.5, (lane, y0), (lane, channel_y))
    w.stack(2, 4, lane, channel_y)
    return lane


VIA_CUT_UM = 0.26  # the deck's fixed via3 square (gf180mcu 7.14)


def require_metal_under(array, level, lx, ly, name):
    """Refuse an access whose via would hang off the array conductor it lands
    on. ARRAY_ACCESS states the array as routed; when a re-route moves a lane
    (#581: the col_sel lanes stepped 0.03 um west) a via on the old coordinate
    leaves the lane, and the deck reports that far downstream as a via-rule
    marker naming no cause."""
    ly_dbu = array.cell.layout().dbu
    half = VIA_CUT_UM / 2
    need = kdb.Region(kdb.DBox(lx - half, ly - half, lx + half, ly + half).to_itype(ly_dbu))
    metal = kdb.Region(array.cell.begin_shapes_rec(array.cell.layout().layer(METAL[level], 0))).merged()
    if (need - metal).count():
        raise ValueError(f"{name}: access at ({lx}, {ly}) is not wholly on efuse_otp_array Metal{level}")


def route_array_pin(w, array, name, channel_y):
    """Escape an array pin to its Metal4 channel track via Metal5."""
    level, lx, ly = ARRAY_ACCESS[name]
    tr = array.dtrans
    tap = tr * kdb.DPoint(lx, ly)
    require_metal_under(array, level, lx, ly, name)
    w.stack(level, 5, tap.x, tap.y, existing_low=True)
    x = tap.x
    if name == "row_sel[1]":
        # Both row inputs share an x coordinate. Escape row 1 north.
        turn = tr * kdb.DPoint(-33, 50)
        w.wire(5, 0.8, (x, tap.y), (x, turn.y))
        w.stack(4, 5, x, turn.y)
        w.wire(4, 0.5, (x, turn.y), (turn.x, turn.y))
        w.stack(4, 5, turn.x, turn.y)
        x, tap = turn.x, turn
    w.wire(5, 0.8, (x, tap.y), (x, channel_y))
    w.stack(4, 5, x, channel_y)
    return x


def route_die(top, pinmap):
    placed = instances(top, pinmap)
    ports = endpoints(pinmap, placed)
    w = Wiring(top)
    ring = route_power(w, pinmap, placed, ports)
    pads = {p["net"]: p for p in pinmap["assigned_pads"] if p["group"] != "supply"}
    channel = placed[CTRL].dbbox().top + 5
    for i, net in enumerate([*pads, *pinmap["macro_interconnect"]]):
        y = channel + 3 * i
        xs = []
        if net in pads:
            xs.append(route_pad(w, pads[net], ports, ring, i, y))

        for path, (_, p) in ports[net].items():
            macro, name = path.rsplit("/", 1)
            if macro == CTRL:
                w.wire(2, 0.28, (p.x, p.y), (p.x, y))
                w.stack(2, 4, p.x, y)
                xs.append(p.x)
            elif macro == ARRAY:
                xs.append(route_array_pin(w, placed[ARRAY], name, y))
        w.wire(4, 0.5, (min(xs), y), (max(xs), y))

    # DM.n.3 needs 2 µm between new conductors and existing dummy metal.
    # Remove only colliding tiles from the die's private macro-fill copies.
    for macro in (ARRAY, CTRL):
        inst = placed[macro]
        (fill,) = (
            i for i in inst.cell.each_inst() if i.cell.name.endswith("__density_fill")
        )
        to_local = (inst.trans * fill.trans).inverted()
        for layer in METAL.values():
            routes = kdb.Region(top.shapes(w.ly.layer(layer, 0))).transformed(to_local)
            shapes = fill.cell.shapes(w.ly.layer(layer, 4))
            retained = kdb.Region(shapes).not_interacting(routes.sized(2000))
            shapes.clear()
            shapes.insert(retained)
