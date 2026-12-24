#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run `klt functional-verification` and per-behaviour RTL mutation verification
for `rtl/efuse_otp_ctrl.v` configured for the 64-bit (`ROWS=8, COLS=8, AW=6`) variant.

  python3 -I verification/variant-8x8/verify_8x8.py           # execute min/nom/max + 5 mutants and write reports
  python3 -I verification/variant-8x8/verify_8x8.py --check   # verify committed JSON reports pass 100%

Every run is verification/runner.py's run_cfg, the one klt path the controller
reports share, on this directory's own testbench module.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERIF_DIR = HERE.parent
ROOT = VERIF_DIR.parent
RTL = ROOT / "rtl" / "efuse_otp_ctrl.v"

sys.path.insert(0, str(VERIF_DIR))

import runner  # noqa: E402

MODULE = "test_efuse_otp_ctrl_8x8"

CONFIGS = [
    {"name": "8x8_min", "rows": 8, "cols": 8, "aw": 6, "clk": 10_000_000, "pulse_us": 1, "expect_n": 10, "settle": 4},
    {"name": "8x8_nom", "rows": 8, "cols": 8, "aw": 6, "clk": 10_000_000, "pulse_us": 10, "expect_n": 100, "settle": 4},
    {"name": "8x8_max", "rows": 8, "cols": 8, "aw": 6, "clk": 10_000_000, "pulse_us": 100, "expect_n": 1000, "settle": 4},
]

MUTANTS = [
    *runner.MUTANTS,
    ("row_decode_corrupted", "row_n[k] = ((addr / COLS) == k);", "row_n[k] = ((addr % COLS) == k);", "test_exhaustive_all_64_addresses"),
    ("col_decode_corrupted", "col_n[k] = ((addr % COLS) == k);", "col_n[k] = ((addr / COLS) == k);", "test_exhaustive_all_64_addresses"),
]


def _sanitize(text: str) -> str:
    return text.replace(str(ROOT) + "/", "").replace(str(ROOT), ".")


def run_one(cfg: dict, rtl_path: Path, work_dir: Path) -> tuple[dict, str]:
    """Run one configuration through runner.run_cfg and return its report and the
    sanitized report text, read back from the report run_cfg wrote under work_dir."""
    runner.run_cfg(cfg, rtl_path, cfg["name"], work_dir, work_dir, MODULE, HERE)
    text = (work_dir / f"{cfg['name']}.report.json").read_text()
    return json.loads(text), _sanitize(text)


def check_committed() -> int:
    for cfg in CONFIGS:
        p = HERE / f"{cfg['name']}.report.json"
        if not p.is_file():
            raise FileNotFoundError(f"Missing committed report: {p}")
        rep = json.loads(p.read_text())
        if rep.get("status") != "pass" or rep.get("failed_count") != 0 or rep.get("passed_count") != 13:
            raise AssertionError(f"{p.name}: expected pass 13/13, got status={rep.get('status')} {rep.get('passed_count')}/{rep.get('test_count')}")
    mp = HERE / "mutation.report.json"
    if not mp.is_file():
        raise FileNotFoundError(f"Missing committed mutation report: {mp}")
    mrep = json.loads(mp.read_text())
    if mrep.get("status") != "pass" or mrep.get("survived_count") != 0 or mrep.get("killed_count") != len(MUTANTS):
        raise AssertionError(f"mutation.report.json failed: {mrep}")
    print(f"CHECK OK: 8x8 functional ({len(CONFIGS)} configs x 13 tests) & mutation ({len(MUTANTS)}/{len(MUTANTS)} killed) verified")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    if args.check:
        return check_committed()

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        for cfg in CONFIGS:
            rep, clean_json = run_one(cfg, RTL, td_path)
            if rep.get("status") != "pass" or rep.get("failed_count") != 0 or rep.get("passed_count") != 13:
                raise AssertionError(f"{cfg['name']} failed: {rep}")
            (HERE / f"{cfg['name']}.report.json").write_text(clean_json)
            print(f"[PASS] {cfg['name']}: {rep['passed_count']}/{rep['test_count']} passed")

        src = RTL.read_text()
        mut_records = []
        killed = 0
        for mname, target, repl, expected_test in MUTANTS:
            if src.count(target) != 1:
                raise RuntimeError(f"Mutant {mname} target did not match uniquely in {RTL}")
            mut_rtl = td_path / f"mut_{mname}.v"
            mut_rtl.write_text(src.replace(target, repl, 1))
            rep, _ = run_one(CONFIGS[0], mut_rtl, td_path)
            failed_tests = [t["name"] for t in rep.get("tests", []) if t.get("status") != "passed"]
            caught = expected_test in failed_tests
            if caught:
                killed += 1
            mut_records.append(
                {
                    "mutant": mname,
                    "expected_catching_test": expected_test,
                    "failed_tests": failed_tests,
                    "killed": caught,
                }
            )
            print(f"[{'KILLED' if caught else 'SURVIVED'}] {mname}: failed_tests={failed_tests}")

        survived = len(MUTANTS) - killed
        mut_summary = {
            "variant": "8x8",
            "parameters": {"ROWS": 8, "COLS": 8, "AW": 6},
            "mutant_count": len(MUTANTS),
            "killed_count": killed,
            "survived_count": survived,
            "mutation_score": round(killed / len(MUTANTS), 4),
            "status": "pass" if survived == 0 else "fail",
            "mutants": mut_records,
        }
        (HERE / "mutation.report.json").write_text(json.dumps(mut_summary, indent=2) + "\n")
        if survived != 0:
            raise AssertionError(f"{survived} mutant(s) survived!")

    print("ALL 8x8 FUNCTIONAL & MUTATION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
