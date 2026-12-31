"""Exercise the isolated sense-cell replay with one measured PVT/fuse case."""
from contextlib import redirect_stdout
import importlib.util
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SIM = Path(__file__).resolve().parent
sys.path.insert(0, str(SIM))
spec = importlib.util.spec_from_file_location("sense_pex", SIM / "post-layout-sense.py")
sense = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sense)


class SenseReplay(unittest.TestCase):
    def setUp(self):
        self.case = ("typical", 125, 2.97, 260)
        self.corner = "typical/125C/2.97V/260ohm"
        rows = []
        for metric, value in (("margin_v", 0.016), ("v_sense_out", 0.0), ("latch_cp_minus_cn_v", -2.84)):
            row = {"corner_id": self.corner, "spec_row": metric, "status": "pass"}
            for side in ("schematic", "device_only", "extracted"):
                row[f"{side}_status"] = "pass"
                row[f"{side}_value"] = value
            rows.append(row)
        self.report = {"status": "pass", "failed": 0, "errored": 0, "unfinished": 0, "delta": rows,
                       "body_bias": {"status": "biased"}, "extraction": {"device_count": 35}}

    def replay(self, native_rc=0):
        raw = json.dumps(self.report)
        with (tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()) as log,
              patch.object(sense, "grid", return_value=[self.case]),
              patch.object(sense.subprocess, "run", return_value=subprocess.CompletedProcess([], native_rc, raw))):
            report_path = Path(tmp) / "pex.report.json"
            rc = sense.replay(sense.GDS, Path(tmp), report_path)
            self.assertEqual(report_path.read_text(), raw)
            return rc, log.getvalue()

    def test_wrong_bit_on_one_leg(self):
        output = self.report["delta"][1]
        for leg in ("schematic", "device_only", "extracted"):
            with self.subTest(leg=leg):
                output[f"{leg}_status"] = "fail"
                output[f"{leg}_value"] = 2.969999
                rc, log = self.replay()
                self.assertEqual(rc, 3)
                label = leg.replace("_", "-")
                self.assertIn(f"{label} {self.corner} v_sense_out: fail (2.969999)", log)
                self.assertIn(f"{label}: 0/1 correct decisions", log)
                if leg != "extracted":
                    self.assertIn("extracted: 1/1 correct decisions", log)
                output[f"{leg}_status"] = "pass"
                output[f"{leg}_value"] = 0.0

    def test_all_legs_and_native_run_must_pass(self):
        self.assertEqual(self.replay()[0], 0)
        self.assertEqual(self.replay(native_rc=3)[0], 3)
        self.report["status"] = "fail"
        self.assertEqual(self.replay()[0], 3)

    def test_missing_leg_status_and_repeated_metric(self):
        del self.report["delta"][0]["schematic_status"]
        rc, log = self.replay()
        self.assertEqual(rc, 3)
        self.assertIn("schematic: 1/1 correct decisions at 38 ns, 1/3 measurements failed", log)
        self.report["delta"][0] = self.report["delta"][1]
        with self.assertRaisesRegex(ValueError, "Incomplete sense PEX report"):
            self.replay()


if __name__ == "__main__":
    unittest.main()
