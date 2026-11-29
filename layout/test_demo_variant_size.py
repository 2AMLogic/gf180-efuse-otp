#!/usr/bin/env python3
"""Unit tests for layout/demo_variant_size.py, the variant sizing model.

Synthetic fixture files in a temp directory stand in for the three committed
reports: no PDK, no klt and no committed stream. They pin the scaling
arithmetic, its validated domain, the pin decomposition, the pad list, the
block footprint and the slot fit, and the CLI contract. One test reads the
committed reports themselves and checks the bindings the sizing report
relies on (spec/demo-variant.md).

    python3 -I -m unittest discover -s layout -p 'test_demo_variant_size.py' -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demo_variant_size as dvs  # noqa: E402  (needs the path insert above under -I)

ROOT = Path(__file__).resolve().parents[1]
# Synthetic baseline: a 4 x 4 array of 400 x 200 um on a 50 x 25 um pitch,
# controller die 100 x 60 um (2000 dbu/um), 23 pins.
PINS = [
    "VDD",
    "VSS",
    "clk",
    "rst",
    "prog_en",
    "rd_en",
    "dout",
    "busy",
    "prog_strobe",
    "sense_en",
    "sense_in",
]
PINS += [f"addr[{i}]" for i in range(4)]
PINS += [f"row_sel[{i}]" for i in range(4)]
PINS += [f"col_sel[{i}]" for i in range(4)]


def write_fixture(root):
    layout = root / "layout"
    layout.mkdir()
    (layout / "efuse_otp_array.report.json").write_text(
        json.dumps(
            {
                "top_cell": "efuse_otp_array",
                "bbox_um": [-10.0, -20.0, 390.0, 180.0],
                "array": {"rows": 4, "cols": 4, "pitch_x_um": 50.0, "pitch_y_um": 25.0},
            }
        )
    )
    (layout / "efuse_otp_ctrl.def").write_text(
        "VERSION 5.8 ;\nUNITS DISTANCE MICRONS 2000 ;\n"
        "DIEAREA ( 0 0 ) ( 200000 120000 ) ;\nEND DESIGN\n"
    )
    (layout / "pnr-report.json").write_text(
        json.dumps(
            {
                "hdl_toplevel": "efuse_otp_ctrl",
                "die_area_um2": 6000.0,
                "core_area_um2": 4800.0,
                "pins": [{"name": n, "edge": "south"} for n in PINS],
            }
        )
    )
    return root


class ModelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = dvs.load_baseline(write_fixture(Path(temp.name)))

    def test_baseline_reads_the_three_reports(self):
        self.assertEqual((self.base["rows"], self.base["cols"]), (4, 4))
        self.assertEqual((self.base["pitch_x"], self.base["pitch_y"]), (50.0, 25.0))
        self.assertEqual((self.base["array_w"], self.base["array_h"]), (400.0, 200.0))
        self.assertEqual((self.base["ctrl_w"], self.base["ctrl_h"]), (100.0, 60.0))
        self.assertEqual(self.base["core_area_um2"], 4800.0)
        self.assertEqual(self.base["pins"], PINS)

    def test_outline_scales_down_from_the_committed_array(self):
        self.assertEqual(dvs.array_outline(4, 4, self.base), (400.0, 200.0))
        self.assertEqual(dvs.array_outline(2, 2, self.base), (300.0, 150.0))
        self.assertEqual(dvs.array_outline(1, 4, self.base), (400.0, 125.0))
        self.assertEqual(dvs.array_outline(4, 2, self.base), (300.0, 200.0))

    def test_outline_refuses_what_it_cannot_size(self):
        for rows, cols in [(0, 4), (5, 4), (4, 0), (4, 1), (4, 5), (2, 1)]:
            with self.subTest(rows=rows, cols=cols), self.assertRaises(ValueError):
                dvs.array_outline(rows, cols, self.base)

    def test_clog2_matches_the_rtl_function(self):
        self.assertEqual(
            [dvs.clog2(n) for n in (1, 2, 3, 4, 5, 8, 9, 256, 257)], [0, 1, 2, 2, 3, 3, 4, 8, 9]
        )

    def test_pins_decompose_into_external_and_boundary_nets(self):
        d = dvs.decompose_pins(PINS)
        self.assertEqual(d["supplies"], ["VDD", "VSS"])
        self.assertEqual(d["external"], ["clk", "rst", "prog_en", "rd_en", "dout", "busy"])
        self.assertEqual(d["addr"], [f"addr[{i}]" for i in range(4)])
        self.assertEqual(len(d["row_sel"]), 4)
        self.assertEqual(len(d["col_sel"]), 4)
        self.assertEqual(d["controller_to_array"], ["prog_strobe", "sense_en"])
        self.assertEqual(d["array_to_controller"], ["sense_in"])
        with self.assertRaisesRegex(ValueError, "spare"):
            dvs.decompose_pins(PINS + ["spare"])
        with self.assertRaisesRegex(ValueError, "col_sel"):
            dvs.decompose_pins([p for p in PINS if not p.startswith("col_sel")])

    def test_pad_list_follows_the_address_width(self):
        pads = dvs.pad_list(2)
        self.assertEqual(pads["supplies"], ["vdd33", "vss", "vprog"])
        self.assertEqual(pads["control"], ["clk", "rst", "prog_en", "rd_en"])
        self.assertEqual(pads["address"], ["addr[0]", "addr[1]"])
        self.assertEqual(pads["output"], ["dout", "busy"])
        self.assertEqual(pads["count"], 11)
        self.assertEqual(dvs.pad_list(8)["count"], 17)

    def test_footprint_takes_the_smaller_arrangement(self):
        fp = dvs.block_footprint(300.0, 150.0, 100.0, 60.0)
        self.assertEqual((fp["arrangement"], fp["width"], fp["height"]), ("beside", 400.0, 150.0))
        self.assertEqual(fp["area_um2"], 60000.0)
        fp = dvs.block_footprint(300.0, 150.0, 300.0, 10.0)
        self.assertEqual((fp["arrangement"], fp["width"], fp["height"]), ("stacked", 300.0, 160.0))
        self.assertEqual(fp["area_um2"], 48000.0)

    def test_floor_fit_in_either_orientation(self):
        fit = dvs.floor_fit(400.0, 150.0, 500.0, 400.0)
        self.assertEqual(
            (fit["fits"], fit["orientation"], fit["occupancy"]), (True, "as placed", 0.3)
        )
        fit = dvs.floor_fit(600.0, 200.0, 500.0, 700.0)
        self.assertEqual((fit["fits"], fit["orientation"]), (True, "rotated"))
        fit = dvs.floor_fit(800.0, 600.0, 500.0, 700.0)
        self.assertEqual(fit["fits"], False)

    def test_variant_collects_the_reported_figures(self):
        v = dvs.size_variant(2, 2, self.base)
        self.assertEqual((v["bits"], v["aw"]), (4, 2))
        self.assertEqual((v["row_select"], v["col_select"]), ("1 of 2", "1 of 2"))
        self.assertTrue(v["both_selects"])
        self.assertEqual(v["array_um"], [300.0, 150.0])
        self.assertEqual(v["array_um2"], 45000.0)
        self.assertEqual(v["array_vs_committed"], 0.5625)
        self.assertEqual((v["controller"], v["controller_um"]), ("upper bound", [100.0, 60.0]))
        self.assertEqual((v["block_um"], v["block_um2"]), ([400.0, 150.0], 60000.0))
        self.assertEqual(v["pads"]["count"], 11)
        self.assertEqual((v["slot"]["fits"], v["slot"]["orientation"]), (True, "as placed"))
        self.assertAlmostEqual(v["slot"]["occupancy"], 60000.0 / 1052.0 / 1647.0)
        v = dvs.size_variant(4, 4, self.base)
        self.assertEqual(v["controller"], "committed")
        self.assertEqual(v["array_vs_committed"], 1.0)
        v = dvs.size_variant(1, 4, self.base)
        self.assertEqual((v["row_select"], v["both_selects"]), ("1 of 1", False))

    def test_cli_json_and_markdown(self):
        script = ROOT / "layout" / "demo_variant_size.py"
        cmd = [
            sys.executable,
            "-I",
            str(script),
            "--root",
            str(self.base["root"]),
            "--sizes",
            "4x4,2x2",
        ]
        out = subprocess.run(cmd + ["--format", "json"], capture_output=True, text=True, check=True)
        report = json.loads(out.stdout)
        self.assertEqual([v["rows"] for v in report["variants"]], [4, 2])
        self.assertEqual(report["variants"][1]["pads"]["count"], 11)
        self.assertEqual(report["slot"]["die_um"], [1936.0, 2531.0])
        out = subprocess.run(
            cmd + ["--format", "markdown"], capture_output=True, text=True, check=True
        )
        self.assertIn("| 2 × 2 | 4 | 2 | 1 of 2 | 1 of 2 |", out.stdout)
        self.assertIn("300.00 × 150.00", out.stdout)
        self.assertIn("slot_0p5x0p5.yaml", out.stdout)
        bad = subprocess.run(cmd + ["--sizes", "32x8"], capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("ValueError", bad.stderr)


class CommittedReportsTest(unittest.TestCase):
    def test_committed_reports_bind_as_the_report_assumes(self):
        base = dvs.load_baseline(ROOT)
        w, h = dvs.array_outline(base["rows"], base["cols"], base)
        self.assertAlmostEqual(w, base["bbox_um"][2] - base["bbox_um"][0], places=6)
        self.assertAlmostEqual(h, base["bbox_um"][3] - base["bbox_um"][1], places=6)
        self.assertAlmostEqual(base["ctrl_w"] * base["ctrl_h"], base["die_area_um2"], delta=0.1)
        d = dvs.decompose_pins(base["pins"])
        counted = sum(len(v) for v in d.values())
        self.assertEqual(counted, len(base["pins"]))
        self.assertEqual(len(d["addr"]), dvs.clog2(base["rows"] * base["cols"]))


if __name__ == "__main__":
    unittest.main()
