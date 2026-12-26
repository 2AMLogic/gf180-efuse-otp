"""The array variant drivers on stand-ins for the stage programs they run."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
# Each array variant's driver, keyed by path with its rows and columns, and
# the line it ends a successful run with, in write mode then --check mode.
# Both source HELPER for the five physical stages, netlist to via2 landing
# gate; the hard-macro export and its own via2 gate are the 8 x 8 driver's.
DRIVERS = {"design/variant-2x2/run.sh": (2, 2),
           "design/variant-8x8/run.sh": (8, 8)}
MACRO_EXPORT = "design/variant-8x8/run.sh"
SUCCESS = {"design/variant-2x2/run.sh":
           "2 x 2 array variant ({mode}): netlist, layout, DRC and LVS all gated",
           "design/variant-8x8/run.sh":
           "8 x 8 array variant ({mode}): netlist, layout, DRC, LVS and hard-macro package all gated"}
HELPER = "design/lib/array_stages.sh"
STUB_LOG = "stages.log"
FAIL = 7  # the exit status of the stand-in making call number $FAIL_AT


# Stand-ins for what the drivers call: the pinned-klt facets of signoff/klt.sh,
# the stage programs design/lib/array_stages.sh points at the variant
# directories (the one netlist generator, the stream, DRC and via2 scripts, and
# the LVS script through uv), and the 8 x 8 driver's own packager. Each
# records [script, *argv] as one JSON array line in $STUB_LOG, so a test can
# see which stages a run reached in what order and with exactly which
# arguments (two flags and one flag holding a space stay distinct); the
# stand-in making call number $FAIL_AT exits FAIL, so a test can stop a run at
# any of them.

KLT_SH = 'klt() { "$@"; }\nklt_python() { "$TEST_PYTHON" "$@"; }\n'
# The one recorder: the Python stand-ins are copies of it, and the shell ones
# hand it their own path and arguments as bin/record.py.
RECORD = '''import json, os, sys
argv = sys.argv[1:] if os.path.basename(sys.argv[0]) == "record.py" else sys.argv
log = os.environ["STUB_LOG"]
with open(log) as stream:
    n = str(1 + len(stream.readlines()))
with open(log, "a") as stream:
    stream.write(json.dumps(argv) + "\\n")
sys.exit(7 if os.environ.get("FAIL_AT") == n else 0)
'''
BASH_STUB = '''#!/usr/bin/env bash
exec "$TEST_PYTHON" -I bin/record.py "$0" "$@"
'''
UV_STUB = '''#!/usr/bin/env bash
[ "$1" = run ] && [ "$2" = --script ] || exit 2
shift 2
exec "$TEST_PYTHON" -I bin/record.py "$@"
'''


def make_driver_tree(case, driver):
    """One real driver and the helper it sources, on the stand-ins above,
    with the uv stand-in in a bin/ the run puts ahead of PATH."""
    root = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, root, ignore_errors=True)
    stand_ins = {"signoff/klt.sh": KLT_SH, "bin/uv": UV_STUB, "bin/record.py": RECORD,
                 "design/variant-2x2/gen_netlist.py": RECORD,
                 "layout/export_macro_views.py": RECORD,
                 "layout/regen-gds.sh": BASH_STUB, "layout/drc.sh": BASH_STUB,
                 "layout/check_via2_landing.sh": BASH_STUB}
    for rel, text in stand_ins.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        p.chmod(0o755)
    for rel in (driver, HELPER):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, p)
    return root


def run_driver(root, driver, *args, fail_at=None):
    """(exit code, output) for one run of driver in the root's tree. Each
    stand-in records its argv in root's stage log, which is emptied first;
    fail_at makes the stand-in making that call exit FAIL."""
    log = root / STUB_LOG
    log.write_text("")
    env = dict(os.environ, TEST_PYTHON=sys.executable, STUB_LOG=str(log),
               PATH=f"{root}/bin{os.pathsep}{os.environ.get('PATH', '')}")
    if fail_at is not None:
        env["FAIL_AT"] = str(fail_at)
    result = subprocess.run(["bash", driver, *args], cwd=root, capture_output=True,
                            text=True, check=False, env=env)
    return result.returncode, result.stdout + result.stderr


def reached(root):
    """The stand-ins the last driver run reached, one [script, *argv] list
    per call in order."""
    return [json.loads(line)
            for line in (root / STUB_LOG).read_text().splitlines()]


def run_argv(driver, check):
    """What a successful run asks of each stand-in, in order: the shared
    stages on the variant's own rows, columns and directories (write mode
    refreshes the LVS reports; --check regenerates and compares the netlist
    and the stream, replays both DRC reports and replays the LVS reports),
    then the 8 x 8 driver's macro export, --verify or --check, and its own
    via2 gate."""
    rows, cols = DRIVERS[driver]
    D, L = f"design/variant-{rows}x{cols}", f"layout/variant-{rows}x{cols}"
    netlist = f"{D}/efuse_otp_array.spice"
    flag = ["--check"] if check else []
    stages = [["design/variant-2x2/gen_netlist.py", "--rows", str(rows),
               "--cols", str(cols), "-o", netlist, *flag],
              ["layout/regen-gds.sh", "--dir", L, "--netlist", netlist, *flag],
              ["layout/drc.sh", "--dir", L, *flag,
               *(["--rerun"] if check else [])],
              ["layout/check_fuse_lvs.py", "--dir", L, "--netlist", netlist,
               *([] if check else ["--write"])],
              ["layout/check_via2_landing.sh", f"{L}/efuse_otp_array.gds"]]
    if driver == MACRO_EXPORT:
        stages += [["layout/export_macro_views.py",
                    "--gds", f"{L}/efuse_otp_array.gds", "--spice", netlist,
                    "--out-dir", f"{L}/macro",
                    "--check" if check else "--verify"],
                   ["layout/check_via2_landing.sh",
                    f"{L}/macro/efuse_otp_array.gds"]]
    return stages


class Test(unittest.TestCase):
    def test_each_driver_runs_the_shared_stages_on_its_own_variant(self):
        for driver in DRIVERS:
            root = make_driver_tree(self, driver)
            for args, mode, check in (((), "write", False),
                                      (("--check",), "--check", True)):
                with self.subTest(driver=driver, args=args):
                    rc, out = run_driver(root, driver, *args)
                    self.assertEqual(rc, 0, out)
                    self.assertEqual(reached(root), run_argv(driver, check))
                    self.assertEqual(out, SUCCESS[driver].format(mode=mode) + "\n")

    def test_invalid_argument_exits_2_before_any_stage(self):
        for driver in DRIVERS:
            with self.subTest(driver=driver):
                root = make_driver_tree(self, driver)
                rc, out = run_driver(root, driver, "--bogus")
                self.assertEqual(rc, 2, out)
                self.assertEqual(out, f"usage: {driver} [--check]\n")
                self.assertEqual(reached(root), [])

    def test_a_failed_stage_stops_the_run_with_its_exit_status(self):
        for driver in DRIVERS:
            for args in ((), ("--check",)):
                full = run_argv(driver, check=bool(args))
                for n in range(1, len(full) + 1):
                    with self.subTest(driver=driver, args=args, at=full[n - 1]):
                        root = make_driver_tree(self, driver)
                        rc, out = run_driver(root, driver, *args, fail_at=n)
                        self.assertEqual(rc, FAIL, out)
                        # No stage after the failing one ran: the 8 x 8 macro
                        # export only ever follows the common gates. The run
                        # did not end on its success line either.
                        self.assertEqual(reached(root), full[:n])
                        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
