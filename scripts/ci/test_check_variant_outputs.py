import hashlib
import json
import os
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
DRIVER = "rtl/variant-2x2/run.sh"
CHECKER = "scripts/ci/check_variant_outputs.py"
VARIANT_DIRS = ("layout/variant-2x2", "sta/variant-2x2", "verification/variant-2x2")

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


# Stand-ins for what rtl/variant-2x2/run.sh calls: the pinned-klt facets of
# signoff/klt.sh and the four 32 x 8 stage scripts it points at the variant
# directories. Each reads in --check mode and publishes only in a write run.
KLT_SH = 'klt() { "$@"; }\nklt_python() { "$TEST_PYTHON" "$@"; }\n'
REGEN_GL = "#!/usr/bin/env bash\n"
PNR = """#!/usr/bin/env bash
dir=layout mode=write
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
"""
STA = """#!/usr/bin/env bash
report="" def="" mode=write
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
python3 -I -c '
import hashlib, json, sys
print(json.dumps({"def_path": {"path": sys.argv[1], "scope": "repo"},
                  "provenance": {"input": {
                      "role": "layout",
                      "content_hash": "sha256:" + hashlib.sha256(
                          open(sys.argv[1], "rb").read()).hexdigest()}}}))
' "$def" > "$report"
"""
FV = """#!/usr/bin/env bash
while [ $# -gt 0 ]; do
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
"""


def make_driver_tree(case):
    """The real rtl/variant-2x2/run.sh and checker, on the stand-ins above."""
    root = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, root, ignore_errors=True)
    stand_ins = {"signoff/klt.sh": KLT_SH, "layout/dbu_export.py": "",
                 "rtl/regen-gl.sh": REGEN_GL, "layout/pnr.sh": PNR,
                 "sta/run.sh": STA, "verification/run.sh": FV}
    for rel, text in stand_ins.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        p.chmod(0o755)
    for rel in (DRIVER, CHECKER):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, p)
    for d in VARIANT_DIRS:
        (root / d).mkdir()
    return root


def run_driver(root, *args):
    result = subprocess.run(["bash", DRIVER, *args], cwd=root, capture_output=True,
                            text=True, check=False,
                            env=dict(os.environ, TEST_PYTHON=sys.executable))
    return result.returncode, result.stdout + result.stderr


def published(root):
    """Every file the driver publishes, with the mtime a rewrite would move."""
    return {f"{d}/{p.name}": (p.read_bytes(), p.stat().st_mtime_ns)
            for d in VARIANT_DIRS for p in sorted((root / d).iterdir())}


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

    def test_driver_publishes_the_sidecar_and_check_mode_only_reads(self):
        root = make_driver_tree(self)
        rc, out = run_driver(root)
        self.assertEqual(rc, 0, out)
        self.assertEqual((root / cvo.ASBUILT_SHA256).read_text(), sidecar())
        clean = published(root)
        rc, out = run_driver(root, "--check")
        self.assertEqual(rc, 0, out)
        self.assertIn(f"{cvo.GDS_SHA256} -> {cvo.GDS}", out)
        self.assertEqual(published(root), clean)

        for output in OUTPUTS:
            with self.subTest(output=output):
                with (root / output).open("ab") as stream:
                    stream.write(b"\n")
                drifted = published(root)
                rc, out = run_driver(root, "--check")
                self.assertEqual(rc, 1, out)
                self.assertEqual(out.count("FAIL: "), 1, out)
                self.assertIn(f"FAIL: {output}: ", out)
                # A check that repaired its own reference would bless the drift.
                self.assertEqual(published(root), drifted)
            (root / output).write_bytes(clean[output][0])
