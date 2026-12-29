"""Self-tests for the two post-route gates: verification/runner.py's PASS
verdict and layout/pnr.sh --check's requested timing outputs (#305).

Hermetic: the runner's klt subprocess and pnr.sh's klt wrapper are stubbed."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "verification"))
import runner  # noqa: E402


def report(names, annotated=True, status="passed"):
    return {"status": "pass" if status == "passed" else "fail", "test_count": len(names),
            "tests": [{"name": n, "status": status} for n in names],
            "environment": {"sdf": {"annotated": annotated}}}


class PostRouteVerdict(unittest.TestCase):
    names = sorted(runner.expected_tests())

    def test_expected_suite_is_the_committed_bench(self):
        self.assertEqual(len(self.names), 12)

    def test_complete_annotated_suite_passes(self):
        self.assertEqual(runner.post_route_evidence_problems(report(self.names), True), [])

    def test_incomplete_or_inconsistent_report_fails(self):
        for doc in (report(["test_busy_idle_low"]),
                    report([]),
                    report(self.names + [self.names[0]]),
                    report(self.names, status="skipped"),
                    {**report(self.names), "test_count": 1},
                    {**report(self.names, status="failed"), "status": "pass"}):
            self.assertTrue(runner.post_route_evidence_problems(doc, True), doc)

    def test_sdf_run_requires_annotation(self):
        for annotated in (False, None, "true"):
            doc = report(self.names, annotated=annotated)
            self.assertTrue(runner.post_route_evidence_problems(doc, True))
        self.assertEqual(runner.post_route_evidence_problems(
            report(self.names, annotated=None), False), [])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.build = Path(tmp.name) / "build"
        self.output = Path(tmp.name) / "reports"
        self.tag = "32x8_nom_postroute"

    def main(self, *argv, doc=None):
        def fake_klt(cmd, **kwargs):
            artifacts = Path(cmd[cmd.index("-o") + 1])
            artifacts.mkdir()
            (artifacts / "results_icarus.xml").write_text(str(len(doc["tests"])))
            return subprocess.CompletedProcess(cmd, 0 if doc["status"] == "pass" else 3,
                                               json.dumps(doc), "")

        with mock.patch.object(runner, "BUILD", self.build), \
                mock.patch.object(subprocess, "run", side_effect=fake_klt) as run, \
                mock.patch.object(sys, "argv", ["runner.py", *argv, "--reports", str(self.output)]), \
                mock.patch.dict("os.environ"), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            try:
                return runner.main(), run.call_count
            except SystemExit as e:
                return e.code, run.call_count

    def evidence(self):
        files = (self.build / "requests" / f"fv-{self.tag}.json",
                 self.output / f"{self.tag}.report.json",
                 self.output / self.tag / "results_icarus.xml")
        return [path.read_bytes() for path in files]

    def test_filtered_invocation_cannot_publish(self):
        partial = report(["test_busy_idle_low"])
        for key in ("COCOTB_TEST_FILTER", "COCOTB_TESTCASE"):
            with mock.patch.dict("os.environ", {key: "test_busy_idle_low"}):
                self.assertEqual(self.main("--post-route-sdf", doc=partial), (1, 0))
        self.assertFalse(self.output.exists())
        self.assertEqual(self.main("--post-route-sdf", doc=partial), (1, 1))
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertFalse((self.build / "requests").exists())

        full = report(self.names, status="failed")
        self.assertEqual(self.main("--post-route-sdf", doc=full), (1, 1))
        before = self.evidence()
        self.assertEqual(json.loads(before[1]), full)
        for invalid in (partial, report(self.names, annotated=False)):
            self.assertEqual(self.main("--post-route-sdf", doc=invalid), (1, 1))
            self.assertEqual(self.evidence(), before)
        self.assertEqual(self.main("--post-route-sdf", doc=report(self.names)), (0, 1))
        self.assertEqual(json.loads(self.evidence()[1])["status"], "pass")

    def test_alternate_bench_cannot_replace_nominal(self):
        self.main("--post-route-sdf", doc=report(self.names, status="failed"))
        before = self.evidence()
        self.main("--post-route-sdf", "--search-path", "/alternate", doc=report(self.names))
        self.assertEqual(self.evidence(), before)
        diagnostic = self.output / "diagnostics" / f"{self.tag}.report.json"
        self.assertEqual(json.loads(diagnostic.read_text())["status"], "pass")
        req = self.build / "requests" / "diagnostics" / f"fv-{self.tag}.json"
        self.assertEqual(json.loads(req.read_text())["testbench"]["search_path"], "/alternate")
        self.assertTrue((diagnostic.parent / self.tag / "results_icarus.xml").is_file())

    def test_alternate_module_cannot_replace_control(self):
        self.tag += "_zerodelay"
        self.main("--post-route-gl", doc=report(self.names, status="failed"))
        before = self.evidence()
        self.main("--post-route-sdf", "--module", "test_efuse_otp_ctrl_zerodelay",
                  doc=report(self.names))
        self.assertEqual(self.evidence(), before)

    def test_only_the_netlist_runs_are_gate_level(self):
        """The bench's dout exception must not reach an RTL run, even from an
        exported EFUSE_GATE_LEVEL."""
        def level(*argv):
            seen = []

            def fake_klt(cmd, env=None, **kwargs):
                seen.append(env["EFUSE_GATE_LEVEL"])
                doc = report(self.names)
                (Path(cmd[cmd.index("-o") + 1])).mkdir()
                return subprocess.CompletedProcess(cmd, 0, json.dumps(doc), "")

            with mock.patch.object(runner, "BUILD", self.build), \
                    mock.patch.object(subprocess, "run", side_effect=fake_klt), \
                    mock.patch.object(sys, "argv",
                                      ["runner.py", *argv, "--reports", str(self.output)]), \
                    mock.patch.dict("os.environ", {"EFUSE_GATE_LEVEL": "1"}), \
                    mock.patch("sys.stdout"):
                runner.main()
            return set(seen)

        self.assertEqual(level("--only", "32x8_nom"), {"0"})
        self.assertEqual(level("--post-route-sdf"), {"1"})
        self.assertEqual(level("--post-route-gl"), {"1"})

    def test_sdf_and_control_are_exclusive(self):
        self.assertEqual(self.main("--post-route-sdf", "--post-route-gl"), (2, 0))


class TimingArtifactCheck(unittest.TestCase):
    """`pnr.sh --check` on a scratch tree with a stub klt."""

    sta = {"annotation_complete": True, "timing_status": "constrained",
           "design_nets_annotated": 1, "design_nets_total": 1,
           "spef_path": "scratch.spef", "sdf_path": {"path": "scratch.sdf"}}

    def check(self, request, present=("spef", "sdf"), spef_target="efuse_otp_ctrl.spef",
              sta=sta):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            (tree / "layout").mkdir()
            (tree / "signoff").mkdir()
            shutil.copy(ROOT / "layout" / "pnr.sh", tree / "layout")
            (tree / "signoff" / "klt.sh").write_text(
                "klt() { :; }\nklt_python() { :; }\n")
            (tree / "layout" / "pnr-request.json").write_text(request)
            (tree / "layout" / "pnr-report.json").write_text(json.dumps({"spef_sta": sta}))
            for ext in ("gds", *present):
                name = f"efuse_otp_ctrl.{ext}"
                target = spef_target if ext == "spef" else name
                (tree / "layout" / target).write_bytes(b"x\n")
                digest = hashlib.sha256(b"x\n").hexdigest()
                (tree / "layout" / f"{name}.sha256").write_text(f"{digest}  {target}\n")
            return subprocess.run(["bash", str(tree / "layout" / "pnr.sh"), "--check"],
                                  capture_output=True).returncode

    def test_formatting_does_not_disable_the_check(self):
        flags = {"post_route_spef": True, "post_route_sdf": True}
        for request in (json.dumps(flags, separators=(",", ":")),
                        json.dumps(flags, indent=4)):
            self.assertEqual(self.check(request), 0)
            for present in ((), ("spef",), ("sdf",)):
                self.assertNotEqual(self.check(request, present), 0, present)

    def test_each_flag_requires_its_own_output(self):
        self.assertEqual(self.check('{"post_route_spef":true}', ("spef",)), 0)
        self.assertEqual(self.check("{}", ()), 0)
        self.assertNotEqual(self.check('{"post_route_sdf":true}', ("spef",)), 0)

    def test_requested_timing_must_match_extraction(self):
        request = '{"post_route_spef":true,"post_route_sdf":true}'
        self.assertNotEqual(self.check(request, sta=None), 0)
        for key, value in (("annotation_complete", False), ("timing_status", "unconstrained"),
                           ("design_nets_annotated", 0), ("spef_path", None), ("sdf_path", None)):
            with self.subTest(key=key):
                self.assertNotEqual(self.check(request, sta={**self.sta, key: value}), 0)

    def test_stale_timing_is_rejected(self):
        self.assertNotEqual(self.check('{"post_route_spef":true}'), 0)
        self.assertNotEqual(self.check("{}"), 0)

    def test_non_boolean_flag_is_refused(self):
        self.assertNotEqual(self.check('{"post_route_spef":"true"}'), 0)

    def test_sidecar_must_name_the_requested_file(self):
        request = '{"post_route_spef":true}'
        self.assertNotEqual(self.check(request, ("spef",), spef_target="efuse_otp_ctrlXspef"), 0)


if __name__ == "__main__":
    unittest.main()
