#!/usr/bin/env python3
"""Assemble the 2 x 2 demo-variant die top (pad ring, array, and controller).

Composes the committed 2 x 2 array GDS (layout/variant-2x2/efuse_otp_array.gds),
the committed 2 x 2 controller GDS (layout/variant-2x2/efuse_otp_ctrl.gds), and
the foundry gf180mcu_fd_io pad ring for the wafer.space 0.5 x 0.5 slot
(wafer-space/gf180mcu-project-template @ 01a69b1d, librelane/slots/slot_0p5x0p5.yaml)
into a single deterministic 0.001 um DBU GDSII stream inside the 1936 x 2531 um
slot outline. The wafer.space perimeter closes the die: the PDK generator's
seal ring in the reserved 26 um band, the template's four CoB ID/marker cells,
and dummy fill over the empty core (#523).

The foundry bond pad leaves Metal2, Metal3 and Metal4 slots under its opening
that the native CUP.3 rule forbids. The pad cells are used as released and
the die closes the slots itself: under every bond opening, the foundry
plate's outline on each of those metals in die_top (#536).

Inputs are driven by layout/die_top_pinmap.json. Disambiguates the shared
`density_fill` cell name between the array and controller streams before
importing so neither partition's fill leaks into the other.

Also writes the die-level reference netlist the assembled stream is compared
against (write_top_spice): every instance as a pin-only black box, wired as
the pad map intends.
"""

import argparse
import hashlib
import importlib
import importlib.util
import itertools
import json
import re
import sys
from pathlib import Path

import klayout.db as kdb

# die-top.sh invokes Python in isolated mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fill_partitions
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

# The template's macro orientations (librelane/macros) in LEF/DEF notation and
# the KLayout rotation each one places the cell at.
DEF_ROTATIONS = {"N": 0, "E": 1, "S": 2, "W": 3}
WS_ID_CELLS = (
    "gf180mcu_ws_ip__qrcode_id",
    "gf180mcu_ws_ip__shuttle_id",
    "gf180mcu_ws_ip__project_id",
    "gf180mcu_ws_ip__marker",
)
SEAL_RING_TYPES = frozenset(("bonding", "flip-chip"))
# The generator also offers MetalTop, which the shuttle's stack excludes
# (precheck check_size.py forbids 53/0 and 82/0).
SEAL_RING_METALS = ("Metal3", "Metal4", "Metal5")

# The foundry bond pad (gf180mcu_fd_io, Bondpad_5LM) is a solid Metal5 plate
# over Metal2, Metal3 and Metal4 drawn as rails: 1.7 um stripes on a 2 um
# pitch, so 0.3 um slots, under the 37/0 opening. The native deck's CUP.3
# (rule_decks/cup.rb) allows no slot narrower than 1 um in metal that touches
# a bond opening; metal that touches a guard_ring_mk is its only exemption,
# and the foundry cells carry none. The die closes the slots at its own level
# (#536): under every bond opening, the foundry plate's outline on each
# slotted metal. The pad cells stay as released.
PAD_OPENING = (37, 0)
PAD_PLATE = (81, 0)
PAD_PLATE_METALS = ((36, 0), (42, 0), (46, 0))
CUP_MIN_SPACE_UM = 1.0

# Die-level dummy fill: one cell, the slot's CORE_AREA as its extent, and the
# layers whose global floor the routed die leaves short (density.rb M1.4, M2.4
# and PL.8). Metal3..Metal5 and COMP clear their floors before any die fill.
DIE_FILL_CELL = "die_top__density_fill"
DIE_FILL_MACRO_MARGIN_UM = 6.0  # kept from each macro's bbox: macros fill themselves
DIE_FILL_METALS = (1, 2)
# density.rb, per drawing layer (its dummy is the same layer at datatype 4):
# name, drawing layer, floor rule, floor %, ceiling rule, ceiling %.
DIE_DENSITY_RULES = (
    ("COMP", fill_partitions.COMP, "DCF.1b", 25, "DCF.1d", 70),
    ("Poly2", fill_partitions.POLY2, "PL.8", 14, None, None),
) + tuple(
    (f"Metal{n}", ld, f"M{n}.4", 30, None, None)
    for n, ld in fill_partitions.METALS.items()
)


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


def validate_perimeter(pinmap):
    """Validate the seal ring, wafer.space asset and die-fill blocks of the pin map."""
    ring, ws, die_fill = (
        pinmap.get(key) for key in ("seal_ring", "wafer_space", "die_fill")
    )
    if not all(isinstance(block, dict) for block in (ring, ws, die_fill)):
        raise TypeError("pinmap missing seal_ring, wafer_space or die_fill object")
    if ring.get("metal_level") not in SEAL_RING_METALS:
        raise ValueError(
            f"unsupported seal ring metal level {ring.get('metal_level')!r}"
        )
    if ring.get("sealring_type") not in SEAL_RING_TYPES:
        raise ValueError(f"unsupported seal ring type {ring.get('sealring_type')!r}")
    if ring.get("keepout_um") != pinmap["geometry_um"]["pad_edge_spacing"]:
        raise ValueError("seal ring keep-out must equal the reserved pad edge spacing")
    layers = ring.get("layers")
    if (
        not isinstance(layers, dict)
        or not layers
        or not all(
            re.fullmatch(r"\d+/\d+", layer)
            and isinstance(row.get("area_um2"), (int, float))
            and isinstance(row.get("polygons"), int)
            for layer, row in layers.items()
        )
    ):
        raise ValueError(
            "seal_ring.layers must record area_um2 and polygons for every layer the "
            "PDK generator draws"
        )

    precheck = ws.get("precheck")
    if not isinstance(precheck, dict) or not all(
        precheck.get(key) for key in ("repository", "revision")
    ):
        raise ValueError(
            "wafer_space.precheck must name the pinned precheck repository and revision"
        )
    cells = ws.get("id_cells")
    if (
        not isinstance(cells, list)
        or tuple(c.get("name") for c in cells) != WS_ID_CELLS
    ):
        raise ValueError(
            f"wafer_space.id_cells must list {WS_ID_CELLS} in template order"
        )
    for asset in (ws.get("golden_mask"), *cells):
        if not isinstance(asset, dict) or not asset.get("file"):
            raise ValueError("every wafer_space asset needs a file name")
        if not re.fullmatch(r"[0-9a-f]{64}", str(asset.get("sha256"))):
            raise ValueError(f"{asset['file']}: sha256 must pin the vendored copy")
    if ws["golden_mask"].get("layer") != [37, 0]:
        raise ValueError("wafer_space.golden_mask.layer must be the pad opening 37/0")
    for cell in cells:
        if cell["orientation"] not in DEF_ROTATIONS:
            raise ValueError(
                f"{cell['name']}: unsupported orientation {cell['orientation']!r}"
            )
        if cell["precheck_bbox_um"][:2] != cell["location_um"]:
            raise ValueError(
                f"{cell['name']}: precheck bbox must start at the template location"
            )

    if die_fill.get("cell") != DIE_FILL_CELL:
        raise ValueError(f"die_fill.cell must be {DIE_FILL_CELL!r}")
    if die_fill.get("extent_um") != pinmap["geometry_um"]["core_area"]:
        raise ValueError("die fill extent must be the slot core area")
    layers = die_fill.get("layers")
    if not isinstance(layers, list) or not layers:
        raise ValueError(
            "die_fill.layers must list the dummy layers the die fill draws"
        )
    for layer in layers:
        if not isinstance(layer, str) or not re.fullmatch(r"\d+/\d+", layer):
            raise ValueError(f"die_fill layer {layer!r} is not a GDS layer/datatype")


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


def _region(top, ld):
    """Merged recursive region of GDS layer `ld` below `top` (empty if absent)."""
    index = top.layout().find_layer(*ld)
    if index is None:
        return kdb.Region()
    return kdb.Region(top.begin_shapes_rec(index)).merged()


def oriented_placement(cell_box, orientation, location_um):
    """Trans placing a cell the way the template's LEF/DEF macro placement does:
    rotated about its origin, then moved so the oriented bounding box starts at
    the location (the lower-left corner of the placed macro, OpenROAD's rule).
    `orientation` is the DEF letter (N, E, S, W); E is 90 degrees counter-clockwise.
    """
    if orientation not in DEF_ROTATIONS:
        raise ValueError(f"unsupported macro orientation {orientation!r}")
    rot = DEF_ROTATIONS[orientation]
    turned = kdb.Trans(rot, False, kdb.Vector()) * cell_box
    origin = kdb.Point(*map(_dbu, location_um)) - turned.p1
    return kdb.Trans(rot, False, origin)


def pinned_asset(directory, spec):
    """Path of a vendored wafer.space asset, after checking its pinned SHA-256."""
    path = Path(directory) / spec["file"]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != spec["sha256"]:
        raise ValueError(
            f"{path.name}: sha256 {digest} differs from the pinned {spec['sha256']}"
        )
    return path


def _pdk_sealring(pymacros_dir):
    """Import the pinned PDK's seal ring module (pymacros/sealring_cells/draw_sealring.py)."""
    package_dir = Path(pymacros_dir) / "sealring_cells"
    init = package_dir / "__init__.py"
    if not init.is_file():
        raise ValueError(f"{package_dir} is not the PDK's sealring_cells package")
    spec = importlib.util.spec_from_file_location(
        "sealring_cells", init, submodule_search_locations=[str(package_dir)]
    )
    package = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = package
    # Isolated mode ignores PYTHONDONTWRITEBYTECODE: keep __pycache__ out of the PDK tree.
    write_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(package)
        return importlib.import_module("sealring_cells.draw_sealring")
    finally:
        sys.dont_write_bytecode = write_bytecode


def tree_layers(ly, cell):
    """Merged region of every GDS layer a cell tree draws, keyed (layer, datatype)."""
    out = {}
    for li in ly.layer_indexes():
        region = kdb.Region(cell.begin_shapes_rec(li)).merged()
        if not region.is_empty():
            info = ly.get_info(li)
            out[(info.layer, info.datatype)] = region
    return out


def same_geometry(ly, cell, other_ly, other_cell):
    """True if two cell trees carry the same merged geometry on every layer."""
    ours, theirs = tree_layers(ly, cell), tree_layers(other_ly, other_cell)
    return ours.keys() == theirs.keys() and all(
        (ours[key] ^ theirs[key]).is_empty() for key in ours
    )


def build_seal_ring(pinmap, pymacros_dir):
    """Draw the slot's seal ring from the pinned PDK's own generator cells.

    LibreLane's KLayout.SealRing step instantiates the PDK's gf180mcu_sealring
    PCell at the DIE_AREA size. Its draw_sealring places four edge cells and
    four corner cells, then flattens the ring, which turns the ~305k contact
    and via cuts into as many shapes. This places the same eight cells with the
    same transformations and leaves them as instances, so the cuts stay arrays.
    The result is the generator's: it is returned only after every layer XORs
    empty against draw_sealring's own output for the same slot.
    """
    cfg = pinmap["seal_ring"]
    module = _pdk_sealring(pymacros_dir)
    ly = kdb.Layout()
    ly.dbu = pinmap["geometry_um"]["dbu_um"]
    x0, y0, x1, y1 = pinmap["geometry_um"]["die_area"]
    width, height = x1 - x0, y1 - y0
    edge = module.sealring_edge_width
    if edge != cfg["edge_width_um"]:
        raise ValueError(
            f"PDK seal ring edge is {edge} um, the pin map records {cfg['edge_width_um']}"
        )
    metal, kind = cfg["metal_level"], cfg["sealring_type"]
    e, w, h = (round(v / ly.dbu) for v in (edge, width, height))

    ring = ly.create_cell(cfg["cell"])

    def put(cell, code, x, y):
        ring.insert(
            kdb.CellInstArray(
                cell.cell_index(),
                kdb.Trans(code.rot % 4, code.is_mirror(), kdb.Point(x, y)),
            )
        )

    # The placements are draw_sealring's, in its order.
    vertical = module.draw_sealring_edge(ly, height - 2 * edge, metal, kind)
    put(vertical, kdb.Trans.M90, e, e)
    put(vertical, kdb.Trans.R0, w - e, e)
    horizontal = module.draw_sealring_edge(ly, width - 2 * edge, metal, kind)
    put(horizontal, kdb.Trans.R90, w - e, h - e)
    put(horizontal, kdb.Trans.R270, e, e)
    corner = module.draw_sealring_corner(ly, metal, kind)
    put(corner, kdb.Trans.R0, 0, 0)
    put(corner, kdb.Trans.R270, 0, h)
    put(corner, kdb.Trans.R180, w, h)
    put(corner, kdb.Trans.R90, w, 0)

    flat_ly = kdb.Layout()
    flat_ly.dbu = ly.dbu
    flat = module.draw_sealring(flat_ly, width, height, metal, kind)
    if not same_geometry(ly, ring, flat_ly, flat):
        raise ValueError("the instanced seal ring differs from the PDK generator's own")
    layers = ring_layers(flat_ly, flat)
    if layers != cfg["layers"]:
        raise ValueError(
            f"seal_ring.layers does not describe the pinned PDK's ring, which draws {layers}"
        )
    return ly


def ring_layers(ly, cell):
    """Merged area and polygon count of every GDS layer a seal ring cell tree draws."""
    return {
        f"{ld[0]}/{ld[1]}": {
            "area_um2": round(region.area() * ly.dbu * ly.dbu, 3),
            "polygons": region.count(),
        }
        for ld, region in tree_layers(ly, cell).items()
    }


def check_seal_ring_stream(ly, pinmap):
    """Refuse a seal ring stream whose cell is not alone on top or spans
    something other than the slot."""
    tops = [c.name for c in ly.top_cells()]
    if tops != [pinmap["seal_ring"]["cell"]]:
        raise ValueError(f"seal ring stream has top cells {tops}")
    x0, y0, x1, y1 = pinmap["geometry_um"]["die_area"]
    box = _dbbox_tuple(ly.top_cell().dbbox())
    if box != (0.0, 0.0, x1 - x0, y1 - y0):
        raise ValueError(f"seal ring stream bbox {box} um does not match the slot")


def place_id_cells(top, pinmap, ws_dir):
    """Instantiate the template's four CoB ID/marker cells at their template locations."""
    ly = top.layout()
    for spec in pinmap["wafer_space"]["id_cells"]:
        source = kdb.Layout()
        source.read(str(pinned_asset(ws_dir, spec)))
        cell = import_cell_tree(ly, source, spec["name"])
        top.insert(
            kdb.CellInstArray(
                cell.cell_index(),
                oriented_placement(
                    cell.bbox(), spec["orientation"], spec["location_um"]
                ),
            )
        )


def _lattice_fill(extent, blocker, dbu, keep_um, passes):
    """Successive square lattices over what each leaves free, every square kept
    `keep_um` from the pieces before it: fill_partitions.fill_class without its
    die-edge frame (the core's edges are routing, not a die edge)."""
    keep = round(keep_um / dbu)
    out = kdb.Region()
    blocker = blocker.dup()
    for size, gap in passes:
        squares = kdb.Region()
        for box in fill_partitions.lattice_boxes(extent, blocker, dbu, size, gap):
            squares.insert(box)
        out += squares
        blocker += squares.sized(keep)
    return out


def _feol_lattice(extent, comp_blocker, poly2_free, dbu):
    """COMP dummy squares at 8 um pitch, each under a 0.3 um larger Poly2 dummy
    square, only where that cover fits: fill_partitions' FEOL lattice without
    its frame. DPF.1 needs every poly2 dummy polygon to cover a comp dummy one."""
    over = round(fill_partitions.FEOL_COVER_OVERHANG_UM / dbu)
    covers = kdb.Region()
    for box in fill_partitions.lattice_boxes(
        extent, comp_blocker, dbu, fill_partitions.FEOL_SIZE, fill_partitions.FEOL_GAP
    ):
        covers.insert(
            kdb.Box(
                box.left - over, box.bottom - over, box.right + over, box.top + over
            )
        )
    comp, poly2 = kdb.Region(), kdb.Region()
    for cover in covers.inside(poly2_free).each():
        b = cover.bbox()
        comp.insert(
            kdb.Box(b.left + over, b.bottom + over, b.right - over, b.top - over)
        )
        poly2.insert(b)
    return comp, poly2


def add_die_fill(top, pinmap, macro_boxes):
    """Dummy FEOL, Metal1 and Metal2 fill over the empty core (#523).

    The extent is the slot's CORE_AREA, so the pad ring, seal ring and ID cells
    are never touched. The macros carry their own fill: the die fill keeps
    DIE_FILL_MACRO_MARGIN_UM from every macro bbox. Pattern and keep-outs are
    fill_partitions' -- each halo is a rule value from the PDK's rule decks,
    plus the 6 um fuse keep-out, plus the dummy-to-dummy space to fill already
    in the stream. Circuit metal keeps DM.n.3's 2 um on its own layer, which
    also holds every square off the vias that metal encloses, so no fill shape
    can land on a net.
    """
    ly = top.layout()
    dbu = ly.dbu

    def sized(region, um):
        return region.sized(round(um / dbu))

    extent = kdb.Region(kdb.Box(*map(_dbu, pinmap["geometry_um"]["core_area"])))
    fuse = kdb.Region()
    for ld in fill_partitions.FUSE_MARKS:
        fuse += _region(top, ld)
    macros = kdb.Region()
    for _, (x0, y0, x1, y1) in macro_boxes:
        macros.insert(kdb.Box(*map(_dbu, (x0, y0, x1, y1))))
    blocked = sized(macros, DIE_FILL_MACRO_MARGIN_UM) + sized(
        fuse, fill_partitions.FUSE_KEEPOUT_UM
    )

    def halos(table):
        out = blocked.dup()
        for ld, um in table:
            out += sized(_region(top, ld), um)
        return out

    comp_blocker = halos(fill_partitions.COMP_HALOS) + sized(
        _region(top, fill_partitions.COMP_DUMMY), fill_partitions.FEOL_GAP
    )
    poly2_free = (
        extent
        - halos(fill_partitions.POLY2_HALOS)
        - sized(
            _region(top, fill_partitions.POLY2_DUMMY), fill_partitions.POLY2_GAP_MIN_UM
        )
    )
    comp, poly2 = _feol_lattice(extent, comp_blocker, poly2_free, dbu)
    fills = {fill_partitions.COMP_DUMMY: comp, fill_partitions.POLY2_DUMMY: poly2}
    for n in DIE_FILL_METALS:
        keepouts = halos([(fill_partitions.METALS[n], fill_partitions.METAL_SPACE_UM)])
        keepouts += sized(
            _region(top, fill_partitions.METAL_DUMMY[n]), fill_partitions.METAL_GAP
        )
        fills[fill_partitions.METAL_DUMMY[n]] = _lattice_fill(
            extent,
            keepouts,
            dbu,
            fill_partitions.METAL_GAP,
            fill_partitions.metal_passes(n),
        )

    cell = ly.create_cell(DIE_FILL_CELL)
    for dummy_ld, region in fills.items():
        shapes = cell.shapes(ly.layer(*dummy_ld))
        for polygon in region.each():
            shapes.insert(polygon)
    top.insert(kdb.CellInstArray(cell.cell_index(), kdb.Trans()))
    return {f"{l}/{d}": region.count() for (l, d), region in fills.items()}


def pad_plate(cell):
    """The foundry plate under a pad cell's bond opening, in cell coordinates:
    the one box on PAD_PLATE that touches the cell's one PAD_OPENING, the
    opening at least CUP.3's minimum space inside it."""
    ly = cell.layout()
    openings = kdb.Region(cell.begin_shapes_rec(ly.layer(*PAD_OPENING))).merged()
    plate = kdb.Region(cell.begin_shapes_rec(ly.layer(*PAD_PLATE))).merged()
    under = list(plate.interacting(openings).each())
    opening = openings.bbox()
    if len(under) == 1 and under[0].is_box():
        margin = _dbu(CUP_MIN_SPACE_UM)
        box = under[0].bbox()
        inside = (
            box.left + margin <= opening.left
            and box.bottom + margin <= opening.bottom
            and box.right - margin >= opening.right
            and box.top - margin >= opening.top
        )
    else:
        inside = False
    if openings.count() != 1 or not inside:
        raise ValueError(
            f"{cell.name}: its bond opening does not sit {CUP_MIN_SPACE_UM} um or more "
            f"inside one box on GDS layer {PAD_PLATE[0]}/{PAD_PLATE[1]}"
        )
    return under[0].bbox()


def pad_slots(cell):
    """Slots the pad cell's own PAD_PLATE_METALS leave under its bond opening,
    {GDS layer: count}: the open pieces narrower than CUP.3's minimum space,
    one marker each."""
    ly = cell.layout()
    opening = kdb.Region(cell.begin_shapes_rec(ly.layer(*PAD_OPENING))).merged()
    slots = {}
    for ld in PAD_PLATE_METALS:
        rails = kdb.Region(cell.begin_shapes_rec(ly.layer(*ld))).merged()
        slots[ld] = sum(
            min(piece.bbox().width(), piece.bbox().height()) * ly.dbu < CUP_MIN_SPACE_UM
            for piece in (opening - rails).each()
        )
    return slots


def add_pad_plates(top, pinmap):
    """Close every placed bond pad's slots at the die level (#536): the foundry
    plate's outline on each PAD_PLATE_METALS in the top cell. Nothing is drawn
    outside the outline the foundry pad already has on each of those metals."""
    ly = top.layout()
    for inst in routing.instances(top, pinmap).values():
        if inst.cell.name not in ALLOWED_PAD_CELLS:
            continue
        plate = inst.trans * pad_plate(inst.cell)
        for ld in PAD_PLATE_METALS:
            top.shapes(ly.layer(*ld)).insert(plate)


def pad_plate_shapes(ly, top, pinmap):
    """The die's pad plates as shape handles: (slot, GDS layer, shape) for
    every top-level shape on a PAD_PLATE_METALS that overlaps a bond pad's
    plate. Collect them before deleting any."""
    for slot, inst in routing.instances(top, pinmap).items():
        if inst.cell.name not in ALLOWED_PAD_CELLS:
            continue
        plate = inst.trans * pad_plate(inst.cell)
        for ld in PAD_PLATE_METALS:
            for shape in top.shapes(ly.layer(*ld)).each_overlapping(plate):
                yield slot, ld, shape


def check_seal_ring(ly, top, pinmap):
    """One ring instance spanning the slot; its marker one closed polygon that
    fills the generator's edge band along all four edges (corners chamfered)."""
    cfg = pinmap["seal_ring"]
    die = tuple(pinmap["geometry_um"]["die_area"])
    rings = [i for i in top.each_inst() if i.cell.name == cfg["cell"]]
    if len(rings) != 1:
        raise ValueError(
            f"seal ring cell {cfg['cell']!r} instantiated {len(rings)} times, expected once"
        )
    box = _dbbox_tuple(rings[0].dbbox())
    if box != die:
        raise ValueError(f"seal ring bbox {box} um does not span the slot {die}")

    edge = round(cfg["edge_width_um"] / ly.dbu)
    outline = kdb.Region(top.bbox())
    span = outline.bbox()
    band = outline - outline.sized(-edge)
    corners = kdb.Region()
    for x in (span.left, span.right - edge):
        for y in (span.bottom, span.top - edge):
            corners.insert(kdb.Box(x, y, x + edge, y + edge))
    marker = _region(top, cfg["guard_ring_mk"])
    polygons = list(marker.each())
    if (
        len(polygons) != 1
        or polygons[0].holes() != 1
        or not (marker - band).is_empty()
        or not ((band - corners) - marker).is_empty()
    ):
        raise ValueError(
            f"GUARD_RING_MK is not one closed band of {cfg['edge_width_um']} um on all four edges"
        )
    layers = ring_layers(ly, rings[0].cell)
    if layers != cfg["layers"]:
        raise ValueError(
            f"seal ring layers differ from the pinned generator's: {layers}"
        )
    inside = (outline - marker - corners).bbox()
    return {
        "cell": cfg["cell"],
        "bbox_um": list(box),
        "metal_level": cfg["metal_level"],
        "sealring_type": cfg["sealring_type"],
        "guard_ring_mk": f"{cfg['guard_ring_mk'][0]}/{cfg['guard_ring_mk'][1]}",
        "edge_width_um": cfg["edge_width_um"],
        "guard_ring_area_um2": round(marker.area() * ly.dbu * ly.dbu, 4),
        "via_cuts": {
            layer: row["polygons"]
            for layer, row in layers.items()
            if layer in ("33/0", "35/0", "38/0", "40/0", "41/0")
        },
        "inside_bbox_um": [
            round(v * ly.dbu, 4)
            for v in (inside.left, inside.bottom, inside.right, inside.top)
        ],
    }


def check_id_cells(ly, top, pinmap):
    """The pinned precheck's CoB placement assertions
    (scripts/klayout/generate_id.py): each cell instantiated exactly once, at
    the bounding box it names, enumerated the way the precheck enumerates."""
    report = {}
    for spec in pinmap["wafer_space"]["id_cells"]:
        cell = ly.cell(spec["name"])
        insts = (
            [] if cell is None else [p.child_inst() for p in cell.each_parent_inst()]
        )
        if len(insts) != 1:
            raise ValueError(
                f"{spec['name']} is instantiated {len(insts)} times, expected exactly once"
            )
        box = _dbbox_tuple(insts[0].dbbox())
        expected = tuple(spec["precheck_bbox_um"])
        if box != expected:
            raise ValueError(
                f"{spec['name']} sits at {box} um, the precheck expects {expected}"
            )
        report[spec["name"]] = {
            "bbox_um": list(box),
            "template_instance": spec["template_instance"],
            "location_um": spec["location_um"],
            "orientation": spec["orientation"],
        }
    return report


def check_pad_mask(ly, top, pinmap, ws_dir):
    """All recursive pad openings (37/0) against the precheck's golden mask.

    scripts/klayout/check_mask.drc fails on `(input and mask) xor mask`, the
    mask openings the die lacks; extra die openings are allowed there. Both
    directions are required empty, which is what the slot ring delivers.
    """
    spec = pinmap["wafer_space"]["golden_mask"]
    mask_ly = kdb.Layout()
    mask_ly.read(str(pinned_asset(ws_dir, spec)))
    mask = _region(mask_ly.top_cell(), tuple(spec["layer"]))
    openings = _region(top, tuple(spec["layer"]))
    missing = (mask & openings) ^ mask
    extra = openings - mask
    if not missing.is_empty() or not extra.is_empty():
        raise ValueError(
            f"pad mask XOR is not empty: {missing.area() * ly.dbu**2:.1f} um^2 missing, "
            f"{extra.area() * ly.dbu**2:.1f} um^2 extra"
        )
    frames = [p for p in openings.each() if not p.is_box()]
    if len(frames) != 1:
        raise ValueError(f"expected one perimeter glass opening, found {len(frames)}")
    frame = frames[0].bbox()
    return {
        "xor_um2": 0.0,
        "mask_polygons": mask.count(),
        "bond_openings": openings.count() - 1,
        "perimeter_opening_um2": round(frames[0].area() * ly.dbu * ly.dbu, 4),
        "perimeter_bbox_um": [
            round(v * ly.dbu, 4)
            for v in (frame.left, frame.bottom, frame.right, frame.top)
        ],
    }


def check_die_density(ly, top, pinmap):
    """Measure the deck's global densities (density.rb: drawn plus dummy area
    over the top cell's extent) and refuse a layer outside its rule's bounds."""
    area = kdb.Region(top.bbox()).area()
    fill_cell = ly.cell(pinmap["die_fill"]["cell"])
    if fill_cell is None:
        raise ValueError(f"missing die fill cell {pinmap['die_fill']['cell']!r}")
    rows = []
    for name, drawing, floor_rule, floor, ceil_rule, ceiling in DIE_DENSITY_RULES:
        dummy = (drawing[0], 4)
        drawn = _region(top, drawing)
        added = _region(fill_cell, dummy)
        covered = (drawn + _region(top, dummy)).area()
        under = 100 * covered < floor * area
        if under or (ceiling is not None and 100 * covered > ceiling * area):
            raise ValueError(
                f"{floor_rule if under else ceil_rule}: {name} covers "
                f"{100 * covered / area:.3f}% of the die"
            )
        rows.append(
            {
                "name": name,
                "drawing": f"{drawing[0]}/{drawing[1]}",
                "dummy": f"{dummy[0]}/{dummy[1]}",
                "drawn_pct": round(100 * drawn.area() / area, 6),
                "die_fill_pct": round(100 * added.area() / area, 6),
                "total_pct": round(100 * covered / area, 6),
                "rule": "/".join(r for r in (floor_rule, ceil_rule) if r),
                "floor_pct": floor,
                "ceiling_pct": ceiling,
                "pass": True,
            }
        )
    return rows


def check_pad_plates(ly, top, pinmap):
    """Every bond pad is one solid plate on each PAD_PLATE_METALS in the stream,
    and the die draws that plate itself. The plate holds the opening with
    CUP.3's minimum space to spare, so no slot edge a CUP.3 marker needs is
    left under any opening."""
    drawn = {ld: kdb.Region(top.shapes(ly.layer(*ld))) for ld in PAD_PLATE_METALS}
    metal = {ld: _region(top, ld) for ld in PAD_PLATE_METALS}
    pads, slots, size = 0, {}, None
    for slot, inst in routing.instances(top, pinmap).items():
        if inst.cell.name not in ALLOWED_PAD_CELLS:
            continue
        foundry_plate = pad_plate(inst.cell)
        plate = kdb.Region(inst.trans * foundry_plate)
        size = foundry_plate
        for ld in PAD_PLATE_METALS:
            layer = f"{ld[0]}/{ld[1]}"
            if not (plate - metal[ld]).is_empty():
                raise ValueError(
                    f"{slot}: GDS layer {layer} is not solid across its bond pad"
                )
            if not (plate - drawn[ld]).is_empty():
                raise ValueError(
                    f"{slot}: the die does not draw its bond pad plate on GDS layer {layer}"
                )
        for ld, count in pad_slots(inst.cell).items():
            if slots.setdefault(ld, count) != count:
                raise ValueError(
                    f"{slot}: its foundry bond pad differs from the other pads'"
                )
        pads += 1
    expected = sum(len(entries) for entries in pinmap["ring_slots"].values())
    if pads != expected:
        raise ValueError(f"{pads} bond pads carry a plate, the ring places {expected}")
    return {
        "pads": pads,
        "opening_layer": f"{PAD_OPENING[0]}/{PAD_OPENING[1]}",
        "plate_layer": f"{PAD_PLATE[0]}/{PAD_PLATE[1]}",
        "plate_layers": [f"{l}/{d}" for l, d in PAD_PLATE_METALS],
        "plate_size_um": [
            round(size.width() * ly.dbu, 3),
            round(size.height() * ly.dbu, 3),
        ],
        "foundry_slots_under_opening": {
            f"{l}/{d}": slots[(l, d)] for l, d in PAD_PLATE_METALS
        },
        "all_solid": True,
    }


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


def assemble_die_top(
    pinmap, io_gds, array_gds, ctrl_gds, out_gds, sealring_gds, ws_dir
):
    """Build the die-level GDS stream and return its placement report dict."""
    summary = validate_pinmap(pinmap)
    validate_perimeter(pinmap)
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
    ring_ly = kdb.Layout()
    ring_ly.read(str(sealring_gds))
    check_seal_ring_stream(ring_ly, pinmap)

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
    add_pad_plates(top, pinmap)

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

    # Seal ring in the reserved perimeter band and the template's ID cells.
    c_ring = import_cell_tree(ly, ring_ly, pinmap["seal_ring"]["cell"])
    top.insert(kdb.CellInstArray(c_ring.cell_index(), kdb.Trans()))
    place_id_cells(top, pinmap, ws_dir)

    routing.route_die(top, pinmap)
    die_fill_shapes = add_die_fill(top, pinmap, macro_boxes)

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
    seal_ring = check_seal_ring(routed, physical, pinmap)
    id_cells = check_id_cells(routed, physical, pinmap)
    pad_mask = check_pad_mask(routed, physical, pinmap, ws_dir)
    density = check_die_density(routed, physical, pinmap)
    pad_plates = check_pad_plates(routed, physical, pinmap)

    pad_opening_count = (
        kdb.Region(top.begin_shapes_rec(ly.layer(37, 0))).merged().count()
    )
    return {
        "top_cell": top_name,
        "dbu_um": ly.dbu,
        "bbox_um": list(top_box),
        "core_area_um": list(core_area),
        "pad_edge_spacing_um": edge_sp,
        "template": pinmap["template"],
        "seal_ring": seal_ring,
        "id_cells": id_cells,
        "pad_mask": pad_mask,
        "pad_plates": pad_plates,
        "die_fill": {
            "cell": DIE_FILL_CELL,
            "extent_um": list(core_area),
            "macro_margin_um": DIE_FILL_MACRO_MARGIN_UM,
            "fuse_keepout_um": fill_partitions.FUSE_KEEPOUT_UM,
            "fill_shapes": die_fill_shapes,
            "keepouts": {
                "comp_dummy": {
                    f"{ld[0]}/{ld[1]}": um for ld, um in fill_partitions.COMP_HALOS
                },
                "poly2_dummy": {
                    f"{ld[0]}/{ld[1]}": um for ld, um in fill_partitions.POLY2_HALOS
                },
                "metal_dummy_same_layer": fill_partitions.METAL_SPACE_UM,
            },
            "pattern_um": {
                "feol_square": fill_partitions.FEOL_SIZE,
                "feol_pitch": fill_partitions.FEOL_SIZE + fill_partitions.FEOL_GAP,
                "metal_square": fill_partitions.METAL_SIZE,
                "metal_pitch": fill_partitions.METAL_SIZE + fill_partitions.METAL_GAP,
                "metal_second_square": fill_partitions.METAL2_SIZE,
                "metal_second_pitch": fill_partitions.METAL2_SIZE
                + fill_partitions.METAL2_GAP,
                "metal_third_square": fill_partitions.METAL_THIRD_SIZE,
                "metal_third_pitch": fill_partitions.METAL_THIRD_SIZE
                + fill_partitions.METAL_THIRD_GAP,
                "metal_third_layers": [
                    f"Metal{n}" for n in fill_partitions.METAL_THIRD_LAYERS
                ],
            },
            "density": density,
            "all_pass": True,
        },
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


#: Die supplies by the name each cell gives its supply pin. The foundry IO
#: library carries DVDD/VDD and DVSS/VSS as separate pins of one ring domain;
#: the controller's standard cells name their rails VDD and VSS.
IO_RAIL_NETS = {"DVDD": "vdd33", "VDD": "vdd33", "DVSS": "vss", "VSS": "vss"}
CTRL_RAIL_NETS = {"VDD": "vdd33", "VSS": "vss"}


class _CellName(str):
    """A cell name where the ring placer asks for a cell index."""

    def cell_index(self):
        return str(self)


def subckt_pins(library, cell):
    """Pin list of a foundry `.SUBCKT` header, in the library's own order."""
    header = re.search(
        rf"^\.SUBCKT\s+{re.escape(cell)}(?:\s+([^\n]*))?",
        library,
        flags=re.MULTILINE | re.IGNORECASE,
    )
    if header is None:
        raise ValueError(f"missing foundry subcircuit {cell}")
    return (header[1] or "").split()


def verilog_ports(text, module):
    """Expanded port list of a gate-level module in declaration order: a bus
    declared `[1:0]` becomes `addr[1]` and `addr[0]`."""
    header = re.search(
        rf"\bmodule\s+{re.escape(module)}\s*\((.*?)\)\s*;",
        text,
        flags=re.DOTALL,
    )
    if header is None:
        raise ValueError(f"missing gate-level module {module}")
    widths = {
        name: (int(hi), int(lo))
        for hi, lo, name in re.findall(
            r"\b(?:input|output|inout)\s*\[\s*(\d+)\s*:\s*(\d+)\s*\]\s*(\w+)",
            text,
        )
    }
    ports = []
    for name in (port.strip() for port in header[1].split(",")):
        if not name:
            continue
        if name in widths:
            hi, lo = widths[name]
            step = -1 if hi >= lo else 1
            ports.extend(f"{name}[{bit}]" for bit in range(hi, lo + step, step))
        else:
            ports.append(name)
    return ports


def commented_subckt_pins(netlist, name):
    """Pin list of an xschem top header, which the file comments out
    (`**.subckt name` followed by `*+ ...` continuation lines)."""
    lines = netlist.splitlines()
    marker = f"**.subckt {name}"
    if marker not in lines:
        raise ValueError(f"missing commented subcircuit header {name}")
    pins = []
    for line in lines[lines.index(marker) + 1 :]:
        if not line.startswith("*+ "):
            break
        pins.extend(line[3:].replace(",", " ").split())
    return pins


def array_probe_pins(pins):
    """The array's labelled internal nodes for its own shape: `bl[c]` under
    each column driver, `wl[r]` beside each row driver and `sbl`. The array
    top labels them on Metal1 beside its pins, so the black-box abstraction
    exposes them as pins; the shape is the header's own `col_sel` and
    `row_sel` pins."""
    shape = {}
    for bus, select in (("bl", "col_sel"), ("wl", "row_sel")):
        bits = [p for p in pins if p.startswith(select + "[")]
        if not bits:
            raise ValueError(f"the array header declares no {select} pins")
        shape[bus] = 1 + max(int(p[len(select) + 1 : -1]) for p in bits)
    return (
        [f"bl[{c}]" for c in range(shape["bl"])]
        + [f"wl[{r}]" for r in range(shape["wl"])]
        + ["sbl"]
    )


class _RingPlan:
    """Names the instances of one edge as the ring placer calls back: a pad
    `<edge>_<n>`, a breaker `<edge>_brk<n>`, a filler `<edge>_fill<n>`."""

    def __init__(self, plan, edge):
        self.plan = plan
        self.edge = edge
        self.counters = {
            "": itertools.count(),
            "brk": itertools.count(),
            "fill": itertools.count(),
        }

    def place(self, pos, width, cell):
        kind = (
            ""
            if cell in ALLOWED_PAD_CELLS
            else "brk"
            if cell in BREAKER_WIDTH
            else "fill"
        )
        self.plan.append((f"{self.edge}_{kind}{next(self.counters[kind])}", cell))


def ring_cell_plan(pinmap):
    """Every pad-ring instance the assembly places, in placement order, as
    (instance name, cell): the four corners, then each edge's slot pads, the
    island breakers and the fillers that close every span to 0.1 um."""
    geom = pinmap["geometry_um"]
    corner_x, corner_y = geom["corner_size"]
    inset = geom["pad_edge_spacing"]
    right = geom["die_area"][2] - inset
    top = geom["die_area"][3] - inset
    names = (
        *ALLOWED_PAD_CELLS,
        *BREAKER_WIDTH,
        CORNER_CELL,
        *(name for _, name in FILLER_CELLS),
    )
    cells = {name: _CellName(name) for name in names}
    plan = [(f"cor_{corner}", CORNER_CELL) for corner in ("sw", "se", "ne", "nw")]
    horizontal = (inset + corner_x, right - corner_x)
    vertical = (inset + corner_y, top - corner_y)
    edges = (
        (
            "south",
            *horizontal,
            geom["horizontal_pad_start"],
            geom["horizontal_pad_pitch"],
        ),
        (
            "north",
            *horizontal,
            geom["horizontal_pad_start"],
            geom["horizontal_pad_pitch"],
        ),
        ("east", *vertical, geom["vertical_pad_start"], geom["vertical_pad_pitch"]),
        ("west", *vertical, geom["vertical_pad_start"], geom["vertical_pad_pitch"]),
    )
    for edge, start, end, pad_start, pitch in edges:
        _place_ring_edge(
            pinmap["ring_slots"][edge],
            _dbu(start),
            _dbu(end),
            pad_start,
            pitch,
            _dbu(geom["pad_size"][0]),
            _RingPlan(plan, edge).place,
            cells,
        )
    return plan


def floating_net(instance, pin):
    """The net of a pin the design leaves open: one per instance and pin, so
    two open pins never share a net."""
    return f"nc_{instance}_{pin}"


def reference_pins(pinmap, io_spice, ctrl_verilog, array_netlist):
    """Pin list of every cell type the die instantiates: the foundry IO cells
    by their library pin order, the controller by its as-built ports behind
    its two rails, the array by its netlist header and labelled internal
    nodes, {cell: [pin, ...]}."""
    pins = {
        cell: subckt_pins(io_spice, cell)
        for cell in sorted({cell for _, cell in ring_cell_plan(pinmap)})
    }
    pins[routing.CTRL] = [*CTRL_RAIL_NETS, *verilog_ports(ctrl_verilog, routing.CTRL)]
    header = commented_subckt_pins(array_netlist, routing.ARRAY)
    pins[routing.ARRAY] = [*header, *array_probe_pins(header)]
    return pins


def reference_intent(pinmap, stubs):
    """The die's design intent, {instance: (cell, {pin: net})}: every instance
    the assembly places and, for each of its pins, the net it is meant to
    reach. Ring cells take the die rails, an assigned pad its net on the bond
    and core pins and its tie-offs on their rails, the North[5] DVDD pad the
    5 V island, and the macros the nets the pad map routes to them. A pin the
    design leaves open keeps a net of its own. A pad-map entry naming a pin
    its cell does not declare is refused."""
    intent = {
        name: (
            cell,
            {
                pin: IO_RAIL_NETS.get(pin, floating_net(name, pin))
                for pin in stubs[cell]
            },
        )
        for name, cell in ring_cell_plan(pinmap)
    }
    slots = {
        slot["slot"]: f"{edge}_{idx}"
        for edge, entries in pinmap["ring_slots"].items()
        for idx, slot in enumerate(entries)
    }
    rails = {routing.CTRL: dict(CTRL_RAIL_NETS), routing.ARRAY: {}}
    for pad in pinmap["assigned_pads"]:
        name = slots[pad["ring_slot"]]
        nets = intent[name][1]
        named = {pad["pad_pin"], pad.get("core_pin"), *pad.get("tie_offs", {})} - {None}
        if missing := named - set(nets):
            raise ValueError(
                f"{pad['net']}: pins its cell {intent[name][0]} does not declare: {sorted(missing)}"
            )
        if pad["group"] == "supply":
            nets[pad["pad_pin"]] = pad["net"]
            for shared in pad.get("shared_ring_slots", []):
                intent[slots[shared]][1][pad["pad_pin"]] = pad["net"]
        else:
            nets[pad["pad_pin"]] = f"{pad['net']}_bond"
            nets[pad["core_pin"]] = pad["net"]
        for pin, rail in pad.get("tie_offs", {}).items():
            if rail not in IO_RAIL_NETS:
                raise ValueError(
                    f"{pad['net']}: tie-off {pin} names unknown rail {rail!r}"
                )
            nets[pin] = IO_RAIL_NETS[rail]
        for macro, pin in (target.split("/") for target in pad["core_targets"]):
            rails[macro][pin] = pad["net"]
    for net, targets in pinmap["macro_interconnect"].items():
        for macro, pin in (target.split("/") for target in targets):
            rails[macro][pin] = net
    for macro, nets in rails.items():
        if missing := sorted(set(nets) - set(stubs[macro])):
            raise ValueError(
                f"{macro}: the pad map routes nets to undeclared pins {missing}"
            )
        intent[macro] = (
            macro,
            {pin: nets.get(pin, floating_net(macro, pin)) for pin in stubs[macro]},
        )
    return intent


def write_top_spice(pinmap, out_spice, io_spice, ctrl_verilog, array_netlist):
    """Write the populated die-level reference: every instance of `die_top`
    as a pin-only black box, wired as the pad map intends."""
    validate_pinmap(pinmap)
    stubs = reference_pins(
        pinmap,
        Path(io_spice).read_text(),
        Path(ctrl_verilog).read_text(),
        Path(array_netlist).read_text(),
    )
    intent = reference_intent(pinmap, stubs)
    assigned = {pad["ring_slot"]: pad for pad in pinmap["assigned_pads"]}
    slots = {
        f"{edge}_{idx}": slot["slot"]
        for edge, entries in pinmap["ring_slots"].items()
        for idx, slot in enumerate(entries)
    }
    lines = [
        "* Structural die-level reference netlist for the 2 x 2 demo variant.",
        "* Generated by layout/gen_die_top.py from layout/die_top_pinmap.json.",
        "* Template: wafer-space/gf180mcu-project-template @ 01a69b1d (slot 0p5x0p5).",
        "* Every cell is a pin-only black box: the foundry IO cells by their library",
        "* pin order, the controller by its as-built ports behind its VDD and VSS,",
        "* the array by its netlist header and the internal nodes it labels (bl, wl, sbl).",
        "* A pin the design leaves open is wired to a net of its own, nc_<instance>_<pin>.",
        "* Ring rails are vdd33 (DVDD, VDD) and vss (DVSS, VSS); the North[5] DVDD pad",
        "* is the 5 V island, vprog. An assigned signal reaches its pad's bond as",
        "* <net>_bond and its core pin and macros as <net>.",
        "",
        f".subckt {pinmap['top_cell']}",
    ]
    for name, (cell, nets) in intent.items():
        if slots.get(name) in assigned:
            pad = assigned[slots[name]]
            lines.append(
                f"* {pad['edge']}[{pad['edge_index']}] {pad['ring_slot']}: {pad['net']}"
            )
        lines.append(
            f"X{name} " + " ".join(nets[pin] for pin in stubs[cell]) + f" {cell}"
        )
    lines.extend([".ends", ""])
    for cell, pins in sorted(stubs.items()):
        lines.extend([f".subckt {cell} {' '.join(pins)}", f".ends {cell}", ""])
    Path(out_spice).write_text("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--pinmap", required=True, help="Path to layout/die_top_pinmap.json"
    )
    ap.add_argument(
        "--write-sealring",
        action="store_true",
        help="Write only the PDK generator's seal ring cell tree to -o, from --pdk-pymacros",
    )
    ap.add_argument(
        "--pdk-pymacros",
        help="The pinned PDK's libs.tech/klayout/tech/pymacros (seal ring generator)",
    )
    ap.add_argument("--io-gds", help="Path to PDK gf180mcu_fd_io.gds")
    ap.add_argument(
        "--io-spice", help="Foundry IO library: the pin order of the ring cells"
    )
    ap.add_argument("--ctrl-verilog", help="As-built controller netlist: its ports")
    ap.add_argument("--array-netlist", help="Array netlist: its header pins")
    ap.add_argument("--array-gds", help="Path to 2x2 efuse_otp_array.gds")
    ap.add_argument("--ctrl-gds", help="Path to 2x2 efuse_otp_ctrl.gds")
    ap.add_argument(
        "--sealring-gds",
        help="Stream carrying the seal ring cell tree (--write-sealring output)",
    )
    ap.add_argument("--ws-dir", help="Vendored wafer.space assets: layout/wafer-space")
    ap.add_argument("-o", "--output", help="Output GDS path")
    ap.add_argument("--report", help="Optional JSON placement report output path")
    ap.add_argument("--spice", help="Optional structural top-level SPICE output path")
    args = ap.parse_args(argv)

    pinmap = load_pinmap(args.pinmap)
    if args.write_sealring:
        if not (args.pdk_pymacros and args.output):
            ap.error("--write-sealring needs --pdk-pymacros and -o")
        opts = kdb.SaveLayoutOptions()
        opts.gds2_write_timestamps = False
        build_seal_ring(pinmap, args.pdk_pymacros).write(args.output, opts)
        written = kdb.Layout()
        written.read(args.output)
        check_seal_ring_stream(written, pinmap)
        return 0

    inputs = {
        "--io-gds": args.io_gds,
        "--array-gds": args.array_gds,
        "--ctrl-gds": args.ctrl_gds,
        "--sealring-gds": args.sealring_gds,
        "--ws-dir": args.ws_dir,
        "-o": args.output,
    }
    if missing := [flag for flag, value in inputs.items() if not value]:
        ap.error(f"the following arguments are required: {', '.join(missing)}")
    report = assemble_die_top(
        pinmap,
        args.io_gds,
        args.array_gds,
        args.ctrl_gds,
        args.output,
        args.sealring_gds,
        args.ws_dir,
    )
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    if args.spice:
        inputs = {
            "--io-spice": args.io_spice
            or (Path(args.io_gds).parent.parent / "spice" / "gf180mcu_fd_io.spice"),
            "--ctrl-verilog": args.ctrl_verilog,
            "--array-netlist": args.array_netlist,
        }
        if missing := [flag for flag, value in inputs.items() if not value]:
            ap.error(f"the following arguments are required: {', '.join(missing)}")
        write_top_spice(
            pinmap,
            args.spice,
            inputs["--io-spice"],
            inputs["--ctrl-verilog"],
            inputs["--array-netlist"],
        )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
