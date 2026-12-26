#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Hermetic unit tests for `layout/export_macro_views.py` (no PDK or OpenROAD required)."""

import os
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import export_macro_views as emv  # noqa: E402
import klayout.db as kdb  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class ExportMacroViewsTest(unittest.TestCase):
    def test_parse_and_convert_spice_8x8_and_32x8(self):
        for rel, exp_rows, exp_cols in [
            ("design/variant-8x8/efuse_otp_array.spice", 8, 8),
            ("design/efuse_otp_array.spice", 32, 8),
        ]:
            sp = ROOT / rel
            rows, cols = emv.parse_array_shape(sp)
            self.assertEqual((rows, cols), (exp_rows, exp_cols))
            cdl = emv.convert_xschem_to_cdl_lvs_spice(sp, rows, cols)
            self.assertIn(f".subckt efuse_otp_array row_sel[{rows - 1}]", cdl)
            self.assertIn("prog_strobe sense_en clk sense_out VDD VPROG VSS", cdl)
            self.assertIn("Rf bl n efuse R=200", cdl)
            self.assertIn("Msel n wl vss vss nfet_06v0 L=0.7u W=60u", cdl)
            # Multi-unit column driver PMOS (m=3) expands to 3 explicit devices
            self.assertIn("Mdrv_0 bl pg vprog vprog pfet_06v0 L=0.55u W=100u", cdl)
            self.assertIn("Mdrv_2 bl pg vprog vprog pfet_06v0 L=0.55u W=100u", cdl)

    def test_verilog_and_liberty_views(self):
        v_txt = emv.render_verilog(8, 8)
        self.assertIn("input  wire [7:0]       row_sel", v_txt)
        self.assertIn("input  wire [7:0]       col_sel", v_txt)
        self.assertIn("inout  wire              VPROG", v_txt)

        lib_txt = emv.render_liberty(8, 8, 363612.928)
        self.assertIn('pg_pin ("VDD")', lib_txt)
        self.assertIn('pg_pin ("VSS")', lib_txt)
        self.assertIn('pin ("VPROG")', lib_txt)
        self.assertIn("bit_width : 8;", lib_txt)

    def test_lef_obs_excludes_pin_ports(self):
        ly = kdb.Layout()
        ly.dbu = 0.001
        top = ly.create_cell(emv.MACRO)
        pins = [
            {
                "name": "row_sel[0]",
                "direction": "INPUT",
                "use": "SIGNAL",
                "ports": [("Metal3", (0.0, 10.0, 3.2, 11.12))],
                "antenna_gate_um2": 3.64,
                "antenna_diff_um2": 0.0,
            },
            {
                "name": "VDD",
                "direction": "INOUT",
                "use": "POWER",
                "ports": [("Metal4", (50.0, 8.0, 55.0, 90.0))],
                "antenna_gate_um2": 0.0,
                "antenna_diff_um2": 0.0,
            },
        ]
        lef = emv.render_lef(ly, top, 60.0, 100.0, pins)
        self.assertIn("CLASS BLOCK ;", lef)
        self.assertIn("SIZE 60.000 BY 100.000 ;", lef)
        # Verify Metal3 OBS rectangles never overlap the Metal3 PIN rectangle
        obs_section = lef.split("  OBS\n", 1)[1]
        m3_obs_block = obs_section.split("    LAYER Metal3 ;\n", 1)[1].split("    LAYER ", 1)[0]
        pin_box = kdb.DBox(0.0, 10.0, 3.2, 11.12).to_itype(0.001)
        obs_reg = kdb.Region()
        for x0, y0, x1, y1 in re.findall(r"RECT\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", m3_obs_block):
            obs_reg.insert(kdb.DBox(float(x0), float(y0), float(x1), float(y1)).to_itype(0.001))
        self.assertTrue((obs_reg & kdb.Region(pin_box)).is_empty(), "LEF OBS overlapped Metal3 PIN port")

        # Verify POWER/GROUND pin ports have exact 0.000 um OBS halo (exact complement = port box)
        m4_obs_block = obs_section.split("    LAYER Metal4 ;\n", 1)[1].split("    LAYER ", 1)[0]
        m4_obs_reg = kdb.Region()
        for x0, y0, x1, y1 in re.findall(r"RECT\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", m4_obs_block):
            m4_obs_reg.insert(kdb.DBox(float(x0), float(y0), float(x1), float(y1)).to_itype(0.001))
        full_reg = kdb.Region(kdb.DBox(0.0, 0.0, 60.0, 100.0).to_itype(0.001))
        m4_open = full_reg - m4_obs_reg
        exp_m4_open = kdb.Region(kdb.DBox(50.0, 8.0, 55.0, 90.0).to_itype(0.001))
        self.assertTrue((m4_open ^ exp_m4_open).is_empty())

    def test_committed_macro_packages_pmndmy_and_pg_port_invariants(self):
        for pkg_rel, exp_fuses in [
            ("layout/variant-8x8/macro", 64),
            ("layout/macro-32x8", 256),
        ]:
            pkg_dir = ROOT / pkg_rel
            ly = kdb.Layout()
            ly.read(str(pkg_dir / "efuse_otp_array.gds"))
            top = ly.cell(emv.MACRO)
            dbu = ly.dbu

            # 1. Every PLFUSE (125/5) is covered by PMNDMY (152/5) with DE.2 >= 0.80 um,
            #    DMn.8 >= 6.0 um to Metal1..5_Dummy, DPF.19 >= 8.0 um to Poly2_Dummy, DPF.1 == 0,
            #    and zero Magic-DRC-hostile Metal*_blk (34..81/5) shapes.
            plfuse = kdb.Region(top.begin_shapes_rec(ly.layer(125, 5)))
            pmndmy = kdb.Region(top.begin_shapes_rec(ly.layer(152, 5)))
            self.assertEqual(plfuse.count(), exp_fuses)
            self.assertEqual(pmndmy.count(), exp_fuses)
            self.assertTrue((plfuse - pmndmy).is_empty(), f"{pkg_rel}: PLFUSE not covered by PMNDMY")
            self.assertEqual(pmndmy.width_check(round(0.800 / dbu), True).count(), 0, f"{pkg_rel}: DE.2 violation")
            for mnum in emv.DUMMY_METALS:
                li_blk = ly.find_layer(mnum, 5)
                if li_blk is not None:
                    self.assertTrue(kdb.Region(top.begin_shapes_rec(li_blk)).is_empty())
                mdum = kdb.Region(top.begin_shapes_rec(ly.layer(mnum, 4)))
                self.assertEqual(mdum.separation_check(pmndmy, round(6.000 / dbu), True).count(), 0)
            p2dum = kdb.Region(top.begin_shapes_rec(ly.layer(30, 4)))
            cdum = kdb.Region(top.begin_shapes_rec(ly.layer(22, 4)))
            self.assertEqual(p2dum.separation_check(pmndmy, round(8.000 / dbu), True).count(), 0)
            self.assertEqual(p2dum.not_covering(cdum).count(), 0)

            # 2. Every VDD/VSS LEF PORT strip has minor width <= 1.600 um (< 1.860 um V4.2b 4x4 threshold)
            #    and >= 5.000 um separation from every internal Via4 cut in the macro GDS.
            v4_internal = kdb.Region(top.begin_shapes_rec(ly.layer(41, 0)))
            lef_txt = (pkg_dir / "efuse_otp_array.lef").read_text()
            for pg_name in ("VDD", "VSS"):
                m = re.search(rf"  PIN {pg_name}\n(.*?)  END {pg_name}\n", lef_txt, re.S)
                self.assertIsNotNone(m)
                rects = [
                    tuple(float(v) for v in r)
                    for r in re.findall(r"RECT\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", m.group(1))
                ]
                self.assertEqual(len(rects), 2)
                for x0, y0, x1, y1 in rects:
                    minor = round(min(x1 - x0, y1 - y0), 3)
                    major = round(max(x1 - x0, y1 - y0), 3)
                    self.assertLessEqual(minor, 1.600)
                    self.assertGreater(major, 100.0)
                    port_reg = kdb.Region(kdb.DBox(x0, y0, x1, y1).to_itype(dbu))
                    self.assertTrue(
                        v4_internal.interacting(port_reg.sized(round(5.000 / dbu))).is_empty(),
                        f"{pkg_rel} {pg_name} PORT {x0},{y0}..{x1},{y1} within 5 um of internal Via4",
                    )

    def test_passivation_layer_refused_in_macro_package(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ly = kdb.Layout()
            ly.dbu = 0.001
            c = ly.create_cell(emv.MACRO)
            c.shapes(ly.layer(37, 0)).insert(kdb.DBox(0, 0, 10, 10).to_itype(0.001))
            bad_gds = td_path / "bad.gds"
            ly.write(str(bad_gds))
            with self.assertRaisesRegex(RuntimeError, "37/0"):
                emv.build_macro_package(
                    bad_gds,
                    ROOT / "design" / "variant-8x8" / "efuse_otp_array.spice",
                    td_path / "out",
                )

    def test_wrong_pitch_in_individual_references_refused_in_macro_package(self):
        # Preserve the stream's original routing and instance count, but
        # replace the affected array with individual, wrongly spaced SREFs.
        for name, dx, dy in (("efuse_row", 0, 500), ("efuse_coldrv", 570, 0)):
            with self.subTest(cell=name), tempfile.TemporaryDirectory() as td:
                ly = kdb.Layout()
                ly.read(str(ROOT / "layout" / "variant-8x8" / "efuse_otp_array.gds"))
                top = ly.cell(emv.MACRO)
                ref = next(i for i in top.each_inst() if i.cell.name == name)
                cell_index = ref.cell_index
                transforms = list(ref.cell_inst.each_trans())
                ref.delete()
                for n, trans in enumerate(transforms):
                    trans.disp = trans.disp + kdb.Vector(n * dx, n * dy)
                    top.insert(kdb.CellInstArray(cell_index, trans))
                bad_gds = Path(td) / "bad.gds"
                ly.write(str(bad_gds))

                # Ensure the fixture really contains eight SREFs after the
                # GDS round trip performed by the packager.
                streamed = kdb.Layout()
                streamed.read(str(bad_gds))
                refs = [i for i in streamed.cell(emv.MACRO).each_inst() if i.cell.name == name]
                self.assertEqual(len(refs), 8)
                self.assertTrue(all(not i.is_regular_array() for i in refs))
                out = Path(td) / "out"
                with self.assertRaisesRegex(ValueError, f"{name} has unexpected instance displacement"):
                    emv.build_macro_package(
                        bad_gds,
                        ROOT / "design" / "variant-8x8" / "efuse_otp_array.spice",
                        out,
                    )
                self.assertEqual(list(out.iterdir()), [])


class CheckPitches(unittest.TestCase):
    """The collar is drawn at STEP_X_UM / STEP_Y_UM, the pitches the stream
    arrays its column drivers and bit rows at (#581 moved the column pitch).
    The guard checks physical instance counts and signed displacements."""

    def _top(self, pitch_x_um, pitch_y_um, cols, rows):
        self.ly = ly = kdb.Layout()  # on the case: a Cell does not keep its Layout alive
        ly.dbu = 0.001
        top = ly.create_cell(emv.MACRO)
        drv, row = ly.create_cell("efuse_coldrv"), ly.create_cell("efuse_row")
        top.insert(kdb.CellInstArray(drv.cell_index(), kdb.Trans(), kdb.Vector(),
                                     kdb.Vector(round(pitch_x_um / ly.dbu), 0), 1, cols))
        top.insert(kdb.CellInstArray(row.cell_index(), kdb.Trans(),
                                     kdb.Vector(0, round(pitch_y_um / ly.dbu)), kdb.Vector(), rows, 1))
        return top

    def test_the_stated_pitches_pass(self):
        top = self._top(emv.STEP_X_UM, emv.STEP_Y_UM, cols=8, rows=32)
        emv.check_pitches(top, rows=32, cols=8)

    def test_another_column_pitch_is_refused(self):
        top = self._top(emv.STEP_X_UM + 0.57, emv.STEP_Y_UM, cols=2, rows=2)
        with self.assertRaisesRegex(ValueError, "efuse_coldrv has unexpected instance displacement"):
            emv.check_pitches(top, rows=2, cols=2)

    def test_another_row_pitch_is_refused(self):
        top = self._top(emv.STEP_X_UM, emv.STEP_Y_UM + 0.5, cols=2, rows=8)
        with self.assertRaisesRegex(ValueError, "efuse_row has unexpected instance displacement"):
            emv.check_pitches(top, rows=8, cols=2)

    def test_a_single_row_or_column_carries_no_pitch(self):
        top = self._top(emv.STEP_X_UM + 0.57, emv.STEP_Y_UM + 0.5, cols=1, rows=1)
        emv.check_pitches(top, rows=1, cols=1)

    def test_instance_counts_must_match_spice_even_for_single_dimensions(self):
        top = self._top(emv.STEP_X_UM, emv.STEP_Y_UM, cols=2, rows=2)
        with self.assertRaisesRegex(ValueError, "efuse_coldrv has 2 physical instances, expected 1"):
            emv.check_pitches(top, rows=2, cols=1)
        with self.assertRaisesRegex(ValueError, "efuse_row has 2 physical instances, expected 3"):
            emv.check_pitches(top, rows=3, cols=2)
        next(i for i in top.each_inst() if i.cell.name == "efuse_row").delete()
        with self.assertRaisesRegex(ValueError, "efuse_row has 0 physical instances, expected 1"):
            emv.check_pitches(top, rows=1, cols=2)

    def test_pitch_along_wrong_axis_is_refused(self):
        top = self._top(emv.STEP_X_UM, emv.STEP_Y_UM, cols=2, rows=2)
        row = next(i for i in top.each_inst() if i.cell.name == "efuse_row")
        row.a = kdb.Vector(round(emv.STEP_Y_UM / top.layout().dbu), 0)
        with self.assertRaisesRegex(ValueError, "efuse_row has unexpected instance displacement"):
            emv.check_pitches(top, rows=2, cols=2)

    def test_individual_references_at_stated_pitch_pass(self):
        top = self._top(emv.STEP_X_UM, emv.STEP_Y_UM, cols=2, rows=8)
        for ref in list(top.each_inst()):
            cell_index = ref.cell_index
            transforms = list(ref.cell_inst.each_trans())
            ref.delete()
            for trans in reversed(transforms):
                top.insert(kdb.CellInstArray(cell_index, trans))
        emv.check_pitches(top, rows=8, cols=2)

        # Duplicate one origin while retaining eight physical row instances.
        row_refs = [i for i in top.each_inst() if i.cell.name == "efuse_row"]
        row_refs[0].trans = row_refs[1].trans
        with self.assertRaisesRegex(ValueError, "efuse_row has unexpected instance displacement"):
            emv.check_pitches(top, rows=8, cols=2)


class RequireMetalUnder(unittest.TestCase):
    """A tap onto existing metal must be wholly on it: the col_sel lanes
    stepped 0.03 um west when the array was re-routed (#581) and a via3 on the
    old coordinate hung 0.01 um off its lane, which the foundry deck reports
    as a via-rule marker naming no cause. The lane here is the committed
    col_sel Metal3 lane of a column, 0.30 um wide."""

    def _cell(self):
        self.ly = ly = kdb.Layout()  # on the case: a Cell does not keep its Layout alive
        ly.dbu = 0.001
        cell = ly.create_cell(emv.MACRO)
        cell.shapes(ly.layer(*emv.LAYER_MAP["Metal3"])).insert(
            kdb.DBox(36.13, -24.4, 36.43, -7.06).to_itype(ly.dbu))
        return cell

    def test_a_tap_wholly_on_the_metal_passes(self):
        cell = self._cell()
        emv.require_metal_under(cell, cell.layout().layer(*emv.LAYER_MAP["Metal3"]), 36.28, -22.0, "col_sel")

    def test_a_tap_hanging_off_the_metal_is_refused(self):
        cell = self._cell()
        with self.assertRaisesRegex(ValueError, "col_sel: its tap at \\(36.31, -22.0\\) is not wholly"):
            emv.require_metal_under(cell, cell.layout().layer(*emv.LAYER_MAP["Metal3"]), 36.31, -22.0, "col_sel")


if __name__ == "__main__":
    unittest.main()
