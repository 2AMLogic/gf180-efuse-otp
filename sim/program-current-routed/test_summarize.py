"""Hermetic replay tests. No PDK, ngspice or batch capacity required."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bench
import summarize

ARCHIVE = HERE / "records/20261225T222900Z-f6eeac7"
WINNERS = {"nom_source": "1,3", "nom_rail": "8,5", "high_source": "31,7", "high_rail": "0,0"}


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rec = Path(tmp.name)
        self.args = SimpleNamespace(root=self.rec, pdk_rev="test", klt="test")
        self.envelopes = [summarize.load(ARCHIVE / "set-report.json")]
        shutil.copytree(ARCHIVE / "sets", self.rec / "sets")
        shutil.copytree(ARCHIVE / "networks", self.rec / "networks")
        # The archived measurement exercises relocation. Give the synthetic
        # survey an independent stream and passing fixed-address controls.
        for path in (self.rec / "networks").glob("*.json"):
            net = summarize.load(path)
            net["sha256"] = "a" * 64
            path.write_text(json.dumps(net))
        stdout = self.rec / "sets/controls.decks/controls/stdout.bin"
        stdout.write_text(stdout.read_text().replace("9.98153e-03", "1.00100e-02"))

    def record(self, units):
        directory = self.rec / "sets" / f"submission{len(self.envelopes)}"
        directory.mkdir()
        reports = []
        for name, log in units.items():
            path = directory / f"{name}.stdout"
            path.write_text(log)
            reports.append({"id": name, "status": "pass", "stdout": path.name})
        (directory / "report.json").write_text(json.dumps({"units": reports}))
        self.envelopes.append({"requests": [{"status": "pass", "report": f"/old/sets/{directory.name}/report.json"}]})

    def survey(self, minimum=9.0):
        units = {}
        for pair, winner in WINNERS.items():
            for col in range(8):
                lines = []
                for row in range(32):
                    current = minimum if pair == "high_rail" else 10.1
                    if f"{row},{col}" != winner:
                        current = 10.5
                    lines.append(f"i_r{row}c{col} = {current / 1000:.6e}")
                units[f"all_{pair}_c{col}"] = "\n".join(lines)
        return units

    def grid(self, fixed=False, minimum=10.2):
        units = {}
        for pair, addr in WINNERS.items():
            row, col = addr.split(",")
            for process in bench.PVT_PROCESS:
                for temp in bench.PVT_TEMP_C:
                    name = f"pvt_{pair}_{process}_{temp}"
                    if not fixed:
                        name += f"_r{row}c{col}"
                    lines = []
                    for _, vprog in bench.PVT_SUPPLY:
                        for fuse in bench.FUSE_OHM:
                            current = 10.6
                            if (pair, process, temp, vprog, fuse) == ("nom_rail", "ff", -40, 5.0, 200):
                                current = minimum
                            lines.append(f"i_v{str(vprog).replace('.', 'p')}_r{fuse} = {current / 1000:.6e}")
                    units[name] = "\n".join(lines)
        return units

    def summary(self):
        return summarize.summarize(self.rec, self.envelopes, self.args)[0]

    def test_archived_report_is_relocatable(self):
        self.args.root = HERE.parents[1]
        out, env = summarize.summarize(ARCHIVE, self.envelopes, self.args)
        self.assertEqual(env["engines"], {"47"})
        model = out["driver_supply_model"]
        self.assertEqual(model["minimum_with_local_supplies_ma"]["binding_case"], 9.98153)
        self.assertEqual(model["judge_review_of_pr_422_on_this_stream"]["sha256"], summarize.JUDGE_STREAM)
        self.args.root = self.rec
        self.assertNotIn("judge_review_of_pr_422_on_this_stream", self.summary()["driver_supply_model"])

    def test_complete_survey_selects_each_grid(self):
        self.record(self.survey())
        decks, _, _ = summarize.units(self.rec, self.envelopes)
        winners = summarize.select_addresses(summarize.address_rows(decks))
        self.assertEqual(winners, WINNERS)
        self.record(self.grid())
        out = self.summary()
        self.assertTrue(out["complete"])
        self.assertEqual(out["worst_case"]["row"], 0)
        self.assertEqual(out["worst_case"]["physical_column"], 0)
        self.assertEqual(out["driver_supply_model"]["shortfall_ua_vs_10_ma"], 1000)
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"],
                         {"binding_case": 9.0, "all_address_sweep": 9.0, "worst_address_135_point_grid": 10.2})
        for corner, body in summarize.PAIRS:
            info = out["results"][corner]["by_body_connection"][body]
            self.assertEqual(info["all_address_cases"], 256)
            self.assertEqual(sum(s["cases"] for s in info["worst_address_program_grid"].values()), 135)

    def test_grid_can_limit_at_another_corner_and_stimulus(self):
        self.record(self.survey(minimum=10.05))
        self.record(self.grid(minimum=9.8))
        out = self.summary()
        self.assertEqual(out["worst_case"], {"row": 8, "physical_column": 5, "logical_bit": 2,
                                            "process": "ff", "temp_c": -40, "vdd33_v": 3.3, "vprog_v": 5.0,
                                            "fuse_ohm": 200, "interconnect": "nom", "body_connection": "rail"})
        self.assertEqual(out["driver_supply_model"]["margin_ua_vs_10_ma"], -200)
        self.assertEqual(out["driver_supply_model"]["local_supply_nodes_v"], {})

    def test_missing_grid_keeps_survey(self):
        self.record(self.survey())
        self.envelopes.append({"requests": [{"status": "error", "request": "pvt", "report": None}]})
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertEqual(out["missing_units"], ["pvt"])
        self.assertEqual(out["coverage"]["high_rail"]["worst_address_135_point_grid"], "not run")
        minima = out["driver_supply_model"]["minimum_with_local_supplies_ma"]
        self.assertEqual(minima["all_address_sweep"], 9.0)
        self.assertIsNone(minima["worst_address_135_point_grid"])

    def test_grid_without_survey_is_unverified(self):
        self.record(self.grid(minimum=9.8))
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertEqual(out["coverage"]["nom_rail"]["worst_address_135_point_grid"], "survey incomplete")
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 9.8)

    def test_missing_controls_keep_survey(self):
        self.envelopes = []
        self.record(self.survey())
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertIn("controls/high_rail_local", out["missing_units"])
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["all_address_sweep"], 9.0)

    def test_fixed_grid_does_not_claim_worst_coverage(self):
        self.record(self.survey(minimum=10.05))
        self.record(self.grid(fixed=True))
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertIn("incomplete", out["driver_supply_model"]["status"])
        self.assertEqual(out["coverage"]["high_rail"]["worst_address_135_point_grid"],
                         "address differs from survey minimum")
        self.assertEqual(out["coverage"]["high_source"]["worst_address_135_point_grid"], "complete")

    def test_duplicate_cannot_mask_a_missing_address(self):
        units = self.survey()
        units["all_nom_source_c0"] = units["all_nom_source_c0"].replace("i_r0c0", "i_r1c0")
        self.record(units)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.summary()

    def test_duplicate_cannot_mask_a_missing_grid_point(self):
        units = self.grid()
        name = "pvt_high_rail_ss_125_r0c0"
        units[name] = units[name].replace("i_v4p5_r140", "i_v4p5_r260")
        self.record(units)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.summary()

    def test_pass_requires_full_coverage(self):
        self.record(self.survey(minimum=10.05))
        self.assertIn("incomplete", self.summary()["driver_supply_model"]["status"])
        self.record(self.grid())
        self.assertIn("pass", self.summary()["driver_supply_model"]["status"])

    def test_partial_grid_keeps_measured_minimum(self):
        self.record(self.survey(minimum=10.05))
        units = self.grid(minimum=9.8)
        del units["pvt_nom_rail_ss_125_r8c5"]
        self.record(units)
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertEqual(out["coverage"]["nom_rail"]["worst_address_135_point_grid"], "partial")
        minima = out["driver_supply_model"]["minimum_with_local_supplies_ma"]
        self.assertEqual(minima["worst_address_135_point_grid"], 9.8)

    def test_decks_drive_column_and_terminate_sense(self):
        network = summarize.load(self.rec / "networks/worst.json")
        decks = bench.build_controls(network, "31,7", False) + bench.build_schematic(False)
        for name, text in decks:
            count = text.count(".subckt a_")
            self.assertEqual(text.count("Rcol col_sel vdd33 1"), count)
            self.assertEqual(text.count("Rsbl sbl 0 1G"), count)
            self.assertEqual(text.count(".meas dc v_col_sel_"), count)
            self.assertEqual(text.count(".meas dc v_rdvprog_"), 0 if name == "schematic20" else count)
        survey = summarize.load(self.rec / "networks/all.json")
        networks = {addr: survey for addr in WINNERS.values()}
        for name, text in bench.build_all(survey, False) + bench.build_pvt(networks, WINNERS, False):
            count = text.count(".subckt a_")
            self.assertEqual(text.count("Rcol col_sel vdd33 1"), count)
            self.assertEqual(text.count("Rsbl sbl 0 1G"), count)
            if name.startswith("pvt_"):
                _, corner, body, _, _, addr = name.split("_")
                row, col = WINNERS[f"{corner}_{body}"].split(",")
                self.assertEqual(addr, f"r{row}c{col}")
                self.assertIn(f"PVT grid {row},{col}", text)


if __name__ == "__main__":
    unittest.main()
