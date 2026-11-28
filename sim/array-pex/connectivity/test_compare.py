# /// script
# requires-python = ">=3.10"
# dependencies = ["igraph==0.11.8"]
# ///
"""Exercise graph-isomorphism and parameter checks on the delivered array netlist."""

import gzip
import json
from pathlib import Path
import tempfile
import unittest

from compare import compare

HERE = Path(__file__).resolve().parent


class ComparisonControls(unittest.TestCase):
    def test_archives_match_report_and_pex_source(self):
        actual = compare(HERE / "archive.spice.gz", HERE / "ubuntu.spice.gz")
        self.assertEqual(actual, json.loads((HERE / "comparison.json").read_text()))
        pex = json.loads(
            (
                HERE.parents[2] / "layout/pex-array-fuse-candidate.report.json"
            ).read_text()
        )
        self.assertEqual(actual["input_sha256"][0], pex["extraction"]["netlist_sha256"])

    def test_real_node_parameter_and_boundary_changes_fail(self):
        source = gzip.decompress((HERE / "ubuntu.spice.gz").read_bytes()).decode()
        edits = (
            (
                "X$1 nb__t1 sense_en__t0",
                "X$1 sense_en__t0 nb__t1",
                "circuit graphs differ",
            ),
            ("Rvsubs_dctie vsubs 0 1e+12", "Rvsubs_dctie vsubs 0 1e+10", "parameters"),
            (
                ".SUBCKT efuse_otp_array row_sel[31] row_sel[30]",
                ".SUBCKT efuse_otp_array row_sel[30] row_sel[31]",
                "Interfaces",
            ),
        )
        with tempfile.TemporaryDirectory() as work:
            fault = Path(work) / "broken.spice"
            for before, after, error in edits:
                with self.subTest(before=before):
                    self.assertEqual(source.count(before), 1)
                    fault.write_text(source.replace(before, after))
                    with self.assertRaisesRegex(ValueError, error):
                        compare(HERE / "archive.spice.gz", fault)


if __name__ == "__main__":
    unittest.main()
