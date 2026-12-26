import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import check_variant_outputs as cvo

REPO_ROOT = Path(__file__).resolve().parents[2]
# Each variant's driver, keyed by path with the variant directory stem it
# runs. Both source HELPER for synthesis, place and route and STA; the bench
# is each driver's own.
DRIVERS = {"rtl/variant-2x2/run.sh": "variant-2x2",
           "rtl/variant-8x8/run.sh": "variant-8x8"}
HELPER = "rtl/lib/variant_stages.sh"
CHECKER = "scripts/ci/check_variant_outputs.py"
STUB_LOG = "stages.log"
# What each driver's own bench looks like in the stage log, write mode then
# --check mode. The 2 x 2 driver re-gates its committed bench reports inline,
# so it reaches no bench stand-in when checking.
BENCH = {"variant-2x2": ("verification/run.sh --only 2x2_min,2x2_nom,2x2_max "
                         "--reports <scratch>/fv", None),
         "variant-8x8": ("verify_8x8.py", "verify_8x8.py --check")}
PATH_KINDS = ("def", "asbuilt", "asbuilt_sha", "gds", "gds_sha", "sta_report")

DEF = b"DESIGN efuse_otp_ctrl ;\nEND DESIGN\n"
ASBUILT = b"module efuse_otp_ctrl; endmodule\n"
GDS = b"\x00\x06\x00\x02\x00\x05"
OUTPUTS = (cvo.DEF, cvo.ASBUILT, cvo.GDS)
SIDECARS = ((cvo.ASBUILT_SHA256, ASBUILT, "efuse_otp_ctrl.asbuilt.v"),
            (cvo.GDS_SHA256, GDS, "efuse_otp_ctrl.gds"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sta_report(recorded=None, def_path=cvo.DEF, scope="repo", role="layout"):
    """sta/variant-2x2/sta-100ns.report.json as the variant flow publishes it:
    the routed DEF named in def_path, hashed in provenance.input.content_hash."""
    return {"geometry_source": "routed",
            "def_path": {"path": def_path, "scope": scope},
            "provenance": {"input": {
                "role": role,
                "content_hash": (recorded if recorded is not None
                                 else "sha256:" + sha(DEF))}}}


def sidecar(data=ASBUILT, name="efuse_otp_ctrl.asbuilt.v", mode=" "):
    """A sha256sum record for data's file in text or binary mode."""
    return f"{sha(data)} {mode}{name}\n"


def clean_tree():
    return {cvo.DEF: DEF, cvo.ASBUILT: ASBUILT, cvo.GDS: GDS,
            cvo.STA_REPORT: sta_report(),
            cvo.ASBUILT_SHA256: sidecar(),
            cvo.GDS_SHA256: sidecar(GDS, "efuse_otp_ctrl.gds")}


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


# Stand-ins for what the drivers call: the pinned-klt facets of signoff/klt.sh,
# the four 32 x 8 stage scripts rtl/lib/variant_stages.sh points at the variant
# directories, the dbu check it runs through the pinned python, and the 8 x 8
# driver's own verifier. Each reads in --check mode and publishes only in a
# write run, and each appends its argv to $STUB_LOG, so a test can see which
# stages a run reached.


def stand_in(name, body):
    """A bash stand-in that logs "<name> <argv>" before running body."""
    return f'#!/usr/bin/env bash\necho "{name} $*" >> "$STUB_LOG"\n{body}'


def py_stand_in(name):
    """A python stand-in that logs "<name> <argv>" and exits 0."""
    return f'''import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(" ".join(["{name}", *sys.argv[1:]]) + "\\n")
'''


KLT_SH = 'klt() { "$@"; }\nklt_python() { "$TEST_PYTHON" "$@"; }\n'
REGEN_GL = stand_in("regen-gl.sh", "")
DBU = py_stand_in("dbu_export.py")
PNR = stand_in("pnr.sh", """dir=layout mode=write
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) dir=$2; shift 2 ;;
    --check) mode=check; shift ;;
    *) exit 2 ;;
  esac
done
[ "$mode" = check ] && exit 0
printf 'DESIGN efuse_otp_ctrl ;\\nEND DESIGN\\n' > "$dir/efuse_otp_ctrl.def"
printf 'module efuse_otp_ctrl; endmodule\\n' > "$dir/efuse_otp_ctrl.asbuilt.v"
: > "$dir/efuse_otp_ctrl.gds"
(cd "$dir" && sha256sum efuse_otp_ctrl.gds > efuse_otp_ctrl.gds.sha256)
""")
STA = stand_in("sta/run.sh", """report="" def="" mode=write
while [ $# -gt 0 ]; do
  case "$1" in
    --report) report=$2; shift 2 ;;
    --expect-def) def=$2; shift 2 ;;
    --check) mode=check; shift ;;
    --request) shift 2 ;;
    *) exit 2 ;;
  esac
done
[ "$mode" = check ] && exit 0
[ -z "${STA_FAIL:-}" ] || { echo '{"status": "error"}' > "$report"; exit 1; }
python3 -I -c '
import hashlib, json, sys
print(json.dumps({"def_path": {"path": sys.argv[1], "scope": "repo"},
                  "provenance": {"input": {
                      "role": "layout",
                      "content_hash": "sha256:" + hashlib.sha256(
                          open(sys.argv[1], "rb").read()).hexdigest()}}}))
' "$def" > "$report"
""")
FV = stand_in("verification/run.sh", """while [ $# -gt 0 ]; do
  case "$1" in
    --reports) reports=$2; shift 2 ;;
    --only) sets=$2; shift 2 ;;
    *) exit 2 ;;
  esac
done
mkdir -p "$reports"
for set in ${sets//,/ }; do
  printf '{"status": "pass", "passed_count": 1,\\n' > "$reports/$set.report.json"
  printf ' "failed_count": 0, "test_count": 1,\\n' >> "$reports/$set.report.json"
  printf ' "tests": [{"status": "passed"}]}\\n' >> "$reports/$set.report.json"
done
""")
VERIFY_8X8 = py_stand_in("verify_8x8.py")


def make_driver_tree(case, driver):
    """One real driver, the helper it sources and the checker, on the stand-ins
    above, with the driver's variant directories created and empty."""
    root = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, root, ignore_errors=True)
    stand_ins = {"signoff/klt.sh": KLT_SH, "layout/dbu_export.py": DBU,
                 "rtl/regen-gl.sh": REGEN_GL, "layout/pnr.sh": PNR,
                 "sta/run.sh": STA, "verification/run.sh": FV,
                 "verification/variant-8x8/verify_8x8.py": VERIFY_8X8}
    for rel, text in stand_ins.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        p.chmod(0o755)
    for rel in (driver, HELPER, CHECKER):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, p)
    variant = DRIVERS[driver]
    for d in (f"layout/{variant}", f"sta/{variant}", f"verification/{variant}"):
        (root / d).mkdir(exist_ok=True)
    return root


def run_driver(root, driver, *args, sta_fail=False):
    """(exit code, output) for one run of driver in the root's tree. The
    driver's scratch directory is kept under the tree, and each stand-in
    appends its argv to root's stage log, which is emptied first. sta_fail
    makes the STA stage fail its write-mode run."""
    scratch = root / "scratch"
    scratch.mkdir(exist_ok=True)
    log = root / STUB_LOG
    log.write_text("")
    env = dict(os.environ, TEST_PYTHON=sys.executable, STUB_LOG=str(log),
               TMPDIR=str(scratch))
    if sta_fail:
        env["STA_FAIL"] = "1"
    result = subprocess.run(["bash", driver, *args], cwd=root, capture_output=True,
                            text=True, check=False, env=env)
    return result.returncode, result.stdout + result.stderr


def reached(root):
    """The stand-ins the last driver run reached, one "<script> <argv>" per
    line in order, with the driver's scratch directory as <scratch>."""
    text = (root / STUB_LOG).read_text()
    text = re.sub(re.escape(str(root)) + r"/scratch/tmp\.[A-Za-z0-9]+", "<scratch>", text)
    return text.splitlines()


def stage_argv(variant, check):
    """What the shared sequence asks of each stage, in order: the variant's
    own request and directories; in write mode the declared dbu of the
    published GDS and the STA report timed into scratch, in --check mode the
    STA report re-gated in place."""
    flag = " --check" if check else ""
    stages = [f"regen-gl.sh --dir rtl/{variant}{flag}",
              f"pnr.sh --dir layout/{variant}{flag}"]
    if not check:
        stages.append(f"dbu_export.py --assert-dbu layout/{variant}/efuse_otp_ctrl.gds")
    report = (f"sta/{variant}/sta-100ns.report.json" if check
              else "<scratch>/sta-100ns.report.json")
    stages.append(f"sta/run.sh --request sta/{variant}/sta-100ns.json --report {report}{flag}"
                  f" --expect-def layout/{variant}/efuse_otp_ctrl.def")
    return stages


def published(root, driver):
    """Every file in the driver's variant directories, with the mtime a
    rewrite would move."""
    variant = DRIVERS[driver]
    dirs = [f"{kind}/{variant}" for kind in ("layout", "sta", "verification")]
    return {f"{d}/{p.name}": (p.read_bytes(), p.stat().st_mtime_ns)
            for d in dirs for p in sorted((root / d).iterdir())}


def outputs(driver):
    """{kind: path} for the driver's variant, as cvo.variant_paths orders them."""
    return dict(zip(PATH_KINDS, cvo.variant_paths(DRIVERS[driver])))


class Test(unittest.TestCase):
    def run_main(self, files):
        out = StringIO()
        with redirect_stdout(out):
            rc = cvo.main(["--root", str(make_tree(self, files))])
        return rc, out.getvalue()

    def test_clean_tree_passes(self):
        rc, out = self.run_main(clean_tree())
        self.assertEqual(rc, 0, out)
        self.assertIn("3 published 2 x 2 output hash(es) match", out)
        for pair in (f"{cvo.STA_REPORT} -> {cvo.DEF}",
                     f"{cvo.ASBUILT_SHA256} -> {cvo.ASBUILT}",
                     f"{cvo.GDS_SHA256} -> {cvo.GDS}"):
            self.assertIn(pair, out)

    def test_recorded_digest_without_the_sha256_prefix_compares_equal(self):
        files = {**clean_tree(), cvo.STA_REPORT: sta_report(recorded=sha(DEF))}
        rc, out = self.run_main(files)
        self.assertEqual(rc, 0, out)

    def test_one_byte_added_to_any_output_fails_naming_it(self):
        for output in OUTPUTS:
            with self.subTest(output=output):
                files = clean_tree()
                files[output] += b"\n"
                rc, out = self.run_main(files)
                self.assertEqual(rc, 1, out)
                self.assertEqual(out.count("FAIL: "), 1, out)
                self.assertIn(f"FAIL: {output}: ", out)
                rc, out = self.run_main(clean_tree())
                self.assertEqual(rc, 0, out)

    def test_missing_output_fails_naming_it(self):
        for output in OUTPUTS:
            with self.subTest(output=output):
                files = clean_tree()
                del files[output]
                rc, out = self.run_main(files)
                self.assertEqual(rc, 1, out)
                self.assertEqual(out.count("FAIL: "), 1, out)
                self.assertIn(f"FAIL: {output}: ", out)

    def test_missing_reference_digest_fails(self):
        files = clean_tree()
        no_report = {k: v for k, v in files.items() if k != cvo.STA_REPORT}
        no_hash = {**files, cvo.STA_REPORT: {
            "geometry_source": "routed", "def_path": files[cvo.STA_REPORT]["def_path"]}}
        no_sidecar = {k: v for k, v in files.items() if k != cvo.ASBUILT_SHA256}
        no_gds_sidecar = {k: v for k, v in files.items() if k != cvo.GDS_SHA256}
        for label, reference, output, tree in (
                ("no STA report", cvo.STA_REPORT, cvo.DEF, no_report),
                ("no content hash", cvo.STA_REPORT, cvo.DEF, no_hash),
                ("no sidecar", cvo.ASBUILT_SHA256, cvo.ASBUILT, no_sidecar),
                ("no GDS sidecar", cvo.GDS_SHA256, cvo.GDS, no_gds_sidecar)):
            with self.subTest(case=label):
                rc, out = self.run_main(tree)
                self.assertEqual(rc, 1, out)
                self.assertEqual(out.count("FAIL: "), 1, out)
                self.assertIn(f"FAIL: {reference}: ", out)
                self.assertIn(output, out)

    def test_unparseable_report_fails_without_a_traceback(self):
        rc, out = self.run_main({**clean_tree(), cvo.STA_REPORT: "{"})
        self.assertEqual(rc, 1, out)
        self.assertIn(f"FAIL: {cvo.STA_REPORT}: ", out)

    def test_report_must_name_the_def_as_its_layout_input(self):
        scratch_def = "layout/variant-2x2/.klt/place-and-route/efuse_otp_ctrl.def"
        for change in (
            {"def_path": {"path": cvo.DEF, "scope": "external"}},
            {"def_path": {"path": scratch_def, "scope": "repo"}},
            {"provenance": {"input": {"role": "netlist",
                                      "content_hash": "sha256:" + sha(DEF)}}},
            {"provenance": {"input": {"role": "layout", "content_hash": 7}}},
        ):
            with self.subTest(change=change):
                tree = {**clean_tree(), cvo.STA_REPORT: {**sta_report(), **change}}
                rc, out = self.run_main(tree)
                self.assertEqual(rc, 1, out)
                self.assertEqual(out.count("FAIL: "), 1, out)
                self.assertIn(f"FAIL: {cvo.STA_REPORT}: ", out)
                self.assertIn(cvo.DEF, out)

    def test_binary_mode_sidecar_passes(self):
        for sidecar_path, data, name in SIDECARS:
            with self.subTest(sidecar=sidecar_path):
                rc, out = self.run_main({**clean_tree(),
                                         sidecar_path: sidecar(data, name, "*")})
                self.assertEqual(rc, 0, out)

    def test_sidecar_must_be_one_sha256sum_line_naming_its_file(self):
        for sidecar_path, name, other in (
                (cvo.ASBUILT_SHA256, "efuse_otp_ctrl.asbuilt.v", "efuse_otp_ctrl.gds"),
                (cvo.GDS_SHA256, "efuse_otp_ctrl.gds", "efuse_otp_ctrl.asbuilt.v")):
            for label, text in (
                    ("names another file", sidecar(name=other)),
                    ("trailing space", sidecar(name=name + " ")),
                    ("leading space", sidecar(name=" " + name)),
                    ("no digest", f"  {name}\n"),
                    ("short digest", f"abc  {name}\n"),
                    ("two lines", sidecar(name=name) * 2),
                    ("empty", ""),
            ):
                with self.subTest(sidecar=sidecar_path, case=label):
                    rc, out = self.run_main({**clean_tree(), sidecar_path: text})
                    self.assertEqual(rc, 1, out)
                    self.assertEqual(out.count("FAIL: "), 1, out)
                    self.assertIn(f"FAIL: {sidecar_path}: ", out)

    def test_a_sidecar_naming_the_gds_cannot_vouch_with_the_netlist_digest(self):
        files = {**clean_tree(),
                 cvo.GDS_SHA256: f"{sha(ASBUILT)}  efuse_otp_ctrl.gds\n"}
        rc, out = self.run_main(files)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out.count("FAIL: "), 1, out)
        self.assertIn(f"FAIL: {cvo.GDS}: ", out)

    def test_each_driver_runs_the_shared_stages_on_its_own_variant(self):
        for driver, variant in DRIVERS.items():
            with self.subTest(driver=driver):
                root = make_driver_tree(self, driver)
                p = outputs(driver)
                rc, out = run_driver(root, driver)
                self.assertEqual(rc, 0, out)
                self.assertEqual(reached(root), stage_argv(variant, check=False)
                                 + [BENCH[variant][0]])
                self.assertEqual((root / p["asbuilt_sha"]).read_text(), sidecar())
                self.assertIn(p["sta_report"], published(root, driver))

                clean = published(root, driver)
                rc, out = run_driver(root, driver, "--check")
                self.assertEqual(rc, 0, out)
                self.assertIn(f"{p['gds_sha']} -> {p['gds']}", out)
                bench = BENCH[variant][1]
                self.assertEqual(reached(root), stage_argv(variant, check=True)
                                 + ([bench] if bench else []))
                # Check mode rewrites nothing: neither the outputs nor the evidence.
                self.assertEqual(published(root, driver), clean)

    def test_invalid_argument_exits_2_before_any_stage(self):
        for driver in DRIVERS:
            with self.subTest(driver=driver):
                root = make_driver_tree(self, driver)
                rc, out = run_driver(root, driver, "--bogus")
                self.assertEqual(rc, 2, out)
                self.assertIn(f"usage: {driver} [--check]", out)
                self.assertEqual(reached(root), [])

    def test_drift_in_any_output_fails_check_before_the_bench(self):
        for driver, variant in DRIVERS.items():
            with self.subTest(driver=driver):
                root = make_driver_tree(self, driver)
                rc, out = run_driver(root, driver)
                self.assertEqual(rc, 0, out)
                p = outputs(driver)
                clean = published(root, driver)
                for kind in ("def", "asbuilt", "gds"):
                    output = p[kind]
                    with self.subTest(output=output):
                        with (root / output).open("ab") as stream:
                            stream.write(b"\n")
                        drifted = published(root, driver)
                        rc, out = run_driver(root, driver, "--check")
                        self.assertEqual(rc, 1, out)
                        self.assertEqual(out.count("FAIL: "), 1, out)
                        self.assertIn(f"FAIL: {output}: ", out)
                        # The outputs are gated as they stand, before STA or
                        # the bench is asked to vouch for anything.
                        self.assertEqual(reached(root), stage_argv(variant, check=True)[:2])
                        # A check that repaired its own reference would bless the drift.
                        self.assertEqual(published(root, driver), drifted)
                        (root / output).write_bytes(clean[output][0])

    def test_failed_write_mode_sta_keeps_the_published_report(self):
        for driver, variant in DRIVERS.items():
            with self.subTest(driver=driver):
                root = make_driver_tree(self, driver)
                rc, out = run_driver(root, driver)
                self.assertEqual(rc, 0, out)
                report = outputs(driver)["sta_report"]
                clean = published(root, driver)[report]
                rc, out = run_driver(root, driver, sta_fail=True)
                self.assertEqual(rc, 1, out)
                # The run stopped at STA: the report it timed into scratch
                # was never moved into place, and the bench never ran.
                self.assertEqual(reached(root), stage_argv(variant, check=False))
                self.assertEqual(published(root, driver)[report], clean)
                # The report still published vouches for the tree as it stands.
                rc, out = run_driver(root, driver, "--check")
                self.assertEqual(rc, 0, out)
