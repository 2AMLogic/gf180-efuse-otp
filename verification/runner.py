"""Build and run the cocotb bench for rtl/efuse_otp_ctrl.v on Icarus.

  python runner.py                     all parameter sets; exit 0 iff all pass
  python runner.py --negative-control  run deliberately broken RTL mutants;
                                       exit 0 iff each mutant is caught by the
                                       check named for it
  python runner.py --only A,B --reports DIR
                                       run just the named CONFIGS rows (the
                                       2 x 2 variant flow emits its own three
                                       this way)
  python runner.py --reports DIR       keep each set's klt report as
                                       DIR/<name>.report.json (this is how the
                                       committed sim/controller-fv/ reports are
                                       produced); the negative control always
                                       writes under verification/build/
  python runner.py --post-route-sdf [--sdf-corner C] [--sdf-entries E]
                              [--module M --search-path DIR] --reports DIR
                                       run the bench once on the routed as-built
                                       netlist layout/efuse_otp_ctrl.asbuilt.v
                                       with layout/efuse_otp_ctrl.sdf
                                       back-annotated (T1 item 7, digital)
  python runner.py --post-route-gl --reports DIR
                                       the zero-delay control for that run: the
                                       same as-built netlist, no SDF

Every run goes through `klt functional-verification` from the pinned klt
(signoff/klt-pin.txt), with the pinned cocotb supplied to klt's throwaway
environment from requirements.txt -- one execution path, so the reports CI
gates on and the reports committed under sim/controller-fv/ come from the same
code. The 8 x 8 variant bench (verification/variant-8x8/verify_8x8.py) runs
through run_cfg too, with its own testbench module and search path. Reports
and run artifacts default to verification/build/ (gitignored).

The post-route runs take no parameter overrides: the as-built netlist is the
fixed 32x8_nom elaboration (ROWS=32, COLS=8, AW=8, CLK_HZ=10 MHz, PULSE_US=10,
SETTLE_CYCLES=4), so the bench gets that row's expected counts and nothing
else. Their cell models (the gf180mcu 7-track library and primitives.v) are
resolved by klt from PDK_ROOT at run time through the request's pdk block.
SDF runs leave FUNCTIONAL and USE_POWER_PINS undefined. The zero-delay
control derives FUNCTIONAL. Only a request whose source is the as-built netlist
sets EFUSE_GATE_LEVEL=1 (the bench's one gate-level exception, on dout); every
other run sets it to 0, whatever the caller's environment holds.
"""
import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RTL = ROOT / "rtl" / "efuse_otp_ctrl.v"
ASBUILT = ROOT / "layout" / "efuse_otp_ctrl.asbuilt.v"
SDF = ROOT / "layout" / "efuse_otp_ctrl.sdf"
# klt expands $VAR in every request path field, so the post-route request
# names its inputs relative to the checkout and stays byte-identical wherever
# the tree lives; run_cfg exports REPO_ROOT.
BUILD = HERE / "build"
PIN = ROOT / "signoff" / "klt-pin.txt"
REQUIREMENTS = HERE / "requirements.txt"
TOP = "efuse_otp_ctrl"
BENCH = "test_efuse_otp_ctrl"
BENCH_PATH = "$REPO_ROOT/verification"
PDK_VARIANT = "gf180mcuD"
CELL_LIBRARY = "gf180mcu_fd_sc_mcu7t5v0"
SDF_CORNER = "typ"
# "all": the only population in which this SDF's parasitics reach the
# simulation. Its INTERCONNECT delays are all 0.000 (the extraction models
# each net as one series R into a lumped C, so no load sits behind a
# resistance), so "interconnect" annotates no delay at all -- and leaves the
# gf180mcu timing models' own specify placeholders (1.0 per arc) unoverridden.
SDF_ENTRIES = "all"

CLK = 10_000_000


def cfg(name, rows, cols, aw, pulse_us, expect_n, clk=CLK, settle=4):
    return dict(name=name, rows=rows, cols=cols, aw=aw, pulse_us=pulse_us,
                expect_n=expect_n, clk=clk, settle=settle)


# Pulse width at 10 MHz: 1 us = 10 cycles (min), 10 us = 100 (nominal),
# 100 us = 1000 (max).  The clamp rows check the 1..100 us limits.
CONFIGS = [
    cfg("32x8_min", 32, 8, 8, 1, 10),
    cfg("32x8_nom", 32, 8, 8, 10, 100),
    cfg("32x8_max", 32, 8, 8, 100, 1000),
    cfg("1x8_min", 1, 8, 3, 1, 10),
    cfg("1x8_nom", 1, 8, 3, 10, 100),
    cfg("1x8_max", 1, 8, 3, 100, 1000, settle=1),
    cfg("2x2_min", 2, 2, 2, 1, 10),
    cfg("2x2_nom", 2, 2, 2, 10, 100),
    cfg("2x2_max", 2, 2, 2, 100, 1000),
    cfg("32x8_clamp_lo", 32, 8, 8, 0, 10, settle=7),
    cfg("32x8_clamp_hi", 32, 8, 8, 500, 1000),
    cfg("32x8_100MHz_max", 32, 8, 8, 100, 10000, clk=100_000_000),
]

# Each mutant edits one line of the RTL and must be caught by the named test.
MUTANTS = [
    ("arming_bypassed", "armed     <= released;", "armed     <= 1'b1;",
     "test_arming_boundary"),
    ("pulse_off_by_one", "cnt    <= PULSE_N - 1;", "cnt    <= PULSE_N;",
     "test_pulse_width_and_selects"),
    ("outputs_not_reset_gated", "assign prog_strobe = prog_q  & ~rst;",
     "assign prog_strobe = prog_q;", "test_reset_mid_pulse"),
]


def klt_request(c, rtl=RTL, module="test_efuse_otp_ctrl", search_path=HERE):
    """The `klt functional-verification` request for one CONFIGS row, on the
    testbench `module` found under `search_path` (default: the 12-check bench
    beside this file)."""
    return {
        "engine": "icarus",
        "sources": [str(rtl)],
        "hdl_toplevel": TOP,
        "testbench": {"module": module, "search_path": str(search_path)},
        "parameters": dict(ROWS=c["rows"], COLS=c["cols"], AW=c["aw"],
                           CLK_HZ=c["clk"], PULSE_US=c["pulse_us"],
                           SETTLE_CYCLES=c["settle"]),
        "options": {"timescale": ["1ns", "1ps"], "build_args": ["-g2001"],
                    "random_seed": 1},
    }


def post_route_request(corner=SDF_CORNER, entries=SDF_ENTRIES, sdf=SDF,
                       module=BENCH, search_path=BENCH_PATH):
    """The `klt functional-verification` request for the post-route run: the
    routed as-built netlist under the committed SDF (`corner` None gives the
    zero-delay control, no `options.sdf`). No `parameters`: the netlist is the
    fixed 32x8_nom elaboration, and klt rejects parameter overrides together
    with `options.sdf`. The `pdk` block resolves the matching cell models
    from PDK_ROOT at run time and leaves FUNCTIONAL and USE_POWER_PINS
    undefined on an SDF run (without `options.sdf` klt itself derives
    FUNCTIONAL, the zero-delay branch)."""
    options = {"timescale": ["1ns", "1ps"], "build_args": ["-g2001"],
               "random_seed": 1}
    if corner is not None:
        options["sdf"] = {"file": f"$REPO_ROOT/{sdf.relative_to(ROOT)}",
                          "corner": corner, "entries": entries}
    return {
        "engine": "icarus",
        "sources": [f"$REPO_ROOT/{ASBUILT.relative_to(ROOT)}"],
        "hdl_toplevel": TOP,
        "testbench": {"module": module, "search_path": str(search_path)},
        "pdk": {"variant": PDK_VARIANT, "cell_library": CELL_LIBRARY},
        "options": options,
    }


def expected_tests(bench=HERE / f"{BENCH}.py"):
    """The names of every `@cocotb.test()` in the committed bench, read from
    its source: the suite a post-route run must cover."""
    names = set()
    for node in ast.parse(bench.read_text()).body:
        if isinstance(node, ast.AsyncFunctionDef) and any(
                ast.unparse(d).startswith("cocotb.test") for d in node.decorator_list):
            names.add(node.name)
    return names


def post_route_evidence_problems(report, sdf_run):
    """A complete failing suite is evidence too. Require exactly one result
    per test and successful annotation before publishing the raw report."""
    expected = expected_tests()
    tests = report.get("tests") or []
    names = [t.get("name") for t in tests]
    problems = []
    if not expected or set(names) != expected or len(names) != len(expected):
        problems.append(f"incomplete suite, not run: {sorted(expected - set(names))}, "
                        f"expected {len(expected)} distinct results, got {len(names)}")
    if any(t.get("status") not in ("passed", "failed") for t in tests):
        problems.append("incomplete suite: skipped or unresolved tests")
    verdict = "fail" if any(t.get("status") == "failed" for t in tests) else "pass"
    if report.get("test_count") != len(tests) or report.get("status") != verdict:
        problems.append("report summary disagrees with the test results")
    if sdf_run:
        sdf = (report.get("environment") or {}).get("sdf") or {}
        if sdf.get("annotated") is not True:
            problems.append("SDF not annotated (environment.sdf.annotated is not true)")
    return problems


def is_gate_level(request):
    """True only for a request that simulates the as-built netlist."""
    return request["sources"] == [f"$REPO_ROOT/{ASBUILT.relative_to(ROOT)}"]


def run_cfg(c, rtl, tag, outdir, reqdir, module="test_efuse_otp_ctrl", search_path=HERE,
            request=None):
    """Run one parameter set through the pinned `klt functional-verification`.

    Writes the request to reqdir/fv-<tag>.json and the klt report verbatim to
    outdir/<tag>.report.json (run artifacts to outdir/<tag>/), and returns the
    (passed, failed) test names read from that report. The expected pulse and
    settle counts reach the bench through the environment, as the testbench
    documents. Raises RuntimeError if klt produced no report: a check that
    cannot run must fail, never look like one that passed. `module` and
    `search_path` name another testbench (the 8 x 8 variant passes its own);
    `request` is a ready-made request document used in place of the RTL one
    (the post-route runs)."""
    reqdir.mkdir(parents=True, exist_ok=True)
    outdir.mkdir(parents=True, exist_ok=True)
    req = reqdir / f"fv-{tag}.json"
    doc = request if request is not None else klt_request(c, rtl, module, search_path)
    req.write_text(json.dumps(doc, indent=2) + "\n")
    artifacts = outdir / tag
    shutil.rmtree(artifacts, ignore_errors=True)
    env = dict(os.environ, REPO_ROOT=str(ROOT),
               EFUSE_ROWS=str(c["rows"]), EFUSE_COLS=str(c["cols"]),
               EFUSE_PULSE_N=str(c["expect_n"]), EFUSE_SETTLE_N=str(c["settle"]),
               EFUSE_GATE_LEVEL=str(int(is_gate_level(doc))))
    argv = ["uvx", "--from", PIN.read_text().strip(),
            "--with-requirements", str(REQUIREMENTS),
            "klt", "functional-verification", str(req),
            "-o", str(artifacts), "--format", "json"]
    # klt exits 0 when every test passes and 3 when the report says fail; both
    # print the report on stdout. Any other exit means the run did not happen.
    proc = subprocess.run(argv, cwd=ROOT, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        report = None
    if not isinstance(report, dict) or not isinstance(report.get("tests"), list):
        raise RuntimeError(
            f"klt functional-verification produced no report for {tag} "
            f"(exit {proc.returncode}): {proc.stderr.strip()[-2000:]}")
    (outdir / f"{tag}.report.json").write_text(proc.stdout)
    passed, failed = [], []
    for t in report["tests"]:
        (passed if t.get("status") == "passed" else failed).append(t.get("name"))
    return passed, failed


def run_post_route(tag, outdir, reqdir, request):
    """Stage all outputs. A filtered run can have the same request hash as
    a full run and a passing klt verdict."""
    if os.environ.get("COCOTB_TEST_FILTER") or os.environ.get("COCOTB_TESTCASE"):
        print(f"[FAIL] {tag}: incomplete suite, remove cocotb test filters")
        return 1
    outdir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=outdir) as tmp:
        stage = Path(tmp)
        passed, failed = run_cfg(CONFIGS[1], ASBUILT, tag, stage, stage, request=request)
        report = stage / f"{tag}.report.json"
        problems = post_route_evidence_problems(
            json.loads(report.read_text()), "sdf" in request["options"])
        if not problems:
            reqdir.mkdir(parents=True, exist_ok=True)
            req = stage / f"fv-{tag}.json"
            shutil.move(req, reqdir / req.name)
            artifacts = outdir / tag
            if artifacts.exists():
                shutil.rmtree(artifacts)
            (stage / tag).rename(artifacts)
            report.replace(outdir / report.name)

    status = "FAIL" if problems or failed else "PASS"
    print(f"[{status}] {tag}: {len(passed)} passed, {len(failed)} failed {failed}")
    for problem in problems:
        print(f"  {problem}")
    return 1 if problems or failed else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--negative-control", action="store_true")
    ap.add_argument("--reports", metavar="DIR")
    ap.add_argument("--only", metavar="NAMES",
                    help="comma-separated CONFIGS names to run (default: all)")
    ap.add_argument("--post-route-sdf", action="store_true",
                    help="run the 32x8_nom bench once on the routed as-built "
                         "netlist with layout/efuse_otp_ctrl.sdf annotated")
    ap.add_argument("--post-route-gl", action="store_true",
                    help="zero-delay control: the as-built netlist, no SDF")
    ap.add_argument("--sdf-corner", choices=["min", "typ", "max"], default=SDF_CORNER,
                    help="SDF triplet member to annotate (default: typ)")
    ap.add_argument("--sdf-entries", choices=["all", "interconnect"], default=SDF_ENTRIES,
                    help="SDF delay population to annotate (default: all)")
    ap.add_argument("--module", default=BENCH,
                    help="post-route runs only: testbench module (default: "
                         "test_efuse_otp_ctrl, the committed bench)")
    ap.add_argument("--search-path", default=BENCH_PATH,
                    help="post-route runs only: directory holding --module "
                         "(default: $REPO_ROOT/verification; $VAR is expanded by "
                         "klt at run time, so the request stays checkout-independent)")
    args = ap.parse_args()
    reqdir = BUILD / "requests"
    post_route = args.post_route_sdf or args.post_route_gl
    modes = (args.negative_control, args.post_route_sdf, args.post_route_gl, args.only)
    if sum(map(bool, modes)) > 1:
        ap.error("--negative-control, --only, --post-route-sdf and --post-route-gl "
                 "are mutually exclusive")
    diagnostic = (args.module, args.search_path) != (BENCH, BENCH_PATH)
    if diagnostic and not post_route:
        ap.error("--module and --search-path apply to the post-route runs only")

    if not all(part.isidentifier() for part in args.module.split(".")):
        ap.error("--module must be a Python module name")

    if post_route:
        # The same default root layout/pnr.sh routes against; an exported
        # PDK_ROOT wins and klt resolves the cell models from it at run time.
        os.environ.setdefault("PDK_ROOT", str(Path.home() / ".ciel"))
        outdir = Path(args.reports).resolve() if args.reports else BUILD
        corner = args.sdf_corner if args.post_route_sdf else None
        entries = args.sdf_entries if args.post_route_sdf else None
        tag = "32x8_nom_postroute"
        if args.post_route_gl:
            tag += "_zerodelay"
        elif (corner, entries) != (SDF_CORNER, SDF_ENTRIES):
            tag += f"_{corner}_{entries}"
        if diagnostic:
            # A different search path can shadow the committed module under
            # its original name. Isolate both SDF and zero-delay diagnostics.
            outdir /= "diagnostics"
            reqdir /= "diagnostics"
            if args.module != BENCH:
                tag += f"_{args.module.removeprefix(BENCH + '_')}"
        request = post_route_request(corner, entries, module=args.module,
                                     search_path=args.search_path)
        return run_post_route(tag, outdir, reqdir, request)

    BUILD.mkdir(exist_ok=True)
    if not args.negative_control:
        outdir = Path(args.reports).resolve() if args.reports else BUILD
        configs = CONFIGS
        if args.only:
            wanted = set(args.only.split(","))
            unknown = wanted - {c["name"] for c in CONFIGS}
            if unknown:
                ap.error(f"unknown configuration(s): {sorted(unknown)}")
            configs = [c for c in CONFIGS if c["name"] in wanted]
        bad = 0
        for c in configs:
            passed, failed = run_cfg(c, RTL, c["name"], outdir, reqdir)
            status = "PASS" if not failed else "FAIL"
            print(f"[{status}] {c['name']}: {len(passed)} passed, {len(failed)} failed {failed}")
            bad += bool(failed) or not passed
        print("ALL CHECKS PASSED" if not bad else f"{bad} configuration(s) FAILED")
        return 1 if bad else 0

    src = RTL.read_text()
    c = CONFIGS[1]  # 32x8 nominal
    escaped = 0
    for name, old, new, must_fail in MUTANTS:
        if src.count(old) != 1:
            print(f"[ERROR] mutant {name}: pattern not found exactly once in RTL")
            return 2
        mdir = BUILD / "mutants" / name
        shutil.rmtree(mdir, ignore_errors=True)
        mdir.mkdir(parents=True)
        mrtl = mdir / RTL.name
        mrtl.write_text(src.replace(old, new))
        passed, failed = run_cfg(c, mrtl, f"mutant_{name}", BUILD, reqdir)
        caught = must_fail in failed
        print(f"[{'CAUGHT' if caught else 'ESCAPED'}] mutant {name}: "
              f"{must_fail} {'failed as required' if caught else 'did NOT fail'}")
        escaped += not caught
    if escaped:
        print(f"NEGATIVE CONTROL FAILED: {escaped} broken variant(s) passed the bench")
        return 1
    print("NEGATIVE CONTROL OK: every broken variant was caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
