#!/usr/bin/env python3
"""Measure local device mismatch at the routed array's two lowest pre-edge margins."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import runpy
import tempfile


ROOT = Path(__file__).resolve().parents[1]
CASES = (("ff", 260), ("ss", 630))
SEEDS = range(36036, 36100)
FIELDS = ("side", "kind", "seed", "mos", "temp_c", "vdd_v", "rfuse_ohm",
          "preedge_margin_v", "cp_minus_cn_v", "output_v", "margin", "latched", "correct")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("Use at least one simulation worker")
    producer = runpy.run_path(str(ROOT / "sim/post-layout-array.py"))
    producer["pin_check"]()
    pins, _ = producer["reference"]()
    report = json.loads((ROOT / "layout/pex-array-fuse-candidate.report.json").read_text())
    hashes = {
        "extracted": ("array.spice", report["extraction"]["netlist_sha256"]),
        "schematic": ("reference.spice", report["reference_netlist_sha256"]),
    }
    with tempfile.TemporaryDirectory() as directory:
        scratch = Path(directory)
        sources = {}
        for side, (filename, expected) in hashes.items():
            netlist = ROOT / producer["WORK"] / "baseline" / filename
            if hashlib.sha256(netlist.read_bytes()).hexdigest() != expected.removeprefix("sha256:"):
                raise ValueError(f"{side} netlist differs from the complete coupled PEX record")
            work = scratch / side
            work.mkdir()
            sources[side] = producer["selected_fuse"](netlist.resolve(), work, side == "schematic")

        def measure(case):
            side, kind, seed, mos, resistance = case
            netlist, target, ends = sources[side]
            config = ("read", mos, 125, 2.97, resistance)
            result = producer["bench"](
                config, scratch / side / kind / str(seed), netlist, target, ends, pins,
                side == "schematic", "mimcap_ff", local_mismatch=(seed, kind != "off"),
            )["measurements"]
            return (side, kind, seed, mos, 125, 2.97, resistance,
                    *(item["value"] for item in result), *(item["status"] for item in result))

        # The two distinct off seeds check that ordinary PDK corners stay deterministic.
        # Repeating the first on seed checks that the random draw precedes elaboration.
        groups = (("off", SEEDS[:2]), ("repeat", SEEDS[:1]), ("on", SEEDS))
        cases = [(side, kind, seed, mos, resistance)
                 for side in sources for mos, resistance in CASES
                 for kind, seeds in groups for seed in seeds]
        with ThreadPoolExecutor(max_workers=args.jobs) as workers:
            results = list(workers.map(measure, cases))
    by_id = {row[:7]: row[7:] for row in results}
    for side in hashes:
        for mos, resistance in CASES:
            condition = (mos, 125, 2.97, resistance)
            off = by_id[side, "off", SEEDS[0], *condition]
            if off != by_id[side, "off", SEEDS[1], *condition]:
                raise ValueError(f"Mismatch-off results vary with seed at {side}/{condition}")
            if by_id[side, "repeat", SEEDS[0], *condition] != by_id[side, "on", SEEDS[0], *condition]:
                raise ValueError(f"First enabled seed did not reproduce at {side}/{condition}")
            if len({by_id[side, "on", seed, *condition][0] for seed in SEEDS}) < 2:
                raise ValueError(f"Enabled seeds did not change the measured margin at {side}/{condition}")
    with args.output.open("w", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(results)
    print(f"{len(results)} seeded measurements including disabled and repeated controls")


if __name__ == "__main__":
    main()
