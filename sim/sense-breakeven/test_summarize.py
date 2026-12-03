#!/usr/bin/env python3
"""Self-test for the break-even interpolation and the folded digital decision:
python3 -I sim/sense-breakeven/test_summarize.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import summarize  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from sense_decision import DECISION_BIT_DEF, RESOLVED_DEF  # noqa: E402
from summarize_fixture import (  # noqa: E402
    SENSE_VDD,
    breakeven_reports,
    good_sense_corner,
    run_sense_main,
    sense_corner,
)


class Digital(unittest.TestCase):
    def fold(self, by_ohm):
        reports = {"s%g" % o: {"corners": cs} for o, cs in by_ohm.items()}
        return summarize.fold(reports, {o: "s%g" % o for o in by_ohm})

    def test_counts_and_lowest_all_corner(self):
        wrong = sense_corner("ff", 25, SENSE_VDD, 0.9, 1.0, SENSE_VDD, 0.0, 0.0)  # valid wrong bit
        rows = self.fold({300: [wrong, good_sense_corner("tt")],
                          400: [good_sense_corner("ff"), good_sense_corner("tt")]})
        d = summarize.digital(rows, [300, 400])
        self.assertEqual(d["correct_corners_by_rfuse_ohm"], {"300": 1, "400": 2})
        self.assertEqual(d["lowest_all_corner_rfuse_ohm"], 400)
        # the wrong-bit reading leaves the analog crossing usable
        ff = [r for r in rows if r["process"] == "ff"][0]
        self.assertEqual(ff["decision_by_rfuse_ohm"]["300"]["decision_bit"], 0)
        self.assertAlmostEqual(ff["break_even_ohm"], 350.0)

    def test_equality_at_thresholds_counts(self):
        edge = sense_corner("tt", 25, SENSE_VDD, 1.0, 0.9, 0.5 * SENSE_VDD, 0.0, 0.7 * SENSE_VDD)
        d = summarize.digital(self.fold({300: [edge], 400: [edge]}), [300, 400])
        self.assertEqual(d["lowest_all_corner_rfuse_ohm"], 300)

    def test_intermediate_output_and_unresolved_do_not_count(self):
        mid = sense_corner("tt", 25, SENSE_VDD, 1.0, 0.9, SENSE_VDD, 0.0, 0.5 * SENSE_VDD)
        unres = sense_corner("tt", 25, SENSE_VDD, 1.0, 0.9, 1.0, 0.9, SENSE_VDD)
        d = summarize.digital(self.fold({300: [mid], 400: [unres]}), [300, 400])
        self.assertEqual(d["correct_corners_by_rfuse_ohm"], {"300": 0, "400": 0})
        self.assertIsNone(d["lowest_all_corner_rfuse_ohm"])

    def test_missing_corner_cannot_qualify(self):
        # 400 ohm lacks the ff corner entirely; 500 has both
        rows = self.fold({400: [good_sense_corner("tt")],
                          500: [good_sense_corner("tt"), good_sense_corner("ff")]})
        d = summarize.digital(rows, [400, 500])
        self.assertEqual(d["correct_corners_by_rfuse_ohm"], {"400": 1, "500": 2})
        self.assertEqual(d["lowest_all_corner_rfuse_ohm"], 500)

    def test_unusable_measurement_cannot_qualify(self):
        bad = sense_corner("tt", 25, SENSE_VDD, 1.0, 0.9, None, 0.0, SENSE_VDD)
        d = summarize.digital(self.fold({300: [bad], 400: [bad]}), [300, 400])
        self.assertIsNone(d["lowest_all_corner_rfuse_ohm"])

    def test_no_rows(self):
        self.assertIsNone(summarize.digital([], [300])["lowest_all_corner_rfuse_ohm"])


class Crossing(unittest.TestCase):
    def test_interpolates(self):
        be, _ = summarize.crossing([(300, -0.02), (340, -0.01), (380, 0.01), (420, 0.03)])
        self.assertAlmostEqual(be, 360.0)

    def test_no_sign_change_is_not_extrapolated(self):
        self.assertIsNone(summarize.crossing([(300, 0.01), (340, 0.02)])[0])

    def test_two_sign_changes_refused(self):
        self.assertIsNone(summarize.crossing([(300, -1), (340, 1), (380, -1)])[0])

    def test_missing_value(self):
        self.assertIsNone(summarize.crossing([(300, None), (340, 1)])[0])


class Definitions(unittest.TestCase):
    """main() emits one top-level definitions block and changes nothing else."""
    KEYS = {"resolved", "decision_bit", "decision_ok",
            "correct_corners_by_rfuse_ohm", "lowest_all_corner_rfuse_ohm"}

    def run_main(self):
        ohms = ["300", "400"]
        argv = ["summarize.py", "rec", "--rref", "400", "--rfuse", " ".join(ohms),
                "--t-pre", "1n", "--t-out", "2n"]
        return run_sense_main(summarize, argv,
                              breakeven_reports({o: [good_sense_corner("tt")] for o in ohms}))

    def test_definitions_present_and_inert(self):
        rec = self.run_main()
        d = rec["definitions"]
        self.assertEqual(set(d), self.KEYS)
        self.assertEqual(d["resolved"], RESOLVED_DEF)
        self.assertEqual(d["decision_bit"], DECISION_BIT_DEF)
        self.assertIn("programmed bit (1)", d["decision_ok"])
        self.assertIn("below the reference", d["decision_ok"])
        self.assertIn("swept", d["lowest_all_corner_rfuse_ohm"])
        self.assertIn("null", d["lowest_all_corner_rfuse_ohm"])
        self.assertNotIn("definitions", rec["ideal_reference"])
        self.assertNotIn("definitions", rec["physical_reference"])
        self.assertEqual(rec["ideal_reference"]["summary"]["digital"]["lowest_all_corner_rfuse_ohm"], 300)


if __name__ == "__main__":
    unittest.main()
