"""Exercise the combined grid and MIM replay without a PDK or simulator."""
import csv
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM))
spec = importlib.util.spec_from_file_location("array_pex", SIM / "post-layout-array.py")
array = importlib.util.module_from_spec(spec)
spec.loader.exec_module(array)


class MimReplay(unittest.TestCase):
    def setUp(self):
        self.report = json.loads((SIM.parent / "layout/pex-array-fuse-candidate.report.json").read_text())

    def test_failed_nominal_leg_stops_replay(self):
        corner = "program/ss/125C/2.97V/260ohm"
        row = next(row for row in self.report["delta"] if row["corner_id"] == corner)
        # KLT grades the extracted leg, so the schematic-only failure still exits 0.
        row.update(schematic_status="fail", schematic_value=0.33478)
        self.report["schematic_failed"] = 1
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(array, "WORK", Path(tmp)),
            patch.object(array, "pin_check"),
            patch.object(array.subprocess, "run") as run,
            patch.object(array, "mim_edges") as edges,
        ):
            output = Path(tmp) / "edges.csv"
            for args in (["--full-grid"], ["--full-grid", "--mim-edges", str(output)]):
                with self.subTest(args=args), redirect_stdout(StringIO()) as log:
                    run.return_value = subprocess.CompletedProcess([], 0, json.dumps(self.report))
                    self.assertEqual(array.main(args), 3)
                    self.assertIn("schematic", log.getvalue())
                    self.assertIn(corner, log.getvalue())
                    self.assertIn("program_current_ma", log.getvalue())
            edges.assert_not_called()
            self.assertFalse(output.exists())

    def test_smoke_requires_both_statuses_on_each_row(self):
        smoke = {array.corner_id(case) for case in array.configurations(False)}
        self.report["delta"] = [row for row in self.report["delta"] if row["corner_id"] in smoke]
        row = self.report["delta"][-1]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(array, "WORK", Path(tmp)),
            patch.object(array, "pin_check"),
            patch.object(array.subprocess, "run") as run,
            redirect_stdout(StringIO()) as log,
        ):
            # Even a passing aggregate cannot cover a missing or failing leg.
            for side in ("schematic", "extracted"):
                with self.subTest(side=side):
                    key = f"{side}_status"
                    row[key] = "fail"
                    run.return_value = subprocess.CompletedProcess([], 0, json.dumps(self.report))
                    self.assertEqual(array.main([]), 3)
                    self.assertIn(f"{side} {row['corner_id']}", log.getvalue())
                    row[key] = "pass"
            del row["schematic_status"]
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps(self.report))
            self.assertEqual(array.main([]), 3)

    def test_full_grid_and_edges_share_one_extraction(self):
        report = self.report
        deck = ("* device instance $1 r0 *1 955.99,683.06 efuse\n"
                "R$1 bl|bl[0]__t0 n__t0 199.9998 efuse L=1.26U W=0.18U\n")
        deck += "".join(f"R${i} bl n{i} 199.9998 efuse L=1.26U W=0.18U\n" for i in range(2, 257))
        report["extraction"]["netlist_sha256"] = hashlib.sha256(deck.encode()).hexdigest()

        def extract(command, **kwargs):
            self.assertIn("--full-grid", command[command.index("--measure-command") + 1])
            netlist = Path(command[command.index("-o") + 1])
            netlist.write_text(deck)
            return subprocess.CompletedProcess(command, 0, json.dumps(report))

        schematic_text = array.reference()[1]

        def read(case, work, path, target, ends, pins, schematic, mim_corner):
            if schematic:
                self.assertEqual(path.read_text(), schematic_text)
            else:
                self.assertEqual(path.read_text(), deck.replace("R$1 ", "Rprogram_target "))
            return {"measurements": [{"value": 1, "status": "pass"}] * 3}

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(array, "WORK", Path(tmp)),
            patch.object(array, "pin_check"),
            patch.object(array.subprocess, "run", side_effect=extract) as run,
            patch.object(array, "bench", side_effect=read),
        ):
            output = Path(tmp) / "edges.csv"
            self.assertEqual(array.main(["--full-grid", "--mim-edges", str(output)]), 0)
            run.assert_called_once()
            with output.open() as stream, (SIM / "array-pex/mim-edge-reads.csv").open() as archived:
                self.assertEqual(
                    [row[:7] for row in csv.reader(stream)],
                    [row[:7] for row in csv.reader(archived)],
                )

            baseline = Path(tmp) / "baseline-full"
            for filename in ("array.spice", "reference.spice"):
                netlist = baseline / filename
                original = netlist.read_bytes()
                netlist.write_bytes(original + b"* stale\n")
                with self.assertRaisesRegex(ValueError, filename):
                    array.mim_edges(output, baseline, report)
                netlist.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
