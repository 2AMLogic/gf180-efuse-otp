"""Self-tests for the two post-route gates: verification/runner.py's PASS
verdict and layout/pnr.sh --check's requested timing outputs (#305).

Hermetic: the runner's klt call and pnr.sh's klt wrapper are stubbed."""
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
    return {"tests": [{"name": n, "status": status} for n in names],
            "environment": {"sdf": {"annotated": annotated}}}


class PostRouteVerdict(unittest.TestCase):
    names = sorted(runner.expected_tests())

    def test_expected_suite_is_the_committed_bench(self):
        self.assertEqual(len(self.names), 12)

    def test_complete_annotated_suite_passes(self):
        self.assertEqual(runner.post_route_problems(report(self.names), True), [])

    def test_filtered_run_fails(self):
        for doc in (report(["test_busy_idle_low"]),
                    report([]),
                    report(self.names, status="skipped")):
            self.assertTrue(runner.post_route_problems(doc, True), doc)

    def test_sdf_run_requires_annotation(self):
        for annotated in (False, None, "true"):
            doc = report(self.names, annotated=annotated)
            self.assertTrue(runner.post_route_problems(doc, True))
        self.assertEqual(runner.post_route_problems(
            report(self.names, annotated=None), False), [])

    def main(self, *argv, doc=None):
        def fake_run_cfg(c, rtl, tag, outdir, reqdir, **kw):
            (outdir / f"{tag}.report.json").write_text(json.dumps(doc))
            return [t["name"] for t in doc["tests"]], []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(runner, "BUILD", Path(tmp)), \
                mock.patch.object(runner, "run_cfg", side_effect=fake_run_cfg) as run, \
                mock.patch.object(sys, "argv", ["runner.py", *argv, "--reports", tmp]), \
                mock.patch.dict("os.environ"), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            try:
                return runner.main(), run.call_count
            except SystemExit as e:
                return e.code, run.call_count

    def test_filtered_invocation_exits_nonzero(self):
        doc = report(["test_busy_idle_low"])
        self.assertEqual(self.main("--post-route-sdf", doc=doc), (1, 1))
        self.assertEqual(self.main("--post-route-sdf", doc=report(self.names)), (0, 1))

    def test_sdf_and_control_are_exclusive(self):
        self.assertEqual(self.main("--post-route-sdf", "--post-route-gl"), (2, 0))


class TimingArtifactCheck(unittest.TestCase):
    """`pnr.sh --check` on a scratch tree with a stub klt."""

    def check(self, request, present=("spef", "sdf"), spef_target="efuse_otp_ctrl.spef"):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            (tree / "layout").mkdir()
            (tree / "signoff").mkdir()
            shutil.copy(ROOT / "layout" / "pnr.sh", tree / "layout")
            (tree / "signoff" / "klt.sh").write_text(
                "klt() { :; }\nklt_python() { :; }\n")
            (tree / "layout" / "pnr-request.json").write_text(request)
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

    def test_non_boolean_flag_is_refused(self):
        self.assertNotEqual(self.check('{"post_route_spef":"true"}'), 0)

    def test_sidecar_must_name_the_requested_file(self):
        request = '{"post_route_spef":true}'
        self.assertNotEqual(self.check(request, ("spef",), spef_target="efuse_otp_ctrlXspef"), 0)


if __name__ == "__main__":
    unittest.main()
