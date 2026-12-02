#!/usr/bin/env python3
"""Self-test for summarize.py: the record describes the submitted request set,
not whatever reports happen to be present, and its `pvt` and `corners` blocks
state the grid the reports actually ran.

Fixture is the newest committed record under records/ (read-only; reports are
copied into a temp directory and the committed record is never touched). The
request set and the provenance arguments are read back out of that record,
so this test does not restate them.

    python3 -I sim/corner-verification/test_summarize.py

Exit 0 = all cases pass. Run by scripts/ci/check_ci.sh, so it runs both in the
local hermetic gate `npm run -s check:ci` and in GitHub CI
(.github/workflows/ci.yml).
"""
import os
import re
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

# What a regenerated record cannot share with a committed one. `tool_versions`
# (#118) and `corners` (#333) the committed records predate; both are asserted
# on their own in test_a. `row_sense_margin` is cited from the repo's
# sim/sense-margin/records, which a temp-dir record directory does not sit in.
REGENERATED = ("tool_versions", "corners", "row_sense_margin")

# Blocks of fixed prose: a later issue may legitimately reword one while
# sim/ records stay append-only, so a reworded summarizer can never again
# reproduce an older record. The durable regression test is over the fields
# the loading path itself determines.
PROSE = ("dut", "assumptions", "verdict")


def axes(report):
    """The PVT axes a report ran, as a record's `pvt` block spells them:
    processes and supply pairs in first-seen order, temperatures sorted."""
    process, temps, supplies = [], set(), []
    for c in report["corners"]:
        if c["process"] not in process:
            process.append(c["process"])
        temps.add(c["temperature_c"])
        s = c.get("supply_v") or {}
        if s not in supplies:
            supplies.append(s)
    return process, sorted(temps), supplies


def supply_pairs(sentence):
    """The (vdd33, vprog) pairs a `pvt.supplies_v` sentence names, in order."""
    return [tuple(float(v) for v in pair)
            for pair in re.findall(r"\(([^,()]+),\s*([^,()]+)\)", sentence)]


def counts(sentence):
    """The integers a record sentence states as counts, skipping parenthetical
    citations such as `(decision 0005)`."""
    return [int(n) for n in re.findall(r"\d+", re.sub(r"\([^)]*\)", "", sentence))]


def data(rec):
    return {k: v for k, v in rec.items() if k not in REGENERATED + PROSE}


def truncate(rep):
    """Fewer corners than klt declared: a short set that still grades something."""
    rep["corners"] = rep["corners"][:-1]


def only_first_process(rep):
    """A valid report on a smaller grid: one process instead of the whole set."""
    first = rep["corners"][0]["process"]
    rep["corners"] = [c for c in rep["corners"] if c["process"] == first]
    rep["corner_count"] = len(rep["corners"])


class Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = newest_record(RECORDS)
        cls.committed = load_json(os.path.join(cls.src, "record.json"))
        # The request set, read out of the record rather than restated: one
        # program-current request per fuse value the record grades, plus the
        # negative control, whose narrowed select width is in its set's stem.
        cls.fuse_ohms = list(cls.committed["fuses"])
        widths = [m.group(1) for m in
                  (re.fullmatch(r"control_rf\d+_w(.+)", d)
                   for d in os.listdir(os.path.join(cls.src, "sets"))) if m]
        if len(widths) != 1:
            raise RuntimeError("fixture %s: one control_rf*_w<width> set expected, found %r"
                               % (cls.src, widths))
        cls.w_control = widths[0]
        cls.stems = (["prog_rf" + r for r in cls.fuse_ohms]
                     + ["control_rf260_w" + cls.w_control])
        cls.args = [
            "--ireq", repr(cls.committed["requirement"]["i_fuse_min_a"]),
            "--rroute", repr(cls.committed["assumptions"]["routing_resistance_ohm"]["value"]),
            "--fuse-ohms", " ".join(cls.fuse_ohms),
            "--w-control", cls.w_control,
            "--pdk-rev", cls.committed["pdk_revision"],
            "--stamp", cls.committed["timestamp_utc"],
            "--klt", cls.committed["klt_version"],
        ]

    def run_case(self, drop=(), edits=(), extra=None, args=None):
        """Copy the fixture's reports (minus `drop`) into a temp dir, optionally
        edit some (`edits`: (stem, mutate) pairs), optionally add one report
        under a stem the request list does not name (`extra`: (source stem,
        new stem, mutate)), and summarize.

        Returns (completed process, record dict or None).
        """
        return run_summarize_case(self, SUMMARIZE, self.src, self.stems, self.args,
                                  prefix="corner-verification-test-", drop=drop,
                                  edits=edits, extra=extra, args=args)

    def fixture_grid(self):
        """The PVT axes the named reports ran, and the corners each of them holds."""
        reports = [load_json(os.path.join(self.src, "sets", s, "report.json"))
                   for s in self.stems]
        per_request = {len(r["corners"]) for r in reports}
        self.assertEqual(len(per_request), 1, "the fixture's reports must share one grid size")
        return axes(reports[0]), per_request.pop()

    def test_a_complete_set_describes_the_whole_grid(self):
        p, rec = self.run_case()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(rec)
        self.assertTrue(rec["complete"])
        (process, temps, supplies), per_request = self.fixture_grid()
        # `pvt` states the grid the reports ran, read back from them rather
        # than retyped from decision 0005, and `corners` restates those axes.
        self.assertEqual(rec["pvt"]["process"], process)
        self.assertEqual(rec["pvt"]["temp_c"], temps)
        self.assertEqual(supply_pairs(rec["pvt"]["supplies_v"]),
                         [(s["vdd33"], s["vprog"]) for s in supplies])
        self.assertEqual(counts(rec["corners"]),
                         [per_request, len(process), len(temps), len(supplies)])
        self.assertEqual(list(rec["fuses"]), self.fuse_ohms)
        for f in rec["fuses"].values():
            self.assertEqual(f["points"], per_request)
        self.assertEqual(rec["tool_versions"],
                         {"klt_sim": self.committed["klt_version"],
                          "ngspice": rec["engine_versions"]})
        # Everything the loading path determines must reproduce the record
        # committed over these same reports.
        self.assertEqual(data(rec), data(self.committed),
                         "the named load must reproduce the committed record's data")

    def test_b_one_request_missing_is_refused(self):
        for stem in self.stems:
            with self.subTest(stem=stem):
                p, rec = self.run_case(drop=[stem])
                self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
                self.assertIsNone(rec, "a partial set must not be recorded")
                self.assertIn(stem, p.stderr)
                self.assertIn("a partial set is not evidence", p.stderr)

    def test_c_no_reports_at_all_is_refused(self):
        p, rec = self.run_case(drop=self.stems)
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        self.assertIsNone(rec, "an empty set must not be recorded")

    def test_d_present_report_without_corners_is_refused(self):
        """Present is not populated: a report that graded nothing is not evidence.

        Two shapes. `declared` leaves klt's own `corner_count` in place, so the
        report contradicts itself; `zeroed` is self-consistent, so only the
        non-empty test catches it.
        """
        for stem in (self.stems[0], self.stems[-1]):
            for shape, mutate in (("declared", empty_corners),
                                  ("zeroed", empty_corners_and_count)):
                with self.subTest(stem=stem, shape=shape):
                    p, rec = self.run_case(edits=[(stem, mutate)])
                    self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
                    self.assertIsNone(rec, "a report with no corners must not be recorded")
                    self.assertIn(stem, p.stderr)
                    self.assertIn("a partial set is not evidence", p.stderr)

    def test_e_a_truncated_report_is_refused(self):
        """`corner_count` is what the request asked for; fewer corners is a short set."""
        stem = self.stems[-1]
        p, rec = self.run_case(edits=[(stem, truncate)])
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        self.assertIsNone(rec, "a truncated set must not be recorded")
        self.assertIn(stem, p.stderr)

    def test_f_a_report_outside_the_request_list_changes_nothing(self):
        """The record describes the submitted requests, not whatever is present.

        A valid report on a smaller grid (one process), under a `prog_rf<ohm>`
        stem the request list does not name. A summarizer that discovered its
        reports instead of naming them would fold it: move `pvt`, add a fuse
        value, or refuse the disagreement.
        """
        p, clean = self.run_case()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(clean)
        unnamed = "prog_rf%d" % (max(int(r) for r in self.fuse_ohms) + 1)
        p, rec = self.run_case(extra=(self.stems[0], unnamed, only_first_process))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["pvt"], clean["pvt"])
        self.assertEqual(rec["fuses"], clean["fuses"])
        self.assertEqual(list(rec["fuses"]), self.fuse_ohms)
        self.assertEqual(rec, clean, "a report outside the request list must be ignored")


if __name__ == "__main__":
    unittest.main(verbosity=2)
