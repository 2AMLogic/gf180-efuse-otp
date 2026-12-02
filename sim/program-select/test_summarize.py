#!/usr/bin/env python3
"""Self-test for summarize.py: the record describes the submitted grid, not
whatever reports happen to be present, and not whatever those reports happen
to contain.

Fixture is the newest committed record under records/ (read-only; reports are
copied into a temp directory and the committed record is never touched). The
grid and the provenance arguments are read back out of that record, so this
test does not restate them.

    python3 -I sim/program-select/test_summarize.py

Exit 0 = all cases pass. Run by scripts/ci/check_ci.sh, so it runs both in the
local hermetic gate `npm run -s check:ci` and in GitHub CI
(.github/workflows/ci.yml).
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SUMMARIZE = os.path.join(HERE, "summarize.py")
RECORDS = os.path.join(HERE, "records")

sys.path.insert(0, os.path.join(HERE, "..", "lib"))
from summarize_fixture import (  # noqa: E402  (needs the path insert above under python3 -I)
    empty_corners,
    empty_corners_and_count,
    load_json,
    newest_record,
    run_summarize_case,
)


def drop_engine_version(rep):
    """A report that does not name the simulator that ran it.

    The documented collect_env() behaviour: such a report adds nothing to
    the record's engine_versions (#176).
    """
    rep.get("environment", {}).pop("engine_version", None)


class Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = newest_record(RECORDS)
        cls.committed = load_json(os.path.join(cls.src, "record.json"))
        cls.fuse_ohms = [int(r) for r in cls.committed["pvt"]["fuse_ohm"]]
        cls.widths_um = [int(w["w_um"]) for w in cls.committed["widths"]]
        cls.stems = ["cell_r%d_w%d" % (r, w)
                     for r in cls.fuse_ohms for w in cls.widths_um]
        cls.args = [
            "--ireq", repr(cls.committed["requirement"]["i_fuse_min_a"]),
            "--vmax", repr(cls.committed["assumptions"]["voltage_limit_v"]["value"]),
            "--rroute", repr(cls.committed["assumptions"]["routing_resistance_ohm"]["value"]),
            "--fuse-ohms", " ".join(str(r) for r in cls.fuse_ohms),
            "--widths-um", " ".join(str(w) for w in cls.widths_um),
            "--pdk-rev", cls.committed["pdk_revision"],
            "--stamp", cls.committed["timestamp_utc"],
            "--klt", cls.committed["klt_version"],
        ]

    def run_case(self, drop=(), edit=None, edits=(), args=None):
        """Copy the fixture's reports (minus `drop`), optionally edit some, summarize.

        `edit` is a single (stem, mutate) pair; `edits` an iterable of them.
        Returns (completed process, record dict or None).
        """
        return run_summarize_case(self, SUMMARIZE, self.src, self.stems, self.args,
                                  prefix="program-select-test-", drop=drop,
                                  edit=edit, edits=edits, args=args)

    def test_a_complete_set_describes_the_whole_grid(self):
        p, rec = self.run_case()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(rec)
        self.assertTrue(rec["complete"])
        self.assertEqual([w["w_um"] for w in rec["widths"]],
                         [float(w) for w in sorted(self.widths_um)])
        corners = len(load_json(os.path.join(
            self.src, "sets", self.stems[0], "report.json"))["corners"])
        for w in rec["widths"]:
            self.assertEqual(w["points"], corners * len(self.fuse_ohms))
        # The verdict the committed record reached over the same reports.
        self.assertEqual(rec["chosen_w_um"], self.committed["chosen_w_um"])
        self.assertEqual(rec["pvt"]["fuse_ohm"], self.fuse_ohms)

    def test_b_one_fuse_value_missing_is_refused(self):
        drop = [s for s in self.stems
                if s.startswith("cell_r%d_w" % max(self.fuse_ohms))]
        p, rec = self.run_case(drop=drop)
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        self.assertIsNone(rec, "a partial set must not be recorded")
        for stem in drop:
            self.assertIn(stem, p.stderr)

    def test_c_no_reports_at_all_is_refused(self):
        p, rec = self.run_case(drop=self.stems)
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        self.assertIsNone(rec, "an empty set must not be recorded")

    def test_d_present_report_without_a_current_is_incomplete(self):
        def blank_first_current(rep):
            for m in rep["corners"][0]["measurements"]:
                if m["name"] == "i_fuse":
                    m["value"] = None
        p, rec = self.run_case(edit=(self.stems[0], blank_first_current))
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIsNotNone(rec, "an incomplete set is still recorded for diagnosis")
        self.assertFalse(rec["complete"])
        self.assertIn("sets/cell_r<ohm>_w<um>/report.json", p.stdout)

    def test_e_an_empty_grid_is_rejected(self):
        for flag in ("--fuse-ohms", "--widths-um"):
            with self.subTest(flag=flag):
                args = list(self.args)
                args[args.index(flag) + 1] = ""
                p, rec = self.run_case(args=args)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertIsNone(rec, "an empty grid must not be recorded")

    def test_f_every_report_present_but_empty_is_refused(self):
        """All 15 reports present with no corners: nothing was measured.

        Two shapes. `declared` leaves klt's own `corner_count` in place, so the
        report contradicts itself; `zeroed` is self-consistent, so only the
        non-empty test catches it. Before this guard both wrote a record with
        `complete: true` and exited 0 (#177 case A).
        """
        for shape, mutate in (("declared", empty_corners),
                              ("zeroed", empty_corners_and_count)):
            with self.subTest(shape=shape):
                p, rec = self.run_case(edits=[(s, mutate) for s in self.stems])
                self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
                self.assertIsNone(rec, "an empty set must not be recorded")
                self.assertIn("a partial set is not evidence", p.stderr)
                for stem in self.stems:
                    self.assertIn(stem, p.stderr)

    def test_g_one_full_width_with_the_rest_empty_is_refused(self):
        """The reachable case: the narrowest width folds, the others vanish.

        Before this guard this exact fixture exited 0 and wrote a record with
        `complete: true` describing one of its five widths, the other four
        absent with no diagnostic -- and with a requirement near the narrow
        widths' boundary the same shape moves `chosen_w_um` (#177 case B; the
        PR records a 40 um -> 20 um flip from emptying one report). The widths
        that returned nothing must be named, and no record may be written.
        """
        keep = min(self.widths_um)
        kept = ["cell_r%d_w%d" % (r, keep) for r in self.fuse_ohms]
        emptied = [s for s in self.stems if s not in kept]
        p, rec = self.run_case(edits=[(s, empty_corners) for s in emptied])
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        self.assertIsNone(rec, "a set missing four of five widths must not be recorded")
        for stem in emptied:
            self.assertIn(stem, p.stderr)
        for stem in kept:
            self.assertNotIn(stem, p.stderr)

    def test_h_engine_versions_is_the_sorted_set_the_reports_carry(self):
        """The provenance header names every engine version that ran the grid.

        The expectation is derived from the fixture's own reports, never a
        retyped literal, so a fixture bump cannot strand the assertion (#176).
        """
        p, rec = self.run_case()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(rec)
        engines = sorted({load_json(os.path.join(self.src, "sets", s, "report.json"))
                          .get("environment", {}).get("engine_version")
                          for s in self.stems} - {None})
        self.assertEqual(rec["engine_versions"], engines)

    def test_i_two_engine_versions_are_both_recorded_sorted(self):
        """A mixed set stays visible instead of collapsing to one value.

        All committed reports carry one version, so the second value only
        exists via the mutation -- deriving it from the reports' own value
        keeps the case literal-free (#176).
        """
        versions = {load_json(os.path.join(self.src, "sets", s, "report.json"))
                    .get("environment", {}).get("engine_version")
                    for s in self.stems} - {None}
        other = max(versions) + "-other"

        def set_other(rep):
            rep["environment"]["engine_version"] = other

        p, rec = self.run_case(edit=(self.stems[0], set_other))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["engine_versions"], sorted(versions | {other}))

    def test_j_a_report_without_a_version_adds_nothing(self):
        """One engine_version dropped: the remaining reports still name theirs.

        The per-report "a report without one adds nothing" behaviour is the
        documented design, not an accident (#176).
        """
        dropped = self.stems[0]
        kept = [s for s in self.stems if s != dropped]
        engines = sorted({load_json(os.path.join(self.src, "sets", s, "report.json"))
                          .get("environment", {}).get("engine_version")
                          for s in kept} - {None})
        p, rec = self.run_case(edit=(dropped, drop_engine_version))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["engine_versions"], engines)

    def test_k_no_report_naming_a_version_records_an_empty_list(self):
        """A wholesale rename of environment.engine_version reads as [] at exit 0.

        The silent failure mode this field's design accepts (#150) -- pinned
        here as the documented behaviour so a rename cannot pass unnoticed (#176).
        """
        p, rec = self.run_case(
            edits=[(s, drop_engine_version) for s in self.stems])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["engine_versions"], [])

    def test_l_one_invalid_or_excessive_voltage_disqualifies_the_selected_width(self):
        chosen = self.committed["chosen_w_um"]
        stem = f"cell_r{self.fuse_ohms[0]}_w{chosen:g}"
        original = next(w for w in self.committed["widths"] if w["w_um"] == chosen)
        report = load_json(os.path.join(self.src, "sets", stem, "report.json"))
        corner = report["corners"][0]
        coordinates = (self.fuse_ohms[0], corner["process"],
                       corner["temperature_c"], corner["supply_v"]["vdd"])
        point = next(p for p in original["point_list"]
                     if (p["fuse_ohm"], p["process"], p["temp_c"], p["vprog_v"]) == coordinates)
        oversized = 10**309
        # Input reading, recorded reading, width maximum.
        cases = ((None, None, None), (False, False, None),
                 (float("-inf"), None, None), (float("inf"), None, None),
                 (float("nan"), None, None), (oversized, oversized, oversized))
        for name in ("vgs", "vds"):
            for value, recorded, maximum in cases:
                with self.subTest(name=name, value=value):

                    def invalidate_voltage(rep, name=name, value=value):
                        measurements = rep["corners"][0]["measurements"]
                        measurement = next(m for m in measurements if m["name"] == name)
                        measurement["value"] = value

                    p, rec = self.run_case(edit=(stem, invalidate_voltage))
                    self.assertEqual(p.returncode, 0, p.stderr)
                    width = next(w for w in rec["widths"] if w["w_um"] == chosen)
                    self.assertTrue(width["all_pass"])
                    self.assertFalse(width["within_voltage_limit"])
                    self.assertFalse(width["candidate"])
                    self.assertNotEqual(rec["chosen_w_um"], chosen)
                    self.assertEqual(width["max_vgs_vds_v"], maximum)
                    self.assertEqual(len(width["point_list"]), original["points"])
                    self.assertIn({**point, name + "_v": recorded}, width["point_list"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
