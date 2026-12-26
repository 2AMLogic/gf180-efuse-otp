"""Hermetic replay tests. No PDK, ngspice or batch capacity required."""
import hashlib
import json
import shutil
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bench
import summarize

ARCHIVE = HERE / "records/20261225T222900Z-f6eeac7"
DELIVERED = HERE / "records/20261226T044339Z-f6eeac7"
WINNERS = {"nom_source": "1,3", "nom_rail": "8,5", "high_source": "31,7", "high_rail": "0,0"}


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rec = self.root / "record"
        self.args = SimpleNamespace(root=self.root, pdk_rev="test", klt="test")
        self.envelopes = []
        shutil.copytree(DELIVERED / "networks", self.rec / "networks")
        logs = {name: (DELIVERED / "probes" / f"{name}.stdout").read_text()
                for name in ("controls", "schematic20")}
        # Passing controls isolate whether the surveyed or PVT minimum decides A2.
        logs["controls"] = logs["controls"].replace("9.98459e-03", "1.00100e-02")
        self.record(logs)

    def record(self, units):
        first = next(iter(units))
        group = "controls" if first == "controls" else first.split("_")[0]
        inputs = self.rec / group
        decks = []
        for name in units:
            source = DELIVERED / group / f"{name}.spice"
            decks.append((name, source.read_text() if source.exists() else f"* fixture {name}\n.end\n"))
        requests = bench.write_request(decks, inputs, f"{group}.decks")
        members = []
        for request in requests:
            member = request.name.removesuffix(".request.json")
            directory = self.rec / "sets" / group / member
            reports = []
            for entry in summarize.load(request)["decks"]:
                name, filename = entry["id"], entry["deck"]
                stdout = f"{name}/stdout.bin"
                (directory / name).mkdir(parents=True)
                (directory / stdout).write_text(units[name])
                digest = hashlib.sha256((inputs / filename).read_bytes()).hexdigest()
                reports.append({"id": name, "status": "pass", "stdout": stdout,
                                "deck": filename, "deck_sha256": digest})
            (directory / "report.json").write_text(json.dumps({"units": reports}))
            members.append({"status": "pass", "request": f"/old/{group}/{request.name}",
                            "report": f"/old/sets/{group}/{member}/report.json"})
        self.envelopes.append({"requests": members})
        return members

    @staticmethod
    def point(key, current_ma, vdd):
        lines = [f"i_{key} = {current_ma / 1000:.6e}"]
        volts = {"fi": 3.8, "fo": 1., "wl": 4.4, "col_sel": vdd,
                 "rdvprog": 4.4, "rdvs": 0.03, "cdvprog": 4.3, "cdvs": 0.06}
        lines += [f"v_{node}_{key} = {v}" for node, v in volts.items()]
        return "\n".join(lines)

    def survey(self, minimum=9.0):
        units = {}
        for pair, winner in WINNERS.items():
            for col in range(8):
                lines = []
                for row in range(32):
                    current = minimum if pair == "high_rail" else 10.1
                    if f"{row},{col}" != winner:
                        current = 10.5
                    lines.append(self.point(f"r{row}c{col}", current, bench.BINDING["vdd33"]))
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
                    for vdd, vprog in bench.PVT_SUPPLY:
                        for fuse in bench.FUSE_OHM:
                            current = 10.6
                            if (pair, process, temp, vprog, fuse) == ("nom_rail", "ff", -40, 5.0, 200):
                                current = minimum
                            lines.append(self.point(f"v{str(vprog).replace('.', 'p')}_r{fuse}", current, vdd))
                    units[name] = "\n".join(lines)
        return units

    def summary(self):
        return summarize.summarize(self.rec, self.envelopes, self.args)[0]

    def write_summary(self, record=None, *options):
        record = record or self.rec
        layout = self.root / "layout"
        layout.mkdir(exist_ok=True)
        stream = summarize.load(record / "networks/worst.json")["sha256"]
        (layout / "efuse_otp_array.gds.sha256").write_text(stream)
        args = [str(record), "--root", str(self.root), "--pdk-rev", "test", "--klt", "test",
                "--stamp", "test", "--write", str(layout / "program-current.json"), *options]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return summarize.main(args)

    def save_reports(self):
        for i, envelope in enumerate(self.envelopes):
            (self.rec / f"set-report-{i}.json").write_text(json.dumps(envelope))

    def test_archived_report_is_relocatable(self):
        self.args.root = HERE.parents[1]
        self.args.read = True
        archive = [summarize.load(ARCHIVE / "set-report.json")]
        with redirect_stderr(StringIO()) as log:
            out, env = summarize.summarize(ARCHIVE, archive, self.args)
        self.assertIn("superseded", log.getvalue())
        self.assertEqual(env["engines"], {"47"})
        model = out["driver_supply_model"]
        self.assertEqual(model["minimum_with_local_supplies_ma"]["binding_case"], 9.98153)
        self.assertEqual(model["judge_review_of_pr_422_on_this_stream"]["sha256"], summarize.JUDGE_STREAM)
        self.args.root = self.rec
        self.assertNotIn("judge_review_of_pr_422_on_this_stream", self.summary()["driver_supply_model"])

    def test_complete_survey_selects_each_grid(self):
        self.record(self.survey())
        decks, _, _ = summarize.units(self.rec, self.envelopes)
        winners = summarize.select_addresses(summarize.address_rows(decks, []))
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
        self.assertEqual(out["driver_supply_model"]["local_supply_nodes_v"],
                         {"row_driver_vprog": 4.4, "row_driver_vss": 0.03,
                          "column_driver_vprog": 4.3, "column_driver_vss": 0.06})

    def test_missing_grid_keeps_survey(self):
        self.record(self.survey())
        (self.rec / "pvt").mkdir()
        request = self.rec / "pvt/pvt.decks.part00.request.json"
        unit = "pvt_high_rail_ss_125_r0c0"
        request.write_text(json.dumps({"decks": [{"id": unit, "deck": f"{unit}.spice"}]}))
        self.envelopes.append({"requests": [{"status": "error", "request": str(request), "report": None}]})
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertEqual(out["missing_units"], [unit])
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
        self.assertTrue(any(s.startswith("controls/high_rail_local:") for s in out["missing_units"]))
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

    def test_historical_report_cannot_publish_under_delivered_stream(self):
        # Both units have the expected ID and filename but ran older deck bytes.
        member = self.envelopes[0]["requests"][0]
        directory = self.rec / "sets" / "controls" / Path(member["report"]).parent.name
        shutil.copytree(ARCHIVE / "sets/controls.decks", directory, dirs_exist_ok=True)
        self.save_reports()
        with self.assertRaisesRegex(ValueError, "controls: deck_sha256"):
            self.write_summary()
        self.assertFalse((self.rec / "record.json").exists())
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_survey_and_grid_decks_are_verified_before_reading_stdout(self):
        self.record(self.survey())
        self.record(self.grid())
        for group, name in (("all", "all_nom_source_c0"), ("pvt", "pvt_high_rail_ss_125_r0c0")):
            path = self.rec / group / f"{name}.spice"
            original = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(original + b"* different network\n")
                with self.assertRaisesRegex(ValueError, f"{name}: deck_sha256"):
                    self.summary()
            path.write_bytes(original)

    def test_unit_must_belong_to_its_submitted_request(self):
        members = self.record(self.survey())
        members[0]["request"] = members[1]["request"]
        with self.assertRaisesRegex(ValueError, "unexpected or duplicate deck"):
            self.summary()

    def test_missing_reported_unit_is_named(self):
        member = self.record(self.survey())[0]
        report = self.rec / Path(member["report"]).relative_to("/old")
        contents = summarize.load(report)
        omitted = contents["units"].pop()
        report.write_text(json.dumps(contents))
        out = self.summary()
        self.assertIn(omitted["id"], out["missing_units"])
        self.assertFalse(out["complete"])

    def test_missing_taps_and_wrong_stimulus_exclude_only_their_cases(self):
        survey = self.survey()
        name = "all_high_rail_c3"
        survey[name] = survey[name].replace("v_rdvprog_r1c3 = 4.4", "v_rdvprog_r1c3 = NaN")
        self.record(survey)
        grid = self.grid(minimum=9.8)
        name = "pvt_nom_rail_ff_-40_r8c5"
        grid[name] = grid[name].replace("v_col_sel_v5p0_r200 = 3.3", "v_col_sel_v5p0_r200 = 1.705")
        self.record(grid)
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertEqual(out["results"]["high"]["by_body_connection"]["rail"]["all_address_cases"], 255)
        points = out["results"]["nom"]["by_body_connection"]["rail"]["worst_address_program_grid"]["200"]
        self.assertEqual(points["cases"], 44)
        self.assertGreater(points["minimum_current_ma"], 9.8)
        self.assertIn("v_rdvprog_r1c3", " ".join(out["missing_units"]))
        self.assertIn("selected column is not at 3.3 V", " ".join(out["missing_units"]))

    def test_incomplete_campaign_returns_four_and_keeps_partial_minimum(self):
        self.record(self.survey())
        grid = self.grid()
        name = "pvt_high_rail_ss_125_r0c0"
        grid[name] = "\n".join(line for line in grid[name].splitlines() if not line.startswith("i_v4p5_r260 ="))
        self.record(grid)
        self.save_reports()
        self.assertEqual(self.write_summary(), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        grid = out["results"]["high"]["by_body_connection"]["rail"]["worst_address_program_grid"]
        self.assertEqual(sum(entry["cases"] for entry in grid.values()), 134)
        self.assertEqual(out["coverage"]["high_rail"]["worst_address_135_point_grid"], "partial")
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 9.0)
        self.assertEqual(out, summarize.load(self.root / "layout/program-current.json"))

    def test_probe_requires_routed_taps_and_schematic_stimulus(self):
        shutil.copytree(DELIVERED / "probes", self.rec / "probes")
        for name, measurement in (("controls", "v_cdvs_high_rail_local"),
                                  ("schematic20", "v_col_sel_route20")):
            stdout = self.rec / "probes" / f"{name}.stdout"
            stdout.write_text("\n".join(line for line in stdout.read_text().splitlines()
                                        if line.split("=")[0].strip() != measurement))
        self.assertEqual(self.write_summary(self.rec, "--probe", "--ngspice", "47"), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assertIn("controls/high_rail_local", " ".join(out["missing_units"]))
        self.assertIn("schematic20/route20", " ".join(out["missing_units"]))
        self.assertIsNone(out["controls"]["schematic_20ohm_route_ma"])
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_failed_probe_keeps_schematic_without_claiming_a_binding_point(self):
        shutil.copytree(DELIVERED / "probes", self.rec / "probes")
        (self.rec / "probes/controls.exit-code").write_text("1\n")
        self.assertEqual(self.write_summary(self.rec, "--probe", "--ngspice", "47"), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assertIsNone(out["worst_case"])
        self.assertIsNone(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"])
        self.assertEqual(out["controls"]["schematic_20ohm_route_ma"], 10.8722)
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_narrower_rerun_keeps_published_sweep_unless_explicitly_replaced(self):
        def probes(record):
            shutil.copytree(DELIVERED / "networks", record / "networks")
            shutil.copytree(DELIVERED / "probes", record / "probes")

        self.record(self.survey())
        self.record(self.grid())
        self.save_reports()
        self.assertEqual(self.write_summary(), 0)
        layout = self.root / "layout/program-current.json"
        previous = layout.read_bytes()
        second = self.root / "controls-only"
        probes(second)
        self.assertEqual(self.write_summary(second, "--probe", "--ngspice", "47", "--controls-only"), 0)
        self.assertEqual(layout.read_bytes(), previous)
        raw = summarize.load(second / "record.json")["result"]
        self.assertFalse(raw["complete"])
        self.assertEqual(raw["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 9.98459)
        replacement = self.root / "replacement"
        probes(replacement)
        self.assertEqual(self.write_summary(replacement, "--probe", "--ngspice", "47", "--replace-diagnostic"), 0)
        self.assertEqual(summarize.load(layout), summarize.load(replacement / "record.json")["result"])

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
