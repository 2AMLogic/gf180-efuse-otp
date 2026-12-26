#!/usr/bin/env python3
"""Regression test: the array's shape comes from its arguments and its netlist (#466).

array_row_cell must draw `cols` bitcells and gen_efuse_otp.array_shape must read
rows and cols from the netlist, so the same routers that generate the committed
32 x 8 stream (design/efuse_otp_array.spice) generate the 2 x 2 demo variant
(design/variant-2x2/efuse_otp_array.spice) instead of refusing it. Synthetic
in-memory bitcell, no PDK and no klt for the row; the real committed netlists
for the shape:

    . signoff/klt.sh && klt_python -I -m unittest discover \
        -s layout -p 'test_array_shape.py' -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analog_core import DBU_UM, LS_M1_LBL, LS_M2, Builder, parse_netlist  # noqa: E402
from route_array import ROW_VSS_RAIL_Y, ROW_WL_RAIL_Y, array_row_cell  # noqa: E402
import gen_efuse_otp  # noqa: E402

import klayout.db as kdb  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BIT_W, BIT_H = 23.845, 16.27  # the committed efuse_bitcell's size (spec/demo-variant.md)
BIT_BOTTOM = -1.35  # its bl lane's south end (route_array.BC_BL_LANE_Y0), below the rails
PITCH_X = 135.14  # the committed column pitch (#581: the routers floorplan on the extent
                  # without the layers klt gen sizes to the deck, Builder.OVERHANG_LAYERS)


def _bitcell(b):
    """A stand-in efuse_bitcell: a box of the committed size whose lower-left is
    the origin (array_row_cell asserts that), with the four pin accesses the
    row labels sit on."""
    bit = b.layout.create_cell("efuse_bitcell")
    li = b.layout.layer(1, 0)
    bit.shapes(li).insert(kdb.Box(0, round(BIT_BOTTOM / DBU_UM), round(BIT_W / DBU_UM),
                                  round((BIT_BOTTOM + BIT_H) / DBU_UM)))
    b.cells["efuse_bitcell"] = bit
    b.bc_ports = {"bl": (2.0, 2.19), "wl": (10.0, 1.0), "vss": (20.0, 7.46), "source": (18.0, 2.0)}
    return bit


class ArrayRowCellShape(unittest.TestCase):
    def _row(self, cols):
        b = Builder(None, None, {})
        _bitcell(b)
        row = array_row_cell(b, PITCH_X, cols)
        self.assertIs(b.cells["efuse_row"], row)
        return b, row

    def _check(self, cols):
        b, row = self._row(cols)
        arrays = list(row.each_inst())
        self.assertEqual([i.cell.name for i in arrays], ["efuse_bitcell"], "one bitcell array per row")
        placed = [t for i in arrays for t in i.cell_inst.each_trans()]
        self.assertEqual(len(placed), cols, "one bitcell instance per column")
        for k, tr in enumerate(placed):
            self.assertAlmostEqual(tr.disp.x * DBU_UM, k * PITCH_X, places=6)
            self.assertEqual(tr.disp.y, 0)
        labels = sorted(s.text.string for s in row.shapes(b.layout.layer(*LS_M1_LBL)).each())
        self.assertEqual(labels, sorted([f"bl[{c}]" for c in range(cols)] + ["wl", "vss"]))
        rails = kdb.Region(row.begin_shapes_rec(b.layout.layer(*LS_M2))).merged()
        self.assertAlmostEqual(rails.bbox().width() * DBU_UM, (cols - 1) * PITCH_X + BIT_W, places=6)
        self.assertEqual(sorted(round(p.bbox().bottom * DBU_UM, 3) for p in rails.each()),
                         sorted([ROW_WL_RAIL_Y[0], ROW_VSS_RAIL_Y[0]]))
        # the rails lie inside the bitcells' extent, so the row is as tall as a bitcell
        w, h = b.size(row)
        self.assertAlmostEqual(w, (cols - 1) * PITCH_X + BIT_W, places=6)
        self.assertAlmostEqual(h, BIT_H, places=6)

    def test_row_cell_two_columns(self):
        self._check(2)

    def test_row_cell_eight_columns(self):
        self._check(8)

    def test_row_cell_eight_columns_is_the_committed_row_size(self):
        _, row = self._row(8)
        bb = row.bbox()
        self.assertAlmostEqual(bb.width() * DBU_UM, 969.825, places=3)
        self.assertAlmostEqual(bb.height() * DBU_UM, 16.27, places=3)


class ArrayShapeFromNetlist(unittest.TestCase):
    def test_committed_32x8(self):
        netlist = parse_netlist(ROOT / "design/efuse_otp_array.spice")
        self.assertEqual(gen_efuse_otp.array_shape(netlist), (32, 8))

    def test_variant_2x2(self):
        netlist = parse_netlist(ROOT / "design/variant-2x2/efuse_otp_array.spice")
        self.assertEqual(gen_efuse_otp.array_shape(netlist), (2, 2))

    def _netlist(self, rows, cols, rowdrv=None, coldrv=None):
        """A parsed synthetic netlist: `rowdrv` row drivers and `coldrv` column
        drivers around rows x cols bits, so a mismatch can be built."""
        rowdrv = rows if rowdrv is None else rowdrv
        coldrv = cols if coldrv is None else coldrv
        lines = (["**.subckt efuse_otp_array"]
                 + [f"Xrd[{r}] row_sel[{r}] wl[{r}] vdd33 vprog vss efuse_rowdrv" for r in range(rowdrv)]
                 + [f"Xcd[{c}] col_sel[{c}] prog_strobe sense_en bl[{c}] sbl vdd33 vprog vss efuse_coldrv"
                    for c in range(coldrv)]
                 + [f"Xarr[{r}] bl[{cols - 1}] bl[0] wl[{r}] vss efuse_row" for r in range(rows)]
                 + ["Xsa sbl sense_en clk sense_out vdd33 vprog vss efuse_sense", "**.ends", "",
                    ".subckt efuse_row " + " ".join(f"bl[{c}]" for c in reversed(range(cols))) + " wl vss"]
                 + [f"Xb[{c}] bl[{c}] wl vss efuse_bitcell" for c in reversed(range(cols))]
                 + [".ends"])
        return self._parse(lines)

    def _parse(self, lines):
        with tempfile.NamedTemporaryFile("w", suffix=".spice", delete=False) as f:
            f.write("\n".join(lines) + "\n")
        try:
            return parse_netlist(f.name)
        finally:
            os.unlink(f.name)

    def test_synthetic_shapes(self):
        for rows, cols in ((1, 2), (2, 2), (4, 4), (32, 8)):
            self.assertEqual(gen_efuse_otp.array_shape(self._netlist(rows, cols)), (rows, cols))

    def test_refuses_fewer_row_drivers_than_rows(self):
        with self.assertRaises(AssertionError):
            gen_efuse_otp.array_shape(self._netlist(2, 2, rowdrv=1))

    def test_refuses_column_driver_per_bitcell_mismatch(self):
        with self.assertRaises(AssertionError):
            gen_efuse_otp.array_shape(self._netlist(2, 2, coldrv=1))

    def test_refuses_two_sense_blocks(self):
        n = self._netlist(2, 2)
        n["efuse_otp_array"].append(
            {"kind": "x", "name": "Xsa2", "master": "efuse_sense", "params": {},
             "nodes": ["sbl", "sense_en", "clk", "sense_out", "vdd33", "vprog", "vss"]})
        with self.assertRaises(AssertionError):
            gen_efuse_otp.array_shape(n)

    def test_refuses_a_row_that_is_not_only_bitcells(self):
        n = self._parse([".subckt efuse_row bl[1] bl[0] wl vss",
                         "Xb[1] bl[1] wl vss efuse_bitcell", "Xb[0] bl[0] wl vss efuse_bitcell",
                         "R1 bl[0] bl[1] 1k", ".ends",
                         "**.subckt efuse_otp_array", "Xarr[0] bl[1] bl[0] wl[0] vss efuse_row",
                         "Xarr[1] bl[1] bl[0] wl[1] vss efuse_row", "**.ends"])
        with self.assertRaises(AssertionError):
            gen_efuse_otp.array_shape(n)


if __name__ == "__main__":
    unittest.main()
