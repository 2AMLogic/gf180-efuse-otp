import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CHECKER = REPO / "signoff" / "check-sta-input.sh"
READER = REPO / "scripts" / "ci" / "check_sta_input.py"
MANIFEST = "signoff/block-manifest.json"
RECORD = "signoff/block-manifest.signoff.json"
DEF = Path("layout/efuse_otp_ctrl.def")
RECORDED = Path("layout/.klt/place-and-route/efuse_otp_ctrl.def")
REPORT = "sim/controller-sta/sta-100ns.e8d7a641.report.json"
OTHER = "sim/controller-sta/other.report.json"
DEF_SHA256 = hashlib.sha256((REPO / DEF).read_bytes()).hexdigest()
BASH = shutil.which("bash")
MISSING = object()
UNSET = object()

# Stand-in for uvx: records the argv it was given and what sat at the recorded
# DEF path when the grader ran, then emits the canned re-grade and exit code.
FAKE_UVX = """#!/usr/bin/env bash
printf 'argv=%s\\n' "$*" >> "$FAKE_UVX_LOG"
if [ -f "$FAKE_RECORDED" ]; then sha256sum "$FAKE_RECORDED" >> "$FAKE_UVX_LOG"; else echo "absent" >> "$FAKE_UVX_LOG"; fi
if [ -n "${FAKE_GRADE_JSON:-}" ]; then cat "$FAKE_GRADE_JSON"; fi
exit "${FAKE_GRADE_RC:-3}"
"""


def regrade(input_verified, kind="sta"):
    citation = {"file": REPORT, "kind": kind, "check_status": "ok",
                "content_hash": "sha256:" + DEF_SHA256, "input_verified": input_verified,
                "exit_status": 0}
    return {"schema_version": 1, "items": [
        {"tier": "T1", "id": 5, "partition": "digital", "status": "met",
         "citation": citation, "citations": [citation]}]}


def scratch(verdict=True, second=UNSET):
    # The committed record as a scratch re-grade: the sta verdict of its item 5
    # digital row rewritten (MISSING drops the key), optionally with a second
    # sta citation reading `second` appended.
    graded = json.loads((REPO / RECORD).read_text(encoding="utf-8"))
    row, = [i for i in graded["items"] if i.get("id") == 5 and i.get("partition") == "digital"]
    sta = [c for c in [row["citation"]] + row["citations"] if c["kind"] == "sta"]
    for citation in sta:
        if verdict is MISSING:
            citation.pop("input_verified", None)
        else:
            citation["input_verified"] = verdict
    if second is not UNSET:
        extra = dict(sta[0], file=OTHER)
        if second is MISSING:
            extra.pop("input_verified", None)
        else:
            extra["input_verified"] = second
        row["citations"].append(extra)
    return json.dumps(graded)


def make_tree():
    root = Path(tempfile.mkdtemp())
    for rel in ("signoff/check-sta-input.sh", "signoff/klt.sh", "signoff/klt-pin.txt", MANIFEST,
                "scripts/ci/check_sta_input.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, root / rel)
    (root / DEF).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / DEF, root / DEF)
    for entry in json.loads((REPO / MANIFEST).read_text(encoding="utf-8"))["evidence"]["5.digital"]:
        (root / entry["file"]).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / entry["file"], root / entry["file"])
    # klt 0.10.10 records the committed DEF itself. The staging cases below need
    # a report that records a path elsewhere (the P&R scratch), so rewrite it.
    report = json.loads((root / REPORT).read_text(encoding="utf-8"))
    report["def_path"] = {"path": str(RECORDED), "scope": "repo"}
    (root / REPORT).write_text(json.dumps(report), encoding="utf-8")
    # The committed record must survive the check byte for byte.
    (root / "signoff/block-manifest.signoff.json").write_text("committed record\n", encoding="utf-8")
    fakebin = root / "fakebin"
    fakebin.mkdir()
    (fakebin / "uvx").write_text(FAKE_UVX, encoding="utf-8")
    (fakebin / "uvx").chmod(0o755)
    return root


class Test(unittest.TestCase):
    def setUp(self):
        self.root = make_tree()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def run_checker(self, *args, input_verified=True, rc=3, output=None, path=None, recorded=RECORDED):
        grade = self.root / "grade.json"
        if output is None:
            grade.write_text(json.dumps(regrade(input_verified)), encoding="utf-8")
        else:
            grade.write_text(output, encoding="utf-8")
        (self.root / "uvx.log").write_text("", encoding="utf-8")
        env = dict(os.environ, FAKE_UVX_LOG=str(self.root / "uvx.log"), FAKE_GRADE_JSON=str(grade),
                   FAKE_GRADE_RC=str(rc), FAKE_RECORDED=str(recorded))
        env["PATH"] = path if path else os.pathsep.join([str(self.root / "fakebin"), env["PATH"]])
        return subprocess.run([BASH, str(self.root / "signoff" / CHECKER.name), *args],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=60)

    def log(self):
        return (self.root / "uvx.log").read_text(encoding="utf-8")

    def recorded(self):
        return self.root / RECORDED

    def assert_scratch_clean(self):
        self.assertFalse((self.root / "layout/.klt").exists())
        self.assertEqual((self.root / "signoff/block-manifest.signoff.json").read_text(encoding="utf-8"),
                         "committed record\n")

    def test_true_passes_and_stages_the_committed_def(self):
        p = self.run_checker()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("OK:", p.stdout)
        log = self.log()
        self.assertIn(f"argv=--from klayout-tools==0.10.10 klt signoff --manifest {MANIFEST} --format json", log)
        self.assertIn(f"{DEF_SHA256}  {RECORDED}", log)
        self.assert_scratch_clean()

    def test_false_fails(self):
        p = self.run_checker(input_verified=False)
        self.assertEqual(p.returncode, 1)
        self.assertIn("input_verified false", p.stderr)
        self.assertNotIn("OK:", p.stdout)
        self.assert_scratch_clean()

    def test_null_fails(self):
        p = self.run_checker(input_verified=None)
        self.assertEqual(p.returncode, 1)
        self.assertIn("input_verified null", p.stderr)
        self.assert_scratch_clean()

    def test_no_sta_citation_fails(self):
        p = self.run_checker(output=json.dumps(regrade(True, kind="functional-verification")))
        self.assertEqual(p.returncode, 1)
        self.assertIn("no kind: sta citation", p.stderr)

    def test_missing_item_row_fails(self):
        p = self.run_checker(output=json.dumps({"items": []}))
        self.assertEqual(p.returncode, 1)
        self.assertIn("item 5 digital", p.stderr)

    def test_every_sta_citation_is_checked(self):
        other = dict(regrade(True)["items"][0]["citation"], file="sim/controller-sta/other.report.json",
                     input_verified=False)
        p = self.run_checker(output=json.dumps({"items": [dict(regrade(True)["items"][0], citations=[
            regrade(True)["items"][0]["citation"], other])]}))
        self.assertEqual(p.returncode, 1)
        self.assertIn("other.report.json: input_verified false", p.stderr)

    def test_existing_file_restored_after_a_pass(self):
        self.recorded().parent.mkdir(parents=True)
        self.recorded().write_bytes(b"local pnr run\n")
        (self.recorded().parent / "sibling").write_bytes(b"kept\n")
        p = self.run_checker()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(f"{DEF_SHA256}  {RECORDED}", self.log())
        self.assertEqual(self.recorded().read_bytes(), b"local pnr run\n")
        self.assertEqual((self.recorded().parent / "sibling").read_bytes(), b"kept\n")

    def test_existing_file_restored_after_a_failure(self):
        self.recorded().parent.mkdir(parents=True)
        self.recorded().write_bytes(b"local pnr run\n")
        p = self.run_checker(input_verified=False)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.recorded().read_bytes(), b"local pnr run\n")

    def test_non_regular_file_at_recorded_path_is_refused(self):
        self.recorded().parent.mkdir(parents=True)
        self.recorded().mkdir()
        p = self.run_checker()
        self.assertEqual(p.returncode, 2)
        self.assertIn(str(RECORDED), p.stderr)
        self.assertTrue(self.recorded().is_dir())
        self.assertEqual(self.log(), "")

    def test_symlink_at_recorded_path_is_refused(self):
        self.recorded().parent.mkdir(parents=True)
        os.symlink(os.path.join("..", "..", str(DEF)), self.recorded())
        p = self.run_checker()
        self.assertEqual(p.returncode, 2)
        self.assertIn(str(RECORDED), p.stderr)
        self.assertTrue(self.recorded().is_symlink())
        self.assertEqual(self.log(), "")

    def test_missing_def_is_not_a_skip(self):
        (self.root / DEF).unlink()
        p = self.run_checker()
        self.assertEqual(p.returncode, 2)
        self.assertIn(str(DEF), p.stderr)
        self.assertEqual(self.log(), "")
        self.assertFalse((self.root / "layout/.klt").exists())

    def test_missing_cited_report_is_not_a_skip(self):
        (self.root / REPORT).unlink()
        p = self.run_checker()
        self.assertEqual(p.returncode, 2)
        self.assertIn(REPORT, p.stderr)
        self.assertEqual(self.log(), "")

    def test_unreadable_manifest_is_not_a_skip(self):
        (self.root / MANIFEST).write_text("{not json", encoding="utf-8")
        p = self.run_checker()
        self.assertEqual(p.returncode, 2)
        self.assertIn("5.digital", p.stderr)
        self.assertEqual(self.log(), "")

    def test_manifest_without_item_5_digital_is_not_a_skip(self):
        (self.root / MANIFEST).write_text(json.dumps({"evidence": {}}), encoding="utf-8")
        p = self.run_checker()
        self.assertEqual(p.returncode, 2)
        self.assertIn("5.digital", p.stderr)
        self.assertEqual(self.log(), "")

    def test_report_without_recorded_path_is_not_a_skip(self):
        report_path = self.root / REPORT
        report = json.loads(report_path.read_text(encoding="utf-8"))
        del report["def_path"]
        report_path.write_text(json.dumps(report), encoding="utf-8")
        p = self.run_checker()
        self.assertEqual(p.returncode, 2)
        self.assertIn("def_path", p.stderr)
        self.assertEqual(self.log(), "")

    def test_recorded_path_outside_the_repo_is_refused(self):
        for path in ("../escape.def", "/tmp/escape.def", "layout/../../escape.def"):
            with self.subTest(path=path):
                report_path = self.root / REPORT
                report = json.loads(report_path.read_text(encoding="utf-8"))
                report["def_path"]["path"] = path
                report_path.write_text(json.dumps(report), encoding="utf-8")
                p = self.run_checker()
                self.assertEqual(p.returncode, 2)
                self.assertIn(path, p.stderr)
                self.assertEqual(self.log(), "")

    def test_recorded_path_that_is_the_committed_def_is_left_in_place(self):
        report_path = self.root / REPORT
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report["def_path"]["path"] = str(DEF)
        report_path.write_text(json.dumps(report), encoding="utf-8")
        p = self.run_checker(recorded=DEF)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(f"{DEF_SHA256}  {DEF}", self.log())
        self.assertFalse((self.root / "layout/.klt").exists())

    def test_negative_control_passes_on_false(self):
        p = self.run_checker("--negative-control", input_verified=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("negative control", p.stdout)
        staged = [line for line in self.log().splitlines() if line.endswith(f"  {RECORDED}")]
        self.assertEqual(len(staged), 1)
        self.assertNotIn(DEF_SHA256, staged[0])
        self.assert_scratch_clean()

    def test_negative_control_fails_on_true(self):
        p = self.run_checker("--negative-control", input_verified=True)
        self.assertEqual(p.returncode, 1)
        self.assertIn("input_verified true", p.stderr)
        self.assert_scratch_clean()

    def test_negative_control_fails_on_null(self):
        p = self.run_checker("--negative-control", input_verified=None)
        self.assertEqual(p.returncode, 1)
        self.assertIn("input_verified null", p.stderr)

    def test_negative_control_without_a_routed_segment_is_not_a_skip(self):
        (self.root / DEF).write_text("VERSION 5.8 ;\nEND DESIGN\n", encoding="utf-8")
        p = self.run_checker("--negative-control")
        self.assertEqual(p.returncode, 2)
        self.assertIn("no routed segment", p.stderr)
        self.assertEqual(self.log(), "")
        self.assertFalse((self.root / "layout/.klt").exists())

    def test_negative_control_restores_a_replaced_committed_def(self):
        report_path = self.root / REPORT
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report["def_path"]["path"] = str(DEF)
        report_path.write_text(json.dumps(report), encoding="utf-8")
        p = self.run_checker("--negative-control", input_verified=False, recorded=DEF)
        self.assertEqual(p.returncode, 0, p.stderr)
        staged = [line for line in self.log().splitlines() if line.endswith(f"  {DEF}")]
        self.assertEqual(len(staged), 1)
        self.assertNotEqual(staged[0].split()[0], DEF_SHA256)
        self.assertEqual(hashlib.sha256((self.root / DEF).read_bytes()).hexdigest(), DEF_SHA256)

    def test_no_uvx_exits_2(self):
        bare = self.root / "barebin"
        bare.mkdir()
        for tool in ("dirname", "cat"):
            (bare / tool).symlink_to(shutil.which(tool))
        p = self.run_checker(path=str(bare))
        self.assertEqual(p.returncode, 2)
        self.assertIn("uvx not found", p.stderr)
        self.assertEqual(self.log(), "")
        self.assertFalse((self.root / "layout/.klt").exists())

    def test_grader_failure_is_not_a_pass(self):
        p = self.run_checker(rc=1, output="")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("klt signoff exited 1", p.stderr)
        self.assertNotIn("OK:", p.stdout)
        self.assert_scratch_clean()

    def test_unparseable_regrade_fails(self):
        p = self.run_checker(output="not json\n")
        self.assertEqual(p.returncode, 1)
        self.assertIn("no JSON", p.stderr)
        self.assert_scratch_clean()

    def test_regrade_without_item_rows_fails(self):
        for output in ('"scalar"', '{"schema_version": 1}'):
            with self.subTest(output=output):
                p = self.run_checker(output=output)
                self.assertEqual(p.returncode, 1)
                self.assertIn("no item rows", p.stderr)

    def test_unknown_argument_is_a_usage_error(self):
        p = self.run_checker("--bogus")
        self.assertEqual(p.returncode, 2)
        self.assertIn("Usage:", p.stderr)
        self.assertEqual(self.log(), "")

    def test_extra_argument_is_a_usage_error(self):
        p = self.run_checker("--negative-control", "extra")
        self.assertEqual(p.returncode, 2)
        self.assertIn("Usage:", p.stderr)
        self.assertEqual(self.log(), "")


class TestReader(unittest.TestCase):
    # The harness job's re-grade step runs the reader alone on the JSON it just
    # produced: no staged path and no second grader run.

    def read(self, graded, *args):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        path = root / "regraded.json"
        path.write_text(graded, encoding="utf-8")
        return subprocess.run([sys.executable, "-I", str(READER), str(path), *args],
                              capture_output=True, text=True, timeout=60)

    def assert_bound(self, p):
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(f"OK: item 5 digital sta citations bound to {DEF} (input_verified true: {REPORT})\n",
                      p.stdout)

    def test_committed_record_passes(self):
        self.assert_bound(self.read((REPO / RECORD).read_text(encoding="utf-8")))

    def test_true_passes(self):
        self.assert_bound(self.read(scratch(verdict=True)))
        self.assert_bound(self.read(json.dumps(regrade(True))))

    def test_false_fails(self):
        p = self.read(scratch(verdict=False))
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"{REPORT}: input_verified false", p.stderr)
        self.assertNotIn("OK:", p.stdout)

    def test_null_fails(self):
        p = self.read(scratch(verdict=None))
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"{REPORT}: input_verified null", p.stderr)
        self.assertNotIn("OK:", p.stdout)

    def test_missing_verdict_fails(self):
        p = self.read(scratch(verdict=MISSING))
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"{REPORT}: input_verified null", p.stderr)
        self.assertNotIn("OK:", p.stdout)

    def test_non_boolean_verdict_fails(self):
        for got in (1, 0, "true", "false", []):
            with self.subTest(got=got):
                p = self.read(scratch(verdict=got))
                self.assertEqual(p.returncode, 1)
                self.assertIn(f"{REPORT}: input_verified {json.dumps(got)} (expected the JSON boolean true)",
                              p.stderr)
                self.assertNotIn("OK:", p.stdout)

    def test_second_sta_citation_that_fails_fails(self):
        for got in (False, None, MISSING):
            with self.subTest(got=got):
                p = self.read(scratch(verdict=True, second=got))
                self.assertEqual(p.returncode, 1)
                self.assertIn(f"{OTHER}: input_verified", p.stderr)
                self.assertNotIn("OK:", p.stdout)

    def test_second_sta_citation_that_passes_passes(self):
        p = self.read(scratch(verdict=True, second=True))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(f"input_verified true: {REPORT}, {OTHER})\n", p.stdout)

    def test_every_citation_of_one_file_is_checked(self):
        # klt allows several JSON pointers into one file, one citation each.
        for got in (False, None, MISSING):
            for args in ((), ("--negative-control",)):
                with self.subTest(got=got, args=args):
                    graded = regrade(not args)
                    row = graded["items"][0]
                    extra = dict(row["citation"], input_verified=got)
                    if got is MISSING:
                        del extra["input_verified"]
                    elif args and got is False:
                        extra["input_verified"] = True
                    row["citations"] = row["citations"] + [extra]
                    p = self.read(json.dumps(graded), *args)
                    self.assertEqual(p.returncode, 1, p.stdout)
                    self.assertIn(f"{REPORT}{' still' if args and got is False else ':'} input_verified", p.stderr)
                    self.assertNotIn("OK:", p.stdout)

    def test_verified_input_that_is_not_the_committed_def_fails(self):
        # input_verified true only binds a report to its own declared input.
        other = "sha256:" + hashlib.sha256(b"another route").hexdigest()
        for got in (other, None, MISSING):
            for name in (REPORT, OTHER):
                with self.subTest(got=got, file=name):
                    graded = regrade(True)
                    row = graded["items"][0]
                    extra = dict(row["citation"], file=name, content_hash=got)
                    if got is MISSING:
                        del extra["content_hash"]
                    row["citations"] = row["citations"] + [extra]
                    p = self.read(json.dumps(graded))
                    self.assertEqual(p.returncode, 1, p.stdout)
                    self.assertIn(f"{name}: content_hash", p.stderr)
                    self.assertNotIn("OK:", p.stdout)

    def test_unreadable_committed_def_is_not_a_pass(self):
        p = self.read(json.dumps(regrade(True)), "--committed", "layout/absent.def")
        self.assertEqual(p.returncode, 1)
        self.assertIn("cannot read the committed routed DEF", p.stderr)

    def test_no_sta_citation_fails(self):
        p = self.read(json.dumps(regrade(True, kind="functional-verification")))
        self.assertEqual(p.returncode, 1)
        self.assertIn("no kind: sta citation", p.stderr)

    def test_missing_item_row_fails(self):
        p = self.read(json.dumps({"items": []}))
        self.assertEqual(p.returncode, 1)
        self.assertIn("item 5 digital", p.stderr)

    def test_two_item_rows_fail(self):
        p = self.read(json.dumps({"items": regrade(True)["items"] * 2}))
        self.assertEqual(p.returncode, 1)
        self.assertIn("found 2", p.stderr)

    def test_negative_control_expects_false(self):
        p = self.read(scratch(verdict=False), "--negative-control")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("OK: negative control", p.stdout)
        p = self.read(scratch(verdict=True), "--negative-control")
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"negative control: {REPORT} still input_verified true", p.stderr)

    def test_unparseable_report_fails(self):
        p = self.read("not json\n")
        self.assertEqual(p.returncode, 1)
        self.assertIn("no JSON", p.stderr)

    def test_report_without_item_rows_fails(self):
        for output in ('"scalar"', '{"schema_version": 1}'):
            with self.subTest(output=output):
                p = self.read(output)
                self.assertEqual(p.returncode, 1)
                self.assertIn("no item rows", p.stderr)

    def test_missing_report_is_not_a_pass(self):
        p = subprocess.run([sys.executable, "-I", str(READER), "/nonexistent/regraded.json"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 1)
        self.assertIn("no JSON", p.stderr)

    def test_missing_report_argument_is_a_usage_error(self):
        p = subprocess.run([sys.executable, "-I", str(READER)], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 2)


if __name__ == "__main__":
    unittest.main()
