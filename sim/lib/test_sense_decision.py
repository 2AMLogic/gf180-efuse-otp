#!/usr/bin/env python3
"""Check sense_decision.decide() directly, and that both sense benches share
sense_decision's definitions and finite check.

Definitions gives RESOLVED_DEF and DECISION_BIT_DEF distinct sentinel strings
before importing the summarizer, then checks its emitted record. A bench
that copies either definition or swaps the two fields fails the check.
Decide exercises sense_decision.decide directly: both thresholds inclusive,
an unresolved latch is never a decision, and a missing or non-finite input is
never a decision. Finite exercises sense_decision.finite directly and drives
both summarizers over synthetic boolean and integer voltage readings.

Each summarizer's main() is driven over synthetic corners with bench_record
mocked out, so this is hermetic: no report set, no committed record, no
simulation. Neither bench directory is a valid module name (hyphen), so both
summarize.py files are imported by path. The synthetic corner, the
sense-breakeven report set and the mocked main() runner come from
summarize_fixture, shared with sim/sense-breakeven/test_summarize.py.

    python3 -I sim/lib/test_sense_decision.py

Exit 0 = all cases pass.
"""
import importlib.util
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sense_decision  # noqa: E402
from sense_decision import decide  # noqa: E402
from summarize_fixture import (  # noqa: E402
    SENSE_VDD,
    breakeven_reports,
    good_sense_corner,
    run_sense_main,
    sense_corner,
)


def intact(proc="tt"):
    """One resolved corner reading the intact bit: margin on the correct side."""
    return sense_corner(proc, 25, SENSE_VDD, 0.9, 1.0, SENSE_VDD, 0.0, 0.0)


def load_summarize(bench):
    """sim/<bench>/summarize.py imported by path: the dir name is not a module name."""
    path = os.path.abspath(os.path.join(HERE, "..", bench, "summarize.py"))
    spec = importlib.util.spec_from_file_location("summarize_%s" % bench.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@mock.patch.multiple(sense_decision, RESOLVED_DEF="sentinel resolved",
                     DECISION_BIT_DEF="sentinel decision bit")
class Definitions(unittest.TestCase):
    def test_sense_margin_emits_the_shared_definitions(self):
        mod = load_summarize("sense-margin")
        argv = ["summarize.py", "rec", "--rref", "400", "--rref-control", "500",
                "--rfuse-intact", "200", "--rfuse-programmed", "900",
                "--rfuse-control", "600", "--t-pre", "1n", "--t-out", "2n",
                "--t-edge", "1n"]
        reports = {"bench_rf200_rr400": {"corners": [intact()]},
                   "bench_rf900_rr400": {"corners": [good_sense_corner()]},
                   "control_rf600_rr500": {"corners": [good_sense_corner()]}}
        d = run_sense_main(mod, argv, reports)["definitions"]
        self.assertEqual(d["resolved"], sense_decision.RESOLVED_DEF)
        self.assertEqual(d["decision_bit"], sense_decision.DECISION_BIT_DEF)

    def test_sense_breakeven_emits_the_shared_definitions(self):
        mod = load_summarize("sense-breakeven")
        argv = ["summarize.py", "rec", "--rref", "400", "--rfuse", "300 400",
                "--t-pre", "1n", "--t-out", "2n"]
        reports = breakeven_reports({o: [good_sense_corner()] for o in ("300", "400")})
        d = run_sense_main(mod, argv, reports)["definitions"]
        self.assertEqual(d["resolved"], sense_decision.RESOLVED_DEF)
        self.assertEqual(d["decision_bit"], sense_decision.DECISION_BIT_DEF)


class Decide(unittest.TestCase):
    def test_resolve_threshold_inclusive(self):
        self.assertTrue(decide(0.5 * SENSE_VDD, 0.0, SENSE_VDD, SENSE_VDD, 1)[0])
        self.assertFalse(decide(0.5 * SENSE_VDD - 1e-9, 0.0, SENSE_VDD, SENSE_VDD, 1)[0])

    def test_logic_thresholds_inclusive(self):
        self.assertEqual(decide(SENSE_VDD, 0, 0.7 * SENSE_VDD, SENSE_VDD, 1)[1], 1)
        self.assertEqual(decide(SENSE_VDD, 0, 0.3 * SENSE_VDD, SENSE_VDD, 0)[1], 0)
        self.assertIsNone(decide(SENSE_VDD, 0, 0.5 * SENSE_VDD, SENSE_VDD, 1)[1])

    def test_unresolved_latch_with_high_output_not_ok(self):
        res, bit, ok = decide(1.0, 0.9, SENSE_VDD, SENSE_VDD, 1)
        self.assertEqual((res, bit, ok), (False, 1, False))

    def test_missing_or_nonfinite(self):
        self.assertEqual(decide(None, 0, SENSE_VDD, SENSE_VDD, 1), (False, None, False))
        self.assertEqual(decide(SENSE_VDD, 0, float("nan"), SENSE_VDD, 1), (False, None, False))


class Finite(unittest.TestCase):
    MARGIN_ARGV = ["summarize.py", "rec", "--rref", "400", "--rref-control", "500",
                   "--rfuse-intact", "200", "--rfuse-programmed", "900",
                   "--rfuse-control", "200", "--t-pre", "1n", "--t-out", "2n",
                   "--t-edge", "1n"]
    BREAKEVEN_ARGV = ["summarize.py", "rec", "--rref", "400", "--rfuse", "260 630",
                      "--t-pre", "1n", "--t-out", "2n"]

    def test_predicate_accepts_numbers_and_rejects_booleans(self):
        for v in (0, 1, -2, 0.0, 3.3, -0.5):
            with self.subTest(v=v):
                self.assertTrue(sense_decision.finite(v))
        for v in (True, False, None, float("nan"), float("inf"), float("-inf"), "0.5"):
            with self.subTest(v=v):
                self.assertFalse(sense_decision.finite(v))

    def test_both_summarizers_use_shared_predicate_without_math_import(self):
        for bench in ("sense-margin", "sense-breakeven"):
            with self.subTest(bench=bench):
                mod = load_summarize(bench)
                self.assertIs(mod.finite, sense_decision.finite)
                self.assertNotIn("math", vars(mod))

    def test_sense_margin_rejects_boolean_sense_line_voltage(self):
        mod = load_summarize("sense-margin")
        argv = ["summarize.py", "rec", "--rref", "400", "--rref-control", "500",
                "--rfuse-intact", "140 200", "--rfuse-programmed", "900",
                "--rfuse-control", "200", "--t-pre", "1n", "--t-out", "2n",
                "--t-edge", "1n"]
        reports = {
            "bench_rf140_rr400": {"corners": [
                sense_corner("tt", 25, SENSE_VDD, False, 0.5, SENSE_VDD, 0, 0.0)]},
            "bench_rf200_rr400": {"corners": [intact()]},
            "bench_rf900_rr400": {"corners": [
                sense_corner("tt", 25, SENSE_VDD, True, 0.5, SENSE_VDD, 0, SENSE_VDD)]},
            "control_rf200_rr500": {"corners": [
                sense_corner("tt", 25, SENSE_VDD, True, 0.5, SENSE_VDD, 0, SENSE_VDD)]},
        }
        rec = run_sense_main(mod, argv, reports)
        for rf in ("140", "900"):
            with self.subTest(rf=rf):
                fuse = rec["fuses"][rf]
                pt = fuse["point_list"][0]
                self.assertIsNone(pt["margin_v"])
                self.assertIsNone(pt["signed_margin_v"])
                self.assertFalse(pt["resolved"])
                self.assertIsNone(pt["decision_bit"])
                self.assertFalse(pt["decision_ok"])
                self.assertFalse(fuse["complete"])
                self.assertIsNone(fuse["min_signed_margin_v"])
                self.assertFalse(fuse["all_margin_positive"])
        self.assertFalse(rec["complete"])
        self.assertFalse(rec["analog_margin_positive_everywhere"])
        self.assertFalse(rec["negative_control"]["demonstrates_bench_can_fail"])

    def test_sense_breakeven_rejects_boolean_sense_line_voltages(self):
        mod = load_summarize("sense-breakeven")
        c260 = sense_corner("tt", 25, SENSE_VDD, False, 0.5, SENSE_VDD, 0, SENSE_VDD)
        c630 = sense_corner("tt", 25, SENSE_VDD, True, 0.5, SENSE_VDD, 0, SENSE_VDD)
        reports = breakeven_reports({"260": [c260], "630": [c630]})
        rec = run_sense_main(mod, self.BREAKEVEN_ARGV, reports)
        self.assertFalse(rec["complete"])
        row = rec["ideal_reference"]["corners"][0]
        self.assertEqual(row["margin_v_by_rfuse_ohm"], {"260": None, "630": None})
        self.assertIsNone(row["break_even_ohm"])
        self.assertEqual(row["break_even_basis"], "missing value")
        self.assertEqual(rec["ideal_reference"]["summary"]["with_break_even"], 0)
        # Comparator measurements are finite numbers, so break-even's own digital
        # corner grading stays intact even when v_sbl is unusable.
        self.assertTrue(row["decision_by_rfuse_ohm"]["260"]["decision_ok"])
        self.assertTrue(row["decision_by_rfuse_ohm"]["630"]["decision_ok"])
        self.assertEqual(mod.crossing([(260.0, False), (630.0, True)]), (None, "missing value"))

    def test_ordinary_integers_including_zero_still_work(self):
        margin_mod = load_summarize("sense-margin")
        margin_reports = {
            "bench_rf200_rr400": {"corners": [
                sense_corner("tt", 25, SENSE_VDD, 0, 0.5, SENSE_VDD, 0, 0)]},
            "bench_rf900_rr400": {"corners": [
                sense_corner("tt", 25, SENSE_VDD, 1, 0.5, SENSE_VDD, 0, SENSE_VDD)]},
            "control_rf200_rr500": {"corners": [
                sense_corner("tt", 25, SENSE_VDD, 1, 0, SENSE_VDD, 0, SENSE_VDD)]},
        }
        mrec = run_sense_main(margin_mod, self.MARGIN_ARGV, margin_reports)
        self.assertTrue(mrec["complete"])
        self.assertTrue(mrec["analog_margin_positive_everywhere"])
        self.assertTrue(mrec["decision_correct_everywhere"])
        self.assertTrue(mrec["negative_control"]["demonstrates_bench_can_fail"])
        self.assertEqual(mrec["fuses"]["200"]["min_signed_margin_v"], 0.5)
        self.assertEqual(mrec["fuses"]["900"]["min_signed_margin_v"], 0.5)

        be_mod = load_summarize("sense-breakeven")
        c260 = sense_corner("tt", 25, SENSE_VDD, 0, 0.5, SENSE_VDD, 0, SENSE_VDD)
        c630 = sense_corner("tt", 25, SENSE_VDD, 1, 0.5, SENSE_VDD, 0, SENSE_VDD)
        be_reports = breakeven_reports({"260": [c260], "630": [c630]})
        brec = run_sense_main(be_mod, self.BREAKEVEN_ARGV, be_reports)
        self.assertTrue(brec["complete"])
        row = brec["ideal_reference"]["corners"][0]
        self.assertEqual(row["margin_v_by_rfuse_ohm"], {"260": -0.5, "630": 0.5})
        self.assertAlmostEqual(row["break_even_ohm"], 445.0)
        self.assertEqual(brec["ideal_reference"]["summary"]["digital"]["lowest_all_corner_rfuse_ohm"], 260.0)

    def test_missing_values_keep_each_benchs_grading_criteria(self):
        margin_mod = load_summarize("sense-margin")
        margin_reports = {
            "bench_rf200_rr400": {"corners": [intact()]},
            "bench_rf900_rr400": {"corners": [
                sense_corner("tt", 25, SENSE_VDD, 1.0, 0.5, None, 0, SENSE_VDD)]},
            "control_rf200_rr500": {"corners": [
                sense_corner("tt", 25, SENSE_VDD, 1.0, 0.5, SENSE_VDD, 0, SENSE_VDD)]},
        }
        mrec = run_sense_main(margin_mod, self.MARGIN_ARGV, margin_reports)
        pt = mrec["fuses"]["900"]["point_list"][0]
        self.assertIsNone(pt["margin_v"])
        self.assertFalse(pt["decision_ok"])
        self.assertFalse(mrec["complete"])

        be_mod = load_summarize("sense-breakeven")
        c260 = sense_corner("tt", 25, SENSE_VDD, 0.0, 0.5, None, 0, SENSE_VDD)
        c630 = sense_corner("tt", 25, SENSE_VDD, 1.0, 0.5, SENSE_VDD, 0, SENSE_VDD)
        be_reports = breakeven_reports({"260": [c260], "630": [c630]})
        brec = run_sense_main(be_mod, self.BREAKEVEN_ARGV, be_reports)
        self.assertTrue(brec["complete"])
        row = brec["ideal_reference"]["corners"][0]
        self.assertAlmostEqual(row["break_even_ohm"], 445.0)
        self.assertFalse(row["decision_by_rfuse_ohm"]["260"]["decision_ok"])
        self.assertEqual(brec["ideal_reference"]["summary"]["digital"]["lowest_all_corner_rfuse_ohm"], 630.0)


if __name__ == "__main__":
    unittest.main()
