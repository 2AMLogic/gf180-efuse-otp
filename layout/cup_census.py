"""Census of the circuit-under-pad markers the native deck draws on the die,
each one traced to the foundry bond pad that draws it (#540).

The pass verdict of layout/die-top.sh runs `decks=all,-density,-antenna,-cup`,
the wafer.space precheck's selection, because the stock gf180mcu_fd_io bond
pad is non-CUP (gf180mcu_fd_io docs/features.rst 2.1) and the DRM's CUP rules
apply to pads with active circuits under them (DRM 9.3). The excluded deck
is not skipped: it runs alone, and this module follows every marker it draws
to the geometry that forms it.

A marker is a (rule, cell, bbox in dbu) triple as klt reports it, in the
coordinates of the cell klt attributes it to. Deep mode attributes a notch
to a cell that depends on the context the die gives each instance, so the
cell name alone says nothing about whose geometry it is. The trace shows:

  1. the marker lies inside a bond opening that an instance of Bondpad_5LM
     draws (37/0, the foundry cell's own shape);
  2. at the marker's box the reporting cell's flat geometry holds, on one
     metal level per marker, the notches of cup.rb's chain -- metal
     .interacting(pad).not_interacting(guard_ring_mk).notch(1um) -- and
     every edge pair there is one Bondpad_5LM draws alone, with nothing
     from the cell above it;
  3. how many times the reporting cell is placed under the top cell, so the
     markers expand to the notches a flat run draws (placed == flat).

  layout/cup_census.py --write CUP_REPORT --gds GDS --klayout-version VERSION --pdk-root DIR -o CENSUS -- <klt drc argv...>
  layout/cup_census.py --check [--pdk-root DIR]
  layout/cup_census.py --negative-control

--write turns one `klt drc --format json` report of the cup deck into the
census and refuses a marker that fails 1, 2 or 3. --check needs no PDK: it
re-derives 1-3 from the committed stream for every committed marker, and
fails a census that names another die, that does not read the pinned count
and digest for an unchanged die, or whose markers no longer trace.
--pdk-root adds the rule-deck hashes. --negative-control seals three mutated
censuses in scratch and requires --check to refuse each. CI runs --check and
--negative-control; layout/die-top.sh runs --write.

Self-test: layout/test_cup_census.py. Exit 0 = clean, 1 = defects found.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

import klayout.db as kdb

ROOT = Path(__file__).resolve().parents[1]
TOP = "die_top"
RULE = "CUP.3"
RULES = ("CUP.2", "CUP.3")
GDS = "layout/die_top.gds"
SIDECAR = "layout/die_top.gds.sha256"
CENSUS = "layout/drc-die-top.cup-census.report.json"
BOND_PAD = "Bondpad_5LM"
GLASS = (37, 0)
GUARD_RING_MK = (167, 5)
# cup.rb's metal_drawn layers (generic_layers.rb) for the 5LM stack of the
# pinned variant: the deck runs CUP.3 on each of them.
METAL = {1: (34, 0), 2: (36, 0), 3: (42, 0), 4: (46, 0), 5: (81, 0)}
NOTCH_DBMU = 1000
DBU_UM = 0.001
ENVELOPE = ("schema_version", "file", "deck", "engine", "dbu_um", "status",
            "violation_count", "rule_counts", "coverage",
            "coverage_assertion", "provenance")
RECORD_KEYS = ("rule", "cell", "bbox_dbu", "metal", "inside_bond_opening",
               "bond_opening_dbu", "drawn_by", "placements", "pad")
DIGEST_SPEC = ("sha256 over the UTF-8 text of one line per marker, "
               "`<rule>\\t<cell>\\t<left>\\t<bottom>\\t<right>\\t<top>\\n`, "
               "sorted by rule and cell in Unicode code point order, then by "
               "(left, bottom, right, top) as integers, all ascending, duplicates kept")
# What each die's census is pinned to, keyed by the stream's sha256 (what
# layout/die_top.gds.sha256 names): (marker count, marker digest). The
# markers are a property of the stream, the deck and the engine, so an
# unchanged stream must read the same figures however the census is
# regenerated: a KLayout that attributes the same notches to other cells
# changes the count. A die that changes is pinned again, deliberately,
# together with its sidecar; until then --check fails.
PINNED = {
    "a387541597fe4277a04e3ae35b93348f7eab749bad06d8c55dd972440ac794ff": (
        435, "sha256:a60b79b137b1038851185c5388e6679c380be6695942c521df9a582cc65b4997"),
}
SHA256SUM_RECORD = re.compile(r"([0-9a-fA-F]{64}) [ *](.+)\n?")


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def normalize(value):
    return value.strip().lower().removeprefix("sha256:")


def section(node, *keys):
    """The object nested at keys (each a dict key), or {} where there is none."""
    for key in keys:
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else {}


def marker_line(marker):
    return "\t".join((marker[0], marker[1], *(str(v) for v in marker[2])))


def marker_digest(markers):
    """The digest of a marker multiset: its lines in canonical order."""
    text = "".join(marker_line(marker) + "\n" for marker in sorted(markers))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def dumps(census):
    """The census as file text: JSON at indent 2, except one marker per line,
    so a marker reads as one line and a re-pin moves only the lines it must."""
    block = census["cup_census"]
    head = json.dumps({**census, "cup_census": {**block, "markers": None}}, indent=2)
    key = '"markers": null'
    at = head.index(key)
    indent = head[head.rindex("\n", 0, at) + 1:at]
    rows = ",\n".join(indent + "  " + json.dumps(record) for record in block["markers"])
    return head[:at] + '"markers": [\n' + rows + "\n" + indent + "]" + head[at + len(key):] + "\n"


def _edge(edge):
    return frozenset(((edge.x1, edge.y1), (edge.x2, edge.y2)))


def _pair(pair):
    return frozenset((_edge(pair.first), _edge(pair.second)))


def _moved(pairs, trans):
    """The same undirected edge pairs after trans (an axis mirror or a
    rotation may reverse an edge or swap a pair's two edges)."""
    moved = set()
    for edge in pairs:
        first, second = (kdb.Edge(*point).transformed(trans) for point in edge)
        moved.add(_pair(kdb.EdgePair(first, second)))
    return moved


def _box(box):
    return (box.left, box.bottom, box.right, box.top)


def deck_notches(metal, pad, guard):
    """cup.rb's CUP.3 chain on one flat frame, {bbox: {edge pairs}}."""
    selected = metal.interacting(pad).not_interacting(guard)
    found = defaultdict(set)
    for pair in selected.notch_check(NOTCH_DBMU, True).interacting(pad).each():
        found[_box(pair.bbox())].add(_pair(pair))
    return dict(found)


class Step:
    def __init__(self, child, trans):
        self.child, self.trans = child, trans


class Frame:
    """One reporting cell's coordinates: what the deck's chain draws there,
    and the Bondpad_5LM instances under the cell that draw an opening."""

    def __init__(self, geom, cell):
        glass = kdb.Region(cell.begin_shapes_rec(geom.glass)).merged()
        guard = kdb.Region(cell.begin_shapes_rec(geom.guard)).merged()
        self.notches = {level: deck_notches(geom.metal(cell, level), glass, guard)
                        for level in METAL}
        self.bonds = []
        for trans, trail in geom.paths(cell, geom.bond):
            for polygon in geom.bond_opening.transformed(trans).each():
                self.bonds.append((_box(polygon.bbox()), polygon, trans, trail))

    def owner(self, bbox):
        """(trans, trail, opening) of the Bondpad_5LM instance whose opening
        holds bbox, else None."""
        box = kdb.Box(*bbox)
        region = kdb.Region(box)
        for opening, polygon, trans, trail in self.bonds:
            if box.inside(kdb.Box(*opening)) and (region - kdb.Region(polygon)).is_empty():
                return trans, trail, opening
        return None


class Geometry:
    """Everything the trace reads from one stream, built once."""

    def __init__(self, layout):
        self.layout = layout
        self.top = layout.top_cell()
        if self.top.name != TOP:
            raise ValueError(f"the stream's top cell is {self.top.name}, not {TOP}")
        self.glass = layout.layer(*GLASS)
        self.guard = layout.layer(*GUARD_RING_MK)
        self.bond = layout.cell(BOND_PAD)
        if self.bond is None:
            raise ValueError(f"the stream has no {BOND_PAD} cell")
        self.bond_opening = kdb.Region(self.bond.shapes(self.glass)).merged()
        if self.bond_opening.is_empty():
            raise ValueError(f"{BOND_PAD} draws no bond opening on {GLASS[0]}/{GLASS[1]}")
        self._metals = {}
        self._paths = {}
        self._frames = {}
        self._alone = {}

    def metal(self, cell, level):
        key = (cell.cell_index(), level)
        if key not in self._metals:
            layer = self.layout.layer(*METAL[level])
            self._metals[key] = kdb.Region(cell.begin_shapes_rec(layer)).merged()
        return self._metals[key]

    def paths(self, src, dst):
        """[(trans, trail)] from cell src to every instance of cell dst under
        it: trans maps dst's coordinates into src's; trail is the instance
        path, its first step an instance of src. src == dst is the empty path
        at the origin. An array instance counts one path per element."""
        key = (src.cell_index(), dst.cell_index())
        if key not in self._paths:
            found = []
            if src.cell_index() == dst.cell_index():
                found.append((kdb.Trans(), []))
            else:
                ancestors = set()
                stack = [dst]
                while stack:
                    for index in stack.pop().each_parent_cell():
                        if index not in ancestors:
                            ancestors.add(index)
                            stack.append(self.layout.cell(index))
                target = dst.cell_index()

                def walk(cell, trans, trail):
                    for inst in cell.each_inst():
                        child = inst.cell
                        index = child.cell_index()
                        if index != target and index not in ancestors:
                            continue
                        for element in inst.cell_inst.each_trans():
                            step = Step(child.name, element)
                            if index == target:
                                found.append((trans * element, trail + [step]))
                            else:
                                walk(child, trans * element, trail + [step])
                walk(src, kdb.Trans(), [])
            self._paths[key] = found
        return self._paths[key]

    def frame(self, cell_name):
        if cell_name not in self._frames:
            cell = self.layout.cell(cell_name)
            if cell is None:
                raise KeyError(cell_name)
            self._frames[cell_name] = Frame(self, cell)
        return self._frames[cell_name]

    def alone(self, level, trans):
        """The CUP.3 edge pairs Bondpad_5LM draws on one level, moved by trans."""
        key = (level, str(trans))
        if key not in self._alone:
            drawn = set()
            for pairs in self.frame(BOND_PAD).notches[level].values():
                drawn |= pairs
            self._alone[key] = _moved(drawn, trans)
        return self._alone[key]

    def flat(self):
        """{level: edge pairs} the deck's chain draws on the top cell, flat."""
        frame = self.frame(TOP)
        return {level: sum(len(pairs) for pairs in frame.notches[level].values())
                for level in METAL}


def trace(geom, markers):
    """(records, owners, problems) for sorted markers: one record per marker
    in marker order, the Bondpad_5LM instance that holds it (or None), and
    what keeps each marker from being the foundry pad's own slot."""
    records, owners, problems = [], [], []
    groups = defaultdict(list)
    for index, marker in enumerate(markers):
        groups[marker].append(index)
    placements = {}
    for (rule, cell, bbox), indexes in sorted(groups.items()):
        where = f"{rule} marker at {bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]} in {cell}"
        owner, levels = None, []
        try:
            frame = geom.frame(cell)
            if cell not in placements:
                placements[cell] = len(geom.paths(geom.top, geom.layout.cell(cell)))
        except KeyError:
            placements[cell] = 0
            problems.append(f"{where}: the stream has no cell {cell}")
        else:
            owner = frame.owner(bbox)
            if owner is None:
                problems.append(f"{where} lies outside every {BOND_PAD} bond opening")
            else:
                rejected = False
                for level in sorted(METAL):
                    pairs = frame.notches[level].get(bbox)
                    if not pairs:
                        continue
                    if pairs <= geom.alone(level, owner[0]):
                        levels.append(level)
                    else:
                        rejected = True
                        problems.append(f"{where}: the Metal{level} slot there is not drawn "
                                        f"by {BOND_PAD} alone")
                if len(levels) != len(indexes) and not rejected:
                    problems.append(f"{where}: {len(indexes)} marker(s) there, but {BOND_PAD} "
                                    f"draws {len(levels)} slot(s){' on ' + str(levels) if levels else ''}")
        for offset in range(len(indexes)):
            drawn = offset < len(levels)
            pad = None
            if cell == TOP and owner is not None:
                first = owner[1][0]
                pad = {"cell": first.child, "trans": str(first.trans)}
            records.append({
                "rule": rule, "cell": cell, "bbox_dbu": list(bbox),
                "metal": levels[offset] if drawn else None,
                "inside_bond_opening": owner is not None,
                "bond_opening_dbu": list(owner[2]) if owner else None,
                "drawn_by": BOND_PAD if drawn else None,
                "placements": placements[cell], "pad": pad})
            owners.append(owner)
    return records, owners, problems


def summarize(records, flat, bond_pads):
    """The census figures, all derived from the records."""
    traced = [record for record in records if record["metal"] is not None]
    placed = Counter()
    for record in traced:
        placed[record["metal"]] += record["placements"]
    pads = {}
    for record in traced:
        if record["cell"] == TOP and record["pad"]:
            entry = pads.setdefault(record["pad"]["cell"], {"pads": set(), "markers": 0})
            entry["pads"].add(record["pad"]["trans"])
            entry["markers"] += 1
    die = [record["metal"] for record in traced if record["cell"] == TOP]
    return {
        "count": len(records),
        "per_cell": dict(sorted(Counter(record["cell"] for record in records).items())),
        "per_metal": {str(level): count for level, count in sorted(
            Counter(record["metal"] for record in traced).items())},
        "placed_count": sum(placed.values()),
        "placed_per_metal": {str(level): count for level, count in sorted(placed.items())},
        "flat_per_metal": {str(level): count for level, count in sorted(flat.items()) if count},
        "bond_pads": bond_pads,
        "all_inside_bond_opening": all(record["inside_bond_opening"] for record in records),
        "drawn_by": dict(sorted(Counter(record["drawn_by"] for record in traced).items())),
        "die_top_markers": {
            "count": len(die),
            "per_metal": {str(level): die.count(level) for level in sorted(set(die))},
            "pads": {cell: {"pads": len(entry["pads"]), "markers": entry["markers"]}
                     for cell, entry in sorted(pads.items())}}}


def report_markers(report):
    """The sorted markers of one `klt drc --format json` report."""
    violations = report.get("violations")
    if not isinstance(violations, list):
        raise ValueError("the report has no violations list")
    if report.get("violation_count") != len(violations):
        raise ValueError(f"the report counts {report.get('violation_count')} violations "
                         f"but lists {len(violations)}")
    markers = []
    for violation in violations:
        bbox = violation.get("bbox") or {}
        values = tuple(bbox.get(edge) for edge in ("left", "bottom", "right", "top"))
        if not all(isinstance(violation.get(key), str) for key in ("rule", "cell")) or \
                not all(isinstance(value, int) for value in values):
            raise ValueError(f"malformed violation: {violation!r}")
        markers.append((violation["rule"], violation["cell"], values))
    return sorted(markers)


def rule_deck_hashes(pdk_root, deck):
    """The rule decks the deck file loads: {path, file_count, content_hash,
    cup_rb}. deck is the report's `pdk/<variant>/.../gf180mcu.drc`; pdk_root
    takes the place of that `pdk/` prefix."""
    parts = deck.split("/")
    folder = Path(pdk_root).joinpath(*parts[1:]).parent / "rule_decks"
    files = sorted(path for path in folder.rglob("*") if path.is_file())
    if not files:
        raise ValueError(f"no rule decks under {folder}")
    lines = "".join(f"{sha256_file(path)}  {path.relative_to(folder).as_posix()}\n" for path in files)
    return {"path": "/".join(parts[1:-1]) + "/rule_decks",
            "file_count": len(files),
            "content_hash": "sha256:" + hashlib.sha256(lines.encode("utf-8")).hexdigest(),
            "cup_rb": "sha256:" + sha256_file(folder / "cup.rb")}


def assemble(envelope, markers, geom, gds_sha256, command, rule_decks, native_version):
    """(census, problems): the census of these markers, and every reason it
    is not the foundry pads' own slot census."""
    records, _, problems = trace(geom, markers)
    flat = geom.flat()
    summary = summarize(records, flat, len(geom.paths(geom.top, geom.bond)))
    if summary["placed_per_metal"] != summary["flat_per_metal"]:
        problems.append(
            "the markers expand to "
            + ", ".join(f"{count} Metal{level}" for level, count in summary["placed_per_metal"].items())
            + f" notches under the pads, but the deck's chain on {TOP} flat draws "
            + ", ".join(f"{count} Metal{level}" for level, count in summary["flat_per_metal"].items()))
    provenance = section(envelope, "provenance")
    census = {key: envelope[key] for key in ENVELOPE if key in envelope}
    census["cup_census"] = {
        "schema_version": 1,
        "top": TOP,
        "rule": RULE,
        "gds_sha256": gds_sha256,
        "klt_version": provenance.get("klt_version"),
        "klayout_version": native_version,
        "klayout_python_version": provenance.get("klayout_version"),
        "rule_decks": rule_decks,
        "command": list(command),
        "marker_digest": marker_digest(markers),
        "marker_digest_spec": DIGEST_SPEC,
        "summary": summary,
        "markers": records}
    return census, problems


def build_census(report, gds_path, geom, command, native_version, pdk_root=None):
    """(census, problems) from the klt report of one cup-deck run on gds_path."""
    problems = []
    gds_sha256 = sha256_file(gds_path)
    source = report.get("file") or {}
    if source.get("scope") not in ("repo", "external"):
        problems.append(f"the report is not about a stream: file is {source!r}")
    provenance = section(report, "provenance")
    recorded = section(provenance, "input").get("content_hash")
    if not isinstance(recorded, str) or normalize(recorded) != gds_sha256:
        problems.append(f"the report was run on {recorded!r}, not on {gds_path} ({gds_sha256})")
    options = section(provenance, "deck", "options")
    if options.get("decks") != "cup" or options.get("run_mode") != "deep":
        problems.append(f"the report is not a deep-mode cup-deck run: deck options {options}")
    coverage = section(report, "coverage")
    if coverage.get("known") is not True or sorted(coverage.get("checked", [])) != sorted(RULES):
        problems.append(f"the deck did not check {list(RULES)}: coverage is {coverage.get('checked')}")
    if section(report, "coverage_assertion").get("satisfied") is not True:
        problems.append("the rule-category assertion is not satisfied")
    markers = report_markers(report)
    foreign = sorted({marker[0] for marker in markers if marker[0] != RULE})
    if foreign:
        problems.append(f"the deck drew {foreign}, not the slot rule this census traces")
    if section(report, "rule_counts").get(RULE, 0) != len(markers):
        problems.append("rule_counts disagrees with the markers")
    rule_decks = rule_deck_hashes(pdk_root, report["deck"]) if pdk_root is not None else None
    census, found = assemble(report, markers, geom, gds_sha256, command, rule_decks, native_version)
    return census, problems + found


def census_markers(block):
    """The sorted markers of a census's records, or the problem with them."""
    records = block.get("markers")
    if not isinstance(records, list):
        return "cup_census.markers is missing"
    markers = []
    for record in records:
        bbox = record.get("bbox_dbu") if isinstance(record, dict) else None
        if not isinstance(record, dict) or sorted(record) != sorted(RECORD_KEYS) or \
                not isinstance(bbox, list) or len(bbox) != 4 or \
                not all(isinstance(value, int) for value in bbox) or \
                not all(isinstance(record[key], str) for key in ("rule", "cell")):
            return f"a marker record is not {list(RECORD_KEYS)}: {record!r}"
        markers.append((record["rule"], record["cell"], tuple(bbox)))
    return sorted(markers)


def check(census_path, gds_path, sidecar_path, pin=None, pdk_root=None):
    """Every defect of one census against the stream beside it."""
    pin = PINNED if pin is None else pin
    name = Path(census_path).name
    try:
        census = json.loads(Path(census_path).read_text())
    except (OSError, ValueError) as error:
        return [f"{name}: unreadable ({error})"]
    block = section(census, "cup_census")
    if not block:
        return [f"{name}: no cup_census object"]
    problems = []

    def fail(message):
        problems.append(f"{name}: {message}")

    # 1. The die: the census, the sidecar and the stream name one digest.
    try:
        actual = sha256_file(gds_path)
    except OSError as error:
        return [f"{name}: cannot hash {gds_path} ({error})"]
    if census.get("file") != {"path": GDS, "scope": "repo"}:
        fail(f"file is {census.get('file')!r}, not the committed {GDS} with scope \"repo\"")
    recorded = section(census, "provenance", "input").get("content_hash")
    for field, value in (("provenance.input.content_hash", recorded),
                         ("cup_census.gds_sha256", block.get("gds_sha256"))):
        if not isinstance(value, str) or normalize(value) != actual:
            fail(f"{field} is {value!r}, but {GDS} hashes to {actual} -- was the census "
                 "regenerated without the die, or the die without the census?")
    try:
        text = Path(sidecar_path).read_text()
    except (OSError, UnicodeDecodeError) as error:
        fail(f"{SIDECAR} is unreadable ({error})")
    else:
        record = SHA256SUM_RECORD.fullmatch(text)
        if record is None:
            fail(f"{SIDECAR} is not one sha256sum line: {text!r}")
        elif record.group(2) != Path(GDS).name or record.group(1).lower() != actual:
            fail(f"{SIDECAR} names {record.group(1)} for {record.group(2)}, but the census "
                 f"stands on the stream that hashes to {actual}")
    # 2. The envelope: one deep cup-deck run that checked both rules.
    options = section(census, "provenance", "deck", "options")
    if options.get("decks") != "cup" or options.get("run_mode") != "deep":
        fail(f"not a deep-mode cup-deck run: deck options {options}")
    if census.get("dbu_um") != DBU_UM:
        fail(f"dbu_um is {census.get('dbu_um')!r}, not {DBU_UM}: the marker boxes are not dbu")
    coverage = section(census, "coverage")
    if coverage.get("known") is not True or sorted(coverage.get("checked", [])) != sorted(RULES):
        fail(f"the deck did not check {list(RULES)}: coverage is {coverage.get('checked')}")
    if section(census, "coverage_assertion").get("satisfied") is not True:
        fail("the rule-category assertion is not satisfied")
    if block.get("top") != TOP or block.get("rule") != RULE:
        fail(f"traces {block.get('rule')} on {block.get('top')}, not {RULE} on {TOP}")
    if pdk_root is not None:
        recorded_decks = section(block, "rule_decks")
        if not recorded_decks or not isinstance(census.get("deck"), str):
            fail("deck or rule_decks is missing, so the rule text the census was taken under "
                 "is unknown")
        else:
            try:
                decks = rule_deck_hashes(pdk_root, census["deck"])
            except (OSError, ValueError) as error:
                fail(f"the rule decks cannot be read back: {error}")
            else:
                for key in ("file_count", "content_hash", "cup_rb"):
                    if recorded_decks.get(key) != decks[key]:
                        fail(f"rule_decks.{key} is {recorded_decks.get(key)!r}, but the pinned "
                             f"tree reads {decks[key]!r}")
    # 3. The markers: one canonical list, sealed by its own digest and the pin.
    markers = census_markers(block)
    if isinstance(markers, str):
        return problems + [f"{name}: {markers}"]
    listed = [(r["rule"], r["cell"], tuple(r["bbox_dbu"])) for r in block["markers"]]
    if listed != markers:
        fail("markers are not sorted by (rule, cell, bbox)")
    summary = block.get("summary")
    if not isinstance(summary, dict):
        return problems + [f"{name}: cup_census.summary is missing"]
    count = summary.get("count")
    if count != len(markers) or census.get("violation_count") != len(markers) or \
            census.get("status") != "violations" or census.get("rule_counts") != {RULE: len(markers)}:
        fail(f"count {count!r}, violation_count {census.get('violation_count')!r}, status "
             f"{census.get('status')!r} and rule_counts {census.get('rule_counts')!r} do not "
             f"all say {len(markers)} {RULE} markers")
    digest = block.get("marker_digest")
    if digest != marker_digest(markers):
        fail(f"marker_digest is {digest!r}, but the listed markers digest to {marker_digest(markers)}")
    pinned = pin.get(actual) if isinstance(pin, dict) else None
    if pinned is None:
        fail(f"no census is pinned for the die {actual}: pin its count and digest in "
             f"layout/cup_census.py PINNED together with {SIDECAR}")
    elif (count, digest) != tuple(pinned):
        fail(f"the die {actual} is pinned at {pinned[0]} markers, digest {pinned[1]}, but the "
             f"census reads {count} and {digest}: the markers of an unchanged die moved")
    # 4. The trace: every committed marker re-derived from the stream.
    try:
        layout = kdb.Layout()
        layout.read(str(gds_path))
        if layout.dbu != DBU_UM:
            raise ValueError(f"dbu {layout.dbu}")
        geom = Geometry(layout)
    except (RuntimeError, ValueError) as error:
        return problems + [f"{name}: cannot trace {gds_path} ({error})"]
    records, _, found = trace(geom, markers)
    problems.extend(f"{name}: {problem}" for problem in found)
    for marker, record, traced in zip(markers, block["markers"], records, strict=True):
        if record != traced:
            keys = sorted(key for key in RECORD_KEYS if record.get(key) != traced.get(key))
            problems.append(f"{name}: {marker_line(marker).replace(chr(9), ' ')} records "
                            + ", ".join(f"{key} {record.get(key)!r}" for key in keys)
                            + ", but the stream gives "
                            + ", ".join(f"{key} {traced.get(key)!r}" for key in keys))
    expected = summarize(records, geom.flat(), len(geom.paths(geom.top, geom.bond)))
    if summary != expected:
        keys = sorted(key for key in set(summary) | set(expected) if summary.get(key) != expected.get(key))
        problems.append(f"{name}: summary disagrees with the markers on {keys}: "
                        + "; ".join(f"{key} recorded {summary.get(key)!r}, re-derived "
                                    f"{expected.get(key)!r}" for key in keys))
    if expected["placed_per_metal"] != expected["flat_per_metal"]:
        fail(f"the markers expand to {expected['placed_per_metal']} notches under the pads, "
             f"but the deck's chain on {TOP} flat draws {expected['flat_per_metal']}")
    return problems


def negative_control(gds_path, sidecar_path, census_path):
    """(lines, problems): three mutated censuses, each sealed the way a
    regeneration seals one, and the defect --check must name for it. A
    mutation that is not a well-formed census, or that --check does not
    refuse for the named reason, is a problem."""
    census = json.loads(Path(census_path).read_text())
    block = census["cup_census"]
    envelope = {key: census[key] for key in ENVELOPE if key in census}
    markers = census_markers(block)
    if isinstance(markers, str):
        raise ValueError(markers)
    layout = kdb.Layout()
    layout.read(str(gds_path))
    geom = Geometry(layout)
    sha, command, decks = block["gds_sha256"], block["command"], block["rule_decks"]
    lines, problems = [], []
    with TemporaryDirectory() as scratch:
        def refused(label, path, pin, defect):
            defects = check(path, gds_path, sidecar_path, pin=pin)
            named = [problem for problem in defects if defect in problem]
            if named:
                lines.append(f"CUP census negative control: {label} -- refused: {named[0]}")
            else:
                problems.append(f"{label} was not refused: {defects or 'check passed'}")

        def sealed(name, mutated):
            """The census of mutated markers as assemble seals it, written to
            scratch, over an envelope that counts them the way a report
            listing them would: (path, the problems assemble found in it)."""
            base = dict(envelope, violation_count=len(mutated), rule_counts={RULE: len(mutated)})
            built, found = assemble(base, mutated, geom, sha, command, decks, block["klayout_version"])
            path = Path(scratch) / name
            path.write_text(dumps(built))
            return path, found

        # a. The same slots, attributed to the pad cells: what the deck does
        #    on a copy of the die without its own shapes. Every marker still
        #    traces and still expands to the flat notches, so only the pin
        #    knows the count moved on an unchanged die.
        _, owners, _ = trace(geom, markers)
        reattributed = [marker for marker in markers if marker[1] != TOP]
        moved = set()
        for marker, owner in zip(markers, owners, strict=True):
            if marker[1] == TOP and owner is not None:
                pad = owner[1][0]
                box = kdb.Box(*marker[2]).transformed(pad.trans.inverted())
                moved.add((marker[0], pad.child, _box(box)))
        path, found = sealed("reattributed.json", sorted(reattributed + list(moved)))
        if found:
            problems.append(f"the re-attributed census is not well-formed: {found}")
        built = json.loads(path.read_text())["cup_census"]
        others = check(path, gds_path, sidecar_path,
                       pin={sha: (built["summary"]["count"], built["marker_digest"])})
        if others:
            problems.append(f"the re-attributed census is refused for more than the pin: {others}")
        refused("a census re-attributed to the pad cells on the unchanged die", path,
                PINNED, "is pinned at")

        # b. A marker outside every pad opening, checked against its own
        #    figures so that only the trace can refuse it.
        path, found = sealed("outside.json",
                             sorted(markers + [(RULE, TOP, (960000, 1100000, 960300, 1103000))]))
        if [problem for problem in found if "lies outside every" not in problem]:
            problems.append(f"the injected marker is not the defect it was meant to be: {found}")
        built = json.loads(path.read_text())["cup_census"]
        refused("a marker injected outside every bond opening", path,
                {sha: (built["summary"]["count"], built["marker_digest"])}, "lies outside every")

        # c. A census that stands on another die.
        other = json.loads(json.dumps(census))
        other["provenance"]["input"]["content_hash"] = "sha256:" + "0" * 64
        other["cup_census"]["gds_sha256"] = "0" * 64
        path = Path(scratch) / "other-die.json"
        path.write_text(json.dumps(other, indent=2) + "\n")
        refused("a census naming another die", path, PINNED, "hashes to")
    return lines, problems


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = []
    if "--" in argv:
        split = argv.index("--")
        argv, command = argv[:split], argv[split + 1:]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", metavar="CUP_REPORT", help="klt drc JSON report of the cup deck")
    parser.add_argument("--gds", help="the stream the report was run on")
    parser.add_argument("--klayout-version", help="native KLayout version measured for this deck run")
    parser.add_argument("--pdk-root", help="PDK root the report's deck path is relative to")
    parser.add_argument("-o", "--output", help="the census --write writes")
    parser.add_argument("--check", action="store_true", help="check the committed census")
    parser.add_argument("--negative-control", action="store_true",
                        help="three mutated censuses must each be refused")
    args = parser.parse_args(argv)
    if args.write:
        if not args.gds or not args.output or not args.klayout_version:
            parser.error("--write needs --gds, --klayout-version and -o")
        try:
            report = json.loads(Path(args.write).read_text())
            layout = kdb.Layout()
            layout.read(args.gds)
            census, problems = build_census(report, args.gds, Geometry(layout), command,
                                            args.klayout_version, args.pdk_root)
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            print(f"FAIL: {Path(args.output).name}: {error}", file=sys.stderr)
            return 1
        if problems:
            for problem in problems:
                print(f"FAIL: {Path(args.output).name}: {problem}", file=sys.stderr)
            return 1
        Path(args.output).write_text(dumps(census))
        summary = census["cup_census"]["summary"]
        print(f"{args.output}: {summary['count']} {RULE} markers, digest "
              f"{census['cup_census']['marker_digest']}, per cell {summary['per_cell']}; "
              f"{summary['placed_count']} placed = flat; all inside a {BOND_PAD} bond opening: "
              f"{summary['all_inside_bond_opening']}")
        return 0
    if args.check:
        problems = check(ROOT / CENSUS, ROOT / GDS, ROOT / SIDECAR, pdk_root=args.pdk_root)
        for problem in problems:
            print(f"FAIL: {problem}")
        if problems:
            return 1
        block = json.loads((ROOT / CENSUS).read_text())["cup_census"]
        summary = block["summary"]
        print(f"{CENSUS} -> {GDS} (sha256 {block['gds_sha256']})")
        print(f"OK: {summary['count']} {RULE} markers, digest {block['marker_digest']}, pinned for "
              f"this die; inside a {BOND_PAD} bond opening: {summary['all_inside_bond_opening']}; "
              f"drawn by {summary['drawn_by']}; {summary['placed_count']} placed = flat "
              f"({', '.join(f'Metal{level} {count}' for level, count in summary['flat_per_metal'].items())})")
        return 0
    if args.negative_control:
        lines, problems = negative_control(ROOT / GDS, ROOT / SIDECAR, ROOT / CENSUS)
        for line in lines:
            print(line)
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1 if problems else 0
    parser.print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())
