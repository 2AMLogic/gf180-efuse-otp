#!/usr/bin/env python3
"""Self-test for summarize.py: the record describes the submitted request set,
not whatever reports happen to be present, and its `pvt` and `corners` blocks
state the grid the reports actually ran.

Fixture is the newest committed record under records/ (read-only; reports are
copied into a temp directory and the committed record is never touched). The
request set and the provenance arguments are read back out of that record,
so this test does not restate them.

    python3 -I sim/corner-verification/test_summarize.py

Exit 0 = all cases pass. Run by the local hermetic gate `npm run -s check:ci`,
alongside the program-select, sense-margin and sense-breakeven self-tests.
Not run by the GitHub workflow, whose only unittest discovery step is scoped
to scripts/ci.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SUMMARIZE = os.path.join(HERE, "summarize.py")
RECORDS = os.path.join(HERE, "records")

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


def reject_constant(token):
    raise ValueError(f"invalid JSON number: {token}")


def load_json(path):
    with open(path) as f:
        return json.load(f, parse_constant=reject_constant)


def newest_record():
    """The newest records/<stamp>-<rev> directory holding a record.json."""
    stamps = sorted(d for d in os.listdir(RECORDS)
                    if os.path.isfile(os.path.join(RECORDS, d, "record.json")))
    if not stamps:
        raise unittest.SkipTest("no committed record under %s" % RECORDS)
    return os.path.join(RECORDS, stamps[-1])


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


def empty_corners(rep):
    """A report that came back present but measured nothing, while klt's own
    `corner_count` still says otherwise: the report contradicts itself."""
    rep["corners"] = []


def empty_corners_and_count(rep):
    """The same, self-consistently: no corners and none declared."""
    rep["corners"] = []
    rep["corner_count"] = 0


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
        cls.src = newest_record()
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
        rec = tempfile.mkdtemp(prefix="corner-verification-test-")
        self.addCleanup(shutil.rmtree, rec, True)
        copies = [(s, s) for s in self.stems if s not in drop]
        mutations = list(edits)
        if extra is not None:
            copies.append(extra[:2])
            mutations.append(extra[1:])
        for src, dst in copies:
            os.makedirs(os.path.join(rec, "sets", dst))
            shutil.copyfile(os.path.join(self.src, "sets", src, "report.json"),
                            os.path.join(rec, "sets", dst, "report.json"))
        for stem, mutate in mutations:
            path = os.path.join(rec, "sets", stem, "report.json")
            rep = load_json(path)
            mutate(rep)
            with open(path, "w") as f:
                json.dump(rep, f)
        p = subprocess.run([sys.executable, "-I", SUMMARIZE, rec]
                           + (self.args if args is None else args),
                           capture_output=True, text=True)
        out = os.path.join(rec, "record.json")
        return p, (load_json(out) if os.path.isfile(out) else None)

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
