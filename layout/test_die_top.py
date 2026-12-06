#!/usr/bin/env python3
"""Unit tests for layout/gen_die_top.py and layout/die_top_pinmap.json.

Uses IO cell trees, the seal ring and both committed macro streams from the
committed die stream, plus the vendored wafer.space assets in
layout/wafer-space. Runs without the PDK installation or OpenROAD; the one
test that redraws the seal ring with the PDK's generator is skipped where the
pinned tree is absent. Pins the 11-pad assignment, 56-slot ring table,
vprog/DV3 rating analysis, precheck checklist schema, outline containment,
density_fill collision disambiguation, byte-identical GDS output, the seal
ring, the four CoB ID cells, the golden-mask XOR, the die-level fill and the
bond-pad plates that close the foundry pad's rail slots.

    . signoff/klt.sh && klt_python -I -m unittest discover -s layout -p 'test_die_top.py' -v
"""

import copy
import json
import os
import re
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
WS_DIR = ROOT / "layout" / "wafer-space"
ID_CELL_BOXES = {
    # scripts/klayout/generate_id.py --cob: the boxes the precheck requires.
    "gf180mcu_ws_ip__qrcode_id": [26.0, 26.0, 168.8, 168.8],
    "gf180mcu_ws_ip__shuttle_id": [26.0, 175.6, 85.5, 371.1],
    "gf180mcu_ws_ip__project_id": [175.6, 26.0, 371.1, 85.5],
    "gf180mcu_ws_ip__marker": [1655.0, 2250.0, 1900.0, 2495.0],
}
RING_VIA_CUTS = {
    "33/0": 66978,
    "35/0": 55016,
    "38/0": 64184,
    "40/0": 55016,
    "41/0": 64184,
}
# The foundry bond pad's open pieces under its 37/0 opening, on each of
# Metal2, Metal3 and Metal4: 28 of 0.3 um between the 1.7 um stripes on a
# 2 um pitch, one of 0.96 um to the last rail, and one of 1.34 um. CUP.3
# flags every piece narrower than 1 um, so 29 per metal per pad.
PAD_OPEN_PIECES_UM = [0.3] * 28 + [0.96, 1.34]
PAD_SLOTS = {(36, 0): 29, (42, 0): 29, (46, 0): 29}
PAD_PLATES = {
    "pads": 56,
    "opening_layer": "37/0",
    "plate_layer": "81/0",
    "plate_layers": ["36/0", "42/0", "46/0"],
    "plate_size_um": [68.0, 65.325],
    "foundry_slots_under_opening": {"36/0": 29, "42/0": 29, "46/0": 29},
    "all_solid": True,
}


def pdk_pymacros():
    """The pinned PDK's pymacros directory, resolved as sim/lib/pdk_env.sh does, or None."""
    pdk = json.loads((ROOT / "sim" / "pdk.json").read_text())
    directory = (
        Path(os.environ.get("CIEL_ROOT", Path.home() / ".ciel"))
        / "ciel/gf180mcu/versions"
        / pdk["open_pdks_revision"]
        / pdk["variant"]
    )
    sources = directory / "SOURCES"
    pinned = f"open_pdks {pdk['open_pdks_revision']}"
    if not sources.is_file() or sources.read_text().strip() != pinned:
        return None
    return directory / "libs.tech/klayout/tech/pymacros"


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
        self.assertEqual(
            {
                key: value["status"]
                for key, value in s8.items()
                if isinstance(value, dict)
            },
            {
                "pad_ring": "handled",
                "seal_ring": "handled",
                "esd": "not handled",
                "power_ring": "handled",
            },
        )
        status = {item["id"]: item["status"] for item in checklist}
        for item in (
            "seal_ring_guard_ring_mk",
            "cob_id_and_marker_cells",
            "cob_pad_mask",
            "klayout_density",
        ):
            self.assertEqual(status[item], "met", item)
        id_row = next(i for i in checklist if i["id"] == "cob_id_and_marker_cells")
        self.assertIn("Placeholder", id_row["open_item"])
        self.assertIn("#525", id_row["open_item"])
        self.assertIn("placeholder", id_row["evidence"])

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

    def test_perimeter_blocks_validate_and_reject_drift(self):
        gdt.validate_perimeter(self.pinmap)
        ws = self.pinmap["wafer_space"]
        self.assertEqual(
            (ws["precheck"]["repository"], ws["precheck"]["revision"]),
            (
                "wafer-space/gf180mcu-precheck",
                "493be696a6573dc3ff0431f2c5eca061cdbe3733",
            ),
        )
        self.assertEqual(
            {cell["name"]: cell["precheck_bbox_um"] for cell in ws["id_cells"]},
            ID_CELL_BOXES,
        )
        cases = {
            "pad edge spacing": lambda p: p["seal_ring"].update(keepout_um=16.0),
            "metal level": lambda p: p["seal_ring"].update(metal_level="MetalTop"),
            "seal ring type": lambda p: p["seal_ring"].update(sealring_type="bga"),
            "seal_ring.layers": lambda p: p["seal_ring"].update(
                layers={"37/0": {"polygons": 1}}
            ),
            "precheck repository": lambda p: p["wafer_space"]["precheck"].update(
                revision=""
            ),
            "template order": lambda p: p["wafer_space"]["id_cells"].reverse(),
            "sha256": lambda p: p["wafer_space"]["id_cells"][0].update(sha256="abc"),
            "37/0": lambda p: p["wafer_space"]["golden_mask"].update(layer=[37, 44]),
            "orientation": lambda p: p["wafer_space"]["id_cells"][1].update(
                orientation="FN"
            ),
            "template location": lambda p: p["wafer_space"]["id_cells"][1][
                "location_um"
            ].__setitem__(0, 27.0),
            "die_fill.cell": lambda p: p["die_fill"].update(cell="density_fill"),
            "core area": lambda p: p["die_fill"].update(
                extent_um=[0.0, 0.0, 1936.0, 2531.0]
            ),
            "GDS layer/datatype": lambda p: p["die_fill"].update(layers=["Metal1"]),
        }
        for message, mutate in cases.items():
            with self.subTest(message=message):
                bad = copy.deepcopy(self.pinmap)
                mutate(bad)
                with self.assertRaisesRegex(ValueError, message):
                    gdt.validate_perimeter(bad)

    def test_wafer_space_assets_match_their_pinned_digests(self):
        ws = self.pinmap["wafer_space"]
        assets = (ws["golden_mask"], *ws["id_cells"])
        self.assertEqual(ws["assets_dir"], "layout/wafer-space")
        for spec in assets:
            self.assertEqual(gdt.pinned_asset(WS_DIR, spec), WS_DIR / spec["file"])
            with self.assertRaisesRegex(ValueError, "differs from the pinned"):
                gdt.pinned_asset(WS_DIR, dict(spec, sha256="0" * 64))
        # Nothing unpinned sits beside them.
        self.assertEqual(
            sorted(path.name for path in WS_DIR.iterdir() if path.suffix == ".gds"),
            sorted(spec["file"] for spec in assets),
        )

    def test_oriented_placement_puts_the_oriented_corner_at_the_location(self):
        # The template's 195.5 x 59.5 um text cell placed "E" at (26, 175.6)
        # turns 90 degrees counter-clockwise with its box starting there.
        cell = kdb.Box(0, 0, 195500, 59500)
        east = gdt.oriented_placement(cell, "E", (26.0, 175.6))
        self.assertEqual((east.rot, east.is_mirror()), (1, False))
        self.assertEqual(east * cell, kdb.Box(26000, 175600, 85500, 371100))
        north = gdt.oriented_placement(cell, "N", (175.6, 26.0))
        self.assertEqual(north * cell, kdb.Box(175600, 26000, 371100, 85500))
        south = gdt.oriented_placement(cell, "S", (300.0, 300.0))
        self.assertEqual(south * cell, kdb.Box(300000, 300000, 495500, 359500))
        west = gdt.oriented_placement(cell, "W", (300.0, 300.0))
        self.assertEqual(west * cell, kdb.Box(300000, 300000, 359500, 495500))
        with self.assertRaisesRegex(ValueError, "orientation"):
            gdt.oriented_placement(cell, "FN", (0.0, 0.0))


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
            # Import only the foundry cells from the die. Routing and die fill
            # are regenerated; the ID cells come from the vendored template
            # assets, and the seal ring from the intermediate stream that
            # layout/die-top.sh hands the assembler, lifted here out of the
            # committed stream's own ring tree.
            io_gds = ROOT / "layout/die_top.gds"
            committed = kdb.Layout()
            committed.read(str(io_gds))
            ring_ly = kdb.Layout()
            ring_ly.dbu = committed.dbu
            gdt.import_cell_tree(ring_ly, committed, pinmap["seal_ring"]["cell"])
            ring_gds = t / "sealring.gds"
            ring_ly.write(str(ring_gds))
            arr_gds = ROOT / pinmap["macros"][gdt.routing.ARRAY]["source_gds"]
            ctrl_gds = ROOT / pinmap["macros"][gdt.routing.CTRL]["source_gds"]
            out1 = t / "die_top_1.gds"
            out2 = t / "die_top_2.gds"
            rep1 = gdt.assemble_die_top(
                pinmap, io_gds, arr_gds, ctrl_gds, out1, ring_gds, WS_DIR
            )
            rep2 = gdt.assemble_die_top(
                pinmap, io_gds, arr_gds, ctrl_gds, out2, ring_gds, WS_DIR
            )
            self.assertEqual(rep1, rep2)
            self.assertEqual(len(rep1["route_endpoints"]), 18)
            self.assertEqual(sum(map(len, rep1["route_endpoints"].values())), 69)
            em = rep1["program_sections"]
            self.assertEqual(em["cuts_per_level"], {"via2": 676, "via3": 676})
            self.assertEqual(em["m4_trunk_width_um"], 18)
            self.assertEqual(em["m4_trunk_to_array_min_width_um"], 18)
            self.assertGreaterEqual(em["limiting_metal_ma"], 10)
            self.assertGreaterEqual(em["limiting_via_bank_ma"], 10)
            self.assertEqual(rep1["seal_ring"]["via_cuts"], RING_VIA_CUTS)
            self.assertEqual(rep1["pad_mask"]["xor_um2"], 0.0)
            self.assertEqual(rep1["pad_plates"], PAD_PLATES)
            self.assertEqual(
                {name: cell["bbox_um"] for name, cell in rep1["id_cells"].items()},
                ID_CELL_BOXES,
            )
            self.assertTrue(rep1["die_fill"]["all_pass"])
            self.assertEqual(rep1["section8_status"]["seal_ring"], "handled")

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

            # Every top-level instance but the seal ring sits inside
            # [26, 26, 1910, 2505]; the ring spans the slot itself.
            for inst in top.each_inst():
                ibb = inst.dbbox()
                if inst.cell.name == pinmap["seal_ring"]["cell"]:
                    self.assertEqual(
                        (ibb.left, ibb.bottom, ibb.right, ibb.top),
                        (0.0, 0.0, 1936.0, 2531.0),
                    )
                    continue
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

            # Verify all 56 bondpad openings land at exact wafer.space 0p5x0p5
            # coordinates. The seal ring's perimeter glass opening is the 57th
            # polygon on the layer, so the openings are the box-shaped ones.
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
            self.assertEqual(pad_reg.count(), 57)
            openings = kdb.Region()
            for polygon in pad_reg.each():
                if polygon.is_box():
                    openings.insert(polygon.bbox())
            self.assertEqual(openings.count(), 56)
            self.assertTrue((expected ^ openings).is_empty())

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


IO_LIBRARY = (
    # The foundry .SUBCKT headers of the cells the ring places; the PDK is
    # not installed where these tests run.
    ".SUBCKT gf180mcu_fd_io__asig_5p0 ASIG5V DVDD DVSS VDD VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__bi_24t A CS DVDD DVSS IE OE PAD PD PU SL VDD VSS Y\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__brk2 VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__brk5 VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__cor DVDD DVSS VDD VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__dvdd DVDD DVSS VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__dvss DVDD DVSS VDD\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__fill1 DVDD DVSS VDD VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__fill5 DVDD DVSS VDD VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__fill10 DVDD DVSS VDD VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__fillnc DVDD DVSS VDD VSS\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__in_c DVDD DVSS PAD PD PU VDD VSS Y\n.ENDS\n"
    ".SUBCKT gf180mcu_fd_io__in_s DVDD DVSS PAD PD PU VDD VSS Y\n.ENDS\n"
)
CTRL_VERILOG = ROOT / "layout/variant-2x2/efuse_otp_ctrl.asbuilt.v"
ARRAY_NETLIST = ROOT / "design/variant-2x2/efuse_otp_array.spice"


class ReferenceNetlistTests(unittest.TestCase):
    """The populated die-level reference layout/die-top.sh compares against."""

    def setUp(self):
        self.pinmap = gdt.load_pinmap(PINMAP_PATH)
        self.stubs = gdt.reference_pins(
            self.pinmap,
            IO_LIBRARY,
            CTRL_VERILOG.read_text(),
            ARRAY_NETLIST.read_text(),
        )

    def test_port_list_readers(self):
        self.assertEqual(
            gdt.verilog_ports(
                "module m (a, b, c);\n input a;\n output [3:0] b;\n inout c;\nendmodule",
                "m",
            ),
            ["a", "b[3]", "b[2]", "b[1]", "b[0]", "c"],
        )
        with self.assertRaisesRegex(ValueError, "missing gate-level module"):
            gdt.verilog_ports("module x();\nendmodule", "m")
        self.assertEqual(
            gdt.commented_subckt_pins("**.subckt t\n*+ a,b c\n*.ipin a\n**.ends", "t"),
            ["a", "b", "c"],
        )
        with self.assertRaisesRegex(ValueError, "missing commented subcircuit header"):
            gdt.commented_subckt_pins(".subckt t a\n.ends", "t")
        self.assertEqual(
            gdt.array_probe_pins(["row_sel[1]", "row_sel[0]", "col_sel[2]", "vss"]),
            ["bl[0]", "bl[1]", "bl[2]", "wl[0]", "wl[1]", "sbl"],
        )
        with self.assertRaisesRegex(ValueError, "no col_sel"):
            gdt.array_probe_pins(["row_sel[0]"])
        self.assertEqual(
            gdt.subckt_pins(".SUBCKT a X Y\n...\n.ENDS\n.subckt b Z\n", "b"), ["Z"]
        )
        with self.assertRaisesRegex(ValueError, "missing foundry subcircuit"):
            gdt.subckt_pins(".SUBCKT b Z\n", "a")

    def test_stubs_carry_each_cells_declared_pins(self):
        self.assertEqual(
            self.stubs["efuse_otp_ctrl"],
            [
                "VDD",
                "VSS",
                "busy",
                "clk",
                "dout",
                "prog_en",
                "prog_strobe",
                "rd_en",
                "rst",
                "sense_en",
                "sense_in",
                "addr[1]",
                "addr[0]",
                "col_sel[1]",
                "col_sel[0]",
                "row_sel[1]",
                "row_sel[0]",
            ],
        )
        self.assertEqual(
            self.stubs["efuse_otp_array"],
            [
                "row_sel[1]",
                "row_sel[0]",
                "col_sel[1]",
                "col_sel[0]",
                "prog_strobe",
                "sense_en",
                "clk",
                "sense_out",
                "vdd33",
                "vprog",
                "vss",
                "bl[0]",
                "bl[1]",
                "wl[0]",
                "wl[1]",
                "sbl",
            ],
        )
        self.assertEqual(self.stubs["gf180mcu_fd_io__dvdd"], ["DVDD", "DVSS", "VSS"])
        self.assertEqual(len(self.stubs), 15)

    def test_ring_plan_is_the_ring_the_committed_die_places(self):
        plan = gdt.ring_cell_plan(self.pinmap)
        ly = kdb.Layout()
        ly.read(str(ROOT / "layout/die_top.gds"))
        placed = [
            inst.cell.name
            for inst in ly.top_cell().each_inst()
            if inst.cell.name.startswith("gf180mcu_fd_io__")
        ]
        self.assertEqual(len(plan), 423)
        self.assertCountEqual([cell for _, cell in plan], placed)
        self.assertEqual(len(dict(plan)), len(plan))
        cells = dict(plan)
        self.assertEqual(
            [name for name, cell in plan if cell in gdt.ALLOWED_PAD_CELLS][:3],
            ["south_0", "south_1", "south_2"],
        )
        self.assertEqual(cells["north_5"], "gf180mcu_fd_io__dvdd")
        self.assertEqual(
            [cells[name] for name in ("north_brk0", "north_brk1")],
            ["gf180mcu_fd_io__brk2", "gf180mcu_fd_io__brk5"],
        )
        self.assertEqual(sum(cell == "gf180mcu_fd_io__cor" for _, cell in plan), 4)
        self.assertEqual(
            sum(cell.startswith("gf180mcu_fd_io__fill") for _, cell in plan), 361
        )

    def test_rails_island_pads_ties_and_macros_follow_the_pin_map(self):
        intent = gdt.reference_intent(self.pinmap, self.stubs)
        self.assertEqual(len(intent), 425)
        for name, (cell, nets) in intent.items():
            if cell.startswith("gf180mcu_fd_io__") and name != "north_5":
                for pin, net in nets.items():
                    if pin in gdt.IO_RAIL_NETS:
                        self.assertEqual(net, gdt.IO_RAIL_NETS[pin], f"{name}.{pin}")
        self.assertEqual(
            intent["north_5"],
            ("gf180mcu_fd_io__dvdd", {"DVDD": "vprog", "DVSS": "vss", "VSS": "vss"}),
        )
        self.assertEqual(
            intent["south_0"][1],
            {
                "DVDD": "vdd33",
                "DVSS": "vss",
                "PAD": "clk_bond",
                "PD": "vss",
                "PU": "vss",
                "VDD": "vdd33",
                "VSS": "vss",
                "Y": "clk",
            },
        )
        self.assertEqual(
            intent["south_4"][1],
            {
                "A": "dout",
                "CS": "vss",
                "DVDD": "vdd33",
                "DVSS": "vss",
                "IE": "vss",
                "OE": "vdd33",
                "PAD": "dout_bond",
                "PD": "vss",
                "PU": "vss",
                "SL": "vss",
                "VDD": "vdd33",
                "VSS": "vss",
                "Y": "nc_south_4_Y",
            },
        )
        slots = {
            slot["slot"]: f"{edge}_{idx}"
            for edge, entries in self.pinmap["ring_slots"].items()
            for idx, slot in enumerate(entries)
        }
        for pad in self.pinmap["assigned_pads"]:
            if pad["group"] == "supply":
                for shared in (pad["ring_slot"], *pad.get("shared_ring_slots", [])):
                    self.assertEqual(
                        intent[slots[shared]][1][pad["pad_pin"]], pad["net"], shared
                    )
        self.assertEqual(
            intent["efuse_otp_ctrl"][1],
            {
                "VDD": "vdd33",
                "VSS": "vss",
                "addr[0]": "addr[0]",
                "addr[1]": "addr[1]",
                "busy": "busy",
                "clk": "clk",
                "col_sel[0]": "col_sel[0]",
                "col_sel[1]": "col_sel[1]",
                "dout": "dout",
                "prog_en": "prog_en",
                "prog_strobe": "prog_strobe",
                "rd_en": "rd_en",
                "row_sel[0]": "row_sel[0]",
                "row_sel[1]": "row_sel[1]",
                "rst": "rst",
                "sense_en": "sense_en",
                "sense_in": "sense_out",
            },
        )
        self.assertEqual(
            intent["efuse_otp_array"][1],
            {
                "row_sel[1]": "row_sel[1]",
                "row_sel[0]": "row_sel[0]",
                "col_sel[1]": "col_sel[1]",
                "col_sel[0]": "col_sel[0]",
                "prog_strobe": "prog_strobe",
                "sense_en": "sense_en",
                "clk": "clk",
                "sense_out": "sense_out",
                "vdd33": "vdd33",
                "vprog": "vprog",
                "vss": "vss",
                "bl[0]": "nc_efuse_otp_array_bl[0]",
                "bl[1]": "nc_efuse_otp_array_bl[1]",
                "wl[0]": "nc_efuse_otp_array_wl[0]",
                "wl[1]": "nc_efuse_otp_array_wl[1]",
                "sbl": "nc_efuse_otp_array_sbl",
            },
        )

    def test_an_open_pin_gets_a_net_no_other_pin_shares(self):
        intent = gdt.reference_intent(self.pinmap, self.stubs)
        open_nets = [
            net
            for _, nets in intent.values()
            for net in nets.values()
            if net.startswith("nc_")
        ]
        self.assertEqual(len(open_nets), len(set(open_nets)))
        self.assertEqual(intent["east_0"][1]["A"], "nc_east_0_A")
        unused = intent["east_0"][1]
        self.assertEqual(
            {pin: net for pin, net in unused.items() if not net.startswith("nc_")},
            {"DVDD": "vdd33", "DVSS": "vss", "VDD": "vdd33", "VSS": "vss"},
        )

    def test_a_pin_map_entry_naming_an_undeclared_pin_is_refused(self):
        for mutate, message in (
            (
                lambda p: p["assigned_pads"][0].update(core_pin="Z"),
                r"does not declare: \['Z'\]",
            ),
            (
                lambda p: p["assigned_pads"][0]["tie_offs"].update(PU="VDX"),
                "unknown rail 'VDX'",
            ),
            (
                lambda p: p["assigned_pads"][0]["core_targets"].append(
                    "efuse_otp_ctrl/clock"
                ),
                r"undeclared pins \['clock'\]",
            ),
        ):
            pinmap = copy.deepcopy(self.pinmap)
            mutate(pinmap)
            with self.assertRaisesRegex(ValueError, message):
                gdt.reference_intent(pinmap, self.stubs)

    def test_written_reference_is_every_instance_and_its_stubs(self):
        intent = gdt.reference_intent(self.pinmap, self.stubs)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "die_top.spice"
            library = Path(tmp) / "io.spice"
            library.write_text(IO_LIBRARY)
            gdt.write_top_spice(self.pinmap, out, library, CTRL_VERILOG, ARRAY_NETLIST)
            text = out.read_text()
            gdt.write_top_spice(self.pinmap, out, library, CTRL_VERILOG, ARRAY_NETLIST)
            self.assertEqual(text, out.read_text())
        lines = [
            line for line in text.splitlines() if line and not line.startswith("*")
        ]
        self.assertEqual(lines[0], ".subckt die_top")
        self.assertEqual(lines[1 + len(intent)], ".ends")
        calls = [line.split() for line in lines[1 : 1 + len(intent)]]
        self.assertEqual([call[0][1:] for call in calls], list(intent))
        self.assertEqual(
            [call[1:] for call in calls],
            [
                [nets[pin] for pin in self.stubs[cell]] + [cell]
                for cell, nets in intent.values()
            ],
        )
        stubs = [
            line.split()[1]
            for line in lines[len(intent) + 2 :]
            if line.startswith(".subckt ")
        ]
        self.assertCountEqual(stubs, list(self.stubs))
        for cell, pins in self.stubs.items():
            self.assertIn(f".subckt {cell} {' '.join(pins)}", lines)
        self.assertIn("* south[0] clk_pad: clk", text)
        self.assertIn("* north[5] analog[0].pad: vprog", text)


class PerimeterTests(unittest.TestCase):
    """Seal ring, CoB ID cells and golden mask on the committed stream."""

    def setUp(self):
        self.pinmap = gdt.load_pinmap(PINMAP_PATH)
        self.ly = kdb.Layout()
        self.ly.read(str(ROOT / "layout/die_top.gds"))
        self.top = self.ly.top_cell()

    def instance(self, name):
        (inst,) = [i for i in self.top.each_inst() if i.cell.name == name]
        return inst

    def test_seal_ring_spans_the_slot_as_one_closed_band(self):
        ring = gdt.check_seal_ring(self.ly, self.top, self.pinmap)
        self.assertEqual(ring["bbox_um"], [0.0, 0.0, 1936.0, 2531.0])
        self.assertEqual(ring["inside_bbox_um"], [16.0, 16.0, 1920.0, 2515.0])
        self.assertEqual(ring["guard_ring_area_um2"], 141758.0)
        self.assertEqual(ring["via_cuts"], RING_VIA_CUTS)
        self.assertEqual(gdt._region(self.top, (37, 0)).count(), 57)

    def test_seal_ring_check_rejects_a_duplicated_shifted_or_thinned_ring(self):
        name = self.pinmap["seal_ring"]["cell"]
        cell = self.instance(name).cell_index
        duplicate = self.top.insert(kdb.CellInstArray(cell, kdb.Trans()))
        with self.assertRaisesRegex(ValueError, "instantiated 2 times"):
            gdt.check_seal_ring(self.ly, self.top, self.pinmap)
        self.top.erase(duplicate)
        self.top.erase(self.instance(name))
        self.top.insert(
            kdb.CellInstArray(cell, kdb.Trans(0, False, kdb.Point(1000, 0)))
        )
        with self.assertRaisesRegex(ValueError, "does not span the slot"):
            gdt.check_seal_ring(self.ly, self.top, self.pinmap)
        self.top.erase(self.instance(name))
        self.top.insert(kdb.CellInstArray(cell, kdb.Trans()))
        # A via array lost on the way into the die leaves band and marker intact.
        contacts = self.ly.layer(33, 0)
        (cut_cell,) = [
            c
            for c in self.ly.each_cell()
            if c.name.startswith("cont_via") and c.shapes(contacts).size()
        ][:1]
        cut_cell.shapes(contacts).clear()
        with self.assertRaisesRegex(ValueError, "layers differ"):
            gdt.check_seal_ring(self.ly, self.top, self.pinmap)

    def test_seal_ring_stream_must_be_the_ring_alone_at_the_slot_size(self):
        ly = kdb.Layout()
        ly.dbu = 0.001
        ring = ly.create_cell(self.pinmap["seal_ring"]["cell"])
        ring.shapes(ly.layer(0, 0)).insert(kdb.Box(0, 0, 1936000, 2531000))
        gdt.check_seal_ring_stream(ly, self.pinmap)
        stray = ly.create_cell("sealring_edge")
        with self.assertRaisesRegex(ValueError, "top cells"):
            gdt.check_seal_ring_stream(ly, self.pinmap)
        ly.delete_cell(stray.cell_index())
        ring.shapes(ly.layer(0, 0)).clear()
        ring.shapes(ly.layer(0, 0)).insert(kdb.Box(0, 0, 1935000, 2531000))
        with self.assertRaisesRegex(ValueError, "does not match the slot"):
            gdt.check_seal_ring_stream(ly, self.pinmap)

    def test_id_cells_sit_at_the_precheck_boxes_and_a_shift_is_rejected(self):
        cells = gdt.check_id_cells(self.ly, self.top, self.pinmap)
        self.assertEqual(
            {name: cell["bbox_um"] for name, cell in cells.items()}, ID_CELL_BOXES
        )
        self.assertEqual(
            {name: cell["orientation"] for name, cell in cells.items()},
            {
                "gf180mcu_ws_ip__qrcode_id": "N",
                "gf180mcu_ws_ip__shuttle_id": "E",
                "gf180mcu_ws_ip__project_id": "N",
                "gf180mcu_ws_ip__marker": "N",
            },
        )
        # generate_id.py sizes the inserted content against each cell's own box.
        for name, size in (
            ("gf180mcu_ws_ip__qrcode_id", (142.8, 142.8)),
            ("gf180mcu_ws_ip__shuttle_id", (195.5, 59.5)),
            ("gf180mcu_ws_ip__project_id", (195.5, 59.5)),
            ("gf180mcu_ws_ip__marker", (245.0, 245.0)),
        ):
            box = self.ly.cell(name).dbbox()
            self.assertEqual((box.width(), box.height()), size, name)
        qrcode = self.instance("gf180mcu_ws_ip__qrcode_id")
        cell = qrcode.cell_index
        self.top.erase(qrcode)
        self.top.insert(
            kdb.CellInstArray(cell, kdb.Trans(0, False, kdb.Point(26001, 26000)))
        )
        with self.assertRaisesRegex(ValueError, "qrcode_id sits at"):
            gdt.check_id_cells(self.ly, self.top, self.pinmap)
        self.top.erase(self.instance("gf180mcu_ws_ip__qrcode_id"))
        with self.assertRaisesRegex(ValueError, "instantiated 0 times"):
            gdt.check_id_cells(self.ly, self.top, self.pinmap)

    def test_pad_mask_xor_is_empty_and_a_lost_perimeter_or_pad_fails_it(self):
        mask = gdt.check_pad_mask(self.ly, self.top, self.pinmap, WS_DIR)
        self.assertEqual(mask["xor_um2"], 0.0)
        self.assertEqual((mask["mask_polygons"], mask["bond_openings"]), (57, 56))
        self.assertEqual(mask["perimeter_opening_um2"], 79736.0)
        self.assertEqual(mask["perimeter_bbox_um"], [3.0, 3.0, 1933.0, 2528.0])
        # The curation's control: all 56 openings intact, only the perimeter gone.
        self.top.erase(self.instance(self.pinmap["seal_ring"]["cell"]))
        with self.assertRaisesRegex(
            ValueError, r"79736\.0 um\^2 missing, 0\.0 um\^2 extra"
        ):
            gdt.check_pad_mask(self.ly, self.top, self.pinmap, WS_DIR)
        # One 60 x 60 um bond opening gone adds its hole to the XOR.
        self.top.erase(self.instance("gf180mcu_fd_io__in_s"))
        with self.assertRaisesRegex(ValueError, r"83336\.0 um\^2 missing"):
            gdt.check_pad_mask(self.ly, self.top, self.pinmap, WS_DIR)

    @unittest.skipUnless(pdk_pymacros(), "pinned PDK tree is not installed")
    def test_pinned_pdk_generator_redraws_the_committed_seal_ring(self):
        built = gdt.build_seal_ring(self.pinmap, pdk_pymacros())
        self.assertEqual([c.name for c in built.top_cells()], ["sealring"])
        self.assertTrue(
            gdt.same_geometry(
                built, built.top_cell(), self.ly, self.ly.cell("sealring")
            )
        )
        # The cuts stay array instances: the flat generator form has ~305k shapes.
        shapes = sum(
            c.shapes(li).size()
            for c in built.each_cell()
            for li in built.layer_indexes()
        )
        self.assertLess(shapes, 100)


class PadPlateTests(unittest.TestCase):
    """The foundry bond pad's rail slots (CUP.3) and the die plates closing them."""

    def setUp(self):
        self.pinmap = gdt.load_pinmap(PINMAP_PATH)
        self.ly = kdb.Layout()
        self.ly.read(str(ROOT / "layout/die_top.gds"))
        self.top = self.ly.top_cell()
        self.placed = gdt.routing.instances(self.top, self.pinmap)
        self.pads = [
            self.placed[entry["slot"]]
            for entries in self.pinmap["ring_slots"].values()
            for entry in entries
        ]

    def own(self, cell, ld, trans):
        """A cell's own merged shapes on GDS layer ld, transformed to the die."""
        region = kdb.Region(cell.begin_shapes_rec(self.ly.layer(*ld))).merged()
        return region.transformed(trans)

    def test_the_foundry_pad_leaves_cup3_slots_under_every_opening(self):
        self.assertEqual(len(self.pads), 56)
        self.assertEqual({i.cell.name for i in self.pads}, set(gdt.ALLOWED_PAD_CELLS))
        for inst in self.pads:
            opening = self.own(inst.cell, gdt.PAD_OPENING, inst.trans)
            self.assertEqual(opening.count(), 1)
            plate = inst.trans * gdt.pad_plate(inst.cell)
            self.assertTrue(opening.bbox().enlarged(1000, 1000).inside(plate))
            for ld in gdt.PAD_PLATE_METALS:
                rails = self.own(inst.cell, ld, inst.trans)
                pieces = sorted(
                    round(min(p.bbox().width(), p.bbox().height()) * self.ly.dbu, 3)
                    for p in (opening - rails).each()
                )
                self.assertEqual(pieces, PAD_OPEN_PIECES_UM, (inst.cell.name, ld))
            self.assertEqual(gdt.pad_slots(inst.cell), PAD_SLOTS)

    def test_the_die_closes_every_slot_and_the_report_says_so(self):
        rows = gdt.check_pad_plates(self.ly, self.top, self.pinmap)
        self.assertEqual(rows, PAD_PLATES)
        report = json.loads((ROOT / "layout/die_top.report.json").read_text())
        self.assertEqual(report["pad_plates"], rows)
        shapes = list(gdt.pad_plate_shapes(self.ly, self.top, self.pinmap))
        self.assertEqual(len(shapes), 56 * len(gdt.PAD_PLATE_METALS))
        for slot, _, shape in shapes:
            inst = self.placed[slot]
            self.assertEqual(shape.box, inst.trans * gdt.pad_plate(inst.cell))

    def test_a_plate_is_its_foundry_footprint_and_nothing_more(self):
        for inst in self.pads:
            plate = kdb.Region(inst.trans * gdt.pad_plate(inst.cell))
            self.assertTrue((plate - kdb.Region(inst.bbox())).is_empty())
            for ld in gdt.PAD_PLATE_METALS:
                footprint = self.own(inst.cell, ld, inst.trans) & plate
                self.assertEqual(footprint.bbox(), plate.bbox())

    def test_an_unplated_pad_fails_the_check_whether_solid_or_not(self):
        shapes = list(gdt.pad_plate_shapes(self.ly, self.top, self.pinmap))
        slot, ld, shape = shapes[0]
        layer = self.ly.layer(*ld)
        saved = shape.box
        shape.delete()
        with self.assertRaisesRegex(
            ValueError, rf"{re.escape(slot)}: GDS layer {ld[0]}/{ld[1]} is not solid"
        ):
            gdt.check_pad_plates(self.ly, self.top, self.pinmap)
        # Solid again, but plated inside the foundry cell: not the die's doing.
        inst = self.placed[slot]
        in_cell = inst.cell.shapes(layer).insert(gdt.pad_plate(inst.cell))
        with self.assertRaisesRegex(
            ValueError, rf"{re.escape(slot)}: the die does not draw"
        ):
            gdt.check_pad_plates(self.ly, self.top, self.pinmap)
        in_cell.delete()
        self.top.shapes(layer).insert(saved)
        gdt.check_pad_plates(self.ly, self.top, self.pinmap)

    def test_without_its_plates_no_pad_passes(self):
        shapes = list(gdt.pad_plate_shapes(self.ly, self.top, self.pinmap))
        for _, _, shape in shapes:
            shape.delete()
        with self.assertRaisesRegex(ValueError, "is not solid across its bond pad"):
            gdt.check_pad_plates(self.ly, self.top, self.pinmap)

    def test_pad_plate_wants_one_opening_inside_one_box_with_room_to_spare(self):
        ly = kdb.Layout()
        ly.dbu = 0.001
        cell = ly.create_cell("pad")
        opening = kdb.Box(2000, 2000, 62000, 62000)
        plate = kdb.Box(-2000, 0, 66000, 65325)
        cell.shapes(ly.layer(*gdt.PAD_OPENING)).insert(opening)
        with self.assertRaisesRegex(ValueError, "pad: its bond opening does not sit"):
            gdt.pad_plate(cell)
        thin = cell.shapes(ly.layer(*gdt.PAD_PLATE)).insert(opening.enlarged(500, 500))
        with self.assertRaisesRegex(ValueError, "1.0 um or more inside one box"):
            gdt.pad_plate(cell)
        thin.delete()
        cell.shapes(ly.layer(*gdt.PAD_PLATE)).insert(plate)
        self.assertEqual(gdt.pad_plate(cell), plate)
        opening_layer = ly.layer(*gdt.PAD_OPENING)
        second = cell.shapes(opening_layer).insert(kdb.Box(0, 0, 1000, 1000))
        with self.assertRaisesRegex(ValueError, "pad: its bond opening does not sit"):
            gdt.pad_plate(cell)
        second.delete()
        # The seal ring's glass opening is a frame under a ring, not a bond pad.
        ring = self.ly.cell(self.pinmap["seal_ring"]["cell"])
        with self.assertRaisesRegex(ValueError, "sealring: its bond opening"):
            gdt.pad_plate(ring)


class DieFillTests(unittest.TestCase):
    """Die-level dummy fill on the committed stream: floors, extent and spacing."""

    def setUp(self):
        self.pinmap = gdt.load_pinmap(PINMAP_PATH)
        self.ly = kdb.Layout()
        self.ly.read(str(ROOT / "layout/die_top.gds"))
        self.top = self.ly.top_cell()
        (inst,) = [i for i in self.top.each_inst() if i.cell.name == gdt.DIE_FILL_CELL]
        self.inst, self.cell = inst, inst.cell

    def layer(self, name):
        return tuple(map(int, name.split("/")))

    def dummy(self, name):
        return kdb.Region(self.cell.shapes(self.ly.layer(*self.layer(name)))).merged()

    def test_floors_hold_match_the_report_and_fail_once_the_fill_is_gone(self):
        rows = gdt.check_die_density(self.ly, self.top, self.pinmap)
        report = json.loads((ROOT / "layout/die_top.report.json").read_text())
        self.assertEqual(report["die_fill"]["density"], rows)
        self.assertEqual(
            [row["name"] for row in rows if row["die_fill_pct"]],
            ["COMP", "Poly2", "Metal1", "Metal2"],
        )
        for row in rows:
            self.assertGreaterEqual(row["total_pct"], row["floor_pct"], row["name"])
            if row["ceiling_pct"] is not None:
                self.assertLessEqual(row["total_pct"], row["ceiling_pct"])
        without = {row["name"]: row["total_pct"] - row["die_fill_pct"] for row in rows}
        self.assertLess(without["Metal1"], 30)
        self.assertLess(without["Poly2"], 14)
        # Without the fill the stream misses its floors again; PL.8 is checked first.
        self.top.erase(self.inst)
        with self.assertRaisesRegex(ValueError, "PL.8: Poly2 covers"):
            gdt.check_die_density(self.ly, self.top, self.pinmap)
        self.ly.delete_cell(self.cell.cell_index())
        with self.assertRaisesRegex(ValueError, "missing die fill cell"):
            gdt.check_die_density(self.ly, self.top, self.pinmap)

    def test_fill_stays_in_the_core_clear_of_macros_and_fuses(self):
        cfg = self.pinmap["die_fill"]
        drawn = sorted(
            f"{self.ly.get_info(li).layer}/{self.ly.get_info(li).datatype}"
            for li in self.ly.layer_indexes()
            if self.cell.shapes(li).size()
        )
        self.assertEqual(drawn, sorted(cfg["layers"]))
        self.assertTrue(all(layer.endswith("/4") for layer in drawn))
        extent = kdb.Region(kdb.Box(*map(gdt._dbu, cfg["extent_um"])))
        everything = kdb.Region()
        for name in cfg["layers"]:
            region = self.dummy(name)
            self.assertTrue((region - extent).is_empty(), name)
            self.assertTrue(all(p.is_box() for p in region.each()), name)
            everything += region
        margin = round(gdt.DIE_FILL_MACRO_MARGIN_UM / self.ly.dbu)
        for name, macro in self.pinmap["macros"].items():
            box = kdb.Box(*map(gdt._dbu, macro["expected_bbox_um"]))
            self.assertTrue(
                (everything & kdb.Region(box).sized(margin)).is_empty(), name
            )
        # The array's four fuses mark themselves on both eFuse layers.
        for ld in ((125, 5), (80, 5)):
            self.assertEqual(gdt._region(self.top, ld).count(), 4)
        fuse = kdb.Region()
        for ld in gdt.fill_partitions.FUSE_MARKS:
            fuse += gdt._region(self.top, ld)
        keep = round(gdt.fill_partitions.FUSE_KEEPOUT_UM / self.ly.dbu)
        self.assertTrue((everything & fuse.sized(keep)).is_empty())

    def test_fill_keeps_the_decks_spacing_to_circuit_layers_and_other_fill(self):
        fp = gdt.fill_partitions
        comp, poly2 = self.dummy("22/4"), self.dummy("30/4")
        m1, m2 = self.dummy("34/4"), self.dummy("36/4")
        dbu = self.ly.dbu
        core = kdb.Region(
            kdb.Box(*map(gdt._dbu, self.pinmap["geometry_um"]["core_area"]))
        )
        # DPF.1: every poly2 dummy polygon covers a comp dummy polygon.
        self.assertTrue(poly2.not_covering(comp).is_empty())
        # (fill, circuit layer, deck space): DCF.4/5/6a, DPF.4/5/6a, DM.1.3, DM.2.3.
        # The fill lies in the core, so only circuit geometry within the core
        # plus the space can be closer than the space.
        for fill, ld, um in (
            (comp, fp.COMP, 3.5),
            (comp, fp.POLY2, 1.5),
            (comp, (21, 0), 1.3),
            (poly2, fp.COMP, 3.2),
            (poly2, fp.POLY2, 5.0),
            (poly2, (21, 0), 1.0),
            (m1, fp.METALS[1], fp.METAL_SPACE_UM),
            (m2, fp.METALS[2], fp.METAL_SPACE_UM),
        ):
            space = round(um / dbu)
            circuit = gdt._region(self.top, ld) & core.sized(space)
            self.assertTrue(fill.separation_check(circuit, space).is_empty(), (ld, um))
        # Dummy to dummy, within the fill and to the macros' own fill:
        # DCF.2b 1.9, DPF.2b 1.1, DM.n.2b 0.98.
        for fill, ld, um in (
            (comp, fp.COMP_DUMMY, 1.9),
            (poly2, fp.POLY2_DUMMY, 1.1),
            (m1, fp.METAL_DUMMY[1], 0.98),
            (m2, fp.METAL_DUMMY[2], 0.98),
        ):
            space = round(um / dbu)
            self.assertTrue(fill.space_check(space).is_empty(), (ld, um))
            others = gdt._region(self.top, ld) - fill
            self.assertFalse(others.is_empty(), ld)
            self.assertTrue(fill.separation_check(others, space).is_empty(), ld)


if __name__ == "__main__":
    unittest.main()
