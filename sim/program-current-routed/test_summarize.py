"""Hermetic replay tests. No PDK, ngspice or batch capacity required."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bench
import probe
import summarize

sys.path.insert(0, str(HERE.parents[1] / "scripts/ci"))
import check_report_inputs

ARCHIVE = HERE / "records/20261225T222900Z-f6eeac7"
# The legacy archive (no execution manifest) and the current stream's controls record.
DELIVERED = HERE / "records/20261226T044339Z-f6eeac7"
CURRENT = HERE / "records/20261226T124116Z-f6eeac7"
# The 1115cba4 stream's binding values, replayed over the current stream's logs so the
# shortfall paths stay under test; the current controls pass A2 (10.084 mA).
SHORTFALL = {"high_rail_local": 9.98459, "high_rail_ideal": 10.0378, "high_rail_local_w4": 1.04143}
WINNERS = {"nom_source": "1,3", "nom_rail": "8,5", "high_source": "31,7", "high_rail": "0,0"}
WORKER = {
    "pdk": {"variant": bench.PDK, "stamp_scheme": "sources-sha256",
            "stamp_sha256": bench.pdk_stamp(bench.PDK_REVISION), "stamp_scope": "executed",
            "models_staged": False},
    "pdk_stamp_comparison": {"status": "match", "required": True},
    "ngspice_init": {"source": "request", "lines": bench.NGSPICE_INIT,
                     "sha256": "sha256:" + hashlib.sha256(("\n".join(bench.NGSPICE_INIT) + "\n").encode()).hexdigest()},
}


def set_measurement(log, name, value):
    updated, count = re.subn(rf"^({name}[ \t]*=[ \t]*)\S+", lambda m: f"{m[1]}{value:.5e}",
                             log, flags=re.MULTILINE)
    assert count == 1, name
    return updated


def with_fuse_current(log, key, current_ma, fuse_ohm=bench.BINDING["fuse_ohm"]):
    current = current_ma / 1000
    fi = summarize.measure(log)[f"v_fi_{key}"]
    log = set_measurement(log, f"v_fo_{key}", fi - current * fuse_ohm)
    return set_measurement(log, f"i_{key}", current)


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rec = self.root / "record"
        self.args = SimpleNamespace(root=self.root, pdk_rev=bench.PDK_REVISION, klt="test")
        self.envelopes = []
        shutil.copytree(CURRENT / "networks", self.rec / "networks")
        self.record(self.control_logs(passing=True))

    @staticmethod
    def control_logs(passing=False):
        logs = {name: (CURRENT / "probes" / f"{name}.stdout").read_text()
                for name in probe.NAMES}
        # Passing controls isolate whether the surveyed or PVT minimum decides A2.
        for key, current_ma in SHORTFALL.items():
            logs["controls"] = with_fuse_current(logs["controls"], key, current_ma)
        if passing:
            logs["controls"] = with_fuse_current(logs["controls"], "high_rail_local", 10.01)
        return logs

    def record(self, units, refined_pitches=None):
        first = next(iter(units))
        group = "controls" if first == "controls" else first.split("_")[0]
        inputs = self.rec / group
        networks = summarize.RecordNetworks(self.rec)
        if group == "controls":
            control = networks.control
            addr = ",".join(map(str, control.data["address"]))
            decks = bench.build_controls(control, addr, False) + bench.build_schematic(False, control)
        elif group == "all":
            decks = bench.build_all(networks.survey, False)
        else:
            selection = {}
            refined = {}
            for name in units:
                _, corner, body, _, _, addr = name.split("_")
                row, col = map(int, addr[1:].split("c"))
                address = f"{row},{col}"
                selection[f"{corner}_{body}"] = address
                if address not in refined:
                    path = self.rec / "networks" / f"refined-{address}.json"
                    net = dict(networks.survey.data, mode="address", address=[row, col],
                               mesh_cell_um=(refined_pitches or {}).get(address, 0.5),
                               networks={c: {address: group[address]}
                                         for c, group in networks.survey.data["networks"].items()})
                    path.write_text(json.dumps(net))
                    refined[address] = bench.Extraction.read(path)
            decks = bench.build_pvt(refined, selection, False)
        requests = bench.write_request([(n, text) for n, text in decks if n in units], inputs, f"{group}.decks")
        members = []
        for request in requests:
            member = request.name.removesuffix(".request.json")
            directory = self.rec / "sets" / group / member
            reports = []
            for entry in summarize.load(request)["decks"]:
                name, filename = entry["id"], entry["deck"]
                stdout = f"{name}/stdout.bin"
                (directory / name).mkdir(parents=True)
                text = (inputs / filename).read_text()
                title = text.splitlines()[0].lower()
                temp = float(re.search(r"^\.temp (\S+)$", text, re.MULTILINE)[1])
                header = f"{bench.INIT_MARKER}\nCircuit: {title}\nDoing analysis at TEMP = {temp:.6f} and TNOM = 27.000000\n"
                measurements = re.sub(r"^(?:Circuit:|Doing analysis at TEMP =).*?$", "",
                                      units[name], flags=re.MULTILINE)
                if "Total analysis time (seconds)" not in measurements:
                    measurements += "\nTotal analysis time (seconds) = 0.01\n"
                (directory / stdout).write_text(header + measurements)
                digest = hashlib.sha256(text.encode()).hexdigest()
                reports.append({"id": name, "status": "pass", "stdout": stdout,
                                "deck": filename, "deck_sha256": digest})
            (directory / "report.json").write_text(json.dumps({
                "status": "pass", "units": reports, "environment": {"remote": {"worker_environment": WORKER}}}))
            members.append({"status": "pass", "request": f"/old/{group}/{request.name}",
                            "report": f"/old/sets/{group}/{member}/report.json"})
        self.envelopes.append({"requests": members})
        return members

    @staticmethod
    def point(key, current_ma, vdd, fuse):
        current = current_ma / 1000
        lines = [f"i_{key} = {current:.5e}"]
        volts = {"fi": 1.0 + current * fuse, "fo": 1.0, "wl": 4.4, "col_sel": vdd,
                 "rdvprog": 4.4, "rdvs": 0.03, "cdvprog": 4.3, "cdvs": 0.06}
        lines += [f"v_{node}_{key} = {v:.5e}" for node, v in volts.items()]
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
                    lines.append(self.point(f"r{row}c{col}", current, bench.BINDING["vdd33"],
                                            bench.BINDING["fuse_ohm"]))
                units[f"all_{pair}_c{col}"] = "\n".join(lines)
        return units

    def grid(self, fixed=False, minimum=10.2):
        units = {}
        for pair, addr in WINNERS.items():
            row, col = addr.split(",")
            for process in bench.PVT_PROCESS:
                for temp in bench.PVT_TEMP_C:
                    name = f"pvt_{pair}_{process}_{temp}"
                    name += "_r31c7" if fixed else f"_r{row}c{col}"
                    lines = []
                    for vdd, vprog in bench.PVT_SUPPLY:
                        for fuse in bench.FUSE_OHM:
                            current = 10.6
                            if (pair, process, temp, vprog, fuse) == ("nom_rail", "ff", -40, 5.0, 200):
                                current = minimum
                            lines.append(self.point(f"v{str(vprog).replace('.', 'p')}_r{fuse}", current, vdd, fuse))
                    units[name] = "\n".join(lines)
        return units

    def summary(self):
        return summarize.summarize(self.rec, self.envelopes, self.args)[0]

    def assert_unit_missing(self, name, reason, out=None):
        out = self.summary() if out is None else out
        self.assertFalse(out["complete"])
        errors = [msg for msg in out["missing_units"] if msg.startswith(f"{name}/")]
        self.assertIn(reason, "\n".join(errors))

    def write_summary(self, record=None, *options):
        record = record or self.rec
        layout = self.root / "layout"
        layout.mkdir(exist_ok=True)
        stream = summarize.load(record / "networks/worst.json")["sha256"]
        (layout / "efuse_otp_array.gds.sha256").write_text(stream)
        args = [str(record), "--root", str(self.root), "--pdk-rev", bench.PDK_REVISION, "--klt", "test",
                "--stamp", "test", "--write", str(layout / "program-current.json"), *options]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return summarize.main(args)

    def save_reports(self):
        for i, envelope in enumerate(self.envelopes):
            (self.rec / f"set-report-{i}.json").write_text(json.dumps(envelope))

    def record_probes(self, record, logs=None, exit_codes=None, gds=None):
        """Simulate ngspice, using the real probe executor and capture path."""
        logs = logs or self.control_logs()
        exit_codes = exit_codes or {}
        if not (record / "networks/worst.json").exists():
            shutil.copytree(CURRENT / "networks", record / "networks")
        net = bench.Extraction.read(record / "networks/worst.json")
        addr = ",".join(map(str, net.data["address"]))
        bench.write_request(bench.build_controls(net, addr, False) + bench.build_schematic(False, net),
                            record / "controls", "controls.decks")
        pdk_root = self.root / "pdk"
        for variant in (bench.PDK_CONFIG["variant"], bench.PDK):
            directory = pdk_root / variant / "libs.tech/ngspice"
            directory.mkdir(parents=True, exist_ok=True)
            (pdk_root / variant / "SOURCES").write_text(f"open_pdks {bench.PDK_REVISION}\n")
            for name in bench.PDK_CONFIG["fleet_checked_model_files"]:
                (directory / name).write_text("fixture model")
        runs = [subprocess.CompletedProcess(["ngspice", "--version"], 0, "ngspice-47\n", "")]
        for name in probe.NAMES:
            title = (record / "controls" / f"{name}.spice").read_text().splitlines()[0].lower()
            stdout = re.sub(r"^Circuit: .*$", f"Circuit: {title}", logs[name], flags=re.MULTILINE)
            runs.append(subprocess.CompletedProcess(probe.COMMAND, exit_codes.get(name, 0), stdout.encode(), b""))
        with mock.patch.object(probe.subprocess, "run", side_effect=runs) as execute:
            probe.execute(record, gds or HERE.parents[1] / "layout/efuse_otp_array.gds", pdk_root,
                          bench.PDK_REVISION)
        for call, name in zip(execute.call_args_list[1:], probe.NAMES):
            self.assertEqual(call.args[0], ["ngspice", "-n", "-b"])
            self.assertEqual(call.kwargs["input"], probe.expand(
                (record / "controls" / f"{name}.spice").read_bytes(), pdk_root))

    def test_controls_at_another_address_cannot_support_a_result(self):
        # A network, decks and logs that agree with each other at (0, 0).
        path = self.rec / "networks/worst.json"
        net = summarize.load(path)
        net["address"] = [0, 0]
        net["networks"] = {c: {"0,0": group["31,7"]} for c, group in net["networks"].items()}
        path.write_text(json.dumps(net))
        shutil.rmtree(self.rec / "controls")
        shutil.rmtree(self.rec / "sets/controls")
        self.envelopes = []
        self.record(self.control_logs(passing=True))
        out = self.summary()
        self.assertEqual(out["missing_units"],
                         ["controls/address (0, 0) is not the reference address (31, 7)"])
        self.assertFalse(out["complete"])
        self.assertEqual(out["controls"]["driver_supply_effect_ma"], {})
        self.assertEqual(out["controls"]["other_address_diagnostic_ma"]["high_rail_local"], 10.01)
        self.assertIsNone(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"])
        self.save_reports()
        self.assertEqual(self.write_summary(None, "--controls-only"), 4)
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_ci_reader_requires_the_reference_address_for_fixed_controls(self):
        data = summarize.load(HERE.parents[1] / "layout/program-current.json")
        self.assertEqual(check_report_inputs.driver_supply_problems(data), [])
        data["controls"]["address"] = {"row": 0, "physical_column": 0, "logical_bit": 7}
        self.assertIn("only at the reference address",
                      "\n".join(check_report_inputs.driver_supply_problems(data)))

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
        decks, _, _ = summarize.units(self.rec, self.envelopes, summarize.RecordNetworks(self.rec))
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
            self.assertEqual(info["refined_mesh_cell_um"], 0.5)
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
        self.assert_unit_missing("all_nom_source_c0", "duplicate measurement")

    def test_duplicate_cannot_mask_a_missing_grid_point(self):
        units = self.grid()
        name = "pvt_high_rail_ss_125_r0c0"
        units[name] = units[name].replace("i_v4p5_r140", "i_v4p5_r260")
        self.record(units)
        self.assert_unit_missing(name, "duplicate measurement")

    def test_pass_requires_full_coverage(self):
        self.record(self.survey(minimum=10.05))
        self.assertIn("incomplete", self.summary()["driver_supply_model"]["status"])
        self.record(self.grid())
        self.assertIn("pass", self.summary()["driver_supply_model"]["status"])

    def test_rounding_at_10_ma_uses_the_precision_on_each_side_of_the_threshold(self):
        # Both printed drops differ from I × R by 20 µV. The next printed
        # current above 10 mA is 10.0001 mA, the one below is 9.99999 mA.
        self.assertTrue(summarize.consistent_fuse_current(0.01, 3.73181, 1.13179, 260))
        self.assertFalse(summarize.consistent_fuse_current(0.01, 3.73177, 1.13179, 260))

    def test_contradictory_control_blocks_publication_but_keeps_verified_siblings(self):
        log = next((self.rec / "sets").rglob("controls/stdout.bin"))
        # Restore the observed terminal voltage from the 9.98459 mA control,
        # leaving its reported current at the synthetic passing value of 10.01 mA.
        log.write_text(set_measurement(log.read_text(), "v_fo_high_rail_local", 1.13179))
        self.record(self.survey(minimum=10.05))
        self.record(self.grid())
        self.save_reports()
        self.assertEqual(self.write_summary(), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assert_unit_missing("controls", "high_rail_local: fuse current", out)
        self.assertEqual(out["controls"]["driver_supply_effect_ma"]["high_rail"], {"external_pin": 10.0378})
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 10.05)
        self.assertTrue(out["driver_supply_model"]["status"].startswith("incomplete_"))
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_ci_replay_rejects_a_pass_when_only_one_fuse_voltage_changes(self):
        passing = self.start_campaign(None, 10.05, 10.2)
        self.assertEqual(check_report_inputs.driver_supply_problems(passing, root=self.root), [])
        log = next((self.rec / "sets").rglob("controls/stdout.bin"))
        log.write_text(set_measurement(log.read_text(), "v_fo_high_rail_local", 1.13179))
        problems = check_report_inputs.driver_supply_problems(passing, root=self.root)
        self.assertIn("controls/high_rail_local: fuse current", " ".join(problems))

    def test_contradictory_survey_and_grid_cases_use_their_own_fuse_resistances(self):
        survey = self.survey()
        name = "all_high_rail_c0"
        survey[name] = set_measurement(survey[name], "i_r0c0", 0.0101)
        self.record(survey)
        grid = self.grid(minimum=9.8)
        name = "pvt_nom_rail_ff_-40_r8c5"
        # This voltage drop would agree with 9.8 mA across 260 Ω. This point uses 200 Ω.
        grid[name] = set_measurement(grid[name], "v_fi_v5p0_r200", 1.0 + 0.0098 * 260)
        self.record(grid)
        out = self.summary()
        self.assert_unit_missing("all_high_rail_c0", "r0c0: fuse current", out)
        self.assert_unit_missing(name, "v5p0_r200: fuse current", out)
        self.assertEqual(out["results"]["high"]["by_body_connection"]["rail"]["all_address_cases"], 255)
        points = out["results"]["nom"]["by_body_connection"]["rail"]["worst_address_program_grid"]
        self.assertEqual({r: p["cases"] for r, p in points.items()}, {"140": 45, "200": 44, "260": 45})
        self.assertEqual(points["200"]["minimum_current_ma"], 10.6)

    def test_calibration_failures_keep_observations_and_block_pass(self):
        self.record(self.survey(minimum=10.05))
        self.record(self.grid())
        for name, key, current_ma, reason in (
                ("controls", "high_rail_local_w4", 10.01, "4 µm select"),
                ("schematic20", "route20", 5.0, "20 Ω route")):
            with self.subTest(name=name):
                log = next((self.rec / "sets").rglob(f"{name}/stdout.bin"))
                before = log.read_text()
                log.write_text(with_fuse_current(before, key, current_ma))
                out = self.summary()
                self.assert_unit_missing(name, reason, out)
                self.assertIn("incomplete", out["driver_supply_model"]["status"])
                controls = out["controls"]
                self.assertEqual(controls["schematic_20ohm_route_ma"], 5 if name == "schematic20" else 10.8722)
                self.assertEqual(controls["undersized_4um_select_local_supplies_ma"]["high_rail"],
                                 10.01 if name == "controls" else 1.04143)
                log.write_text(before)

    def test_binding_extractions_require_both_resistance_corners(self):
        self.record(self.survey(minimum=10.05))
        self.record(self.grid())
        for stem, unit in (("worst", "controls"), ("all", "all_high_rail_c0"),
                           ("refined-8,5", "pvt_nom_rail_ff_-40_r8c5")):
            with self.subTest(network=stem):
                path = self.rec / "networks" / f"{stem}.json"
                before = path.read_bytes()
                net = json.loads(before)
                net["coefficients_ohm"]["high"] = net["coefficients_ohm"]["nom"]
                path.write_text(json.dumps(net))
                self.assert_unit_missing(unit, "resistance coefficients")
                path.write_bytes(before)

    def test_standalone_rejects_regenerated_decks_with_wrong_via_resistance(self):
        self.rec = self.root / "wrong-via"
        self.envelopes = []
        shutil.copytree(CURRENT / "networks", self.rec / "networks")
        path = self.rec / "networks/worst.json"
        net = summarize.load(path)
        net["coefficients_ohm"]["high"]["via"] = 4.5
        path.write_text(json.dumps(net))
        self.record_probes(self.rec, self.control_logs(passing=True))
        self.assertEqual(self.write_summary(self.rec, "--controls-only", "--probe"), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assert_unit_missing("controls", "resistance coefficients", out)
        self.assertIsNone(out["worst_case"])

    def test_coarse_controls_do_not_bind_fleet_or_standalone_results(self):
        self.rec = self.root / "coarse"
        self.envelopes = []
        shutil.copytree(CURRENT / "networks", self.rec / "networks")
        path = self.rec / "networks/worst.json"
        path.write_text(json.dumps(dict(summarize.load(path), mesh_cell_um=2)))
        logs = self.control_logs(passing=True)
        self.record(logs)
        self.record(self.survey(minimum=10.05))
        self.record(self.grid())
        out = self.summary()
        self.assert_unit_missing("controls", "mesh pitch 2", out)
        self.assertIsNone(out["controls"]["schematic_20ohm_route_ma"])
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 10.05)
        self.assertIn("incomplete", out["driver_supply_model"]["status"])
        # A standalone run can still save the raw alternate-mesh diagnostics.
        self.record_probes(self.rec, logs)
        self.assertEqual(self.write_summary(self.rec, "--controls-only", "--probe"), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assert_unit_missing("controls", "mesh pitch 2", out)
        self.assertIsNone(out["worst_case"])
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_survey_requires_1um_for_selection_and_binding(self):
        path = self.rec / "networks/all.json"
        path.write_text(json.dumps(dict(summarize.load(path), mesh_cell_um=0.5)))
        self.record(self.survey(minimum=8.0))
        self.save_reports()
        out = self.summary()
        self.assert_unit_missing("all_high_rail_c0", "mesh pitch 0.5", out)
        self.assertIsNone(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["all_address_sweep"])
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 10.01)
        selection = self.rec / "selection.json"
        with self.assertRaisesRegex(ValueError, "0 of 256 addresses"):
            summarize.main([str(self.rec), "--root", str(self.root), "--select", str(selection)])
        self.assertFalse(selection.exists())

    def test_unrefined_winner_does_not_bind_even_with_matching_decks_and_logs(self):
        self.record(self.survey(minimum=10.05))
        self.record(self.grid(minimum=8.0), refined_pitches={"8,5": 1.0})
        out = self.summary()
        self.assert_unit_missing("pvt_nom_rail_ff_-40_r8c5", "mesh pitch 1.0", out)
        rail = out["results"]["nom"]["by_body_connection"]["rail"]
        self.assertEqual(rail["refined_mesh_cell_um"], 1.0)
        self.assertNotIn("worst_address_program_grid", rail)
        self.assertEqual(out["coverage"]["high_rail"]["worst_address_135_point_grid"], "complete")
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 10.01)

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
        self.assertEqual(self.write_summary(), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assert_unit_missing("controls", "deck_sha256", out)
        self.assertIsNone(out["worst_case"])
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_fleet_controls_cannot_move_between_extractions(self):
        self.rec = self.root / "historical-controls"
        self.envelopes = []
        directory = self.rec / "networks"
        directory.mkdir(parents=True)
        shutil.copyfile(ARCHIVE / "networks/worst.json", directory / "worst.json")
        self.record(self.control_logs())
        self.save_reports()
        # Leave the request, deck, worker digest, stamp and stdout together.
        # Substituting only the source extraction used to relabel these units.
        shutil.copyfile(CURRENT / "networks/worst.json", directory / "worst.json")
        self.assertEqual(self.write_summary(self.rec, "--controls-only"), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assert_unit_missing("controls", "deck source", out)
        self.assertIsNone(out["worst_case"])
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_survey_and_pvt_require_their_own_extraction_within_one_stream(self):
        self.record(self.survey())
        self.record(self.grid())
        self.save_reports()
        for name, unit in (("all", "all_nom_source_c0"), ("refined-8,5", "pvt_nom_rail_ss_125_r8c5")):
            path = self.rec / "networks" / f"{name}.json"
            before = path.read_bytes()
            changed = json.loads(before)
            changed["nodes"] += 1
            path.write_text(json.dumps(changed))
            with self.subTest(name=name):
                self.assert_unit_missing(unit, "deck source")
            if name == "all":
                with self.assertRaisesRegex(ValueError, "0 of 256 addresses"):
                    summarize.main([str(self.rec), "--root", str(self.root),
                                    "--select", str(self.rec / "selection.json")])
            path.write_bytes(before)

    def test_survey_deck_cannot_be_relabeled_within_its_source_network(self):
        member = self.record(self.survey())[0]
        report_path = self.rec / Path(member["report"]).relative_to("/old")
        report = summarize.load(report_path)
        unit, other = report["units"][:2]
        deck = (self.rec / "all" / other["deck"]).read_bytes()
        (self.rec / "all" / unit["deck"]).write_bytes(deck)
        unit["deck_sha256"] = hashlib.sha256(deck).hexdigest()
        report_path.write_text(json.dumps(report))
        self.assert_unit_missing(unit["id"], "deck source")

    def test_stdout_must_belong_to_the_control_address_and_extraction(self):
        published = self.start_campaign(None, 10.05, 10.2)
        path = next((self.rec / "sets").rglob("controls/stdout.bin"))
        original = path.read_text()
        network = summarize.RecordNetworks(self.rec)
        for addr in ("0,0", "31,7"):
            with self.subTest(addr=addr):
                # Same stream, same control names and stimulus. Use the other
                # extraction even at 31,7 to exercise the mesh identity.
                title = bench.build_controls(network.survey, addr, False)[0][1].splitlines()[0]
                path.write_text(re.sub(r"^Circuit: .*$", f"Circuit: {title.lower()}", original,
                                       flags=re.MULTILINE))
                self.assert_unit_missing("controls", "simulator circuit title")
                problems = check_report_inputs.driver_supply_problems(published, root=self.root)
                self.assertIn("simulator circuit title", " ".join(problems))

    def test_survey_selection_and_pvt_reject_other_units_stdout(self):
        self.record(self.survey())
        self.record(self.grid())
        self.save_reports()
        for target, other in (("all_high_rail_c0", "all_high_source_c0"),
                              ("pvt_high_rail_ss_125_r0c0", "pvt_high_rail_ff_125_r0c0")):
            with self.subTest(target=target):
                log = next((self.rec / "sets").rglob(f"{target}/stdout.bin"))
                original = log.read_bytes()
                log.write_bytes(next((self.rec / "sets").rglob(f"{other}/stdout.bin")).read_bytes())
                self.assert_unit_missing(target, "simulator circuit title")
                if target.startswith("all_"):
                    with self.assertRaisesRegex(ValueError, "224 of 256 addresses"):
                        summarize.main([str(self.rec), "--root", str(self.root),
                                        "--select", str(self.rec / "selection.json")])
                log.write_bytes(original)

    def test_correct_worker_digest_for_changed_stimulus_is_rejected(self):
        self.record(self.survey())
        self.record(self.grid())
        for group, name in (("controls", "controls"), ("all", "all_high_rail_c0"),
                            ("pvt", "pvt_high_rail_ss_125_r0c0")):
            with self.subTest(name=name):
                deck = self.rec / group / f"{name}.spice"
                original = deck.read_bytes()
                altered = original.replace(b".temp 125\n", b".temp 25\n")
                self.assertNotEqual(original, altered)
                deck.write_bytes(altered)
                report = next((self.rec / "sets").rglob(f"{name}/stdout.bin")).parents[1] / "report.json"
                saved = report.read_bytes()
                data = json.loads(saved)
                unit = next(u for u in data["units"] if u["id"] == name)
                unit["deck_sha256"] = hashlib.sha256(altered).hexdigest()
                report.write_text(json.dumps(data))
                self.assert_unit_missing(name, "stimulus disagrees with the generated bench")
                report.write_bytes(saved)
                deck.write_bytes(original)

    def test_worker_stdout_digest_is_checked_when_present(self):
        log = next((self.rec / "sets").rglob("controls/stdout.bin"))
        path = log.parents[1] / "report.json"
        report = summarize.load(path)
        unit = next(unit for unit in report["units"] if unit["id"] == "controls")
        unit["stdout_sha256"] = hashlib.sha256(log.read_bytes()).hexdigest()
        path.write_text(json.dumps(report))
        self.assertEqual(self.summary()["missing_units"], [])
        log.write_bytes(log.read_bytes() + b"\n")
        self.assert_unit_missing("controls", "stdout_sha256")

    def test_unreadable_or_ambiguous_unit_preserves_the_other_control(self):
        log = next((self.rec / "sets").rglob("controls/stdout.bin"))
        path = log.parents[1] / "report.json"
        original = summarize.load(path)
        original_log = log.read_text()
        for change in ("path", "absent", "duplicate", "extra case", "truncated table"):
            with self.subTest(change=change):
                report = json.loads(json.dumps(original))
                unit = next(unit for unit in report["units"] if unit["id"] == "controls")
                if change == "duplicate":
                    report["units"].append(unit)
                elif change == "extra case":
                    log.write_text(original_log.replace("\nTotal analysis time", "\ni_other = 0.001\nTotal analysis time"))
                elif change == "truncated table":
                    log.write_text(original_log.split("i_high_rail_ideal", 1)[0])
                else:
                    unit["stdout"] = None if change == "absent" else "schematic20/stdout.bin"
                path.write_text(json.dumps(report))
                out = self.summary()
                self.assertIsNone(out["worst_case"])
                self.assertFalse(out["complete"])
                self.assertEqual(out["controls"]["schematic_20ohm_route_ma"], 10.8722)

    def test_simulator_temperature_must_match_its_verified_deck(self):
        log = next((self.rec / "sets").rglob("controls/stdout.bin"))
        log.write_text(log.read_text().replace("TEMP = 125.", "TEMP = 25."))
        self.assert_unit_missing("controls", "simulator temperature")

    def test_survey_and_grid_decks_are_verified_before_reading_stdout(self):
        self.record(self.survey())
        self.record(self.grid())
        for group, name in (("all", "all_nom_source_c0"), ("pvt", "pvt_high_rail_ss_125_r0c0")):
            path = self.rec / group / f"{name}.spice"
            original = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(original + b"* different network\n")
                self.assert_unit_missing(name, "deck_sha256")
            path.write_bytes(original)

    def test_unit_must_belong_to_its_submitted_request(self):
        members = self.record(self.survey())
        members[0]["request"] = members[1]["request"]
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertIn("unexpected deck all_nom_source_c0", "\n".join(out["missing_units"]))
        self.assertEqual(out["results"]["nom"]["by_body_connection"]["source"]["all_address_cases"], 128)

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
        survey[name] = set_measurement(survey[name], "v_rdvprog_r1c3", float("nan"))
        self.record(survey)
        grid = self.grid(minimum=9.8)
        name = "pvt_nom_rail_ff_-40_r8c5"
        grid[name] = set_measurement(grid[name], "v_col_sel_v5p0_r200", 1.705)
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
        logs = self.control_logs()
        for name, measurement in (("controls", "v_cdvs_high_rail_local"),
                                  ("schematic20", "v_col_sel_route20")):
            logs[name] = "\n".join(line for line in logs[name].splitlines()
                                   if line.split("=")[0].strip() != measurement)
        self.record_probes(self.rec, logs)
        self.assertEqual(self.write_summary(self.rec, "--probe", "--ngspice", "47"), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assertIn("controls/high_rail_local", " ".join(out["missing_units"]))
        self.assertIn("schematic20/route20", " ".join(out["missing_units"]))
        self.assertIsNone(out["controls"]["schematic_20ohm_route_ma"])
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_failed_probe_keeps_schematic_without_claiming_a_binding_point(self):
        self.record_probes(self.rec, exit_codes={"controls": 1})
        self.assertEqual(self.write_summary(self.rec, "--probe", "--ngspice", "47"), 4)
        out = summarize.load(self.rec / "record.json")["result"]
        self.assertIsNone(out["worst_case"])
        self.assertIsNone(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"])
        self.assertEqual(out["controls"]["schematic_20ohm_route_ma"], 10.8722)
        self.assertFalse((self.root / "layout/program-current.json").exists())

    def test_narrower_rerun_keeps_published_sweep_unless_explicitly_replaced(self):
        self.record(self.survey())
        self.record(self.grid())
        self.save_reports()
        self.assertEqual(self.write_summary(), 0)
        layout = self.root / "layout/program-current.json"
        previous = layout.read_bytes()
        second = self.root / "controls-only"
        self.record_probes(second)
        self.assertEqual(self.write_summary(second, "--probe", "--ngspice", "47", "--controls-only"), 0)
        self.assertEqual(layout.read_bytes(), previous)
        raw = summarize.load(second / "record.json")["result"]
        self.assertFalse(raw["complete"])
        self.assertEqual(raw["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 9.98459)
        replacement = self.root / "replacement"
        self.record_probes(replacement)
        self.assertEqual(self.write_summary(replacement, "--probe", "--ngspice", "47", "--replace-diagnostic"), 0)
        self.assertEqual(summarize.load(layout), summarize.load(replacement / "record.json")["result"])

    def test_unbound_probe_logs_cannot_be_published_or_replayed(self):
        shutil.copytree(CURRENT / "probes", self.rec / "probes")
        (self.rec / "probes" / "provenance.json").unlink()
        with self.assertRaisesRegex(ValueError, "execution provenance"):
            self.write_summary(self.rec, "--probe", "--ngspice", "47")
        self.assertFalse((self.rec / "record.json").exists())
        self.assertFalse((self.root / "layout/program-current.json").exists())
        # Giving the bare logs a record header does not make --read safe.
        (self.rec / "record.json").write_text(json.dumps({
            "pdk_revision": bench.PDK_REVISION, "klt_version": None, "engine_versions": ["47"]}))
        with self.assertRaisesRegex(ValueError, "execution provenance"):
            summarize.main([str(self.rec), "--root", str(self.root), "--read"])

    def test_probe_identity_checks_stream_network_decks_and_output(self):
        older = self.root / "other"
        shutil.copytree(CURRENT / "networks", older / "networks")
        gds = self.root / "other.gds"
        gds.write_bytes(b"another stream")
        path = older / "networks/worst.json"
        net = summarize.load(path)
        net["sha256"] = hashlib.sha256(gds.read_bytes()).hexdigest()
        path.write_text(json.dumps(net))
        self.record_probes(older, gds=gds)
        # Even genuine delivered control decks cannot rebind another run's logs.
        shutil.copytree(older / "probes", self.rec / "probes")
        with self.assertRaisesRegex(ValueError, "provenance disagrees"):
            self.write_summary(self.rec, "--probe")
        shutil.rmtree(self.rec / "probes")
        self.record_probes(self.rec)
        for filename in ("networks/worst.json", "controls/controls.spice"):
            path = self.rec / filename
            before = path.read_bytes()
            with self.subTest(filename=filename):
                path.write_bytes(before + b"\n")
                with self.assertRaisesRegex(ValueError, "provenance disagrees|probe .*sha256"):
                    self.write_summary(self.rec, "--probe")
                path.write_bytes(before)
        self.assertEqual(self.write_summary(self.rec, "--probe"), 0)
        published = summarize.load(self.root / "layout/program-current.json")
        self.assertEqual(check_report_inputs.driver_supply_problems(published, root=self.root), [])
        with redirect_stdout(StringIO()):
            summarize.main([str(self.rec), "--root", str(self.root), "--read"])
        path = self.rec / "probes/controls.stdout"
        path.write_bytes(path.read_bytes() + b"\n")
        with redirect_stdout(StringIO()) as replay:
            summarize.main([str(self.rec), "--root", str(self.root), "--read"])
        self.assert_unit_missing("controls", "stdout_sha256", json.loads(replay.getvalue()))
        self.assertIn("recorded result or coverage disagrees with replay", "\n".join(
            check_report_inputs.driver_supply_problems(published, root=self.root)))
        manifest_path = self.rec / probe.MANIFEST
        manifest = summarize.load(manifest_path)
        manifest["units"]["controls"]["stdout_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "manifest disagrees with the saved record"):
            summarize.main([str(self.rec), "--root", str(self.root), "--read"])

    def test_original_probe_archive_is_read_only_and_hash_checked(self):
        self.args.root = HERE.parents[1]
        self.args.probe = self.args.read = True
        with redirect_stderr(StringIO()) as log:
            out, _ = summarize.summarize(DELIVERED, [], self.args)
        self.assertIn("without an execution manifest", log.getvalue())
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 9.98459)
        archive = self.root / DELIVERED.name
        shutil.copytree(DELIVERED, archive)
        self.args.root = self.root
        path = archive / "probes/controls.stdout"
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "legacy probe archive identity mismatch"):
            summarize.summarize(archive, [], self.args)

    def test_startup_must_be_pinned_at_probe_execution(self):
        self.record_probes(self.rec)
        path = self.rec / probe.MANIFEST
        manifest = summarize.load(path)
        self.assertEqual(manifest["ngspice_argv"], ["ngspice", "-n", "-b"])
        for metadata in ({"schema_version": 1}, {"ngspice_argv": ["ngspice", "-b"]}):
            with self.subTest(metadata=metadata):
                path.write_text(json.dumps(manifest | metadata))
                with self.assertRaisesRegex(ValueError, "pinned ngspice startup"):
                    self.write_summary(self.rec, "--probe")
        archive = HERE / "records" / probe.PRE_PIN_RECORD
        args = [str(archive), "--root", str(HERE.parents[1])]
        with redirect_stdout(StringIO()) as result:
            summarize.main(args + ["--read"])
        self.assertEqual(json.loads(result.getvalue())["probe_provenance_sha256"], probe.PRE_PIN_MANIFEST_SHA)
        with self.assertRaisesRegex(ValueError, "pinned ngspice startup"):
            summarize.main(args + ["--verify"])

    def test_fleet_requires_requested_and_executed_startup_on_each_shard(self):
        request, = (self.rec / "controls").glob("*.request.json")
        submitted = summarize.load(request)
        self.assertEqual(submitted["options"]["ngspice_init"], bench.NGSPICE_INIT)
        submitted["options"]["ngspice_init"] = ["option gmin=1e-6", *bench.NGSPICE_INIT]
        request.write_text(json.dumps(submitted))
        self.assert_unit_missing("controls", "request does not pin ngspice startup")
        submitted["options"]["ngspice_init"] = bench.NGSPICE_INIT
        request.write_text(json.dumps(submitted))
        path, = (self.rec / "sets").rglob("report.json")
        report = summarize.load(path)
        shards = [{"unit_ids": [name], "worker_pdk": WORKER["pdk"],
                   "pdk_stamp_comparison": WORKER["pdk_stamp_comparison"], "ngspice_init": WORKER["ngspice_init"]}
                  for name in probe.NAMES]
        report["environment"]["remote"] = {"shards": shards}
        changed = ["option gmin=1e-6", *bench.NGSPICE_INIT]
        altered = {"source": "request", "lines": changed,
                   "sha256": "sha256:" + hashlib.sha256(("\n".join(changed) + "\n").encode()).hexdigest()}
        for init in (None, altered, WORKER["ngspice_init"] | {"source": "home"},
                     WORKER["ngspice_init"] | {"sha256": "0" * 64}):
            with self.subTest(init=init):
                shards[0]["ngspice_init"] = init
                path.write_text(json.dumps(report))
                out = self.summary()
                self.assert_unit_missing("controls", "worker ngspice startup", out)
                self.assertIsNone(out["worst_case"])
                self.assertEqual(out["controls"]["schematic_20ohm_route_ma"], 10.8722)
        shards[0]["ngspice_init"] = WORKER["ngspice_init"]
        path.write_text(json.dumps(report))
        self.assertEqual(self.summary()["missing_units"], [])
        # A correct request and worker stamp alone do not identify a substituted run.
        log = next((self.rec / "sets").rglob("controls/stdout.bin"))
        log.write_text(log.read_text().replace(bench.INIT_MARKER + "\n", ""))
        self.assert_unit_missing("controls", "simulator output does not confirm")

    def test_requests_and_result_reader_require_worker_stamp(self):
        for request in (self.rec / "controls").glob("*.request.json"):
            data = summarize.load(request)
            self.assertIs(data["options"]["require_pdk_match"], True)
            self.assertEqual(data["models"]["pdk_expect"]["stamp_sha256"], bench.pdk_stamp(bench.PDK_REVISION))
        self.record(self.survey(minimum=10.05))
        self.record(self.grid())
        member = self.envelopes[0]["requests"][0]
        path = self.rec / Path(member["report"]).relative_to("/old")
        original = summarize.load(path)
        for change in ("mismatch", "not_comparable", "missing", "different_digest", "image"):
            with self.subTest(change=change):
                data = json.loads(json.dumps(original))
                remote = data["environment"]["remote"]
                worker = remote["worker_environment"]
                if change == "missing":
                    del remote["worker_environment"]
                elif change == "different_digest":
                    worker["pdk"]["stamp_sha256"] = "a" * 64
                elif change == "image":
                    worker["pdk"]["stamp_scope"] = "image"
                else:
                    worker["pdk_stamp_comparison"]["status"] = change
                path.write_text(json.dumps(data))
                out = self.summary()
                self.assertFalse(out["complete"])
                self.assertEqual(out["controls"]["driver_supply_effect_ma"], {})
                self.assertIn("worker PDK does not match", " ".join(out["missing_units"]))
        # A good shard remains usable when a different worker ran the other deck.
        worker = original["environment"]["remote"]["worker_environment"]
        original["environment"]["remote"] = {"shards": [
            {"unit_ids": ["controls"], "worker_pdk": worker["pdk"],
             "ngspice_init": worker["ngspice_init"],
             "pdk_stamp_comparison": worker["pdk_stamp_comparison"]},
            {"unit_ids": ["schematic20"], "worker_pdk": worker["pdk"],
             "pdk_stamp_comparison": {"status": "mismatch"}}]}
        path.write_text(json.dumps(original))
        out = self.summary()
        self.assertFalse(out["complete"])
        self.assertEqual(len(out["controls"]["driver_supply_effect_ma"]), 4)
        self.assertIsNone(out["controls"]["schematic_20ohm_route_ma"])

    def start_campaign(self, name, survey_min, grid_min):
        if name:
            self.rec = self.root / name
            shutil.copytree(CURRENT / "networks", self.rec / "networks")
            self.envelopes = []
            self.record(self.control_logs(passing=True))
        self.record(self.survey(minimum=survey_min))
        self.record(self.grid(minimum=grid_min))
        self.save_reports()
        self.assertEqual(self.write_summary(), 0)
        return summarize.load(self.rec / "record.json")["result"]

    def test_same_stream_conflicting_rerun_cannot_leave_a_published_pass(self):
        first = self.start_campaign(None, 10.05, 10.2)
        second = self.start_campaign("conflicting", 10.051, 9.8)
        layout = self.root / "layout/program-current.json"
        published = summarize.load(layout)
        self.assertTrue(published["complete"])
        self.assertEqual(published["record"], first["record"])
        self.assertEqual(published["results"], first["results"])
        self.assertEqual(published["retained_shortfall"], {
            "record": second["record"], "minimum_current_ma": 9.8})
        self.assertEqual(published["worst_case"], second["worst_case"])
        self.assertEqual(published["driver_supply_model"]["margin_ua_vs_10_ma"], -200)
        self.assertIn("shortfall", published["driver_supply_model"]["status"])
        self.assertEqual(check_report_inputs.driver_supply_problems(published, root=self.root), [])
        # A later passing campaign can improve the primary coverage, but the
        # previously retained measurement must still bind the verdict.
        third = self.start_campaign("third", 10.049, 10.15)
        published = summarize.load(layout)
        self.assertEqual(published["record"], third["record"])
        self.assertEqual(published["retained_shortfall"]["record"], second["record"])
        self.assertEqual(published["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 9.8)
        self.assertEqual(check_report_inputs.driver_supply_problems(published, root=self.root), [])
        # The checker independently resolves the referenced record.
        published["retained_shortfall"]["record"] = "invented"
        self.assertIn("cannot verify retained shortfall record", " ".join(
            check_report_inputs.driver_supply_problems(published, root=self.root)))

    def test_ci_replays_primary_and_retained_fleet_records(self):
        passing = self.start_campaign(None, 10.05, 10.2)
        failing = self.start_campaign("conflicting", 10.051, 9.8)
        layout = self.root / "layout/program-current.json"
        retained = layout.read_bytes()
        (self.root / "layout/efuse_otp_array.gds").symlink_to(HERE.parents[1] / "layout/efuse_otp_array.gds")

        def check():
            return subprocess.run([sys.executable, "-I", check_report_inputs.__file__, "--root", str(self.root)],
                                  capture_output=True, text=True)

        ok = check()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        # A reference to a genuine 9.8 mA record cannot substantiate a 10.01 mA pass.
        layout.write_text(json.dumps(dict(passing, record=failing["record"])))
        wrong = check()
        self.assertEqual(wrong.returncode, 1)
        self.assertIn("published field results disagrees with campaign evidence", wrong.stdout + wrong.stderr)
        layout.write_bytes(retained)

        # A self-consistent saved summary must still agree with the raw fleet logs.
        raw = next((self.rec / "sets").rglob("pvt_nom_rail_ff_-40_r8c5/stdout.bin"))
        orig = raw.read_text()
        raw.write_text(with_fuse_current(orig, "v5p0_r200", 10.2, fuse_ohm=200))
        wrong = check()
        self.assertEqual(wrong.returncode, 1)
        self.assertIn("cannot verify retained shortfall record conflicting", wrong.stdout + wrong.stderr)
        self.assertIn("recorded result or coverage disagrees with replay", wrong.stdout + wrong.stderr)

    def test_partial_control_shortfall_invalidates_an_earlier_pass(self):
        first = self.start_campaign(None, 10.05, 10.2)
        second = self.root / "partial"
        logs = self.control_logs()
        logs["controls"] = "\n".join(line for line in logs["controls"].splitlines()
                                     if not line.startswith("i_high_rail_ideal "))
        self.record_probes(second, logs)
        self.assertEqual(self.write_summary(second, "--probe"), 4)
        published = summarize.load(self.root / "layout/program-current.json")
        self.assertEqual(published["results"], first["results"])
        self.assertEqual(published["retained_shortfall"]["minimum_current_ma"], 9.98459)
        self.assertIn("shortfall", published["driver_supply_model"]["status"])
        self.assertEqual(check_report_inputs.driver_supply_problems(published, root=self.root), [])

    def test_runner_finalizes_survey_when_pvt_preflight_returns_no_envelope(self):
        self.check_runner_failure("submit", 1)

    def test_runner_finalizes_survey_when_refined_extraction_fails(self):
        self.check_runner_failure("extract", 23)

    def test_runner_finalizes_survey_when_pvt_deck_generation_fails(self):
        self.check_runner_failure("bench", 2)

    def test_runner_recovers_members_after_interrupted_survey(self):
        self.check_runner_failure("interrupted-survey", 137)

    def test_runner_keeps_survey_and_readable_pvt_members_after_truncation(self):
        self.check_runner_failure("truncated-member", 4)

    def test_runner_retains_survey_shortfall_after_truncated_pvt_request(self):
        self.check_runner_failure("truncated-request", 4)

    def test_runner_publishes_shortfall_after_one_truncated_unit_stdout(self):
        self.check_runner_failure("truncated-stdout", 4)

    def test_runner_keeps_fleet_exit_code_after_unreadable_unit_stdout(self):
        self.check_runner_failure("invalid-stdout", 137)

    def check_runner_failure(self, stage, expected_rc):
        # The real runner uses cached networks and a simulated batch transport.
        self.record(self.survey())
        self.record(self.grid())
        fixture = self.rec
        repo = self.root / "runner"
        replay = repo / "sim/program-current-routed"
        replay.mkdir(parents=True)
        (repo / "sim/lib").mkdir()
        for name in ("run.sh", "bench.py", "summarize.py", "probe.py", "current_spec.py"):
            shutil.copyfile(HERE / name, replay / name)
        for name in ("bench_record.py", "pdk_env.sh"):
            shutil.copyfile(HERE.parent / "lib" / name, repo / "sim/lib" / name)
        shutil.copyfile(HERE.parent / "pdk.json", repo / "sim/pdk.json")
        archive = repo / bench.ARCHIVE.relative_to(HERE.parents[1])
        archive.parent.mkdir(parents=True)
        shutil.copyfile(bench.ARCHIVE, archive)
        (repo / "layout").mkdir()
        for name in ("efuse_otp_array.gds", "efuse_otp_array.gds.sha256"):
            (repo / "layout" / name).symlink_to(HERE.parents[1] / "layout" / name)
        if stage in ("truncated-stdout", "truncated-request"):
            prior = self.start_campaign("previous", 10.05, 10.2)
            self.assertTrue(prior["driver_supply_model"]["status"].startswith("pass_"))
            shutil.copytree(self.rec, repo / prior["record"])
            shutil.copyfile(self.root / "layout/program-current.json", repo / "layout/program-current.json")
        ciel = self.root / "ciel"
        pdk = ciel / "ciel/gf180mcu/versions" / bench.PDK_REVISION
        for variant in (bench.PDK_CONFIG["variant"], bench.PDK):
            models = pdk / variant / "libs.tech/ngspice"
            models.mkdir(parents=True)
            (pdk / variant / "SOURCES").write_text(f"open_pdks {bench.PDK_REVISION}\n")
            for name in bench.PDK_CONFIG["fleet_checked_model_files"]:
                (models / name).write_text("fixture model")
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        scripts = {
            "uv": """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

def arg(name):
    return sys.argv[sys.argv.index(name) + 1]

fixture = Path(os.environ["REPLAY_FLEET_FIXTURE"]) / "networks"
out = Path(arg("--out") + ".json")
out.parent.mkdir(parents=True, exist_ok=True)
if out.name.startswith("refined-"):
    if os.environ["REPLAY_FAIL_STAGE"] == "extract":
        print("refinement failed", file=sys.stderr)
        sys.exit(23)
    if os.environ["REPLAY_FAIL_STAGE"] == "bench":
        net = json.loads((fixture / out.name).read_text())
        net["address"] = [-1, -1]  # let the real PVT bench reject this extraction
        out.write_text(json.dumps(net))
        sys.exit(0)
out.write_bytes((fixture / out.name).read_bytes())
""",
            "klt": """#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("test klt")
    sys.exit(0)
stage = Path(sys.argv[sys.argv.index("-o") + 1])
failure = os.environ["REPLAY_FAIL_STAGE"]
if stage.name == "pvt" and failure == "submit":
    print("preflight refused", file=sys.stderr)
    sys.exit(1)
fixture = Path(os.environ["REPLAY_FLEET_FIXTURE"])
stage.mkdir(parents=True)
entries, aggregate = [], []
for arg in sys.argv:
    if not arg.endswith(".request.json"):
        continue
    request = Path(arg)
    stem = request.name.removesuffix(".request.json")
    directory = stage / stem
    status = "pending"
    if failure != "interrupted-survey" or stem in ("controls.decks.part00", "all.decks.part06"):
        shutil.copytree(fixture / "sets" / request.parent.name / stem, directory)
        # klt can be interrupted between closing report.json and updating this status.
        status = "running" if failure == "interrupted-survey" else "pass"
        if failure == "truncated-request" and stem == "pvt.decks.part01":
            request.write_text('{"decks": [')
        if failure == "truncated-member" and stem == "pvt.decks.part01":
            (directory / "report.json").write_text('{"units": [')
        if failure in ("truncated-stdout", "invalid-stdout") and stem == "pvt.decks.part01":
            unit = json.loads((directory / "report.json").read_text())["units"][0]
            (directory / unit["stdout"]).write_bytes(b"Cir" if failure == "truncated-stdout" else bytes([255]))
    entries.append({"index": len(entries), "request": arg, "dir": str(directory), "status": status})
    aggregate.append({"request": arg, "status": status, "report": str(directory / "report.json")})
(stage / "set-manifest.json").write_text(json.dumps({"schema_version": 1, "requests": entries}))
if failure == "interrupted-survey":
    print('{"requests": [')
    sys.exit(137)
print(json.dumps({"requests": aggregate}))
if stage.name == "pvt" and failure == "invalid-stdout":
    sys.exit(137)
""",
        }
        for name, script in scripts.items():
            path = bin_dir / name
            path.write_text(script)
            path.chmod(0o755)
        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "CIEL_ROOT": str(ciel),
               "REPLAY_FLEET_FIXTURE": str(fixture),
               "REPLAY_FAIL_STAGE": stage}
        run = subprocess.run(["bash", str(replay / "run.sh")], cwd=repo, env=env, capture_output=True, text=True)
        self.assertEqual(run.returncode, expected_rc, run.stdout + run.stderr)
        record, = (replay / "records").iterdir()
        saved = summarize.load(record / "record.json")
        out = saved["result"]
        if stage == "interrupted-survey":
            self.assertFalse((record / "set-report-survey.json").exists())
            self.assertTrue((record / "klt-survey.stdout").read_text())
            self.assertEqual(out["submission_exit_codes"], {"survey": 137})
            self.assertIn("survey/klt exited 137", out["missing_units"])
            self.assertTrue(any(path.endswith("sets/survey/set-manifest.json") for path in saved["submissions"]))
            self.assertEqual(len(out["controls"]["driver_supply_effect_ma"]), 4)
        elif stage in ("truncated-request", "truncated-member", "truncated-stdout", "invalid-stdout"):
            self.assertEqual(out["submission_exit_codes"], {"survey": 0, "pvt": 137 if stage == "invalid-stdout" else 0})
            if stage in ("truncated-request", "truncated-member"):
                kind = "request" if stage == "truncated-request" else "report"
                self.assertIn(f"pvt/pvt.decks.part01.request.json: unreadable member {kind}", out["missing_units"])
            else:
                failed = summarize.load(record / "sets/pvt/pvt.decks.part01/report.json")["units"][0]["id"]
                self.assertTrue(any(msg.startswith(f"{failed}/") for msg in out["missing_units"]))
            count = sum(point["cases"] for c, b in summarize.PAIRS
                        for point in out["results"][c]["by_body_connection"][b]["worst_address_program_grid"].values())
            self.assertEqual(count, 504 if stage in ("truncated-request", "truncated-member") else 531)
        elif stage == "submit":
            self.assertTrue((record / "klt-pvt.stdout").exists())
            self.assertEqual(out["submission_exit_codes"], {"pvt": 1, "survey": 0})
            self.assertIn("pvt/klt exited 1", out["missing_units"])
            for c, b in summarize.PAIRS:
                self.assertEqual(out["results"][c]["by_body_connection"][b]["refined_mesh_cell_um"], 0.5)
        else:
            self.assertEqual(out["submission_exit_codes"], {"survey": 0})
            self.assertEqual(out["pvt_preparation_exit_code"], expected_rc)
            self.assertIn(f"pvt/preparation exited {expected_rc}", out["missing_units"])
            self.assertTrue((record / "prepare-pvt.stderr").read_text())
        self.assertEqual(out["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"], 9.0)
        self.assertFalse(out["complete"])
        count = sum(out["results"][c]["by_body_connection"].get(b, {}).get("all_address_cases", 0)
                    for c, b in summarize.PAIRS)
        self.assertEqual(count, 128 if stage == "interrupted-survey" else 1024)
        published = summarize.load(repo / "layout/program-current.json")
        if stage in ("truncated-stdout", "truncated-request"):
            self.assertEqual(published["record"], prior["record"])
            self.assertEqual(published["retained_shortfall"], {"record": out["record"], "minimum_current_ma": 9.0})
            self.assertTrue(published["driver_supply_model"]["status"].startswith("shortfall_"))
            self.assertEqual(check_report_inputs.driver_supply_problems(published, root=repo), [])
        else:
            self.assertEqual(out, published)
        replayed = subprocess.run([sys.executable, "-I", str(replay / "summarize.py"), str(record),
                                   "--read", "--root", str(repo)], cwd=repo, capture_output=True, text=True)
        self.assertEqual(replayed.returncode, 0, replayed.stderr)
        self.assertEqual(json.loads(replayed.stdout), out)

    def test_decks_drive_column_and_terminate_sense(self):
        network = bench.Extraction.read(self.rec / "networks/worst.json")
        decks = bench.build_controls(network, "31,7", False) + bench.build_schematic(False)
        for name, text in decks:
            count = text.count(".subckt a_")
            self.assertEqual(text.count("Rcol col_sel vdd33 1"), count)
            self.assertEqual(text.count("Rsbl sbl 0 1G"), count)
            self.assertEqual(text.count(".meas dc v_col_sel_"), count)
            self.assertEqual(text.count(".meas dc v_rdvprog_"), 0 if name == "schematic20" else count)
        survey = bench.Extraction.read(self.rec / "networks/all.json")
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
