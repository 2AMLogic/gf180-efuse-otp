"""Read the routed program-current measurements and select the PVT addresses.

The fixed-address controls, 256-address survey and 135-point grid are separate
groups. Only a complete survey can select a grid address. A partial run keeps
the measured minima, with coverage explicit for each interconnect/body pair.
"""
import argparse
import json
import math
import re
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "lib")]
import bench
import bench_record

TARGET_MA = 10.0
CORNERS, BODIES = bench.CORNERS, bench.BODIES
PAIRS = tuple(product(CORNERS, BODIES))
ADDRESSES = set(product(range(32), range(8)))
PVT = set(product(bench.PVT_PROCESS, bench.PVT_TEMP_C, bench.PVT_SUPPLY, bench.FUSE_OHM))
VDD_OF_VPROG = {vprog: vdd for vdd, vprog in bench.PVT_SUPPLY}
BODY_TEXT = {
    "source": "each program PMOS body on its own extracted source group and the select "
              "NMOS body on its extracted source group",
    "rail": "each program PMOS body on the external VPROG pin and the select NMOS body "
            "on the external VSS pin",
}
TAPS = {"row_driver_vprog": "rdvprog", "row_driver_vss": "rdvs",
        "column_driver_vprog": "cdvprog", "column_driver_vss": "cdvs"}
# PR #422 review, row 31, physical column 7, high interconnect, SS, 125 C.
JUDGE_STREAM = "40f7f4cd0fd6f97c9a767584c14fed588ea781d6087a6a27e367e9dddcbf9841"
JUDGE_HIGH_LOCAL_MA = {"source": 10.0433, "rail": 9.97635}
JUDGE_HIGH_IDEAL_MA = {"source": 10.0955, "rail": 10.0296}
JUDGE_TAPS_V = {"row_driver_vprog": 4.44026, "row_driver_vss": 0.0332891,
                "column_driver_vprog": 4.38195, "column_driver_vss": 0.0596957}
JUDGE_4UM_SELECT_HIGH_MA = 1.04492
SCHEMATIC_RECORD_MA = 10.8722  # sim/corner-verification 20261123T205019Z-f6eeac7


def load(path):
    return json.loads(Path(path).read_text())


def measure(stdout):
    """Read each ngspice measurement once. A repeated case cannot fill a gap."""
    values = {}
    for name, number in re.findall(r"^([iv]_\w+)\s*=\s*(\S+)", stdout, re.MULTILINE):
        value = float(number)
        if name in values or not math.isfinite(value):
            raise ValueError(f"duplicate or non-finite measurement {name}")
        values[name] = value
    return values


def units(rec, envelopes):
    """Resolve fleet output under this record, including after a checkout moves."""
    env = {"backends": set(), "jobs": set(), "engines": set()}
    found, missing = {}, []
    for envelope in envelopes:
        for member in envelope["requests"]:
            if not member.get("report"):
                missing.append(member["request"])
                continue
            # The envelope stores the submitter's absolute path. Only the
            # member directory name is portable across checkouts.
            path = Path(member["report"])
            parts = path.parts
            if "sets" not in parts or ".." in parts:
                raise ValueError(f"unexpected member report path {path}")
            directory = rec.joinpath(*parts[parts.index("sets"):-1])
            if member["status"] != "pass":
                missing.append(member["request"])
                if not (directory / "report.json").exists():
                    continue
            report = load(directory / "report.json")
            bench_record.collect_env(report, env["backends"], env["jobs"], env["engines"])
            for unit in report["units"]:
                name = unit["id"]
                if unit["status"] != "pass":
                    missing.append(name)
                    continue
                if name in found:
                    raise ValueError(f"duplicate deck {name}")
                stdout = (directory / unit["stdout"]).read_text()
                found[name] = measure(stdout)
    return found, env, missing


def cases(meas):
    """Pair each fuse current with voltages from the same SPICE instance."""
    for name, value in meas.items():
        if name.startswith("i_"):
            key = name[2:]
            volts = {k: round(meas[f"v_{k}_{key}"], 6)
                     for k in TAPS.values() if f"v_{k}_{key}" in meas}
            yield key, dict(current_ma=round(value * 1000, 5), **volts)


def address_rows(decks):
    rows = {pair: {} for pair in PAIRS}
    for unit, meas in decks.items():
        if not unit.startswith("all_"):
            continue
        _, corner, body, column = unit.split("_")
        group = rows[corner, body]
        for key, point in cases(meas):
            row, col = map(int, re.fullmatch(r"r(\d+)c(\d+)", key).groups())
            if (row, col) not in ADDRESSES or column != f"c{col}" or (row, col) in group:
                raise ValueError(f"unexpected or duplicate address {unit}/{key}")
            group[row, col] = dict(point, row=row, col=col, **bench.BINDING)
    return rows


def grid_rows(decks, control_addr):
    rows = {pair: {} for pair in PAIRS}
    addresses = {}
    for unit, meas in decks.items():
        if not unit.startswith("pvt_"):
            continue
        _, corner, body, process, temp, *address = unit.split("_")
        pair = (corner, body)
        # Older fixed-address decks identify the extraction in worst.json.
        addr = control_addr
        if address:
            row, col = re.fullmatch(r"r(\d+)c(\d+)", address[0]).groups()
            addr = int(row), int(col)
        if addr not in ADDRESSES or addresses.setdefault(pair, addr) != addr:
            raise ValueError(f"inconsistent PVT address in {unit}")
        group = rows[pair]
        for key, point in cases(meas):
            voltage, fuse = re.fullmatch(r"v(\d+p\d+)_r(\d+)", key).groups()
            vprog = float(voltage.replace("p", "."))
            vdd = VDD_OF_VPROG[vprog]
            case = (process, int(temp), (vdd, vprog), int(fuse))
            if case not in PVT or case in group:
                raise ValueError(f"unexpected or duplicate PVT point {unit}/{key}")
            group[case] = dict(point, row=addr[0], col=addr[1], process=process,
                               temp_c=int(temp), vdd33=vdd, vprog=vprog, fuse_ohm=int(fuse))
    return rows, addresses


def lowest(rows):
    return min(rows, key=lambda r: (r["current_ma"], r["row"], r["col"]))


def select_addresses(survey):
    """Refine each pair's measured minimum, breaking ties by physical address."""
    selection = {}
    for pair, group in survey.items():
        if group.keys() != ADDRESSES:
            raise ValueError(f"{pair}: {len(group)} of 256 addresses, cannot select the PVT grid")
        low = lowest(group.values())
        selection["_".join(pair)] = f"{low['row']},{low['col']}"
    return selection


def location(point):
    return {"row": point["row"], "logical_bit": 7 - point["col"], "physical_column": point["col"]}


def voltages(point):
    return {key: point[node] for key, node in TAPS.items() if node in point}


def sweep_summary(group):
    low = lowest(group.values())
    return {"all_address_cases": len(group),
            "all_address_passing": sum(r["current_ma"] >= TARGET_MA for r in group.values()),
            "all_address_minimum_ma": low["current_ma"],
            "all_address_maximum_ma": max(r["current_ma"] for r in group.values()),
            "all_address_worst": location(low),
            "local_taps_at_worst_v": voltages(low)}


def grid_summary(group):
    low = lowest(group)
    return {"cases": len(group), "passing": sum(r["current_ma"] >= TARGET_MA for r in group),
            "minimum_current_ma": low["current_ma"],
            "maximum_current_ma": max(r["current_ma"] for r in group),
            "minimum_at": {"process": low["process"], "temp_c": low["temp_c"],
                           "vdd33_v": low["vdd33"], "vprog_v": low["vprog"]}}


def comparison(ctl):
    def delta(replay, judge):
        return {"judge_review_ma": judge, "replay_ma": replay,
                "replay_minus_judge_ua": round((replay - judge) * 1000, 2)}

    return {
        "sha256": JUDGE_STREAM,
        "high_local_tap": {b: delta(ctl[f"high_{b}_local"]["current_ma"], v)
                           for b, v in JUDGE_HIGH_LOCAL_MA.items()},
        "high_external_pin": {b: delta(ctl[f"high_{b}_ideal"]["current_ma"], v)
                              for b, v in JUDGE_HIGH_IDEAL_MA.items()},
        "local_taps_v": {k: {"judge": v, "replay": voltages(ctl["high_rail_local"]).get(k)}
                         for k, v in JUDGE_TAPS_V.items()},
        "difference_cause": "The grid-clipped GEOS mesh and the reference Triangle mesh give "
                            "different section resistances. See the same-stream comparison in "
                            "sim/program-current-routed/README.md.",
        "undersized_4um_select_high_ma": delta(ctl["high_rail_local_w4"]["current_ma"],
                                               JUDGE_4UM_SELECT_HIGH_MA),
    }

def summarize(rec, envelopes, args):
    control = load(rec / "networks/worst.json")
    control_addr = tuple(control["address"])
    control_id = ",".join(map(str, control_addr))
    all_path = rec / "networks/all.json"
    allnet = load(all_path) if all_path.exists() else None
    if control["mode"] != "address" or (allnet and allnet["mode"] != "all"):
        raise ValueError("expected a single control address and an all-address survey")
    if allnet and allnet["sha256"] != control["sha256"]:
        raise ValueError("control and survey extractions use different streams")
    decks, env, missing = units(rec, envelopes)
    probe = getattr(args, "probe", False)
    if probe:
        if envelopes:
            raise ValueError("local probes and fleet submissions must be recorded separately")
        for name in ("controls", "schematic20"):
            decks[name] = measure((rec / "probes" / f"{name}.stdout").read_text())
        env["engines"].add(args.ngspice)
        env["backends"].add(json.dumps({"mode": "local control probes"}))
    ctl = dict(cases(decks.get("controls", {})))
    expected = {f"{c}_{b}_{suffix}" for c, b in PAIRS for suffix in ("local", "ideal", "local_w4")}
    if ctl.keys() - expected:
        raise ValueError(f"unexpected controls {sorted(ctl.keys() - expected)}")
    missing.extend(f"controls/{name}" for name in sorted(expected - ctl.keys()))
    schematic = None
    if "i_route20" in decks.get("schematic20", {}):
        schematic = round(decks["schematic20"]["i_route20"] * 1000, 5)
    else:
        missing.append("schematic20")
    if probe and missing:
        raise ValueError(f"missing standalone measurements {missing}")
    survey = address_rows(decks)
    grids, grid_addresses = grid_rows(decks, control_addr)
    results, measured = {}, []
    coverage = {}
    for corner in CORNERS:
        result = dict(control["networks"][corner][control_id], by_body_connection={})
        if allnet:
            sections = [a["effective_branch_ohm"] for a in allnet["networks"][corner].values()]
            result["all_address_extracted_section_ohm_range"] = {
                k: [min(s[k] for s in sections), max(s[k] for s in sections)] for k in sections[0]}
        results[corner] = result
        for body in BODIES:
            pair = corner, body
            key = f"{corner}_{body}"
            group, grid = survey[pair], grids[pair]
            if f"{key}_local" in ctl:
                fixed = dict(ctl[f"{key}_local"], row=control_addr[0], col=control_addr[1], **bench.BINDING)
                measured.append((fixed, pair, "controls"))
            info = {}
            full = group.keys() == ADDRESSES
            winner = None
            if group:
                info.update(sweep_summary(group))
                low = lowest(group.values())
                measured.append((low, pair, "all_address_sweep"))
                if full:
                    winner = (low["row"], low["col"])
            address_status = "complete" if full else "partial" if group else "not run"
            grid_status = "not run"
            if grid:
                addr = grid_addresses[pair]
                verified = addr == winner
                info["refined_address_is_sweep_worst"] = verified
                low = lowest(grid.values())
                info["grid_address"] = location(low)
                grid_key = "worst_address_program_grid" if verified else "unverified_address_program_grid"
                info[grid_key] = {
                    str(fuse): grid_summary([r for r in grid.values() if r["fuse_ohm"] == fuse])
                    for fuse in bench.FUSE_OHM if any(r["fuse_ohm"] == fuse for r in grid.values())}
                measured.append((low, pair, grid_key))
                if verified:
                    grid_status = "complete" if grid.keys() == PVT else "partial"
                else:
                    grid_status = "address differs from survey minimum" if full else "survey incomplete"
                refined = rec / "networks" / f"refined-{addr[0]},{addr[1]}.json"
                if refined.exists():
                    net = load(refined)
                    if net["sha256"] != control["sha256"] or tuple(net["address"]) != addr:
                        raise ValueError(f"wrong stream or address in {refined.name}")
                    info["refined_network"] = net["networks"][corner][f"{addr[0]},{addr[1]}"]
            if info:
                result["by_body_connection"][body] = info
            coverage[key] = {"all_address_sweep": address_status, "worst_address_135_point_grid": grid_status}

    complete = not missing and all(s == "complete" for pair in coverage.values() for s in pair.values())
    if not measured:
        raise ValueError(f"no local-tap measurements, missing {missing}")
    binding, (corner, body), group = min(measured, key=lambda item: item[0]["current_ma"])
    current = binding["current_ma"]
    minima = {"binding_case": current}
    for source, name in (("all_address_sweep", "all_address_sweep"),
                         ("worst_address_program_grid", "worst_address_135_point_grid"),
                         ("unverified_address_program_grid", "unverified_address_grid")):
        value = min((r["current_ma"] for r, _, kind in measured if kind == source), default=None)
        if value is not None or name != "unverified_address_grid":
            minima[name] = value
    case = dict(location(binding), process=binding["process"], temp_c=binding["temp_c"],
                vdd33_v=binding["vdd33"], vprog_v=binding["vprog"], fuse_ohm=binding["fuse_ohm"],
                interconnect=corner, body_connection=body)
    status = "shortfall" if current < TARGET_MA else "pass" if complete else "incomplete"
    model = {
        "binding": "local_tap_driver_supplies",
        "status": f"{status}_against_10_ma_with_local_driver_supplies",
        "binding_group": group,
        "binding_case": f"row {case['row']}, logical bit {case['logical_bit']}, "
                        f"physical column {case['physical_column']}, {corner} interconnect, "
                        f"{case['process']}, {case['temp_c']} C, VDD33 {case['vdd33_v']} V, "
                        f"VPROG {case['vprog_v']} V, {case['fuse_ohm']} ohm, {body}-tied bodies, "
                        "local driver supplies",
        "local_supply_nodes_v": voltages(binding),
        "margin_ua_vs_10_ma": round((current - TARGET_MA) * 1000, 2),
        "shortfall_ua_vs_10_ma": round(max(0, TARGET_MA - current) * 1000, 2),
        "minimum_with_local_supplies_ma": minima,
        "ideal_supply_note": "external_pin_driver_supplies is a control that bypasses the shared rails.",
        "tracking": "https://github.com/2AMLogic/gf180-efuse-otp/issues/407",
    }
    for c, label in (("nom", "nominal_corner_ma"), ("high", "high_corner_ma")):
        model[label] = {
            f"{supply}_driver_supplies": {b: ctl[f"{c}_{b}_{mode}"]["current_ma"]
                                          for b in BODIES if f"{c}_{b}_{mode}" in ctl}
            for supply, mode in (("external_pin", "ideal"), ("local_tap", "local"))}
    if ctl.keys() == expected and control["sha256"] == JUDGE_STREAM and control_addr == (31, 7):
        model["judge_review_of_pr_422_on_this_stream"] = comparison(ctl)

    out = {
        "gds": "layout/efuse_otp_array.gds", "sha256": control["sha256"],
        "method": "Linear 2-D sheet conductance on M1-M5 (" + control["mesher"] +
                  "), finite via and device contact resistances, Schur-reduced multiport networks "
                  "in the archived selected-state bench (sim/corner-verification 20261123T205019Z-f6eeac7). "
                  "Gate drivers use the solved local supplies. Independent DC diagnostic.",
        "reproduction": "bash sim/program-current-routed/run.sh" + (" --probe-controls" if probe else ""),
        "pdk_revision": args.pdk_rev,
        "ngspice_version": next(iter(env["engines"])) if len(env["engines"]) == 1 else sorted(env["engines"]),
        "klt_version": None if probe else args.klt,
        "record": str(rec.relative_to(args.root)) if args.root else str(rec),
        "extraction": {k: control[k] for k in ("mesh_cell_um", "nodes", "mesher", "via_cuts_in_stream",
                                               "coefficients_ohm", "coefficient_source", "probe_um",
                                               "terminal_contacts", "local_taps_um")},
        "body_connections": BODY_TEXT,
        "driver_supply_model": model,
        "coverage": coverage, "missing_units": missing, "complete": complete,
        "worst_case": case, "results": results,
        "controls": {
            "address": location({"row": control_addr[0], "col": control_addr[1]}),
            "schematic_20ohm_route_ma": schematic, "schematic_record_ma": SCHEMATIC_RECORD_MA,
            "undersized_4um_select_local_supplies_ma": {
                f"{c}_{b}": ctl[f"{c}_{b}_local_w4"]["current_ma"]
                for c, b in PAIRS if f"{c}_{b}_local_w4" in ctl},
            "driver_supply_effect_ma": {
                f"{c}_{b}": {"external_pin": ctl[f"{c}_{b}_ideal"]["current_ma"],
                             "local_tap": ctl[f"{c}_{b}_local"]["current_ma"]}
                for c, b in PAIRS if f"{c}_{b}_ideal" in ctl and f"{c}_{b}_local" in ctl}},
    }
    if allnet:
        out["extraction_all_address"] = {k: allnet[k] for k in ("mesh_cell_um", "nodes")}
    return out, env


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("record")
    ap.add_argument("--set-report", action="append", help="default: every <record>/set-report*.json")
    ap.add_argument("--select", help="write survey winners for the refined PVT decks and exit")
    ap.add_argument("--write", help="write the result here (layout/program-current.json)")
    ap.add_argument("--read", action="store_true", help="recompute a saved record on stdout without writing")
    ap.add_argument("--root", default=".", help="repository root, for a repo-relative record path")
    ap.add_argument("--probe", action="store_true", help="read standalone control probes")
    ap.add_argument("--ngspice", help="engine version for standalone probes")
    ap.add_argument("--pdk-rev")
    ap.add_argument("--stamp")
    ap.add_argument("--klt")
    args = ap.parse_args(argv)
    rec = Path(args.record).resolve()
    root = Path(args.root).resolve()
    args.root = root
    if not rec.is_relative_to(root):
        ap.error("the record must live inside the repository")
    paths = [Path(p).resolve() for p in args.set_report] if args.set_report else sorted(rec.glob("set-report*.json"))
    envelopes = [load(p) for p in paths]
    if args.read:
        if args.select or args.write:
            ap.error("--read cannot write a selection or a result")
        saved = load(rec / "record.json")
        args.pdk_rev = saved["pdk_revision"]
        args.klt = saved["klt_version"]
        args.probe = (rec / "probes").is_dir()
        if args.probe:
            args.ngspice, = saved["engine_versions"]
        out, _ = summarize(rec, envelopes, args)
        print(json.dumps(out, indent=2))
        return
    if args.select:
        decks, _, _ = units(rec, envelopes)
        selection = select_addresses(address_rows(decks))
        Path(args.select).write_text(json.dumps(selection, indent=2) + "\n")
        return
    if not args.pdk_rev or not args.stamp or (not args.probe and not args.klt):
        ap.error("a new record requires --pdk-rev, --stamp and, for fleet submissions, --klt")
    if args.probe and not args.ngspice:
        ap.error("--probe requires --ngspice")
    if args.probe:
        args.klt = None
    out, env = summarize(rec, envelopes, args)
    if args.write and out["sha256"] != (root / "layout/efuse_otp_array.gds.sha256").read_text().split()[0]:
        ap.error("the measured stream does not match the delivered GDS")
    record = bench_record.header(args, env["backends"], env["jobs"], env["engines"])
    if args.probe:
        record["variant_simulated"] = "gf180mcuD (local probes, checked against gf180mcuC by run.sh)"
    record.update({
        "dut": "layout/efuse_otp_array.gds, the routed 32 x 8 array, selected program path",
        "corners": {"interconnect": list(CORNERS), "process": list(bench.PVT_PROCESS),
                    "temperature_c": list(bench.PVT_TEMP_C),
                    "supply_v": {"vdd33": [vdd for vdd, _ in bench.PVT_SUPPLY],
                                 "vprog": [vprog for _, vprog in bench.PVT_SUPPLY]},
                    "fuse_ohm": list(bench.FUSE_OHM), "body_connection": list(BODIES),
                    "driver_supplies": ["local_tap", "external_pin"]},
        "requirement": "A2 requires >= 10 mA through the selected fuse at the worst corner, with the "
                       "gate drivers on their routed local supplies (spec section 2, decision 0002).",
        "assumptions": "The PDK Magic tech file supplies the interconnect coefficients. The archived "
                       "bench uses a fixed fuse resistance.",
        "submissions": [str(p.relative_to(root)) for p in paths],
        "complete": out["complete"], "result": out,
    })
    if (rec / "record.json").exists():
        ap.error("record.json already exists, use a fresh directory")
    bench_record.write_record(rec, record)
    if args.write:
        if any(unit.startswith("controls/") or unit == "schematic20" for unit in out["missing_units"]):
            ap.error("partial controls saved in the record, cannot publish the layout diagnostic")
        Path(args.write).write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"status": out["driver_supply_model"]["status"],
                      "minimum_with_local_supplies_ma": out["driver_supply_model"]["minimum_with_local_supplies_ma"],
                      "coverage": out["coverage"]}, indent=2))


if __name__ == "__main__":
    main()
