"""Exercise the CUP census on a synthetic two-pad die: the trace, the seal
and --check's gates. No PDK and no committed stream: the fixture is drawn
here with the stock pad's shape (1.7 um stripes with 0.3 um slots across a
60 x 60 um opening, Metal2 reaching the opening edge and Metal3 set back),
scaled to three stripes."""

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import klayout.db as kdb

import cup_census as cc

DVDD = "gf180mcu_fd_io__dvdd"
IN_C = "gf180mcu_fd_io__in_c"
BOND_AT = 5500                      # Bondpad_5LM inside each pad cell
IN_C_AT = 200000                    # the in_c pad inside die_top
SLOTS = ((20000, 2000, 20300, 62000), (37300, 2000, 37600, 62000))   # Metal2, Bondpad_5LM frame
SET_BACK = (20000, 2290, 20300, 61600)                              # Metal3, same frame
SET_BACKS = (SET_BACK, (37300, 2290, 37600, 61600))
LOST = (960000, 1100000, 960300, 1103000)                           # the core, under no pad


def die(extra=()):
    """The fixture stream, plus any die_top shapes given as (layer, box)."""
    layout = kdb.Layout()
    layout.dbu = cc.DBU_UM
    glass, metal2, metal3 = (layout.layer(*layer) for layer in (cc.GLASS, cc.METAL[2], cc.METAL[3]))
    bond = layout.create_cell(cc.BOND_PAD)
    bond.shapes(glass).insert(kdb.Box(2000, 2000, 62000, 62000))
    for x in (3000, 20300, 37600):
        bond.shapes(metal2).insert(kdb.Box(x, 2000, x + 17000, 62000))
        bond.shapes(metal3).insert(kdb.Box(x, 2290, x + 17000, 61600))
    # Metal2 is one comb, joined below the opening (its slots run the opening's
    # full height); Metal3 is joined inside the opening at both ends (holes).
    bond.shapes(metal2).insert(kdb.Box(3000, 0, 54600, 2000))
    bond.shapes(metal3).insert(kdb.Box(3000, 2000, 54600, 2290))
    bond.shapes(metal3).insert(kdb.Box(3000, 61600, 54600, 62000))
    pads = {}
    for name in (DVDD, IN_C):
        pad = layout.create_cell(name)
        pad.insert(kdb.CellInstArray(bond.cell_index(), kdb.Trans(BOND_AT, 0)))
        pads[name] = pad
    top = layout.create_cell(cc.TOP)
    top.insert(kdb.CellInstArray(pads[DVDD].cell_index(), kdb.Trans()))
    top.insert(kdb.CellInstArray(pads[IN_C].cell_index(), kdb.Trans(IN_C_AT, 0)))
    top.shapes(metal2).insert(kdb.Box(0, 10000, BOND_AT + 3000, 20000))   # the die's own Metal2
    for layer, box in extra:
        top.shapes(layout.layer(*layer)).insert(kdb.Box(*box))
    return layout


def moved(slots, dx):
    return [(left + dx, bottom, right + dx, top) for left, bottom, right, top in slots]


def markers():
    """Six markers as deep mode might spread them: Metal3 in the bond pad's
    frame (both pads), Metal2 of the dvdd pad in that pad cell's frame, and
    Metal2 of the in_c pad at die_top."""
    return sorted([(cc.RULE, cc.BOND_PAD, box) for box in SET_BACKS]
                  + [(cc.RULE, DVDD, box) for box in moved(SLOTS, BOND_AT)]
                  + [(cc.RULE, cc.TOP, box) for box in moved(SLOTS, IN_C_AT + BOND_AT)])


def at(marker):
    return f"{marker[0]} marker at {marker[2][0]},{marker[2][1]},{marker[2][2]},{marker[2][3]} in {marker[1]}"


def report(found, sha, path=cc.GDS, scope="repo"):
    """A klt drc report of the cup deck listing `found`, as far as the census
    and --check read it."""
    return {
        "schema_version": 3, "file": {"path": path, "scope": scope},
        "deck": "pdk/gf180mcuC/libs.tech/klayout/tech/drc/gf180mcu.drc",
        "engine": "klayout", "dbu_um": cc.DBU_UM, "status": "violations",
        "violation_count": len(found), "rule_counts": {cc.RULE: len(found)},
        "coverage": {"known": True, "checked": list(cc.RULES)},
        "coverage_assertion": {"satisfied": True},
        "provenance": {
            "input": {"content_hash": "sha256:" + sha, "role": "layout"},
            "deck": {"options": {"decks": "cup", "run_mode": "deep"}},
            "klt_version": "0.0", "klayout_version": "0.0"},
        "violations": [{"rule": rule, "cell": cell,
                        "bbox": dict(zip(("left", "bottom", "right", "top"), box, strict=True))}
                       for rule, cell, box in found]}


def record(rule, cell, box, metal, opening, placements, pad=None):
    return {"rule": rule, "cell": cell, "bbox_dbu": list(box), "metal": metal,
            "inside_bond_opening": True, "bond_opening_dbu": list(opening),
            "drawn_by": cc.BOND_PAD if metal else None, "placements": placements, "pad": pad}


class DigestTests(unittest.TestCase):
    def test_order_and_duplicates(self):
        # Numeric coordinate order differs from the order of serialized lines.
        a = (cc.RULE, cc.BOND_PAD, (2, 0, 3, 1))
        b = (cc.RULE, cc.BOND_PAD, (10, 0, 11, 1))
        self.assertEqual(cc.marker_digest([a, b]), cc.marker_digest([b, a]))
        self.assertNotEqual(cc.marker_digest([a, b]), cc.marker_digest([a, a, b]))
        text = "".join(cc.marker_line(marker) + "\n" for marker in (a, a, b))
        self.assertEqual(cc.marker_digest([b, a, a]),
                         "sha256:" + hashlib.sha256(text.encode()).hexdigest())

    def test_report_markers_are_sorted_and_counted(self):
        listed = report([(cc.RULE, cc.TOP, SLOTS[1]), (cc.RULE, cc.BOND_PAD, SLOTS[0])], "0" * 64)
        self.assertEqual(cc.report_markers(listed),
                         [(cc.RULE, cc.BOND_PAD, SLOTS[0]), (cc.RULE, cc.TOP, SLOTS[1])])
        listed["violation_count"] = 1
        with self.assertRaises(ValueError):
            cc.report_markers(listed)


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.geom = cc.Geometry(die())

    def index(self, found, cell, box):
        return found.index((cc.RULE, cell, box))

    def test_every_marker_is_the_bond_pads_own_slot(self):
        found = markers()
        records, owners, problems = cc.trace(self.geom, found)
        self.assertEqual(problems, [])
        self.assertEqual(records[self.index(found, cc.BOND_PAD, SET_BACK)],
                         record(cc.RULE, cc.BOND_PAD, SET_BACK, 3, (2000, 2000, 62000, 62000), 2))
        in_pad = moved(SLOTS, BOND_AT)[0]
        self.assertEqual(records[self.index(found, DVDD, in_pad)],
                         record(cc.RULE, DVDD, in_pad, 2, (7500, 2000, 67500, 62000), 1))
        at_die = moved(SLOTS, IN_C_AT + BOND_AT)[0]
        self.assertEqual(records[self.index(found, cc.TOP, at_die)],
                         record(cc.RULE, cc.TOP, at_die, 2, (207500, 2000, 267500, 62000), 1,
                                {"cell": IN_C, "trans": "r0 200000,0"}))
        self.assertEqual([len(owner[1]) for owner in owners], [0, 0, 2, 2, 1, 1])

    def test_a_marker_outside_every_opening_is_named(self):
        lost = (cc.RULE, cc.TOP, LOST)
        found = sorted(markers() + [lost])
        records, owners, problems = cc.trace(self.geom, found)
        self.assertEqual(problems, [f"{at(lost)} lies outside every {cc.BOND_PAD} bond opening"])
        self.assertEqual(records[self.index(found, cc.TOP, LOST)],
                         {"rule": cc.RULE, "cell": cc.TOP, "bbox_dbu": list(LOST), "metal": None,
                          "inside_bond_opening": False, "bond_opening_dbu": None,
                          "drawn_by": None, "placements": 1, "pad": None})
        self.assertEqual(owners[self.index(found, cc.TOP, LOST)], None)

    def test_a_slot_the_die_draws_under_a_pad_is_not_the_pads(self):
        # A die-level Metal2 comb in the in_c pad's opening, clear of the
        # stripes, with a 0.3 um slot: under the pad, but not the foundry pad's.
        x = IN_C_AT + BOND_AT + 56000
        geom = cc.Geometry(die([((36, 0), (x, 10000, x + 1500, 50000)),
                                ((36, 0), (x + 1800, 10000, x + 3300, 50000)),
                                ((36, 0), (x, 8000, x + 3300, 10000))]))
        slot = (cc.RULE, cc.TOP, (x + 1500, 10000, x + 1800, 50000))
        records, _, problems = cc.trace(geom, [slot])
        self.assertEqual(problems, [f"{at(slot)}: the Metal2 slot there is not drawn by "
                                   f"{cc.BOND_PAD} alone"])
        self.assertEqual((records[0]["inside_bond_opening"], records[0]["metal"],
                          records[0]["drawn_by"]), (True, None, None))

    def test_markers_at_one_box_take_one_level_each(self):
        twice = (cc.RULE, cc.BOND_PAD, SET_BACK)
        records, _, problems = cc.trace(self.geom, [twice, twice])
        self.assertEqual(problems, [f"{at(twice)}: 2 marker(s) there, but Bondpad_5LM draws "
                                   f"1 slot(s) on [3]"])
        self.assertEqual([entry["metal"] for entry in records], [3, None])

    def test_a_marker_in_a_cell_the_stream_lacks_is_a_defect(self):
        ghost = (cc.RULE, "no_such_cell", SLOTS[0])
        records, _, problems = cc.trace(self.geom, [ghost])
        self.assertEqual(problems, [f"{at(ghost)}: the stream has no cell no_such_cell"])
        self.assertEqual((records[0]["placements"], records[0]["inside_bond_opening"]), (0, False))


class CensusTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        layout = die()
        (self.root / "layout").mkdir()
        self.gds = self.root / cc.GDS
        options = kdb.SaveLayoutOptions()
        options.gds2_write_timestamps = False
        layout.write(str(self.gds), options)
        self.sha = cc.sha256_file(self.gds)
        (self.root / cc.SIDECAR).write_text(f"{self.sha}  die_top.gds\n")
        self.geom = cc.Geometry(layout)

    def seal(self, found=None):
        census, problems = cc.build_census(
            report(found if found is not None else markers(), self.sha), self.gds, self.geom,
            ["klt", "drc"], native_version="0.30.12")
        return census, problems

    def pin_of(self, census):
        block = census["cup_census"]
        return {self.sha: (block["summary"]["count"], block["marker_digest"])}

    def check(self, census, pin):
        path = self.root / "census.json"
        path.write_text(cc.dumps(census))
        return cc.check(path, self.gds, self.root / cc.SIDECAR, pin=pin)

    def test_the_sealed_census_passes_check(self):
        census, problems = self.seal()
        self.assertEqual(problems, [])
        text = cc.dumps(census)
        # a JSON round trip, tuples read back as lists
        self.assertEqual(json.loads(text), json.loads(json.dumps(census)))
        self.assertEqual([line.rstrip(",") for line in text.splitlines()
                          if line.startswith('      {"rule"')],
                         ['      ' + json.dumps(record) for record in census["cup_census"]["markers"]])
        block = census["cup_census"]
        self.assertEqual(block["summary"], {
            "count": 6, "per_cell": {cc.BOND_PAD: 2, DVDD: 2, cc.TOP: 2},
            "per_metal": {"2": 4, "3": 2}, "placed_count": 8,
            "placed_per_metal": {"2": 4, "3": 4}, "flat_per_metal": {"2": 4, "3": 4},
            "bond_pads": 2, "all_inside_bond_opening": True, "drawn_by": {cc.BOND_PAD: 6},
            "die_top_markers": {"count": 2, "per_metal": {"2": 2},
                                "pads": {IN_C: {"pads": 1, "markers": 2}}}})
        self.assertEqual(block["klayout_version"], "0.30.12")
        self.assertEqual(block["klayout_python_version"], "0.0")
        self.assertEqual((block["gds_sha256"], block["command"]), (self.sha, ["klt", "drc"]))
        self.assertEqual(self.check(census, self.pin_of(census)), [])

    def test_an_unpinned_die_is_refused(self):
        census, _ = self.seal()
        path = self.root / "census.json"
        path.write_text(cc.dumps(census))
        self.assertEqual(cc.check(path, self.gds, self.root / cc.SIDECAR),
                         [f"census.json: no census is pinned for the die {self.sha}: pin its count "
                          f"and digest in layout/cup_census.py PINNED together with {cc.SIDECAR}"])

    def test_moved_markers_on_an_unchanged_die_are_refused_by_the_pin(self):
        census, _ = self.seal()
        pin = self.pin_of(census)
        # the same slots, all attributed to the bond pad: well-formed, another count
        census, problems = self.seal([(cc.RULE, cc.BOND_PAD, box) for box in SLOTS + SET_BACKS])
        self.assertEqual(problems, [])
        self.assertEqual(self.check(census, pin),
                         [f"census.json: the die {self.sha} is pinned at 6 markers, digest "
                          f"{pin[self.sha][1]}, but the census reads 4 and "
                          f"{census['cup_census']['marker_digest']}: the markers of an unchanged "
                          f"die moved"])

    def test_a_census_on_another_die_is_refused(self):
        census, _ = self.seal()
        pin = self.pin_of(census)
        (self.root / cc.SIDECAR).write_text(f"{'0' * 64}  die_top.gds\n")
        self.assertEqual(self.check(census, pin),
                         [f"census.json: {cc.SIDECAR} names {'0' * 64} for die_top.gds, but the "
                          f"census stands on the stream that hashes to {self.sha}"])

    def test_an_edited_marker_is_refused_by_the_digest(self):
        census, _ = self.seal()
        census["cup_census"]["markers"][0]["bbox_dbu"][0] += 1
        found = self.check(census, self.pin_of(census))
        self.assertIn(f"census.json: marker_digest is {census['cup_census']['marker_digest']!r}, "
                      f"but the listed markers digest to "
                      f"{cc.marker_digest(cc.census_markers(census['cup_census']))}", found)

    def test_an_edited_trace_is_refused_by_the_stream(self):
        census, _ = self.seal()
        census["cup_census"]["markers"][2]["inside_bond_opening"] = False
        marker = markers()[2]
        self.assertEqual(self.check(census, self.pin_of(census)),
                         [f"census.json: {cc.marker_line(marker).replace(chr(9), ' ')} records "
                          f"inside_bond_opening False, but the stream gives inside_bond_opening True"])

    def test_an_edited_summary_or_order_is_refused(self):
        census, _ = self.seal()
        pin = self.pin_of(census)
        census["cup_census"]["summary"]["placed_count"] = 7
        self.assertEqual(self.check(census, pin), [
            "census.json: summary disagrees with the markers on ['placed_count']: placed_count "
            "recorded 7, re-derived 8"])
        census, _ = self.seal()
        census["cup_census"]["markers"].reverse()
        census["cup_census"]["marker_digest"] = cc.marker_digest(
            [(r["rule"], r["cell"], tuple(r["bbox_dbu"])) for r in census["cup_census"]["markers"]])
        found = self.check(census, pin)
        self.assertIn("census.json: markers are not sorted by (rule, cell, bbox)", found)

    def test_a_marker_outside_every_opening_is_refused_by_the_trace(self):
        lost = (cc.RULE, cc.TOP, LOST)
        census, problems = self.seal(sorted(markers() + [lost]))
        self.assertEqual(problems, [f"{at(lost)} lies outside every {cc.BOND_PAD} bond opening"])
        # sealed with the lost marker and checked against its own figures:
        # only the trace can refuse it
        self.assertEqual(self.check(census, self.pin_of(census)),
                         [f"census.json: {at(lost)} lies outside every {cc.BOND_PAD} bond opening"])

    def test_a_malformed_census_is_a_defect_not_a_traceback(self):
        census, _ = self.seal()
        census["provenance"] = "garbage"
        census["coverage"] = None
        path = self.root / "census.json"
        path.write_text(json.dumps(census, indent=2) + "\n")
        found = cc.check(path, self.gds, self.root / cc.SIDECAR, pin=self.pin_of(census))
        self.assertEqual(found, [
            "census.json: provenance.input.content_hash is None, but layout/die_top.gds hashes "
            f"to {self.sha} -- was the census regenerated without the die, or the die without "
            "the census?",
            "census.json: not a deep-mode cup-deck run: deck options {}",
            "census.json: the deck did not check ['CUP.2', 'CUP.3']: coverage is None"])
        path.write_text("{not json")
        self.assertEqual(cc.check(path, self.gds, self.root / cc.SIDECAR),
                         ["census.json: unreadable (Expecting property name enclosed in double "
                          "quotes: line 1 column 2 (char 1))"])
        path.write_text("[]")
        self.assertEqual(cc.check(path, self.gds, self.root / cc.SIDECAR),
                         ["census.json: no cup_census object"])

    def test_a_report_that_is_not_the_cup_deck_is_refused(self):
        other = report(markers(), self.sha)
        other["provenance"]["deck"]["options"]["decks"] = "all"
        other["coverage"]["checked"] = [cc.RULE]
        del other["coverage_assertion"]
        _, problems = cc.build_census(other, self.gds, self.geom, [], native_version="0.30.12")
        self.assertEqual(problems, [
            "the report is not a deep-mode cup-deck run: deck options "
            "{'decks': 'all', 'run_mode': 'deep'}",
            f"the deck did not check {list(cc.RULES)}: coverage is ['CUP.3']",
            "the rule-category assertion is not satisfied"])


if __name__ == "__main__":
    unittest.main()
