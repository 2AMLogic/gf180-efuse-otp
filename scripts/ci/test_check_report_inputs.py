import hashlib
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import check_report_inputs as cri

REPO_ROOT = Path(__file__).resolve().parents[2]

ARRAY = b"array gds bytes\n"
CTRL = b"ctrl gds bytes\n"  # shared by the drc-ctrl and lvs-ctrl shapes
NETLIST = b"module efuse_otp_ctrl;\nendmodule\n"
VARIANT_NETLIST = b"module efuse_otp_ctrl_2x2;\nendmodule\n"
# The historical dff2f9c-era drift: a report recording e9786490... beside a
# stream hashing 186be6b6.... Seeded here as a tmp tree, never by editing a
# committed artifact.
DRIFT = "sha256:" + "e9786490" + "0" * 56


def sha(data):
    return hashlib.sha256(data).hexdigest()


def report(role, field, stream_path, data, scope="repo", recorded=None,
           extra=None):
    """A layout report naming its input stream the way the generators do."""
    node = {"provenance": {"input": {
        "role": role,
        "content_hash": recorded if recorded is not None else "sha256:" + sha(data),
    }}}
    if field is not None:
        node[field] = {"path": stream_path, "scope": scope}
    if extra:
        node.update(extra)
    return node


def variant_pnr_report(recorded=None):
    """The layout/variant-2x2/pnr-report.json shape: the pnr-report shape one
    directory below layout/, naming the variant netlist under rtl/variant-2x2/
    and carrying the same scratch def_path / gds_path / verilog_path entries a
    heuristic would mis-follow."""
    scratch = "layout/variant-2x2/.klt/place-and-route/"
    return report("netlist", "netlist", "rtl/variant-2x2/efuse_otp_ctrl.gl.v",
                  VARIANT_NETLIST, recorded=recorded,
                  extra={"def_path": {"path": scratch + "x.def", "scope": "repo"},
                         "gds_path": {"path": scratch + "x.gds", "scope": "repo"},
                         "verilog_path": {"path": scratch + "x.v", "scope": "repo"}})


def passing_current(complete=True):
    """A routed diagnostic with independent controls and four measured pairs."""
    coverage, results, effects, widths = {}, {}, {}, {}
    minima = {"binding_case": 10.01, "all_address_sweep": 10.1 if complete else None,
              "worst_address_135_point_grid": 10.2 if complete else None}
    model = {"status": "pass" if complete else "incomplete", "minimum_with_local_supplies_ma": minima}
    address = {"row": 0, "physical_column": 7, "logical_bit": 0}
    for corner, field in (("nom", "nominal_corner_ma"), ("high", "high_corner_ma")):
        model[field] = {"local_tap_driver_supplies": {}, "external_pin_driver_supplies": {}}
        bodies = {}
        for body in ("source", "rail"):
            pair = f"{corner}_{body}"
            effects[pair] = {"local_tap": 10.01, "external_pin": 10.10}
            widths[pair] = 1.04
            model[field]["local_tap_driver_supplies"][body] = 10.01
            model[field]["external_pin_driver_supplies"][body] = 10.10
            state = "complete" if complete else "not run"
            coverage[pair] = {"all_address_sweep": state, "worst_address_135_point_grid": state}
            if complete:
                bodies[body] = {"all_address_cases": 256, "all_address_passing": 256,
                                "all_address_minimum_ma": 10.1,
                                "all_address_worst": address, "grid_address": address,
                                "refined_address_is_sweep_worst": True, "refined_mesh_cell_um": 0.5,
                                "worst_address_program_grid": {
                                    fuse: {"cases": 45, "passing": 45, "minimum_current_ma": 10.2}
                                    for fuse in ("140", "200", "260")}}
        results[corner] = {"by_body_connection": bodies}
    return {"driver_supply_model": model, "complete": complete, "coverage": coverage,
            "extraction": {"mesh_cell_um": 0.5}, "extraction_all_address": {"mesh_cell_um": 1.0},
            "results": results, "missing_units": [], "controls": {"driver_supply_effect_ma": effects,
                "address": {"row": 31, "physical_column": 7, "logical_bit": 0},
                "schematic_20ohm_route_ma": 10.87, "undersized_4um_select_local_supplies_ma": widths}}


def clean_tree():
    """The eleven gated layout/ reports -- ten at the root plus the
    variant-2x2 P&R report the recursive glob reaches -- and the two skipped
    ones, all matching."""
    return {
        "layout/efuse_otp_array.gds": ARRAY,
        "layout/efuse_otp_ctrl.gds": CTRL,
        "rtl/efuse_otp_ctrl.gl.v": NETLIST,
        "layout/drc-array.report.json":
            report("layout", "file", "layout/efuse_otp_array.gds", ARRAY),
        "layout/drc-ctrl.report.json":
            report("layout", "file", "layout/efuse_otp_ctrl.gds", CTRL),
        # The routed analog cells (efuse_ls, efuse_rowdrv, efuse_coldrv): each
        # DRC'd and LVS'd as a top of the analog stream, so the report names
        # efuse_otp_array.gds, not a per-cell stream.
        **{f"layout/{kind}-{cell}.report.json":
           report("layout", "file", "layout/efuse_otp_array.gds", ARRAY)
           for kind in ("drc", "lvs") for cell in ("ls", "rowdrv", "coldrv")},
        # The lvs-ctrl shape: role layout, resolved via .layout.path, no .file.
        "layout/lvs-ctrl.report.json":
            report("layout", "layout", "layout/efuse_otp_ctrl.gds", CTRL),
        # The pnr-report shape: stream outside layout/, plus the def_path /
        # gds_path / verilog_path fields a heuristic would mis-follow.
        "layout/pnr-report.json":
            report("netlist", "netlist", "rtl/efuse_otp_ctrl.gl.v", NETLIST,
                   extra={"def_path": {"path": "layout/.klt/place-and-route/x.def",
                                       "scope": "repo"},
                          "gds_path": {"path": "layout/.klt/place-and-route/x.gds",
                                       "scope": "repo"},
                          "verilog_path": {"path": "layout/.klt/place-and-route/x.v",
                                           "scope": "repo"}}),
        # The efuse_otp_array.report.json shape: no provenance block at all.
        "layout/efuse_otp_array.report.json":
            {"array": [], "bbox_um": [0, 0, 1, 1], "top_cell": "efuse_otp_array"},
        # The variant-2x2 subtree (#474): pnr-report.json beside
        # efuse_otp_ctrl.gds, both regenerated in place by
        # rtl/variant-2x2/run.sh, reached through the recursive glob; and the
        # variant fill report, the same provenance: null shape as the root
        # fill-*.report.json files.
        "rtl/variant-2x2/efuse_otp_ctrl.gl.v": VARIANT_NETLIST,
        "layout/variant-2x2/pnr-report.json": variant_pnr_report(),
        "layout/variant-2x2/fill-ctrl.report.json":
            {"all_pass": True, "input": "routed.gds",
             "output": "efuse_otp_ctrl.gds", "provenance": None},
    }


def make_tree(case, files):
    root = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, root, ignore_errors=True)
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, (bytes, bytearray)):
            p.write_bytes(content)
        elif isinstance(content, str):
            p.write_text(content)
        else:
            p.write_text(json.dumps(content))
    return root


class Test(unittest.TestCase):
    def run_main(self, files, args=()):
        out = StringIO()
        with redirect_stdout(out):
            rc = cri.main(["--root", str(make_tree(self, files)), *args])
        return rc, out.getvalue()

    def check_counting_reads(self, root):
        reads = []
        read_bytes = Path.read_bytes

        def counting(path):
            reads.append(path)
            return read_bytes(path)

        with mock.patch.object(Path, "read_bytes", counting):
            result = cri.check(root)
        return result, reads

    def test_clean_tree_passes(self):
        rc, out = self.run_main(clean_tree())
        self.assertEqual(rc, 0)
        self.assertIn("11 report input hash(es) match", out)
        self.assertIn("2 skipped", out)

    def test_clean_run_lists_each_gated_report(self):
        # A clean run names every pair it checked, so a report's coverage is
        # read off the CI log rather than inferred from the count (#474).
        rc, out = self.run_main(clean_tree())
        self.assertEqual(rc, 0, out)
        variant = ("layout/variant-2x2/pnr-report.json -> "
                   "rtl/variant-2x2/efuse_otp_ctrl.gl.v")
        for pair in ("layout/drc-array.report.json -> layout/efuse_otp_array.gds",
                     "layout/pnr-report.json -> rtl/efuse_otp_ctrl.gl.v",
                     variant):
            self.assertIn(pair, out)
        # One line per gated report; the skipped ones are not "checked".
        self.assertEqual(sum(" -> " in line for line in out.splitlines()), 11)

    def test_empty_tree_passes_vacuously(self):
        # An empty tree gates nothing, so main() takes its vacuous-pass
        # branch and check:ci is green with nothing seeded. No gated pair
        # is exercised here -- the real-tree pin lives in
        # test_real_tree_gates_fortyone_reports.
        rc, out = self.run_main({})
        self.assertEqual(rc, 0, out)
        self.assertIn("passes vacuously", out)

    def test_real_tree_gates_fortyseven_reports(self):
        problems, gated, skipped, _ = cri.check(REPO_ROOT)
        self.assertEqual(problems, [])
        # The 24 the old non-recursive glob reached, plus
        # layout/variant-2x2/pnr-report.json (#474) and
        # layout/erc-array-ties.report.json, plus
        # layout/lvs-array.report.json, plus the 2 x 2 array
        # variant's five under layout/variant-2x2/ (#466): drc-array{,.native}
        # and the fuse-aware checker's intact, swap and bridge reports, plus
        # the 2 x 2 die-top's five under layout/ (#468):
        # drc-die-top.{native,antenna,density} and lvs-die-top{,-ctrl}, plus
        # three more die-top reports (#524), each naming layout/die_top.gds:
        # the placed array's native DRC and fuse-aware LVS, and the die-level
        # runset probe, plus the CUP census (#540),
        # layout/drc-die-top.cup-census.report.json, on the same stream, plus
        # the 8 x 8 variant's six under layout/variant-8x8/: pnr-report.json,
        # drc-array{,.native} and the three fuse-aware LVS reports. The
        # program-current diagnostic measures the #581 stream. The older
        # digest-named record remains historical.
        self.assertEqual(gated, 47)
        # Skipped (no provenance.input.content_hash): efuse_otp_array.report.json
        # (generator report), die_top.report.json (#468 generator report), plus
        # the fill-*.report.json files, whose input is the generators' unwritten
        # intermediate -- the root filled streams are gated by
        # regen-gds.sh/pnr.sh byte compares and the drc.sh input hashes instead
        # (#310), the controller variants' by rtl/variant-{2x2,8x8}/run.sh --check,
        # the array variants' by design/variant-{2x2,8x8}/run.sh --check, and the die
        # top by layout/die-top.sh --check. Seven through #468, plus three under
        # layout/variant-8x8/ (efuse_otp_array.report.json, fill-{array,ctrl}.report.json).
        self.assertEqual(skipped, 10)

    def test_real_tree_reads_each_stream_once(self):
        (problems, gated, _, checked), reads = self.check_counting_reads(
            REPO_ROOT)
        self.assertEqual(problems, [])
        streams = {REPO_ROOT / stream for _, stream in checked}
        self.assertGreater(gated, len(streams))
        self.assertEqual(sorted(p for p in reads if p in streams),
                         sorted(streams))

    def test_program_current_is_bound_to_delivered_array(self):
        stream = "layout/efuse_otp_array.gds"
        report_path = "layout/program-current.json"
        record = {"gds": stream, "sha256": sha(ARRAY),
                  "driver_supply_model": {
                      "status": "shortfall_against_10_ma_with_local_driver_supplies",
                      "high_corner_ma": {"local_tap_driver_supplies": {
                          "source_tied_bodies": 10.0433,
                          "vprog_pmos_vss_nmos_bodies": 9.97635}}}}
        files = {stream: ARRAY, report_path: record}
        rc, out = self.run_main(files)
        self.assertEqual(rc, 0, out)
        self.assertIn("1 report input hash(es) match", out)

        for change, error in (({"sha256": "0" * 64}, "does not match stream"),
                              ({"gds": "layout/efuse_otp_ctrl.gds"}, "gds must name")):
            with self.subTest(change=change):
                rc, out = self.run_main({**files, report_path: {**record, **change}})
                self.assertEqual(rc, 1, out)
                self.assertIn(report_path, out)
                self.assertIn(error, out)

    def test_program_current_requires_local_driver_supply_case(self):
        # A replay that gives Xrd/Xcd ideal external-pin supplies must not
        # stand alone, and a sub-10 mA local-tap result cannot be labeled a pass.
        stream = "layout/efuse_otp_array.gds"
        report_path = "layout/program-current.json"
        base = {"gds": stream, "sha256": sha(ARRAY)}
        local = {"high_corner_ma": {"local_tap_driver_supplies": {"a": 9.97635}}}
        for model, error in (
                (None, "driver_supply_model is missing"),
                ({**local, "status": "pass"}, "not a shortfall"),
                ({"high_corner_ma": {}, "status": "x"}, "local_tap_driver_supplies")):
            with self.subTest(model=model):
                record = dict(base)
                if model is not None:
                    record["driver_supply_model"] = model
                rc, out = self.run_main({stream: ARRAY, report_path: record})
                self.assertEqual(rc, 1, out)
                self.assertIn(error, out)

    def test_program_current_rejects_pass_below_target_on_any_corner(self):
        # The nominal corner, a sweep minimum or a labelled pass: each recorded
        # local-tap figure is judged against 10 mA, not only the high corner.
        base = passing_current()
        model = base["driver_supply_model"]
        self.assertEqual(cri.driver_supply_problems(base), [])
        base["controls"]["driver_supply_effect_ma"]["nom_rail"]["local_tap"] = 9.99
        model["nominal_corner_ma"]["local_tap_driver_supplies"]["rail"] = 9.99
        self.assertIn("below 10 mA", "\n".join(cri.driver_supply_problems(base)))
        base["controls"]["driver_supply_effect_ma"]["nom_rail"]["local_tap"] = 10.01
        model["nominal_corner_ma"]["local_tap_driver_supplies"]["rail"] = 10.01
        model["status"] = "shortfall_against_10_ma"
        self.assertIn("is 'shortfall_against_10_ma'", "\n".join(cri.driver_supply_problems(base)))
        del model["nominal_corner_ma"]["local_tap_driver_supplies"]
        self.assertIn("nominal_corner_ma.local_tap_driver_supplies", "\n".join(cri.driver_supply_problems(base)))

    def test_a2_pass_requires_calibrated_controls(self):
        for field, value in (("schematic_20ohm_route_ma", 5.0),
                             ("undersized_4um_select_local_supplies_ma", 10.0)):
            with self.subTest(field=field):
                data = passing_current()
                if field == "schematic_20ohm_route_ma":
                    data["controls"][field] = value
                    data["controls"]["schematic_record_ma"] = value
                else:
                    data["controls"][field]["nom_source"] = value
                self.assertIn("cannot claim an A2 pass", " ".join(cri.driver_supply_problems(data)))

    def test_passing_replay_requires_a_campaign_record(self):
        stream = "layout/efuse_otp_array.gds"
        data = {"gds": stream, "sha256": sha(ARRAY), **passing_current()}
        rc, message = self.run_main({stream: ARRAY, "layout/program-current.json": data})
        self.assertEqual(rc, 1)
        self.assertIn("missing record reference", message)

    def test_program_current_checks_measured_sweeps(self):
        data = passing_current()
        model = data["driver_supply_model"]
        body = data["results"]["high"]["by_body_connection"]["rail"]
        body["all_address_minimum_ma"] = 9.90
        body["worst_address_program_grid"]["260"]["minimum_current_ma"] = 9.80
        errors = "\n".join(cri.driver_supply_problems(data))
        self.assertIn("measured minimum in results is 9.9", errors)
        self.assertIn("measured minimum in results is 9.8", errors)
        self.assertIn("below 10 mA", errors)
        model["minimum_with_local_supplies_ma"].update(
            binding_case=9.8, all_address_sweep=9.9, worst_address_135_point_grid=9.8)
        model["status"] = "shortfall"
        body["all_address_passing"] = 255
        body["worst_address_program_grid"]["260"]["passing"] = 44
        self.assertEqual(cri.driver_supply_problems(data), [])
        for bad in ("9.95", True, float("inf"), float("nan")):
            with self.subTest(bad=bad):
                body["worst_address_program_grid"]["260"]["minimum_current_ma"] = bad
                self.assertIn("minimum_current_ma must be a finite current",
                              "\n".join(cri.driver_supply_problems(data)))

    def test_binding_measurements_require_the_documented_mesh_pitches(self):
        data = passing_current()
        rail = data["results"]["high"]["by_body_connection"]["rail"]
        for group, key, value, error in (
                (data["extraction"], "mesh_cell_um", 2, "fixed control measurements require"),
                (data["extraction_all_address"], "mesh_cell_um", True, "survey measurements require"),
                (rail, "refined_mesh_cell_um", 1.0, "refined_mesh_cell_um must be 0.5")):
            with self.subTest(error=error):
                previous = group[key]
                group[key] = value
                self.assertIn(error, "\n".join(cri.driver_supply_problems(data)))
                group[key] = previous

    def test_program_current_allows_only_unrun_sweep_nulls(self):
        data = passing_current(complete=False)
        model = data["driver_supply_model"]
        self.assertEqual(cri.driver_supply_problems(data), [])
        for bad in ("9.95", False, float("nan"), float("inf")):
            with self.subTest(bad=bad):
                model["minimum_with_local_supplies_ma"]["all_address_sweep"] = bad
                self.assertIn("all_address_sweep must be a finite current",
                              "\n".join(cri.driver_supply_problems(data)))
        model["minimum_with_local_supplies_ma"]["all_address_sweep"] = None
        model["status"] = "pass"
        data["complete"] = True
        self.assertIn("incomplete program-current coverage", "\n".join(cri.driver_supply_problems(data)))

    def test_fixed_controls_and_binding_claim_checked_independently(self):
        data = passing_current()
        data["controls"]["driver_supply_effect_ma"]["high_rail"]["local_tap"] = 9.98459
        errors = "\n".join(cri.driver_supply_problems(data))
        self.assertIn("must match controls.driver_supply_effect_ma.high_rail.local_tap", errors)
        self.assertIn("9.98459 mA", errors)
        self.assertIn("below 10 mA", errors)
        data = passing_current()
        data["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"] = 9.0
        data["driver_supply_model"]["status"] = "shortfall"
        self.assertIn("lowest measured local-tap current (10.01 mA)", "\n".join(cri.driver_supply_problems(data)))

    def test_complete_requires_each_pair_and_its_measured_case_counts(self):
        for defect in ("coverage", "pair", "survey", "grid", "fuse", "winner", "request"):
            with self.subTest(defect=defect):
                data = passing_current()
                bodies = data["results"]["nom"]["by_body_connection"]
                entry = bodies["source"]
                if defect == "coverage":
                    data["coverage"]["nom_rail"]["all_address_sweep"] = "not run"
                elif defect == "pair":
                    del bodies["rail"]
                elif defect == "survey":
                    entry["all_address_cases"] = 255
                elif defect == "grid":
                    entry["worst_address_program_grid"]["140"]["cases"] = 44
                elif defect == "fuse":
                    del entry["worst_address_program_grid"]["260"]
                elif defect == "winner":
                    entry["refined_address_is_sweep_worst"] = False
                else:
                    data["missing_units"].append("controls")
                self.assertIn("incomplete program-current coverage", "\n".join(cri.driver_supply_problems(data)))

    def test_program_current_rejects_contradictory_passing_counts(self):
        for survey_count, grid_count in ((255, 44), (257, 46), (True, False), (None, -1), (256.0, 45.0)):
            with self.subTest(survey_count=survey_count, grid_count=grid_count):
                data = passing_current()
                rail = data["results"]["high"]["by_body_connection"]["rail"]
                rail["all_address_passing"] = survey_count
                rail["worst_address_program_grid"]["260"]["passing"] = grid_count
                errors = "\n".join(cri.driver_supply_problems(data))
                self.assertIn("all_address: passing", errors)
                self.assertIn("worst_address_program_grid.260: passing", errors)
        data = passing_current()
        rail = data["results"]["high"]["by_body_connection"]["rail"]
        rail["all_address_minimum_ma"] = 9.9
        rail["worst_address_program_grid"]["260"]["minimum_current_ma"] = 9.8
        model = data["driver_supply_model"]
        model["status"] = "shortfall"
        model["minimum_with_local_supplies_ma"].update(
            binding_case=9.8, all_address_sweep=9.9, worst_address_135_point_grid=9.8)
        errors = "\n".join(cri.driver_supply_problems(data))
        self.assertIn("passing count 256 of 256", errors)
        self.assertIn("passing count 45 of 45", errors)
        rail["all_address_passing"] = 255
        rail["worst_address_program_grid"]["260"]["passing"] = 44
        self.assertTrue(cri.full_coverage(data))
        self.assertEqual(cri.driver_supply_problems(data), [])

    def test_recorded_hash_mismatch_fails(self):
        files = clean_tree()
        files["layout/drc-array.report.json"] = report(
            "layout", "file", "layout/efuse_otp_array.gds", ARRAY,
            recorded=DRIFT)
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("layout/drc-array.report.json", out)
        self.assertIn("e9786490", out)
        self.assertIn("layout/efuse_otp_array.gds", out)
        self.assertIn(sha(ARRAY), out)

    def test_mismatch_fails_via_layout_path(self):
        # Prove the lvs-ctrl shape is gated, not skipped.
        files = clean_tree()
        files["layout/lvs-ctrl.report.json"] = report(
            "layout", "layout", "layout/efuse_otp_ctrl.gds", CTRL,
            recorded=DRIFT)
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("layout/lvs-ctrl.report.json", out)

    def test_unknown_role_fails(self):
        files = clean_tree()
        files["layout/drc-array.report.json"] = report(
            "spice", "file", "layout/efuse_otp_array.gds", ARRAY)
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("unknown provenance.input.role 'spice'", out)

    def test_missing_role_field_fails(self):
        # The controller-sta shape: role layout, no .file, no .layout, but a
        # def_path into the uncommitted layout/.klt/ tree. Must fail rather
        # than silently follow def_path.
        files = clean_tree()
        files["layout/drc-array.report.json"] = report(
            "layout", None, None, ARRAY,
            extra={"def_path": {"path": "layout/.klt/place-and-route/x.def",
                                "scope": "repo"}})
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("none of .file.path or .layout.path carries a string path", out)
        # The def_path was never followed: no .klt path anywhere in the output.
        self.assertNotIn(".klt", out)

    def test_non_string_path_fails(self):
        files = clean_tree()
        bad = report("layout", "file", "layout/efuse_otp_array.gds", ARRAY)
        bad["file"]["path"] = 123
        files["layout/drc-array.report.json"] = bad
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("none of .file.path or .layout.path carries a string path", out)

    def test_non_repo_scope_fails(self):
        files = clean_tree()
        files["layout/drc-array.report.json"] = report(
            "layout", "file", "layout/efuse_otp_array.gds", ARRAY, scope="work")
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("scope 'work', not \"repo\"", out)

    def test_absent_stream_file_fails(self):
        files = clean_tree()
        files["layout/drc-array.report.json"] = report(
            "layout", "file", "layout/ghost.gds", ARRAY)
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("layout/ghost.gds", out)
        self.assertIn("not present in the tree", out)

    def test_no_provenance_skipped(self):
        problems, gated, skipped, _ = cri.check(make_tree(self, clean_tree()))
        self.assertEqual(problems, [])
        self.assertEqual(gated, 11)
        self.assertEqual(skipped, 2)

    def test_hash_without_prefix_matches(self):
        files = clean_tree()
        files["layout/drc-array.report.json"] = report(
            "layout", "file", "layout/efuse_otp_array.gds", ARRAY,
            recorded=sha(ARRAY))
        rc, out = self.run_main(files)
        self.assertEqual(rc, 0, out)

    def test_unparseable_report_is_defect(self):
        files = clean_tree()
        files["layout/drc-array.report.json"] = "{not json"
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("unparseable JSON", out)

    def test_non_object_report_is_defect(self):
        files = clean_tree()
        files["layout/drc-array.report.json"] = "[]"
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("top level must be a JSON object", out)

    def test_stream_outside_layout_gated_normally(self):
        # The glob bounds which reports are read, never which streams may be
        # named: pnr-report names rtl/... and must be checked like the rest.
        files = clean_tree()
        files["layout/pnr-report.json"] = report(
            "netlist", "netlist", "rtl/efuse_otp_ctrl.gl.v", NETLIST,
            recorded=DRIFT)
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("layout/pnr-report.json", out)
        self.assertIn("rtl/efuse_otp_ctrl.gl.v", out)

    def test_nested_variant_report_mismatch_fails(self):
        # The #474 regression: layout/variant-2x2/pnr-report.json sits one
        # directory below layout/, which the old non-recursive glob never
        # read, so a variant netlist regenerated without a P&R re-run drifted
        # silently. The recursive glob must fail it like a root report.
        files = clean_tree()
        drifted = variant_pnr_report(recorded=DRIFT)
        files["layout/variant-2x2/pnr-report.json"] = drifted
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1)
        self.assertIn("layout/variant-2x2/pnr-report.json", out)
        self.assertIn("rtl/variant-2x2/efuse_otp_ctrl.gl.v", out)
        self.assertIn("e9786490", out)
        # Hashed against its own stream, not the 32 x 8 netlist it shadows.
        self.assertIn(sha(VARIANT_NETLIST), out)
        self.assertNotIn(sha(NETLIST), out)

    def test_stream_named_by_two_reports_is_read_once(self):
        stream = "layout/efuse_otp_array.gds"
        good = "layout/drc-array.report.json"
        stale = "layout/drc-ls.report.json"
        files = {stream: ARRAY,
                 good: report("layout", "file", stream, ARRAY),
                 stale: report("layout", "file", stream, ARRAY,
                               recorded=DRIFT)}
        root = make_tree(self, files)
        (problems, gated, _, checked), reads = self.check_counting_reads(root)
        self.assertEqual(reads.count(root / stream), 1)
        self.assertEqual((gated, checked), (2, [(root / good, stream)]))
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith(f"{root}/{stale}: "),
                        problems[0])
        self.assertIn(f"(actual sha256:{sha(ARRAY)})", problems[0])

        regenerated = ARRAY + b"regenerated\n"
        (root / stream).write_bytes(regenerated)
        (problems, gated, _, checked), reads = self.check_counting_reads(root)
        self.assertEqual(reads.count(root / stream), 1)
        self.assertEqual((gated, checked), (2, []))
        self.assertEqual(len(problems), 2)
        for problem, name in zip(problems, (good, stale)):
            self.assertTrue(problem.startswith(f"{root}/{name}: "), problem)
            self.assertIn(f"(actual sha256:{sha(regenerated)})", problem)

    def test_scratch_tree_reports_are_not_gated(self):
        # layout/**/ also reaches the gitignored klt scratch trees --
        # layout/.klt/, layout/.pnr.*/ and layout/variant-2x2/.klt/ -- on any
        # host that ran the flows; CI's fresh checkout has none. Scratch is not
        # evidence: an unparseable stray report there must not turn check:ci
        # red with nothing committed having changed.
        files = clean_tree()
        for stray in ("layout/.klt/place-and-route/pnr-report.json",
                      "layout/.pnr.4711/pnr-report.json",
                      "layout/variant-2x2/.klt/place-and-route/pnr-report.json"):
            files[stray] = "{not json"
        rc, out = self.run_main(files)
        self.assertEqual(rc, 0, out)
        self.assertIn("11 report input hash(es) match", out)


if __name__ == "__main__":
    unittest.main()
