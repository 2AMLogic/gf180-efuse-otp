#!/usr/bin/env python3
"""Summarize the routed program-current replay (#407) into its record and
into layout/program-current.json.

    python3 -I sim/program-current-routed/summarize.py <record dir> --write <path> \
        --pdk-rev REV --stamp STAMP --klt VERSION

<record dir> holds the extraction networks (networks/worst.json, the refined
single-address extraction; networks/all.json, the all-address sweep
extraction), the rendered decks (all/, pvt/, controls/) and the
`klt sim --batch-set` envelope(s) (set-report*.json) whose member reports
carry each unit's ngspice stdout. Every current is read from the fleet's deck
logs; nothing is recomputed.

Pass/fail against the 10 mA target (A2, spec/efuse-otp.md section 2) is data.
The binding result is the lowest current with local driver supplies over the
controls at the refined worst address, and the record's status says
"shortfall" while it is below the target. The ideal-supply figures are kept
beside it as a labelled control. stdlib only.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import bench_record  # noqa: E402

TARGET_MA = 10.0
BODIES = ("source", "rail")
CORNERS = ("nom", "high")
FUSE_OHM = (140, 200, 260)
VDD_OF_VPROG = {4.5: 2.97, 5.0: 3.30, 5.5: 3.63}
BODY_TEXT = {
    "source": "each program PMOS body on its own extracted source group and the select "
              "NMOS body on its extracted source group",
    "rail": "each program PMOS body on the external VPROG pin and the select NMOS body "
            "on the external VSS pin",
}
PREFIX = {"all": "all_", "pvt": "pvt_", "controls": "controls", "schematic": "schematic"}
# Judge review of PR #422 on this stream: the local-tap replay at the worst
# address, high interconnect, SS, 125 C, 2.97/4.5 V, 260 ohm.
JUDGE_HIGH_LOCAL_MA = {"source": 10.0433, "rail": 9.97635}
JUDGE_HIGH_IDEAL_MA = {"source": 10.0955, "rail": 10.0296}
JUDGE_TAPS_V = {"row_driver_vprog": 4.44026, "row_driver_vss": 0.0332891,
                "column_driver_vprog": 4.38195, "column_driver_vss": 0.0596957}
JUDGE_4UM_SELECT_HIGH_MA = 1.04492
SCHEMATIC_RECORD_MA = 10.8722  # sim/corner-verification 20261123T205019Z-f6eeac7


def load(path):
    return json.loads(Path(path).read_text())


def measure(stdout):
    """Every `.meas` line of one unit's ngspice stdout as a dict name -> float."""
    return {m.group(1): float(m.group(2)) for m in
            re.finditer(r"^(\w+)\s*=\s*(-?[\d.]+e[+-]\d+)", stdout, re.M)}


def units(rec, group, envelopes):
    """(unit id, measurements) for every unit of one deck group across every
    submission envelope. A unit that did not pass stops the summary: a
    partial set is not a result."""
    found = []
    for env in envelopes:
        for member in env["requests"]:
            if member["status"] != "pass":
                raise SystemExit(f"{member['request']}: member {member['status']}: {member.get('error')}")
            report = load(member["report"])
            for unit in report["units"]:
                if not unit["id"].startswith(PREFIX[group]):
                    continue
                if unit["status"] != "pass":
                    raise SystemExit(f"{group}/{unit['id']}: deck {unit['status']}: {unit.get('diagnostics')}")
                stdout = (Path(member["report"]).parent / unit["stdout"]).read_text()
                found.append((unit["id"], measure(stdout)))
    return found


def all_address(rec, envelopes):
    rows = []
    for unit_id, meas in units(rec, "all", envelopes):
        _, corner, body, col = unit_id.split("_")
        for name, value in meas.items():
            m = re.match(r"i_r(\d+)c(\d+)$", name)
            if m:
                row, c = int(m.group(1)), int(m.group(2))
                rows.append(dict(corner=corner, body=body, row=row, col=c, bit=7 - c,
                                 current_ma=round(value * 1000, 5),
                                 **{k: round(v, 6) for k, v in meas.items()
                                    if k.endswith(f"_r{row}c{c}") and k.startswith("v_")}))
    return rows


def pvt(envelopes):
    rows = []
    for unit_id, meas in units(rec=None, group="pvt", envelopes=envelopes):
        _, corner, body, process, temp = unit_id.split("_")
        for name, value in meas.items():
            m = re.match(r"i_v(\d+p\d+)_r(\d+)$", name)
            if m:
                vprog, fuse = float(m.group(1).replace("p", ".")), int(m.group(2))
                rows.append(dict(corner=corner, body=body, process=process, temp_c=int(temp),
                                 vdd33_v=VDD_OF_VPROG[vprog], vprog_v=vprog, fuse_ohm=fuse,
                                 current_ma=round(value * 1000, 5)))
    return rows


def controls(envelopes):
    out = {}
    for unit_id, meas in units(None, "controls", envelopes):
        for name, value in meas.items():
            if name.startswith("i_"):
                key = name[2:]
                out[key] = dict(current_ma=round(value * 1000, 5),
                                **{k[2:][:-len(key)].rstrip("_"): round(v, 6) for k, v in meas.items()
                                   if k.startswith("v_") and k[2:].endswith(key)})
    return out


def schematic(envelopes):
    [(_, meas)] = units(None, "schematic", envelopes)
    return round(meas["i_route20"] * 1000, 5)


def sweep_summary(sel):
    low = min(sel, key=lambda r: r["current_ma"])
    return {"all_address_cases": len(sel),
            "all_address_passing": sum(r["current_ma"] >= TARGET_MA for r in sel),
            "all_address_minimum_ma": low["current_ma"],
            "all_address_maximum_ma": max(r["current_ma"] for r in sel),
            "all_address_worst": {"row": low["row"], "logical_bit": low["bit"],
                                  "physical_column": low["col"]},
            "local_taps_at_worst_v": {k: low[k] for k in
                                      ("v_rdvprog", "v_rdvs", "v_cdvprog", "v_cdvs") if k in low}}


def grid_summary(sel):
    low = min(sel, key=lambda r: r["current_ma"])
    return {"cases": len(sel), "passing": sum(r["current_ma"] >= TARGET_MA for r in sel),
            "minimum_current_ma": low["current_ma"],
            "maximum_current_ma": max(r["current_ma"] for r in sel),
            "minimum_at": {k: low[k] for k in ("process", "temp_c", "vdd33_v", "vprog_v")}}


def summarize(rec, envelopes, args):
    worst, allnet = load(rec / "networks/worst.json"), load(rec / "networks/all.json")
    assert worst["sha256"] == allnet["sha256"], "the two extractions come from two streams"
    assert worst["mode"] == "address" and allnet["mode"] == "all"
    backends, jobs, engines = set(), set(), set()
    for env in envelopes:
        for member in env["requests"]:
            bench_record.collect_env(load(member["report"]), backends, jobs, engines)
    addresses, grid_rows, ctl = all_address(rec, envelopes), pvt(envelopes), controls(envelopes)
    assert ctl, "no controls unit in the submitted set"
    row, col = worst["address"]
    addr_net = worst["networks"]
    results, sweep_min, grid_min = {}, [], []
    if not (addresses and grid_rows):
        for corner in CORNERS:
            eff = [a["effective_branch_ohm"] for a in allnet["networks"][corner].values()]
            results[corner] = {
                "sweeps": "not run: the all-address and PVT deck lists were submitted to the "
                          "batch fleet and not launched within the capacity wait "
                          "(batch_no_capacity); rerun with sim/program-current-routed/run.sh",
                "effective_branch_ohm": addr_net[corner][f"{row},{col}"]["effective_branch_ohm"],
                "reduced_edge_ohm": addr_net[corner][f"{row},{col}"]["reduced_edge_ohm"],
                "all_address_extracted_section_ohm_range": {
                    k: [min(e[k] for e in eff), max(e[k] for e in eff)] for k in eff[0]}}
        sweep_corners = CORNERS if (addresses and grid_rows) else ()
    for corner in sweep_corners:
        per = {}
        for body in BODIES:
            sel = [r for r in addresses if (r["corner"], r["body"]) == (corner, body)]
            assert len(sel) == 256, f"{corner}/{body}: {len(sel)} addresses, not 256"
            s = sweep_summary(sel)
            s["refined_address_is_sweep_worst"] = (s["all_address_worst"]["row"], s["all_address_worst"]["physical_column"]) == (row, col)
            s["worst_address_program_grid"] = {}
            for fuse in FUSE_OHM:
                g = [r for r in grid_rows if (r["corner"], r["body"], r["fuse_ohm"]) == (corner, body, fuse)]
                assert len(g) == 45, f"{corner}/{body}/{fuse}: {len(g)} points, not 45"
                s["worst_address_program_grid"][str(fuse)] = grid_summary(g)
            per[body] = s
            sweep_min.append(s["all_address_minimum_ma"])
            grid_min.extend(s["worst_address_program_grid"][f]["minimum_current_ma"] for f in FUSE_OHM)
        results[corner] = {"by_body_connection": per,
                           "effective_branch_ohm": addr_net[corner][f"{row},{col}"]["effective_branch_ohm"],
                           "reduced_edge_ohm": addr_net[corner][f"{row},{col}"]["reduced_edge_ohm"]}
    local = {(c, b): ctl[f"{c}_{b}_local"]["current_ma"] for c in CORNERS for b in BODIES}
    bind_corner, bind_body = min(local, key=local.get)
    binding = ctl[f"{bind_corner}_{bind_body}_local"]
    shortfall = max(0.0, TARGET_MA - binding["current_ma"])
    lowest = min(list(local.values()) + sweep_min + grid_min)
    sec = addr_net["high"][f"{row},{col}"]["effective_branch_ohm"]

    def delta(replay, judge):
        return {"judge_review_ma": judge, "replay_ma": replay,
                "replay_minus_judge_ua": round((replay - judge) * 1000, 2)}

    out = {
        "gds": "layout/efuse_otp_array.gds", "sha256": worst["sha256"],
        "method": "Linear 2-D sheet conductance on the connected M1-M5 metal (" + worst["mesher"] +
                  "), finite resistance per physical via cut and per device contact, Schur-reduced "
                  "multiport networks inserted into the archived selected-state transistor bench "
                  "(sim/corner-verification record 20261123T205019Z-f6eeac7) with the gate drivers "
                  "fed from their solved rail taps. Independent DC diagnostic; the ngspice decks "
                  "ran as `klt sim` deck lists on the batch fleet.",
        "reproduction": "bash sim/program-current-routed/run.sh (extract.py, bench.py, klt sim "
                        "--batch-set, summarize.py); layout/README.md, program-current section",
        "pdk_revision": args.pdk_rev,
        "ngspice_version": sorted(engines)[0] if len(engines) == 1 else sorted(engines),
        "klt_version": args.klt,
        "record": str(rec.relative_to(args.root)) if args.root else str(rec),
        "extraction": {k: worst[k] for k in ("mesh_cell_um", "nodes", "mesher", "via_cuts_in_stream",
                                              "coefficients_ohm", "coefficient_source", "probe_um",
                                              "terminal_contacts", "local_taps_um")},
        "extraction_all_address": {"mesh_cell_um": allnet["mesh_cell_um"], "nodes": allnet["nodes"]},
        "body_connections": BODY_TEXT,
        "driver_supply_model": {
            "binding": "local_tap_driver_supplies",
            "status": "shortfall_against_10_ma_with_local_driver_supplies" if lowest < TARGET_MA
            else "pass_against_10_ma_with_local_driver_supplies",
            "binding_case": f"row {row}, logical bit {7 - col}, physical column {col}, {bind_corner} "
                            f"interconnect, ss, 125 C, VDD33 2.97 V, VPROG 4.5 V, 260 ohm, "
                            f"{bind_body}-tied bodies, local driver supplies",
            "source": "this repository's replay (sim/program-current-routed/run.sh) on the committed "
                      "GDS; reruns the Judge's review measurement of PR #422 with the same "
                      "coefficients on a different mesher",
            "local_supply_nodes_v": {"row_driver_vprog": binding["rdvprog"],
                                     "row_driver_vss": binding["rdvs"],
                                     "column_driver_vprog": binding["cdvprog"],
                                     "column_driver_vss": binding["cdvs"]},
            "high_corner_ma": {f"{supply}_driver_supplies": {b: ctl[f"high_{b}_{'ideal' if supply == 'external_pin' else 'local'}"]["current_ma"]
                                                            for b in BODIES}
                               for supply in ("external_pin", "local_tap")},
            "nominal_corner_ma": {f"{supply}_driver_supplies": {b: ctl[f"nom_{b}_{'ideal' if supply == 'external_pin' else 'local'}"]["current_ma"]
                                                               for b in BODIES}
                                  for supply in ("external_pin", "local_tap")},
            "shortfall_ua_vs_10_ma": round(shortfall * 1000, 2),
            "minimum_with_local_supplies_ma": {
                "binding_case": binding["current_ma"],
                "all_address_sweep": min(sweep_min) if sweep_min else None,
                "worst_address_135_point_grid": min(grid_min) if grid_min else None},
            "judge_review_of_pr_422_on_this_stream": {
                "high_local_tap": {b: delta(ctl[f"high_{b}_local"]["current_ma"], v)
                                   for b, v in JUDGE_HIGH_LOCAL_MA.items()},
                "high_external_pin": {b: delta(ctl[f"high_{b}_ideal"]["current_ma"], v)
                                      for b, v in JUDGE_HIGH_IDEAL_MA.items()},
                "local_taps_v": {k: {"judge": JUDGE_TAPS_V[k], "replay": binding[t]}
                                 for k, t in (("row_driver_vprog", "rdvprog"), ("row_driver_vss", "rdvs"),
                                              ("column_driver_vprog", "cdvprog"), ("column_driver_vss", "cdvs"))},
                "difference_cause": "the replay meshes each sheet with a square-grid clip and a "
                                    "GEOS constrained Delaunay triangulation instead of the "
                                    "reference Triangle quality mesh. The bitcell sections come out "
                                    "0.6-1.3 % lower (fo+sd 8.4223 vs 8.4713 ohm, vss+ss 11.8850 vs "
                                    "12.0466 ohm, high), and refining the clip from 1.0 to 0.5 um "
                                    "moves each toward the reference, so the replay reads a few uA "
                                    "high; the shortfall conclusion is unchanged.",
                "undersized_4um_select_high_ma": delta(ctl["high_rail_local_w4"]["current_ma"],
                                                       JUDGE_4UM_SELECT_HIGH_MA)},
            "ideal_supply_note": "external_pin_driver_supplies is a control that bypasses the shared "
                                 "rails; it is not the binding result.",
            "tracking": "https://github.com/2AMLogic/gf180-efuse-otp/issues/407",
        },
        "worst_case": {"row": row, "logical_bit": 7 - col, "physical_column": col,
                       "process": "ss", "temp_c": 125, "vdd33_v": 2.97, "vprog_v": 4.5,
                       "fuse_ohm": 260, "interconnect": bind_corner,
                       "body_connection": bind_body},
        "results": results,
        "controls": {"schematic_20ohm_route_ma": schematic(envelopes),
                     "schematic_record_ma": SCHEMATIC_RECORD_MA,
                     "undersized_4um_select_local_supplies_ma": {
                         f"{c}_{b}": ctl[f"{c}_{b}_local_w4"]["current_ma"] for c in CORNERS for b in BODIES},
                     "driver_supply_effect_at_worst_address_ma": {
                         f"{c}_{b}": {"external_pin": ctl[f"{c}_{b}_ideal"]["current_ma"],
                                      "local_tap": ctl[f"{c}_{b}_local"]["current_ma"]}
                         for c in CORNERS for b in BODIES}},
    }
    return out, dict(backends=backends, jobs=jobs, engines=engines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("record")
    ap.add_argument("--set-report", action="append", help="envelope(s) of the submitted set "
                    "(default: every <record>/set-report*.json)")
    ap.add_argument("--write", help="write the result here (layout/program-current.json)")
    ap.add_argument("--root", default=".", help="repository root, for a repo-relative record path")
    bench_record.add_common_args(ap)
    args = ap.parse_args(argv)
    rec = Path(args.record).resolve()
    root = Path(args.root).resolve()
    assert rec.is_relative_to(root), "the record must live inside the repository"
    paths = [Path(p) for p in args.set_report] if args.set_report else sorted(rec.glob("set-report*.json"))
    envelopes = [load(p) for p in paths]
    out, env = summarize(rec, envelopes, args)
    record = dict(bench_record.header(args, env["backends"], env["jobs"], env["engines"]))
    record.update({
        "dut": "layout/efuse_otp_array.gds, the routed 32 x 8 array, selected program path",
        "corners": {"interconnect": ["nom", "high"],
                    "process": ["typical", "ff", "ss", "fs", "sf"],
                    "temperature_c": [-40, 25, 125],
                    "supply_v": {"vdd33": [2.97, 3.30, 3.63], "vprog": [4.5, 5.0, 5.5]},
                    "fuse_ohm": list(FUSE_OHM), "body_connection": list(BODIES),
                    "driver_supplies": ["local_tap", "external_pin"]},
        "requirement": "A2: >= 10 mA through the selected fuse at the worst corner, with the gate "
                       "drivers on their routed local supplies (spec section 2; decision 0002)",
        "assumptions": "Interconnect coefficients are the PDK Magic tech file's layer-resistance "
                       "table; device contact and fuse state are as stated in body_connections and "
                       "the archived bench. No claim about the fuse changing state.",
        "submissions": [str(p.relative_to(root)) for p in paths],
        "complete": "by_body_connection" in out["results"]["nom"] and all(
            m["status"] == "pass" for e in envelopes for m in e["requests"]),
        "result": out,
    })
    bench_record.write_record(rec, record)
    if args.write:
        Path(args.write).write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"status": out["driver_supply_model"]["status"],
                      "minimum_with_local_supplies_ma": out["driver_supply_model"]["minimum_with_local_supplies_ma"],
                      "shortfall_ua": out["driver_supply_model"]["shortfall_ua_vs_10_ma"]}))


if __name__ == "__main__":
    main()
