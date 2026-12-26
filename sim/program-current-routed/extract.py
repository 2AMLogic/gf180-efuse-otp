# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "klayout==0.30.14",
#   "shapely==2.2.0",
#   "scipy==1.18.1",
# ]
# ///
"""Reduced program-path resistance networks from the routed array GDS (#407).

    uv run --script sim/program-current-routed/extract.py --mode address --row 31 --col 7 \
        --cell 0.5 --out layout/program-current/networks/worst
    uv run --script sim/program-current-routed/extract.py --mode all --cell 1.0 \
        --out layout/program-current/networks/all

Linear 2-D sheet conductance on the connected M1-M5 metal of the selected
program path (vprog port -> column driver Mdrv sources -> bit line -> fuse ->
select -> row/grid return -> vss port), a finite resistor per physical
inter-metal cut and per device contact, reduced (Schur complement) to one
multiport network per selected address. Every gate driver's level shifter is a
port too: the row driver's and the column driver's own VPROG/VSS taps sit on
rails that carry program current, so the bench can feed Xrd/Xcd from the
solved local supplies instead of the external pins.

Mesher: each sheet polygon minus its electrode patches is clipped to a square
grid of --cell um and every clipped part is triangulated by GEOS
(shapely.constrained_delaunay_triangles). Neighbouring parts share the
clipped grid edge exactly, so the union is a conforming mesh of linear
triangles with at most --cell^2 um^2 of area each -- the same element and area
bound as the published reference mesh, without a non-free mesher.

Coefficients are the PDK Magic tech file's "Layer resistance" table
(libs.tech/magic/gf180mcuD.tech, document 180MCU_YI-141-EP059-01_10): sheet
milliohms per square and per-cut milliohms at the typical and high-end
variants.

Model limits, all deliberate: a device terminal is the set of PCell
source/drain contacts under its strap, each with the per-cut resistance only
(no diffusion or poly spreading); nothing is said about the fuse changing
state, self-heating or transient behaviour; vdd33 carries no program current
and is not extracted.
"""
import argparse
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import klayout.db as k
import numpy as np
import scipy.sparse as sp
import shapely
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu

METALS = [(34, 0), (36, 0), (42, 0), (46, 0), (81, 0)]  # M1..M5
VIAS = [(35, 0), (38, 0), (40, 0), (41, 0)]  # via1..via4; VIAS[i] joins METALS[i] and METALS[i+1]
CONTACT = (33, 0)
LABEL = (34, 10)
PROBE_UM = 0.20  # square M1 electrode at every port and local tap
VIA_UM = 0.26  # every inter-metal cut box in the stream is this square
TOP = "efuse_otp_array"

# Base-matrix kinds: 0-4 sheet M1-M5, 5 inter-metal cut, 6 driver p-diffusion
# contact, 7 select n-diffusion contact, 8 fuse poly contact. A corner scales
# each by 1/R; sheet conductance is per square, so no thickness enters.
KIND_NAME = ("m1", "m2", "m3", "m4", "m5", "via", "pdiff", "ndiff", "poly")
CORNERS = {
    "nom": {"sheet_m1_m4": 0.090, "sheet_m5": 0.040, "via": 4.5,
            "pdiff": 5.2, "ndiff": 6.3, "poly": 8.0},
    "high": {"sheet_m1_m4": 0.104, "sheet_m5": 0.049, "via": 15.0,
             "pdiff": 15.0, "ndiff": 15.0, "poly": 15.0},
}
# Four electrically separate nets per address; the first name is each net's
# reference terminal. rd*/cd* are the row and column driver's local taps.
NETS = (("vprog", "mds0", "mds1", "mds2", "cdvprog", "rdvprog"),
        ("fi", "mdd0", "mdd1", "mdd2"),
        ("fo", "sd"),
        ("vss", "ss", "cdvss", "rdvss"))


def corner_resistances(coefs):
    return ([coefs["sheet_m1_m4"]] * 4 + [coefs["sheet_m5"], coefs["via"],
            coefs["pdiff"], coefs["ndiff"], coefs["poly"]])


def rect(box):
    return shapely.box(box.left, box.bottom, box.right, box.top)


def square(center, um, dbu):
    h = round(um / dbu / 2)
    return shapely.box(center.x - h, center.y - h, center.x + h, center.y + h)


class Stream:
    """The flattened GDS, its via graph and the electrode bookkeeping."""

    def __init__(self, path):
        self.path = Path(path)
        self.sha256 = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.ly = k.Layout()
        self.ly.read(str(path))
        self.top = self.ly.cell(TOP)
        self.dbu = self.ly.dbu
        self.metals, self.trees, self.offsets = [], [], []
        for layer in METALS:
            polys = [self.poly(p) for p in self.region(layer).each()]
            self.offsets.append(len(self.metals))
            self.metals.extend(polys)
            self.trees.append(shapely.STRtree(polys))
        self.via_cuts, self.cutpoints, counts = [], {}, Counter()
        for i, via in enumerate(VIAS):
            boxes = [p.bbox() for p in self.region(via).each()]
            assert all(b.width() == b.height() == round(VIA_UM / self.dbu) for b in boxes), \
                f"via layer {via} is not all {VIA_UM} um squares"
            lo, hi = self.covers(i, [rect(b) for b in boxes]), self.covers(i + 1, [rect(b) for b in boxes])
            counts.update(zip(lo, hi))
            self.via_cuts.append(len(boxes))
            self.cutpoints[i] = list(zip(lo, hi, [b.center() for b in boxes]))
        edge = np.array(list(counts))
        graph = sp.coo_matrix((list(counts.values()), (edge[:, 0], edge[:, 1])),
                              shape=(len(self.metals), len(self.metals))).tocsr()
        self.components = connected_components(graph + graph.T)[1]
        self.patches = defaultdict(list)  # sheet metal id -> [(key, shapely box)]
        self.vias = []  # ((lower-sheet key), (upper-sheet key))
        self.contacts = []  # (patch key, terminal name, kind)
        self.probes_um, self.terminal_contacts, self.parent = {}, Counter(), {}
        self.indexes, self.active, self.port_metal = {}, set(), {}

    def region(self, layer):
        return k.Region(self.top.begin_shapes_rec(self.ly.layer(*layer))).merged()

    def poly(self, p):
        return shapely.Polygon(
            [(a.x, a.y) for a in p.each_point_hull()],
            [[(a.x, a.y) for a in p.each_point_hole(i)] for i in range(p.holes())])

    def covers(self, layer, geoms):
        """Metal polygon id covering each geometry, exactly one each."""
        gi, mi = self.trees[layer].query(geoms, predicate="covered_by")
        assert np.array_equal(np.sort(gi), np.arange(len(geoms))), \
            f"{METALS[layer]}: some inputs absent or not covered by one polygon"
        return mi[np.argsort(gi)] + self.offsets[layer]

    def placements(self, parent, name):
        cell = self.ly.cell(parent)
        return sorted((t for i in cell.each_inst() if i.cell.name == name
                       for t in i.cell_inst.each_trans()), key=lambda t: (t.disp.x, t.disp.y))

    def text(self, cell, name):
        """A cell's 34/10 text position as a Point (a Vector would not transform)."""
        [s] = [s for s in self.ly.cell(cell).shapes(self.ly.layer(*LABEL)).each()
               if s.is_text() and s.text.string == name]
        return k.Point(s.text.trans.disp.x, s.text.trans.disp.y)

    def strap_points(self, cell):
        """Source (south) and drain (north) strap centres of a PCell core in
        the unrotated PCell's own frame: its two long M1 bars."""
        [core] = list(self.ly.cell(cell).each_inst())
        bars = sorted((s.box for s in core.cell.shapes(self.ly.layer(*METALS[0])).each()
                       if s.is_box() and s.box.width() > 5 * s.box.height()),
                      key=lambda b: b.center().y)
        assert len(bars) == 2, f"{cell}: expected two strap bars"
        return [core.trans * b.center() for b in bars]

    def electrode(self, name, cell, tr, local, kind):
        """Every PCell source/drain contact under one strap: a finite resistor
        from its M1 footprint to the ideal terminal `name`."""
        m1 = k.Region(self.ly.cell(cell).begin_shapes_rec(self.ly.layer(*METALS[0]))).merged()
        [shape] = [p for p in m1.each() if p.inside(local)]
        contacts = k.Region(self.ly.cell(cell).begin_shapes_rec(self.ly.layer(*CONTACT))) \
            .merged().inside(k.Region(shape))
        assert contacts.count() > 0, f"{name}: no contact under the strap"
        for p in contacts.each():
            box = p.bbox().transformed(tr)
            geom = rect(box)
            [mid] = self.covers(0, [geom])
            if self.port_metal.setdefault(name, mid) != mid:
                raise ValueError(f"{name}: contacts span multiple M1 shapes")
            self.active.add(self.components[mid])
            key = ("contact", name, box.left, box.bottom)
            self.patches[mid].append((key, geom))
            self.contacts.append((key, name, kind))
        self.terminal_contacts[name] = contacts.count()

    def probe(self, name, point, net):
        """A square M1 electrode centred on a 34/10 text, on `net`'s component."""
        geom = square(point, PROBE_UM, self.dbu)
        [mid] = self.covers(0, [geom])
        assert self.components[mid] == self.components[self.net_metal[net]], \
            f"{name}: probe is not on {net}"
        self.port_metal[name] = mid
        self.active.add(self.components[mid])
        self.patches[mid].append((name, geom))
        self.terminal_contacts[name] = 1
        self.probes_um[name] = [round(point.x * self.dbu, 4), round(point.y * self.dbu, 4)]

    def find(self, key):
        root = key
        while self.parent.get(root, root) != root:
            root = self.parent[root]
        while self.parent.get(key, key) != key:
            key, self.parent[key] = self.parent[key], root
        return root

    def node(self, key):
        if key not in self.indexes:
            self.indexes[key] = len(self.indexes)
        return self.indexes[key]

    def port(self, name):
        """Matrix node of a terminal: a probe's own (coalesced) patch, or the
        ideal node a contact-terminal's resistors hang from."""
        return self.node(self.find(name)) if name in self.probes_um else self.node(name)


def build(st, mode, row, col):
    """Place every electrode, then keep the cuts on components that carry current."""
    rows = st.placements(TOP, "efuse_row")
    cols = st.placements(TOP, "efuse_coldrv")
    rds = st.placements(TOP, "efuse_rowdrv")
    bits = st.placements("efuse_row", "efuse_bitcell")
    mdrv_t = st.placements("efuse_coldrv", "efuse_coldrv__Mdrv")
    assert (len(rows), len(cols), len(bits), len(rds), len(mdrv_t)) == (32, 8, 8, 32, 3), \
        "not the 32 x 8 array with three driver units per column"
    [sel_t] = st.placements("efuse_bitcell", "efuse_bitcell__Xsel")
    [fuse_t] = st.placements("efuse_bitcell", "efuse_bitcell__Xf")
    mdrv_s, mdrv_d = st.strap_points("efuse_coldrv__Mdrv")
    sel_s, sel_d = st.strap_points("efuse_bitcell__Xsel")
    fuse_pads = sorted((s.box for s in st.ly.cell("efuse_bitcell__Xf")
                        .shapes(st.ly.layer(*METALS[0])).each()), key=lambda b: b.left)
    assert len(fuse_pads) == 2, "fuse cell must carry exactly two M1 pads"
    labels = {s.text.string: k.Point(s.text.trans.disp.x, s.text.trans.disp.y) for s in
              st.top.shapes(st.ly.layer(*LABEL)).each() if s.is_text()}
    st.net_metal = {net: st.covers(0, [square(labels[net], PROBE_UM, st.dbu)])[0]
                    for net in ("vprog", "vss")}

    # External power landings.
    for net in ("vprog", "vss"):
        st.probe(net, labels[net], net)

    # Level-shifter supply taps of every gate driver: row driver of each row,
    # column driver of each physical column (the ls cell's own 34/10 texts).
    ls_in = {parent: [i.trans for i in st.ly.cell(parent).each_inst() if i.cell.name == "efuse_ls"]
             for parent in ("efuse_rowdrv", "efuse_coldrv")}
    assert all(len(t) == 1 for t in ls_in.values()), "one level shifter per driver cell"
    taps = {"row_driver": {"vprog": [], "vss": []}, "column_driver": {"vprog": [], "vss": []}}
    for r, tr in enumerate(rds):
        for net in ("vprog", "vss"):
            st.probe(f"rd{net}.r{r}", tr * ls_in["efuse_rowdrv"][0] * st.text("efuse_ls", net), net)
            taps["row_driver"][net].append(st.probes_um[f"rd{net}.r{r}"])
    for c, tr in enumerate(cols):
        for net in ("vprog", "vss"):
            st.probe(f"cd{net}.c{c}", tr * ls_in["efuse_coldrv"][0] * st.text("efuse_ls", net), net)
            taps["column_driver"][net].append(st.probes_um[f"cd{net}.c{c}"])
    st.taps = taps

    # Each column shares its three program drivers across all 32 rows.
    for c in (range(8) if mode == "all" else [col]):
        csfx = f".c{c}" if mode == "all" else ""
        for i, td in enumerate(mdrv_t):
            st.electrode(f"mds{i}{csfx}", "efuse_coldrv__Mdrv", cols[c] * td, mdrv_s, 6)
            st.electrode(f"mdd{i}{csfx}", "efuse_coldrv__Mdrv", cols[c] * td, mdrv_d, 6)

    wanted = [(row, col)] if mode == "address" else [(r, c) for c in range(8) for r in range(32)]
    st.addresses = {}
    for r, c in wanted:
        sfx = f".r{r}c{c}" if mode == "all" else ""
        csfx = f".c{c}" if mode == "all" else ""
        geom = rows[r] * bits[c]
        for n, pt in (("ss", sel_s), ("sd", sel_d)):
            st.electrode(n + sfx, "efuse_bitcell__Xsel", geom * sel_t, pt, 7)
        for n, bb in zip(("fi", "fo"), fuse_pads):
            st.electrode(n + sfx, "efuse_bitcell__Xf", geom * fuse_t, bb.center(), 8)
        st.addresses[f"{r},{c}"] = {
            "vprog": "vprog", "vss": "vss", "rdvprog": f"rdvprog.r{r}", "rdvss": f"rdvss.r{r}",
            "cdvprog": f"cdvprog.c{c}", "cdvss": f"cdvss.c{c}",
            **{f"mds{i}": f"mds{i}{csfx}" for i in range(3)},
            **{f"mdd{i}": f"mdd{i}{csfx}" for i in range(3)},
            "ss": "ss" + sfx, "sd": "sd" + sfx, "fi": "fi" + sfx, "fo": "fo" + sfx}

    # Reduction treats each rail, column bit line and fuse output as a
    # separate island. Verify that partition against the GDS via graph before
    # any ports can be eliminated independently.
    expected_net = {}
    for addr, names in st.addresses.items():
        _, column = addr.split(",")
        net_names = {"vprog": "vprog", "fi": f"bitline.c{column}", "fo": f"fuse_out.{addr}", "vss": "vss"}
        for terminals in NETS:
            net = net_names[terminals[0]]
            components = {st.components[st.port_metal[names[t]]] for t in terminals}
            if len(components) != 1:
                raise ValueError(f"address {addr}: disconnected terminals of {net}")
            component, = components
            previous = expected_net.setdefault(component, net)
            if previous != net:
                raise ValueError(f"address {addr}: metal short between {previous} and {net}")

    # Inter-metal cuts on the active components only.
    for cuts in st.cutpoints.values():
        for a, b, center in cuts:
            if st.components[a] not in st.active:
                continue
            box = square(center, VIA_UM, st.dbu)
            lo, hi = (a, center.x, center.y), (b, center.x, center.y)
            st.patches[a].append((lo, box))
            st.patches[b].append((hi, box))
            st.vias.append((lo, hi))


def mesh_sheet(st, sheet, patches, h, weights, sheet_id):
    """Clip one simple sheet polygon to an h-DBU square grid, triangulate each
    part with GEOS and accumulate the linear-FEM stiffness into `weights`."""
    minx, miny, maxx, maxy = sheet.bounds
    xs = np.arange(np.floor(minx / h) * h, maxx + h, h)
    ys = np.arange(np.floor(miny / h) * h, maxy + h, h)
    if len(xs) < 2 or len(ys) < 2:
        return
    x0, y0 = np.meshgrid(xs[:-1], ys[:-1])
    x1, y1 = np.meshgrid(xs[1:], ys[1:])
    parts = shapely.intersection(sheet, shapely.box(x0.ravel(), y0.ravel(), x1.ravel(), y1.ravel()))
    # A cell may hold two pieces (MultiPolygon) or a piece beside a degenerate
    # line or point where the sheet meets a cell corner (GeometryCollection):
    # keep every polygon piece and drop the rest, or a gap would open.
    types = shapely.get_type_id(parts)
    while True:
        nested = (types == 6) | (types == 7)  # MultiPolygon, GeometryCollection
        if not nested.any():
            break
        parts = np.concatenate([parts[~nested], shapely.get_parts(parts[nested])])
        types = shapely.get_type_id(parts)
    parts = parts[types == 3]
    if len(parts) == 0:
        return
    tris = shapely.get_parts(shapely.constrained_delaunay_triangles(parts))
    coords = shapely.get_coordinates(tris).reshape(-1, 4, 2)[:, :3, :]  # 3 vertices + closing point
    two_a = ((coords[:, 1, 0] - coords[:, 0, 0]) * (coords[:, 2, 1] - coords[:, 0, 1])
             - (coords[:, 2, 0] - coords[:, 0, 0]) * (coords[:, 1, 1] - coords[:, 0, 1]))
    keep = np.abs(two_a) > 1e-6 * h * h
    coords, two_a = coords[keep], two_a[keep]
    if len(coords) == 0:
        return
    # Every piece of the sheet must be meshed, or a cut corner would open a gap.
    assert abs(np.abs(two_a).sum() / 2 - sheet.area) < 1e-6 * sheet.area + 1.0, \
        f"mesh covers {np.abs(two_a).sum() / 2} of {sheet.area} DBU^2"
    # Vertices shared by neighbouring triangles and cells: clip results agree to
    # rounding, so vertices are keyed on a 0.001 DBU lattice.
    pts = np.round(coords.reshape(-1, 2) / 1e-3).astype(np.int64)
    view = np.ascontiguousarray(pts).view(np.dtype((np.void, 16))).ravel()
    uniq, inverse = np.unique(view, return_inverse=True)
    uniq = uniq.view(np.int64).reshape(-1, 2) * 1e-3
    ids = np.full(len(uniq), -1, dtype=np.int64)
    if patches:
        tree = shapely.STRtree([g.buffer(1.0, quad_segs=1) for g, _ in patches])
        point_i, patch_i = tree.query(shapely.points(uniq), predicate="intersects")
        assert len(set(point_i.tolist())) == len(point_i), "a mesh vertex lies on two patches"
        ids[point_i] = np.array([n for _, n in patches])[patch_i]
    for i in np.where(ids < 0)[0]:
        ids[i] = st.node(("mesh", sheet_id, int(uniq[i, 0]), int(uniq[i, 1])))
    ids = ids[inverse].reshape(-1, 3)
    b = np.stack([coords[:, 1, 1] - coords[:, 2, 1], coords[:, 2, 1] - coords[:, 0, 1],
                  coords[:, 0, 1] - coords[:, 1, 1]], axis=1)
    c = np.stack([coords[:, 2, 0] - coords[:, 1, 0], coords[:, 0, 0] - coords[:, 2, 0],
                  coords[:, 1, 0] - coords[:, 0, 0]], axis=1)
    r, c_, w = weights
    for i in range(3):
        for j in range(3):
            r.extend(ids[:, i])
            c_.extend(ids[:, j])
            w.extend((b[:, i] * b[:, j] + c[:, i] * c[:, j]) / (2 * np.abs(two_a)))


def assemble(st, cell_um):
    """Mesh every sheet that joins two electrodes (coalesce() first) and return
    one unit-conductance base matrix per resistance kind."""
    weights = [([], [], []) for _ in KIND_NAME]
    h = round(cell_um / st.dbu)
    sheet_id = 0
    for count, (mid, items) in enumerate(sorted(st.patches.items())):
        groups = defaultdict(list)
        for key, geom in items:
            groups[st.find(key)].append(geom)
        # One electrode, or a stub reached by one cut only, carries no DC current.
        if len(groups) < 2:
            st.node(next(iter(groups)))
            continue
        shapes, nodes = [], []
        for key, geoms in groups.items():
            for part in shapely.get_parts(shapely.union_all(geoms)):
                shapes.append(part)
                nodes.append(st.node(key))
        sheet = st.metals[mid] - shapely.union_all(shapes)
        for part in shapely.get_parts(sheet):
            mesh_sheet(st, part, list(zip(shapes, nodes)), h, weights[
                int(np.searchsorted(st.offsets, mid, side="right") - 1)], sheet_id)
            sheet_id += 1
        if count % 500 == 0:
            print(f"sheet {count}/{len(st.patches)} nodes {len(st.indexes)}", file=sys.stderr, flush=True)
    for lo, hi in st.vias:
        a, b = st.node(st.find(lo)), st.node(st.find(hi))
        for key in (lo, hi):
            st.node(st.find(key))
        r, c, w = weights[5]
        r.extend([a, a, b, b])
        c.extend([a, b, b, a])
        w.extend([1, -1, 1, -1])
    for key, name, kind in st.contacts:
        a, b = st.node(st.find(key)), st.node(name)
        r, c, w = weights[kind]
        r.extend([a, a, b, b])
        c.extend([a, b, b, a])
        w.extend([1, -1, 1, -1])
    size = len(st.indexes)
    return [sp.coo_matrix((w, (r, c)), shape=(size, size)).tocsc() for r, c, w in weights], size


def reduce_island(L, comps, terminals):
    """Conductance matrix between all `terminals` of one island with every
    interior node of that island eliminated (Schur complement)."""
    fixed = np.array(sorted(set(terminals)))
    assert len(set(comps[fixed])) == 1, "terminals span two components"
    interior = np.setdiff1d(np.where(comps == comps[fixed[0]])[0], fixed)
    cross = L[fixed, :][:, interior]
    cond = L[fixed, :][:, fixed].toarray()
    if len(interior):
        cond -= cross @ splu(L[interior, :][:, interior].tocsc()).solve(cross.T.toarray())
    assert np.allclose(cond.sum(axis=1), 0, atol=1e-7), cond.sum(axis=1)
    return fixed, cond


def reduce_address(cond, ids):
    """Keep ports in the requested order, with zero current at every omitted port."""
    other = np.setdiff1d(np.arange(len(cond)), ids)
    reduced = cond[np.ix_(ids, ids)]
    if len(other):
        # I_other = 0 gives V_other = -solve(Y_oo, Y_ok @ V_keep).
        reduced = reduced - cond[np.ix_(ids, other)] @ np.linalg.solve(
            cond[np.ix_(other, other)], cond[np.ix_(other, ids)])
    return reduced


def solve(st, bases, size):
    comps = connected_components(sum(bases))[1]  # connectivity is corner-independent
    island_of = {}
    for names in st.addresses.values():
        for name in names.values():
            node = st.port(name)
            island_of.setdefault(comps[node], set()).add(node)
    networks = {}
    for corner, coefs in CORNERS.items():
        L = sum(a / r for a, r in zip(bases, corner_resistances(coefs))).tocsc()
        islands = {}
        for comp, nodes in island_of.items():
            fixed, cond = reduce_island(L, comps, nodes)
            islands[comp] = (dict(zip(fixed.tolist(), range(len(fixed)))), cond)
        scale = max(np.abs(cond).max() for _, cond in islands.values())
        results = {}
        for addr, names in st.addresses.items():
            per = {"effective_branch_ohm": {}, "reduced_edge_ohm": {}}
            for net in NETS:
                ix, cond = islands[comps[st.port(names[net[0]])]]
                pos = [ix[st.port(names[n])] for n in net]
                sn = list(net)
                assert len(set(pos)) == len(pos), f"{sn}: two terminals share one node"
                cond_n = reduce_address(cond, pos)
                # Section resistance with the gate drivers' taps left open.
                keep = [i for i, n in enumerate(sn) if not n.startswith(("cdv", "rdv"))]
                sec = reduce_address(cond_n, keep)
                per["effective_branch_ohm"]["+".join(sn[i] for i in keep)] = round(1 / sec[0, 0], 6)
                for i, a in enumerate(sn):
                    for j in range(i + 1, len(sn)):
                        if cond_n[i, j] < -1e-9 * scale:
                            per["reduced_edge_ohm"][f"{a} {sn[j]}"] = round(-1 / cond_n[i, j], 6)
            results[addr] = per
        networks[corner] = results
        print(f"{corner}: reduced {len(st.addresses)} address(es)", file=sys.stderr, flush=True)
    return networks


def coalesce(st):
    """Merge electrode patches that touch on one sheet into one node."""
    for items in st.patches.values():
        geoms = [g for _, g in items]
        tree = shapely.STRtree(geoms)
        for i, j in tree.query(geoms, predicate="intersects").T:
            if j > i:
                st.parent[st.find(items[j][0])] = st.find(items[i][0])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gds", default="layout/efuse_otp_array.gds")
    ap.add_argument("--mode", choices=["address", "all"], default="address")
    ap.add_argument("--row", type=int, default=31)
    ap.add_argument("--col", type=int, default=7, help="physical column, west 0")
    ap.add_argument("--cell", type=float, default=0.5, help="mesh cell pitch in um")
    ap.add_argument("--out", required=True, help="output path, .json appended")
    args = ap.parse_args(argv)
    t0 = time.time()
    st = Stream(args.gds)
    build(st, args.mode, args.row, args.col)
    coalesce(st)
    print(f"stream {st.sha256[:12]}: {len(st.vias)} cuts on the active nets, "
          f"{len(st.patches)} patched sheets", file=sys.stderr, flush=True)
    bases, size = assemble(st, args.cell)
    print(f"assembled {size} nodes in {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
    networks = solve(st, bases, size)
    out = {
        "gds": args.gds, "sha256": st.sha256, "mode": args.mode,
        "address": [args.row, args.col] if args.mode == "address" else None,
        "mesh_cell_um": args.cell, "nodes": size,
        "mesher": "GEOS constrained Delaunay triangulation of grid-clipped sheets",
        "via_cuts_in_stream": st.via_cuts,
        "coefficients_ohm": CORNERS,
        "coefficient_source": "libs.tech/magic/gf180mcuD.tech 'Layer resistance' "
                              "(180MCU_YI-141-EP059-01_10)",
        "probe_um": PROBE_UM,
        "terminal_contacts": dict(sorted(st.terminal_contacts.items())),
        "local_taps_um": st.taps,
        "networks": networks,
    }
    path = Path(args.out).with_suffix(".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(f"wrote {path} in {time.time() - t0:.0f} s", file=sys.stderr)


if __name__ == "__main__":
    main()
