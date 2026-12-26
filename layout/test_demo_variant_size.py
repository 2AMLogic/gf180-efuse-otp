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
    layout = write_measured_fixture(
        root, "layout", 4, 4, die_um=(100.0, 60.0), core_area_um2=4800.0, utilization_pct=None
    )
    (layout / "efuse_otp_array.report.json").write_text(
        json.dumps(
            {
                "top_cell": "efuse_otp_array",
                "bbox_um": [-10.0, -20.0, 390.0, 180.0],
                "array": {"rows": 4, "cols": 4, "pitch_x_um": 50.0, "pitch_y_um": 25.0},
            }
        )
    )
    return root


def write_measured_fixture(
    root, name, rows, cols, die_um=(60.0, 40.0), *, core_area_um2=1800.0, utilization_pct=38.1783
):
    """A placed-and-routed rows x cols controller's DEF and report under root/name."""
    directory = root / name
    directory.mkdir()
    (directory / "efuse_otp_ctrl.def").write_text(
        "VERSION 5.8 ;\nUNITS DISTANCE MICRONS 2000 ;\n"
        f"DIEAREA ( 0 0 ) ( {int(die_um[0] * 2000)} {int(die_um[1] * 2000)} ) ;\nEND DESIGN\n"
    )
    pins = PINS[:11]
    pins += [f"addr[{i}]" for i in range(dvs.clog2(rows * cols))]
    pins += [f"row_sel[{i}]" for i in range(rows)]
    pins += [f"col_sel[{i}]" for i in range(cols)]
    report = {
        "hdl_toplevel": "efuse_otp_ctrl",
        "die_area_um2": die_um[0] * die_um[1],
        "core_area_um2": core_area_um2,
        "pins": [{"name": n, "edge": "north"} for n in pins],
    }
    if utilization_pct is not None:
        report["utilization_pct"] = utilization_pct
    (directory / "pnr-report.json").write_text(json.dumps(report))
    return directory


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

    def test_baseline_rejects_controller_bus_widths_that_disagree_with_array(self):
        root = self.base["root"]
        path = root / "layout/efuse_otp_array.report.json"
        report = json.loads(path.read_text())
        for rows, cols, bus in [(2, 2, "addr"), (3, 4, "row_sel"), (4, 3, "col_sel")]:
            with self.subTest(rows=rows, cols=cols):
                report["array"].update(rows=rows, cols=cols)
                path.write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, f"4-bit {bus} bus"):
                    dvs.load_baseline(root)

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

    def test_parse_measured_controllers(self):
        tokens = ["2x2=variant-2x2", " 1x4 = variant-1x4 "]
        self.assertEqual(
            dvs.parse_measured_controllers(tokens, self.base),
            {(2, 2): "variant-2x2", (1, 4): "variant-1x4"},
        )
        self.assertEqual(dvs.parse_measured_controllers([], self.base), {})
        for bad, msg in [
            (["2x2"], "RxC=directory"),
            (["4x4=variant-4x4"], "committed size"),
            (["2x1=variant-2x1"], "outside"),
            (["2x2=a", "2x2=b"], "twice"),
        ]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, msg):
                dvs.parse_measured_controllers(bad, self.base)

    def test_measured_controller_sizes_its_own_row_only(self):
        root = self.base["root"]
        write_measured_fixture(root, "variant-2x2", 2, 2)
        measured = dvs.load_measured_controller(root, 2, 2, "variant-2x2")
        self.assertEqual((measured["ctrl_w"], measured["ctrl_h"]), (60.0, 40.0))
        v = dvs.size_variant(2, 2, self.base, measured)
        self.assertEqual((v["controller"], v["controller_um"]), ("measured", [60.0, 40.0]))
        self.assertEqual((v["block_um"], v["block_um2"]), ([360.0, 150.0], 54000.0))
        self.assertEqual(v["controller_core_um2"], 1800.0)
        self.assertEqual(v["controller_utilization_pct"], 38.1783)
        self.assertEqual(
            v["controller_source"],
            ["variant-2x2/efuse_otp_ctrl.def", "variant-2x2/pnr-report.json"],
        )
        with self.assertRaisesRegex(ValueError, "2 x 2"):
            dvs.size_variant(1, 4, self.base, measured)
        v = dvs.size_variant(1, 4, self.base)
        self.assertEqual((v["controller"], v["controller_um"]), ("upper bound", [100.0, 60.0]))
        self.assertEqual(
            v["controller_source"], ["layout/efuse_otp_ctrl.def", "layout/pnr-report.json"]
        )

    def test_measured_controller_must_be_that_size(self):
        root = self.base["root"]
        write_measured_fixture(root, "variant-2x2", 2, 2)
        write_measured_fixture(root, "variant-4x4", 4, 4)
        three_columns = write_measured_fixture(root, "variant-2x2-3col", 2, 2)
        report = json.loads((three_columns / "pnr-report.json").read_text())
        report["pins"].append({"name": "col_sel[2]", "edge": "north"})
        (three_columns / "pnr-report.json").write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "addr"):
            dvs.load_measured_controller(root, 2, 2, "variant-4x4")
        with self.assertRaisesRegex(ValueError, "row_sel"):
            dvs.load_measured_controller(root, 1, 4, "variant-2x2")
        with self.assertRaisesRegex(ValueError, "col_sel"):
            dvs.load_measured_controller(root, 2, 2, "variant-2x2-3col")
        with self.assertRaises(OSError):
            dvs.load_measured_controller(root, 2, 2, "nowhere")

    def test_cli_measured_controller(self):
        root = self.base["root"]
        write_measured_fixture(root, "variant-2x2", 2, 2)
        script = ROOT / "layout" / "demo_variant_size.py"
        cmd = [sys.executable, "-I", str(script), "--root", str(root), "--sizes", "4x4,2x2"]
        flag = ["--measured-controller", "2x2=variant-2x2"]
        out = subprocess.run(
            cmd + flag + ["--format", "json"], capture_output=True, text=True, check=True
        )
        report = json.loads(out.stdout)
        self.assertEqual(report["variants"][0]["controller"], "committed")
        v = report["variants"][1]
        self.assertEqual((v["controller"], v["controller_um"]), ("measured", [60.0, 40.0]))
        self.assertEqual((v["block_um"], v["block_um2"]), ([360.0, 150.0], 54000.0))
        out = subprocess.run(
            cmd + flag + ["--format", "markdown"], capture_output=True, text=True, check=True
        )
        self.assertIn("| measured | 360.00 × 150.00 | 0.0540 | 11 |", out.stdout)
        self.assertIn("Measured, 2 × 2", out.stdout)
        self.assertIn("60.00 × 40.00 µm = 0.0024 mm², core 1800 µm²", out.stdout)
        self.assertIn(
            "(`variant-2x2/efuse_otp_ctrl.def`, `variant-2x2/pnr-report.json`)", out.stdout
        )
        out = subprocess.run(cmd + ["--format", "json"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout)["variants"][1]["controller"], "upper bound")
        for bad_flag in (["2x2"], ["2x2=nowhere"], ["1x4=variant-2x2"], ["4x4=variant-4x4"]):
            bad = subprocess.run(
                cmd + ["--measured-controller"] + bad_flag, capture_output=True, text=True
            )
            self.assertNotEqual(bad.returncode, 0, bad_flag)
            expected = "FileNotFoundError" if "nowhere" in bad_flag[0] else "ValueError"
            self.assertIn(expected, bad.stderr)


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

    def test_committed_variant_controller_binds_as_the_report_assumes(self):
        base = dvs.load_baseline(ROOT)
        m = dvs.load_measured_controller(ROOT, 2, 2, "layout/variant-2x2")
        self.assertEqual((m["ctrl_w"], m["ctrl_h"]), (116.55, 116.55))
        self.assertAlmostEqual(m["ctrl_w"] * m["ctrl_h"], m["die_area_um2"], delta=0.1)
        self.assertEqual((m["die_area_um2"], m["core_area_um2"]), (13583.9, 9061.79))
        self.assertEqual(len(m["pins"]), 17)
        v = dvs.size_variant(2, 2, base, m)
        self.assertEqual(v["controller"], "measured")
        self.assertEqual(v["arrangement"], "beside")
        # the committed 32 x 8 outline scales to the committed 135.14 um column
        # pitch (#581): 289.22 um of array beside the 116.55 um controller
        self.assertEqual([round(x, 2) for x in v["block_um"]], [405.77, 163.84])
        self.assertEqual(round(v["block_um2"] / 1e6, 4), 0.0665)
        self.assertEqual(round(100 * v["slot"]["occupancy"], 1), 3.8)
        self.assertEqual(v["controller_utilization_pct"], 38.1783)


if __name__ == "__main__":
    unittest.main()
