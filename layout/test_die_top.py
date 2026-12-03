#!/usr/bin/env python3
"""Unit tests for layout/gen_die_top.py and layout/die_top_pinmap.json.

Uses IO cell trees from the committed die stream and both committed macro
streams. Runs without the PDK installation or OpenROAD. Pins the 11-pad assignment, 56-slot ring table,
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

    def test_controller_to_array_signals(self):
        # The seven internal nets from spec/demo-variant.md §5 have no pad.
        expected = {}
        for pin in (
            "row_sel[0]",
            "row_sel[1]",
            "col_sel[0]",
            "col_sel[1]",
            "prog_strobe",
            "sense_en",
        ):
            expected[pin] = [f"efuse_otp_ctrl/{pin}", f"efuse_otp_array/{pin}"]
        expected["sense_out"] = ["efuse_otp_array/sense_out", "efuse_otp_ctrl/sense_in"]
        self.assertEqual(self.pinmap["macro_interconnect"], expected)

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


class ProgramCapacityTests(unittest.TestCase):
    def setUp(self):
        self.pinmap = gdt.load_pinmap(PINMAP_PATH)
        self.layout = kdb.Layout()
        self.layout.read(str(ROOT / "layout/die_top.gds"))
        self.top = self.layout.top_cell()

    def remove_box(self, layer, x0, y0, x1, y1):
        shapes = self.top.shapes(self.layout.layer(layer, 0))
        cut = kdb.DBox(x0, y0, x1, y1).to_itype(self.layout.dbu)
        kept = kdb.Region(shapes) - kdb.Region(cut)
        shapes.clear()
        shapes.insert(kept)

    def assert_capacity_rejected(self, reason):
        routes = gdt.check_routes(self.top, self.pinmap)
        self.assertEqual(sum(map(len, routes.values())), 69)
        with self.assertRaisesRegex(ValueError, reason):
            gdt.routing.program_sections(self.top, self.pinmap)

    def test_open_parallel_feeds(self):
        # Five fingers are open between the pad and header. One 9.5 µm feed
        # still connects the whole net, but can carry only 6.365 mA.
        self.remove_box(36, 942, 2145, 1006, 2146)
        self.assert_capacity_rejected("program Metal2 feed")

    def test_narrowed_feed(self):
        # The second finger still conducts across a 1 µm neck.
        self.remove_box(36, 945.26, 2145, 954.51, 2146)
        self.assert_capacity_rejected("program Metal2 feed")

    def test_split_landing(self):
        self.remove_box(42, 967.4, 2121, 968.6, 2139)
        # Keep 312 Via2 cuts on the left and 312 Via3 cuts on the right.
        # A single Via3 on the left completes the path at 0.18 mA.
        self.remove_box(38, 967.4, 2121, 977, 2139)
        self.remove_box(40, 959, 2121, 968.6, 2139)
        self.top.shapes(self.layout.layer(40, 0)).insert(
            kdb.DBox(959.87, 2121.87, 960.13, 2122.13).to_itype(self.layout.dbu)
        )
        self.assert_capacity_rejected("program Metal3 landing")

    def test_vias_on_separate_metal4_patch(self):
        # All 676 Via3 cuts still touch the plate and Metal4. Only the
        # bottom row of 26 touches the outgoing trunk, limiting it to 4.68 mA.
        self.remove_box(46, 958, 2122.2, 978, 2122.4)
        self.assert_capacity_rejected(r"'limiting_via_bank_ma': 4\.68\b")

    def shift_array_tap(self, local_y):
        # Replace the last bend of the 18 µm trunk. Its end face now abuts
        # the array bus at x = 1025.71 µm, with the shared width set by y.
        self.remove_box(46, 990, 1240, 1140, 1290)
        array = gdt.routing.instances(self.top, self.pinmap)[gdt.routing.ARRAY]
        tap = array.dtrans * kdb.DPoint(214.71, local_y)
        east = array.dbbox().right + 40
        gdt.routing.Wiring(self.top).wire(
            4, 18, (east, 1290), (east, tap.y), (tap.x, tap.y)
        )

    def test_shifted_tap_leaves_one_micron_contact(self):
        self.shift_array_tap(-84)
        self.assert_capacity_rejected(r"'limiting_metal_ma': 0\.67\b")

    def test_array_bus_contact_sets_metal_limit(self):
        self.shift_array_tap(-99)
        sections = gdt.routing.program_sections(self.top, self.pinmap)
        self.assertEqual(sections["m4_trunk_to_array_min_width_um"], 16)
        self.assertEqual(sections["limiting_metal_ma"], 10.72)

    def test_array_bus_contact_just_below_target(self):
        # A 14.925 µm contact rounds to 10.000 mA at three decimal places.
        self.shift_array_tap(-97.925)
        self.assert_capacity_rejected(r"'limiting_metal_ma': 9\.99975\b")


class RoutedAssemblyTests(unittest.TestCase):
    def test_assemble_die_top_containment_pad_positions_disambiguation_and_determinism(
        self,
    ):
        pinmap = gdt.load_pinmap(PINMAP_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Import only the foundry cells from the die. Routing is regenerated.
            io_gds = ROOT / "layout/die_top.gds"
            arr_gds = ROOT / pinmap["macros"][gdt.routing.ARRAY]["source_gds"]
            ctrl_gds = ROOT / pinmap["macros"][gdt.routing.CTRL]["source_gds"]
            out1 = t / "die_top_1.gds"
            out2 = t / "die_top_2.gds"
            rep1 = gdt.assemble_die_top(pinmap, io_gds, arr_gds, ctrl_gds, out1)
            rep2 = gdt.assemble_die_top(pinmap, io_gds, arr_gds, ctrl_gds, out2)
            self.assertEqual(rep1, rep2)
            self.assertEqual(len(rep1["route_endpoints"]), 18)
            self.assertEqual(sum(map(len, rep1["route_endpoints"].values())), 69)
            em = rep1["program_sections"]
            self.assertEqual(em["cuts_per_level"], {"via2": 676, "via3": 676})
            self.assertEqual(em["m4_trunk_width_um"], 18)
            self.assertEqual(em["m4_trunk_to_array_min_width_um"], 18)
            self.assertGreaterEqual(em["limiting_metal_ma"], 10)
            self.assertGreaterEqual(em["limiting_via_bank_ma"], 10)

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
            # Active/poly tiles are untouched by the metal routing. Check both
            # private copies against their respective sources after GDS roundtrip.
            for fill, source in ((arr_fill, arr_gds), (ctrl_fill, ctrl_gds)):
                original = kdb.Layout()
                original.read(str(source))
                before = kdb.Region(
                    original.cell("density_fill").shapes(original.layer(22, 4))
                )
                after = kdb.Region(fill.shapes(ly.layer(22, 4)))
                self.assertTrue((before ^ after).is_empty())
                self.assertFalse(after.is_empty())

            # Verify all 56 bondpad openings land at exact wafer.space 0p5x0p5 coordinates
            pad_reg = kdb.Region(top.begin_shapes_rec(ly.layer(37, 0))).merged()
            expected = kdb.Region()
            for i in range(11):
                x = 418 + 104 * i
                for y in (28, 2443):
                    expected.insert(kdb.DBox(x, y, x + 60, y + 60).to_itype(ly.dbu))
            for i in range(17):
                y = 419.5 + 102 * i
                for x in (28, 1848):
                    expected.insert(kdb.DBox(x, y, x + 60, y + 60).to_itype(ly.dbu))
            self.assertEqual(pad_reg.count(), 56)
            self.assertTrue((expected ^ pad_reg).is_empty())

            # Remove the array clock drop inside the macro-channel gap.
            # Pad and controller must remain on the same physical cluster.
            gap = kdb.DBox(896.19, 1229, 896.21, 1230).to_itype(ly.dbu)
            (drop,) = top.shapes(ly.layer(81, 0)).each_overlapping(gap)
            saved = drop.polygon
            drop.delete()
            extraction = gdt.extract_metal(top)
            tr, stack = extraction
            clock = rep1["route_endpoints"]["clk"]
            for port in ("clk_pad/Y", "efuse_otp_ctrl/clk"):
                point = kdb.DPoint(*clock[port]["xy_um"])
                n = tr.probe_net(stack[2], point)
                self.assertEqual(n.circuit().name, "die_top")
                if port == "clk_pad/Y":
                    pad_cluster = n.cluster_id
                else:
                    self.assertEqual(n.cluster_id, pad_cluster)
            with self.assertRaisesRegex(
                ValueError, r"clk: disconnected efuse_otp_array/clk"
            ):
                gdt.check_routes(top, pinmap, extraction)
            top.shapes(ly.layer(81, 0)).insert(saved)

            # Bridge the two M4 array buses. The probe must name both domains.
            bridge = top.shapes(ly.layer(46, 0)).insert(
                kdb.Box(950000, 1240000, 951000, 1256000)
            )
            with self.assertRaisesRegex(ValueError, r"short between vdd33 and vprog"):
                gdt.check_routes(top, pinmap)
            bridge.delete()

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
            (strap,) = top.shapes(ly.layer(81, 0)).each_overlapping(
                kdb.DBox(994, 2259, 995, 2260).to_itype(ly.dbu)
            )
            strap.delete()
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
