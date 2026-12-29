"""Exercise the combined grid and MIM replay without a PDK or simulator."""
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM))
spec = importlib.util.spec_from_file_location("array_pex", SIM / "post-layout-array.py")
array = importlib.util.module_from_spec(spec)
spec.loader.exec_module(array)


class MimReplay(unittest.TestCase):
    def test_full_grid_and_edges_share_one_extraction(self):
        report = json.loads((SIM.parent / "layout/pex-array-fuse-candidate.report.json").read_text())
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
