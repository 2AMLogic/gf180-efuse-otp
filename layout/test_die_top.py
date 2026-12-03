#!/usr/bin/env python3
"""Unit tests for layout/gen_die_top.py and layout/die_top_pinmap.json.

Synthetic in-memory/temp-directory fixtures only: no PDK, no OpenROAD, no
committed GDS required. Pins the 11-pad assignment, 56-slot ring table,
vprog/DV3 rating analysis, precheck checklist schema, outline containment,
density_fill collision disambiguation, and byte-identical GDS output.

    . signoff/klt.sh && klt_python -I -m unittest discover -s layout -p 'test_die_top.py' -v
"""

import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path

import klayout.db as kdb

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_die_top as gdt
import order_gds

ROOT = Path(__file__).resolve().parents[1]
PINMAP_PATH = ROOT / "layout" / "die_top_pinmap.json"


def _make_synthetic_gds_set(tmpdir: Path):
    """Build minimal synthetic IO, 2x2 array, and 2x2 controller GDS streams."""
    io_path = tmpdir / "io.gds"
    io_ly = kdb.Layout()
    io_ly.dbu = 0.001
    l_pr = io_ly.layer(0, 0)
    l_pad = io_ly.layer(37, 0)
    l_m5 = io_ly.layer(81, 0)

    def add_io_cell(name, w_um, h_um, has_pad=False):
        cell = io_ly.create_cell(name)
        cell.shapes(l_pr).insert(kdb.Box(0, 0, round(w_um * 1000), round(h_um * 1000)))
        width = round(w_um * 1000)
        if name.endswith("__cor"):
            for lo, hi in (
                (70, 85),
                (118, 125),
                (230, 245),
                (246, 253),
                (254, 261),
                (318, 325),
            ):
                lo, hi = lo * 1000, hi * 1000
                cell.shapes(l_m5).insert(kdb.Box(lo, lo, width, hi))
                cell.shapes(l_m5).insert(kdb.Box(lo, lo, hi, width))
            return
        # Representative LEF rail ports. A breaker passes just the two VSS buses.
        for lo, hi in ((246, 253), (318, 325)):
            for layer in (42, 46, 81) if "__brk" in name else (81,):
                cell.shapes(io_ly.layer(layer, 0)).insert(
                    kdb.Box(0, lo * 1000, width, hi * 1000)
                )
        if "__brk" in name:
            return
        for lo, hi in ((70, 85), (118, 125), (230, 245), (254, 261)):
            cell.shapes(l_m5).insert(kdb.Box(0, lo * 1000, width, hi * 1000))
        if has_pad:
            bond = kdb.Box(7_500, 2_000, 67_500, 62_000)
            cell.shapes(l_pad).insert(bond)
            cell.shapes(l_m5).insert(bond)
        if name.endswith(("__dvdd", "__dvss")):
            power_pad = name.endswith("__dvdd")
            for x, ys in (
                (20_000, [121, 257] + ([30] if power_pad else [])),
                (40_000, [77, 238] + ([] if power_pad else [30, 249, 321])),
            ):
                cell.shapes(io_ly.layer(46, 0)).insert(
                    kdb.Box(
                        x - 500, min(ys) * 1000 - 500, x + 500, max(ys) * 1000 + 500
                    )
                )
                for y in ys:
                    cell.shapes(io_ly.layer(41, 0)).insert(
                        kdb.Box(x - 200, y * 1000 - 200, x + 200, y * 1000 + 200)
                    )
            if power_pad:
                # A Metal2 exit connected through Via2/3/4 to the DVDD bus.
                cell.shapes(io_ly.layer(36, 0)).insert(
                    kdb.Box(5000, 120000, 7000, 350000)
                )
                for layer in (38, 42, 40, 46, 41):
                    cell.shapes(io_ly.layer(layer, 0)).insert(
                        kdb.Box(5500, 120500, 6500, 121500)
                    )

    for width, name in ((2, "brk2"), (5, "brk5")):
        add_io_cell("gf180mcu_fd_io__" + name, width, 350)
    add_io_cell("gf180mcu_fd_io__cor", 355.0, 355.0, has_pad=False)
    for pad_cell in (
        "gf180mcu_fd_io__in_s",
        "gf180mcu_fd_io__in_c",
        "gf180mcu_fd_io__bi_24t",
        "gf180mcu_fd_io__asig_5p0",
        "gf180mcu_fd_io__dvdd",
        "gf180mcu_fd_io__dvss",
    ):
        add_io_cell(pad_cell, 75.0, 350.0, has_pad=True)
    for w_um, fill_cell in (
        (10.0, "gf180mcu_fd_io__fill10"),
        (5.0, "gf180mcu_fd_io__fill5"),
        (1.0, "gf180mcu_fd_io__fill1"),
        (0.1, "gf180mcu_fd_io__fillnc"),
    ):
        add_io_cell(fill_cell, w_um, 350.0, has_pad=False)
    io_ly.write(str(io_path))

    # Synthetic 2x2 array with a colliding 'density_fill' subcell
    arr_path = tmpdir / "efuse_otp_array.gds"
    arr_ly = kdb.Layout()
    arr_ly.dbu = 0.001
    arr_top = arr_ly.create_cell("efuse_otp_array")
    arr_fill = arr_ly.create_cell("density_fill")
    arr_fill.shapes(arr_ly.layer(34, 0)).insert(kdb.Box(0, 0, 1000, 1000))
    arr_top.shapes(arr_ly.layer(34, 0)).insert(
        kdb.Box(-20_890, -122_000, 269_420, 41_840)
    )
    arr_top.insert(kdb.CellInstArray(arr_fill.cell_index(), kdb.Trans(kdb.Point(0, 0))))
    arr_ly.write(str(arr_path))

    # Synthetic 2x2 controller with a colliding 'density_fill' subcell
    ctrl_path = tmpdir / "efuse_otp_ctrl.gds"
    ctrl_ly = kdb.Layout()
    ctrl_ly.dbu = 0.001
    ctrl_top = ctrl_ly.create_cell("efuse_otp_ctrl")
    ctrl_fill = ctrl_ly.create_cell("density_fill")
    ctrl_fill.shapes(ctrl_ly.layer(36, 0)).insert(kdb.Box(5000, 5000, 7000, 7000))
    ctrl_top.shapes(ctrl_ly.layer(36, 0)).insert(kdb.Box(0, 0, 121_430, 121_430))
    ctrl_top.insert(
        kdb.CellInstArray(ctrl_fill.cell_index(), kdb.Trans(kdb.Point(0, 0)))
    )
    ctrl_ly.write(str(ctrl_path))

    return io_path, arr_path, ctrl_path


class PinmapAndChecksTests(unittest.TestCase):
    def setUp(self):
        self.pinmap = gdt.load_pinmap(PINMAP_PATH)

    def test_committed_pinmap_passes_validation(self):
        summary = gdt.validate_pinmap(self.pinmap)
        self.assertEqual(summary["assigned_pad_count"], 11)
        self.assertEqual(summary["ring_slot_count"], 56)
        self.assertEqual(
            summary["edge_counts"], {"south": 11, "east": 17, "north": 11, "west": 17}
        )

    def test_assigned_pads_match_spec_demo_variant_section5(self):
        expected_nets = {
            "vdd33",
            "vss",
            "vprog",
            "clk",
            "rst",
            "prog_en",
            "rd_en",
            "addr[0]",
            "addr[1]",
            "dout",
            "busy",
        }
        actual_nets = {p["net"] for p in self.pinmap["assigned_pads"]}
        self.assertEqual(actual_nets, expected_nets)
        self.assertEqual(len(self.pinmap["assigned_pads"]), 11)

    def test_rejects_duplicate_ring_slot_assignment(self):
        bad = copy.deepcopy(self.pinmap)
        bad["assigned_pads"][1]["ring_slot"] = bad["assigned_pads"][0]["ring_slot"]
        with self.assertRaisesRegex(ValueError, "duplicate|mismatch"):
            gdt.validate_pinmap(bad)

    def test_rejects_duplicate_slot_in_ring_definition(self):
        bad = copy.deepcopy(self.pinmap)
        bad["ring_slots"]["south"][5]["slot"] = bad["ring_slots"]["south"][4]["slot"]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            gdt.validate_pinmap(bad)

    def test_rejects_wrong_assigned_pad_count(self):
        bad = copy.deepcopy(self.pinmap)
        bad["assigned_pads"].pop()
        with self.assertRaisesRegex(ValueError, "11"):
            gdt.validate_pinmap(bad)

    def test_vprog_analysis_documents_dv3_finding_and_assumptions(self):
        vp = self.pinmap["vprog_path_analysis"]
        self.assertEqual(vp["pad_cell"], "gf180mcu_fd_io__dvdd")
        self.assertEqual(vp["program_voltage"]["status"], "assumption")
        self.assertEqual(vp["program_current"]["status"], "assumption")
        self.assertEqual(vp["voltage_domain_check"]["verdict"], "ISOLATED_5V_ISLAND")
        em = vp["current_rating_check"]
        self.assertAlmostEqual(
            sum(em["core_m2_port_widths_um"]) * em["m2_dc_limit_ma_per_um"],
            em["core_m2_dc_limit_ma"],
        )
        self.assertGreater(em["core_m2_dc_limit_ma"], vp["program_current"]["min_ma"])

    def test_precheck_checklist_and_section8_status(self):
        allowed = {"met", "not met", "not checked"}
        checklist = self.pinmap["precheck_checklist"]
        self.assertGreaterEqual(len(checklist), 10)
        ids = set()
        for item in checklist:
            self.assertIn(item["status"], allowed)
            self.assertTrue(item["evidence"])
            self.assertNotIn(item["id"], ids)
            ids.add(item["id"])
        s8 = self.pinmap["section8_status"]
        for key in ("pad_ring", "seal_ring", "esd", "power_ring"):
            self.assertIn(s8[key]["status"], {"handled", "not handled"})
            self.assertTrue(s8[key]["detail"])

    def test_outline_containment_checker_accepts_and_rejects(self):
        outline = (0.0, 0.0, 1936.0, 2531.0)
        core = (442.0, 442.0, 1494.0, 2089.0)
        gdt.check_box_contained((26.0, 26.0, 1910.0, 2505.0), outline, "ring")
        gdt.check_box_contained((799.11, 1238.0, 1089.42, 1401.84), core, "array")
        with self.assertRaisesRegex(ValueError, "outside"):
            gdt.check_box_contained(
                (-1.0, 26.0, 100.0, 100.0), outline, "left_overflow"
            )
        with self.assertRaisesRegex(ValueError, "outside"):
            gdt.check_box_contained(
                (26.0, 26.0, 1936.1, 2505.0), outline, "right_overflow"
            )
        with self.assertRaisesRegex(ValueError, "outside"):
            gdt.check_box_contained(
                (400.0, 500.0, 600.0, 600.0), core, "macro_outside_core"
            )
        with self.assertRaisesRegex(ValueError, "overlap"):
            gdt.check_boxes_disjoint(
                [
                    ("a", (500.0, 500.0, 700.0, 700.0)),
                    ("b", (650.0, 650.0, 800.0, 800.0)),
                ]
            )


class SyntheticAssemblyTests(unittest.TestCase):
    def test_assemble_die_top_containment_pad_positions_disambiguation_and_determinism(
        self,
    ):
        pinmap = gdt.load_pinmap(PINMAP_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            io_gds, arr_gds, ctrl_gds = _make_synthetic_gds_set(t)
            out1 = t / "die_top_1.gds"
            out2 = t / "die_top_2.gds"
            rep1 = gdt.assemble_die_top(pinmap, io_gds, arr_gds, ctrl_gds, out1)
            rep2 = gdt.assemble_die_top(pinmap, io_gds, arr_gds, ctrl_gds, out2)
            self.assertEqual(rep1, rep2)

            b1 = order_gds.order_boundaries(out1.read_bytes())
            b2 = order_gds.order_boundaries(out2.read_bytes())
            self.assertEqual(b1, b2)

            ly = kdb.Layout()
            ly.read(str(out1))
            self.assertEqual(ly.dbu, 0.001)
            tops = list(ly.top_cells())
            self.assertEqual([c.name for c in tops], ["die_top"])
            top = tops[0]
            bb = top.dbbox()
            self.assertEqual(
                (bb.left, bb.bottom, bb.right, bb.top), (0.0, 0.0, 1936.0, 2531.0)
            )

            # Every top-level instance must sit inside [26, 26, 1910, 2505]
            for inst in top.each_inst():
                ibb = inst.dbbox()
                self.assertGreaterEqual(
                    ibb.left, 25.8, f"{inst.cell.name} left {ibb.left}"
                )
                self.assertGreaterEqual(
                    ibb.bottom, 25.8, f"{inst.cell.name} bottom {ibb.bottom}"
                )
                self.assertLessEqual(
                    ibb.right, 1910.2, f"{inst.cell.name} right {ibb.right}"
                )
                self.assertLessEqual(ibb.top, 2505.2, f"{inst.cell.name} top {ibb.top}")

            # Verify density_fill collision was disambiguated without mixing layers
            self.assertIsNone(ly.cell("density_fill"))
            arr_fill = ly.cell("efuse_otp_array__density_fill")
            ctrl_fill = ly.cell("efuse_otp_ctrl__density_fill")
            self.assertIsNotNone(arr_fill)
            self.assertIsNotNone(ctrl_fill)
            self.assertEqual(arr_fill.shapes(ly.layer(34, 0)).size(), 1)
            self.assertEqual(arr_fill.shapes(ly.layer(36, 0)).size(), 0)
            self.assertEqual(ctrl_fill.shapes(ly.layer(36, 0)).size(), 1)
            self.assertEqual(ctrl_fill.shapes(ly.layer(34, 0)).size(), 0)

            # Verify all 56 bondpad openings land at exact wafer.space 0p5x0p5 coordinates
            pad_reg = kdb.Region(top.begin_shapes_rec(ly.layer(37, 0)))
            boxes = [
                (
                    round(p.bbox().left * ly.dbu, 3),
                    round(p.bbox().bottom * ly.dbu, 3),
                    round(p.bbox().right * ly.dbu, 3),
                    round(p.bbox().top * ly.dbu, 3),
                )
                for p in pad_reg.each()
            ]
            self.assertEqual(len(boxes), 56)
            south = sorted([b for b in boxes if b[1] < 200], key=lambda b: b[0])
            north = sorted([b for b in boxes if b[3] > 2300], key=lambda b: b[0])
            west = sorted([b for b in boxes if b[0] < 200], key=lambda b: b[1])
            east = sorted([b for b in boxes if b[2] > 1700], key=lambda b: b[1])
            for i in range(11):
                x = 418.0 + 104.0 * i
                self.assertEqual(south[i], (x, 28.0, x + 60, 88.0))
                self.assertEqual(north[i], (x, 2443.0, x + 60, 2503.0))
            for i in range(17):
                y = 419.5 + 102.0 * i
                self.assertEqual(west[i], (28.0, y, 88.0, y + 60))
                self.assertEqual(east[i], (1848.0, y, 1908.0, y + 60))

            breakers = {
                i.cell.name: i for i in top.each_inst() if "__brk" in i.cell.name
            }
            self.assertEqual(
                {name: str(i.trans) for name, i in breakers.items()},
                {
                    "gf180mcu_fd_io__brk2": "r180 930500,2505000",
                    "gf180mcu_fd_io__brk5": "r180 1010500,2505000",
                },
            )
            # Replace the east breaker with the same-width ordinary filler.
            east_break = breakers["gf180mcu_fd_io__brk5"]
            east_break.cell = ly.cell("gf180mcu_fd_io__fill5")
            with self.assertRaisesRegex(ValueError, "rail isolation"):
                gdt.check_island_connectivity(top, pinmap)
            east_break.cell = ly.cell("gf180mcu_fd_io__brk5")
            top.shapes(ly.layer(81, 0)).clear()
            with self.assertRaisesRegex(ValueError, "open DVSS/VSS return"):
                gdt.check_island_connectivity(top, pinmap)

            # Verify structural top-level SPICE netlist writer
            spice_path = t / "die_top.spice"
            io_spice = t / "io.spice"
            io_spice.write_text(
                ".SUBCKT gf180mcu_fd_io__brk2 VSS\n.ENDS\n"
                ".SUBCKT gf180mcu_fd_io__brk5 VSS\n.ENDS\n"
                ".SUBCKT gf180mcu_fd_io__dvdd DVDD DVSS VSS\n.ENDS\n"
            )
            gdt.write_top_spice(pinmap, spice_path, io_spice)
            spice_text = spice_path.read_text()
            self.assertIn(".subckt die_top", spice_text)
            self.assertIn("Xprog vprog vss vss gf180mcu_fd_io__dvdd", spice_text)
            self.assertIn("Xwest vss gf180mcu_fd_io__brk2", spice_text)
            self.assertIn("Xeast vss gf180mcu_fd_io__brk5", spice_text)
            for pad in pinmap["assigned_pads"]:
                self.assertIn(pad["net"], spice_text)


if __name__ == "__main__":
    unittest.main()
