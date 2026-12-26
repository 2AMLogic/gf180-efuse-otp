"""Read the routed program-current measurements and select the PVT addresses.

The fixed-address controls, 256-address survey and 135-point grid are separate
groups. Only a complete survey can select a grid address. A partial run keeps
the measured minima, with coverage explicit for each interconnect/body pair.
"""
import argparse
import copy
import fcntl
import hashlib
import json
import math
import os
import re
import sys
from collections import defaultdict
from decimal import Context, Decimal
from itertools import product
from pathlib import Path
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "lib")]
import bench
import bench_record
import probe as probe_record
from current_spec import (COEFFICIENTS_OHM, REFERENCE_ADDRESS, SCHEMATIC_RECORD_MA, TARGET_MA,
                          calibration_errors)

CORNERS, BODIES = bench.CORNERS, bench.BODIES
PAIRS = tuple(product(CORNERS, BODIES))
ADDRESSES = set(product(range(32), range(8)))
PVT = set(product(bench.PVT_PROCESS, bench.PVT_TEMP_C, bench.PVT_SUPPLY, bench.FUSE_OHM))
NGSPICE_PRECISION = Context(prec=6)  # .meas prints six significant digits
BINDING_STIMULUS = (bench.BINDING["vdd33"], bench.BINDING["vprog"], bench.BINDING["fuse_ohm"])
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


def load(path):
    return json.loads(Path(path).read_text())


def read_collection(path, field):
    """An interrupted klt write may leave a partial JSON document."""
    try:
        data = load(path)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and isinstance(data.get(field), list):
        return data
    return None


def measure(stdout):
    """Read each ngspice measurement once. A repeated case cannot fill a gap."""
    values = {}
    for name, number in re.findall(r"^([iv]_\w+)\s*=\s*(\S+)", stdout, re.MULTILINE):
        if name in values:
            raise ValueError(f"duplicate measurement {name}")
        try:
            values[name] = float(number)
        except ValueError:
            values[name] = math.nan
    return values


def check_worker(report, name, revision, historical):
    """Check the PDK and effective init on the worker that ran this unit."""
    remote = report.get("environment", {}).get("remote") or {}
    if "shards" in remote:
        if not isinstance(remote["shards"], list):
            raise ValueError("unreadable worker shard list")
        shards = [shard for shard in remote["shards"] if isinstance(shard, dict)
                  and isinstance(shard.get("unit_ids"), list) and name in shard["unit_ids"]]
        if len(shards) != 1:
            raise ValueError("cannot identify the executing worker shard")
        worker = shards[0]
        pdk = worker.get("worker_pdk") or {}
    else:
        worker = remote.get("worker_environment")
        if not isinstance(worker, dict):
            raise ValueError("worker PDK does not match the pinned revision (missing worker environment)")
        pdk = worker.get("pdk") or {}
    comparison = worker.get("pdk_stamp_comparison") or {}
    if not (isinstance(comparison, dict) and isinstance(pdk, dict)
            and comparison.get("status") == "match" and pdk.get("variant") == bench.PDK
            and pdk.get("stamp_scheme") == "sources-sha256"
            and pdk.get("stamp_sha256") == bench.pdk_stamp(revision)
            and pdk.get("stamp_scope") == "executed" and pdk.get("models_staged") is False):
        raise ValueError("worker PDK does not match the pinned revision")
    if not historical:
        init = worker.get("ngspice_init")
        lines = init.get("lines") if isinstance(init, dict) else None
        # klt can prepend its single-thread pin when units share a worker.
        if lines not in (bench.NGSPICE_INIT, ["set num_threads=1", *bench.NGSPICE_INIT]):
            raise ValueError("worker ngspice startup does not match the pinned settings")
        digest = hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest()
        if init.get("source") != "request" or init.get("sha256") != f"sha256:{digest}":
            raise ValueError("worker ngspice startup source or digest disagrees with the request")


def require_binding_extraction(network, group):
    if network.data.get("coefficients_ohm") != COEFFICIENTS_OHM:
        raise ValueError(f"{group} resistance coefficients disagree with the pinned PDK corners")
    pitch = network.data.get("mesh_cell_um")
    required = 1.0 if group == "all" else 0.5
    if type(pitch) not in (int, float) or pitch != required:
        raise ValueError(f"{group} mesh pitch {pitch!r} µm, binding measurements require {required} µm")


def pvt_deck_case(unit):
    match = re.fullmatch(r"pvt_([a-z]+)_([a-z]+)_([a-z]+)_(-?\d+)_r(\d+)c(\d+)", unit)
    if not match:
        raise ValueError(f"{unit}: expected a PVT deck with a physical address")
    corner, body, process, temp, row, col = match.groups()
    return (corner, body), process, int(temp), (int(row), int(col))


class RecordNetworks:
    """Read each extraction once for both deck identity and result metadata."""

    def __init__(self, rec):
        self.directory = rec / "networks"
        self.control = bench.Extraction.read(self.directory / "worst.json")
        all_path = self.directory / "all.json"
        self.survey = bench.Extraction.read(all_path) if all_path.exists() else None
        if self.control.data["mode"] != "address" or (self.survey and self.survey.data["mode"] != "all"):
            raise ValueError("expected a single control address and an all-address survey")
        if self.survey and self.survey.data["sha256"] != self.control.data["sha256"]:
            raise ValueError("control and survey extractions use different streams")
        self.refined = {}

    def refinement(self, addr):
        """Read the winner's mesh even when the PVT submission was interrupted."""
        if addr not in self.refined:
            path = self.directory / f"refined-{addr[0]},{addr[1]}.json"
            try:
                network = bench.Extraction.read(path)
            except FileNotFoundError:
                network = None
            except OSError as exc:
                raise ValueError(f"cannot read {path.name}: {exc.strerror}") from exc
            if network and (not isinstance(network.data, dict)
                            or network.data.get("sha256") != self.control.data["sha256"]
                            or network.data.get("mode") != "address" or network.data.get("address") != list(addr)):
                raise ValueError(f"{path.name}: refined network has the wrong stream or address")
            self.refined[addr] = network
        return self.refined[addr]

    def expected_deck(self, group, name):
        """Render the portable deck for this unit from the record's extraction."""
        if group == "controls" and name in probe_record.NAMES:
            require_binding_extraction(self.control, group)
            if name == "schematic20":
                return bench.build_schematic(False, self.control)[0][1]
            addr = ",".join(map(str, self.control.data["address"]))
            return bench.build_controls(self.control, addr, False)[0][1]
        if group == "all" and self.survey:
            require_binding_extraction(self.survey, group)
            match = re.fullmatch(r"all_(nom|high)_(source|rail)_c([0-7])", name)
            if match:
                corner, body, col = match.groups()
                return bench.survey_deck(self.survey, corner, body, int(col), False)[1]
        if group == "pvt":
            pair, process, temp, addr = pvt_deck_case(name)
            if (pair not in PAIRS or process not in bench.PVT_PROCESS
                    or temp not in bench.PVT_TEMP_C or addr not in ADDRESSES):
                raise ValueError(f"{name}: unknown PVT stimulus or address")
            address = f"{addr[0]},{addr[1]}"
            network = self.refinement(addr)
            if network is None:
                raise ValueError(f"missing refinement at {address}")
            require_binding_extraction(network, group)
            unit, text = bench.pvt_deck(network, address, *pair, process, temp, False)
            if unit == name:
                return text
        raise ValueError(f"{group}/{name}: no matching bench unit")


# These two historical fleet controls predate in-deck identities. Archive
# mode recognizes only the original network, input decks and simulator logs.
OLD_NETWORK_SHA = "89742a3584a890ccd684dc6c2907de8da954687fef835c9bfcb64d272b59f2b0"
OLD_CONTROL_HASHES = {
    "controls": ("25c949f4c0f8a60de53bbec3aef18e34e916179851734b48c88ad879518183d6",
                 "fe2c30b300fad2673847bc44a907f8302956ad1ca478bb94d1f98a064514658a"),
    "schematic20": ("8502ab50dc0f20b1c41f704ceb83037eec7ed8f93251e15d31434ec5f648250d",
                    "57b226864d682ec96978fd8afc509018052777774339044988fd87dda29cf98f"),
}


def simulator_measurements(deck, stdout):
    # ngspice lowercases and echoes the circuit title, including the
    # generated identity, and prints the temperature used for this analysis.
    title = deck.partition(b"\n")[0].decode().lower()
    if re.findall(r"^Circuit: (.*)$", stdout, re.MULTILINE) != [title]:
        raise ValueError("simulator circuit title disagrees with the expected deck")
    temp = float(re.search(rb"^\.temp (\S+)$", deck, re.MULTILINE)[1])
    measured = re.findall(r"^Doing analysis at TEMP = (\S+) and TNOM =", stdout, re.MULTILINE)
    if len(measured) != 1 or float(measured[0]) != temp:
        raise ValueError("simulator temperature disagrees with the expected deck")
    # ngspice prints its timing statistics after the last measurement. EOF
    # mid-table can leave a parseable but truncated final numeric value.
    table, end, _ = stdout.partition("\nTotal analysis time (seconds) =")
    if not end:
        raise ValueError("incomplete simulator measurement table")
    return measure(table)


def unit_measurements(unit, entry, report, report_path, request_dir, networks, revision, historical):
    group = request_dir.name
    name = unit["id"]
    filename = entry["deck"]
    if filename != f"{name}.spice" or Path(filename).name != filename or unit.get("deck") != filename:
        raise ValueError("deck filename disagrees with request")
    if not historical and (entry.get("inputs") or entry.get("includes")):
        raise ValueError("unexpected staged inputs in the deck request")
    deck = (request_dir / filename).read_bytes()
    actual = hashlib.sha256(deck).hexdigest()
    if unit.get("deck_sha256") != actual:
        raise ValueError(f"deck_sha256 disagrees with {filename}")
    stdout_sha = unit.get("stdout_sha256")
    if historical:
        if group != "controls" or networks.control.sha256 != OLD_NETWORK_SHA or name not in OLD_CONTROL_HASHES:
            raise ValueError("unknown historical extraction or unit")
        expected_deck_sha, stdout_sha = OLD_CONTROL_HASHES[name]
        if actual != expected_deck_sha:
            raise ValueError("historical deck hash disagrees with archive")
    elif deck != networks.expected_deck(group, name).encode():
        raise ValueError("deck source or stimulus disagrees with the generated bench")
    check_worker(report, name, revision, historical)
    if unit.get("stdout") != f"{name}/stdout.bin":
        raise ValueError("unexpected stdout path")
    output = (report_path.parent / unit["stdout"]).read_bytes()
    if stdout_sha is not None and hashlib.sha256(output).hexdigest() != stdout_sha:
        raise ValueError("stdout_sha256 disagrees with collected output")
    stdout = output.decode()
    if not historical and stdout.splitlines().count(bench.INIT_MARKER) != 1:
        raise ValueError("simulator output does not confirm the pinned ngspice startup")
    return simulator_measurements(deck, stdout)


def member_decks(rec, member, env, missing, revision, networks, historical):
    """Use the request's deck list as the authority for each reported unit."""
    request = Path(member["request"])
    group = request.parent.name
    if group not in ("controls", "all", "pvt") or not request.name.endswith(".request.json"):
        raise ValueError(f"unexpected member request path {request}")
    # klt may record absolute paths on the submitter, or repo-relative ones.
    # All generated requests live immediately under their group in this record.
    request_dir = rec / group
    submitted = read_collection(request_dir / request.name, "decks")
    if not submitted or not submitted["decks"]:
        missing.append(f"{group}/{request.name}: unreadable member request")
        return {}
    expected = {}
    for entry in submitted["decks"]:
        if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
                or not entry["id"] or not isinstance(entry.get("deck"), str)):
            missing.append(f"{group}/{request.name}: unreadable deck entry")
            return {}
        name = entry["id"]
        if name in expected:
            missing.append(f"{group}/{request.name}: duplicate deck ID {name}")
            return {}
        expected[name] = entry
    if not member.get("report"):
        missing.extend(expected)
        return {}
    options = submitted.get("options")
    if not historical and (not isinstance(options, dict) or options.get("ngspice_init") != bench.NGSPICE_INIT):
        missing.extend(f"{name}/request does not pin ngspice startup" for name in expected)
        return {}
    path = Path(member["report"])
    if "sets" not in path.parts or ".." in path.parts or path.name != "report.json":
        raise ValueError(f"unexpected member report path {path}")
    # The checkout itself may also live beneath a directory named sets.
    sets_root = next(parent for parent in path.parents if parent.name == "sets")
    report_path = rec / "sets" / path.relative_to(sets_root)
    report = read_collection(report_path, "units")
    if (report is None or not isinstance(report.get("environment", {}), dict)
            or not isinstance(report.get("environment", {}).get("remote") or {}, dict)):
        missing.append(f"{group}/{request.name}: unreadable member report")
        missing.extend(expected)
        return {}
    status = member["status"]
    if status in ("pending", "running"):
        status = report.get("status", status)  # the manifest update may not have landed
    if status != "pass":
        missing.append(f"{group}/{request.name}")
    bench_record.collect_env(report, env["backends"], env["jobs"], env["engines"])
    reported = defaultdict(list)
    for unit in report["units"]:
        if not isinstance(unit, dict) or not isinstance(unit.get("id"), str):
            missing.append(f"{group}/{request.name}: unreadable unit entry")
            continue
        name = unit["id"]
        if name not in expected:
            missing.append(f"{group}/{request.name}: unexpected deck {name}")
            continue
        reported[name].append(unit)
    found = {}
    for name, entry in expected.items():
        matches = reported[name]
        if len(matches) != 1:
            missing.append(f"{name}/duplicate unit reports" if matches else name)
            continue
        unit = matches[0]
        if unit.get("status") != "pass" or unit.get("exit_code", 0) != 0 or unit.get("timed_out"):
            missing.append(name)
            continue
        try:
            found[name] = unit_measurements(unit, entry, report, report_path, request_dir,
                                            networks, revision, historical)
        except OSError as exc:
            missing.append(f"{name}/cannot read {Path(exc.filename).name}: {exc.strerror}")
        except ValueError as exc:
            missing.append(f"{name}/{exc}")
    return found


def read_submissions(rec, set_reports):
    """Recover members absent from aggregate reports using klt's stage manifest."""
    paths = ([Path(p).resolve() for p in set_reports] if set_reports
             else sorted(rec.glob("set-report*.json")))
    missing = []
    for stage in ("survey", "pvt"):
        aggregate = rec / f"set-report-{stage}.json"
        manifest = rec / "sets" / stage / "set-manifest.json"
        if manifest.is_file() and (not set_reports or aggregate in paths):
            paths.append(manifest)
            if not aggregate.is_file():
                missing.append(f"{stage}/missing batch-set envelope")

    members = []
    indexed = {}
    for path in paths:
        manifest = path.name == "set-manifest.json"
        data = read_collection(path, "requests")
        if data is None:
            missing.append(f"{path.name}: unreadable batch-set index")
            continue
        for entry in data["requests"]:
            if (not isinstance(entry, dict) or not isinstance(entry.get("request"), str)
                    or not isinstance(entry.get("status"), str)
                    or (manifest and not isinstance(entry.get("dir"), str))
                    or (entry.get("report") is not None and not isinstance(entry["report"], str))):
                missing.append(f"{path.name}: unreadable member entry")
                continue
            request = Path(entry["request"])
            key = (request.parent.name, request.name)
            if manifest:
                # klt writes the member report in this directory before
                # updating its status and writing the aggregate envelope.
                report = str(Path(entry["dir"]) / "report.json")
                if key in indexed:
                    member = indexed[key]
                    if not member.get("report"):
                        member["report"] = report
                    continue
                entry = dict(entry, report=report)
            members.append(entry)
            indexed[key] = entry
    return paths, [{"requests": members}] if paths else [], missing


def units(rec, envelopes, networks, revision=bench.PDK_REVISION, *, historical=False):
    env = {"backends": set(), "jobs": set(), "engines": set()}
    found, missing = {}, []
    for envelope in envelopes:
        for member in envelope["requests"]:
            decks = member_decks(rec, member, env, missing, revision, networks, historical)
            if found.keys() & decks.keys():
                raise ValueError(f"duplicate deck across requests: {found.keys() & decks.keys()}")
            found.update(decks)
    return found, env, missing


def measurement_interval(value):
    """Values that can round to this ngspice reading, including at a power of ten."""
    value = Decimal(str(value))
    if value.is_zero():
        return value, value
    lower = (value.next_minus(NGSPICE_PRECISION) + value) / 2
    upper = (value.next_plus(NGSPICE_PRECISION) + value) / 2
    return lower, upper


def consistent_fuse_current(current, fi, fo, fuse_ohm):
    """The ranges of I × R and Vfi − Vfo must overlap."""
    i_low, i_high = measurement_interval(current)
    fi_low, fi_high = measurement_interval(fi)
    fo_low, fo_high = measurement_interval(fo)
    return i_low * fuse_ohm <= fi_high - fo_low and fi_low - fo_high <= i_high * fuse_ohm


def cases(unit, meas, expected, missing, *, historical=False):
    """Yield cases consistent with the generated stimulus and fuse voltage drop."""
    unexpected = {k[2:] for k in meas if k.startswith("i_")} - expected.keys()
    if unexpected:
        missing.append(f"{unit}/unexpected cases {sorted(unexpected)}")
        return
    nodes = list(bench.SELECTED_NODES)
    if historical:
        nodes.remove("col_sel")  # read-only replay of the superseded floating-column controls
    if unit != "schematic20":
        nodes.extend(bench.TAP_NODES)
    for key, (vdd, _, fuse_ohm) in expected.items():
        current = f"i_{key}"
        fields = [current] + [f"v_{node}_{key}" for node in nodes]
        absent = [field for field in fields if not math.isfinite(meas.get(field, math.nan))]
        if absent:
            missing.append(f"{unit}/{key}: missing or invalid {', '.join(absent)}")
            continue
        if not historical and not math.isclose(meas[f"v_col_sel_{key}"], vdd, abs_tol=0.0001):
            missing.append(f"{unit}/{key}: selected column is not at {vdd} V")
            continue
        fi, fo = meas[f"v_fi_{key}"], meas[f"v_fo_{key}"]
        if not consistent_fuse_current(meas[current], fi, fo, fuse_ohm):
            missing.append(f"{unit}/{key}: fuse current {meas[current]:g} A disagrees with "
                           f"({fi:g} V - {fo:g} V) / {fuse_ohm} Ω = {(fi - fo) / fuse_ohm:.9g} A")
            continue
        point = {"current_ma": round(meas[current] * 1000, 5)}
        if unit != "schematic20":
            point.update({node: round(meas[f"v_{node}_{key}"], 6) for node in bench.TAP_NODES})
        yield key, point


def address_rows(decks, missing):
    rows = {pair: {} for pair in PAIRS}
    for unit, meas in decks.items():
        if not unit.startswith("all_"):
            continue
        _, corner, body, column = unit.split("_")
        group = rows[corner, body]
        expected = {f"r{row}{column}": BINDING_STIMULUS for row in range(32)}
        for key, point in cases(unit, meas, expected, missing):
            row, col = map(int, re.fullmatch(r"r(\d+)c(\d+)", key).groups())
            if (row, col) not in ADDRESSES or column != f"c{col}" or (row, col) in group:
                raise ValueError(f"unexpected or duplicate address {unit}/{key}")
            group[row, col] = dict(point, row=row, col=col, **bench.BINDING)
    return rows


def grid_rows(decks, missing):
    rows = {pair: {} for pair in PAIRS}
    addresses = {}
    for unit, meas in decks.items():
        if not unit.startswith("pvt_"):
            continue
        pair, process, temp, addr = pvt_deck_case(unit)
        if addr not in ADDRESSES or addresses.setdefault(pair, addr) != addr:
            raise ValueError(f"inconsistent PVT address in {unit}")
        group = rows[pair]
        for key, point in cases(unit, meas, bench.PVT_STIMULI, missing):
            vdd, vprog, fuse = bench.PVT_STIMULI[key]
            case = (process, temp, (vdd, vprog), fuse)
            if case not in PVT or case in group:
                raise ValueError(f"unexpected or duplicate PVT point {unit}/{key}")
            group[case] = dict(point, row=addr[0], col=addr[1], process=process,
                               temp_c=temp, vdd33=vdd, vprog=vprog, fuse_ohm=fuse)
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
    return {key: point[node] for key, node in TAPS.items()}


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

def summarize(rec, envelopes, args, submission_errors=()):
    networks = RecordNetworks(rec)
    control = networks.control.data
    control_addr = tuple(control["address"])
    control_id = ",".join(map(str, control_addr))
    allnet = networks.survey.data if networks.survey else None
    historical = (getattr(args, "read", False) and control["sha256"] == JUDGE_STREAM
                  and rec.name == "20261225T222900Z-f6eeac7")
    decks, env, missing = units(rec, envelopes, networks, args.pdk_rev, historical=historical)
    missing.extend(submission_errors)
    submission_exit_codes = {
        path.name.removeprefix("klt-").removesuffix(".exit-code"): int(path.read_text())
        for path in sorted(rec.glob("klt-*.exit-code"))}
    for stage, rc in submission_exit_codes.items():
        if rc:
            missing.append(f"{stage}/klt exited {rc}")
    preparation_status = rec / "prepare-pvt.exit-code"
    preparation_rc = int(preparation_status.read_text()) if preparation_status.exists() else 0
    if preparation_rc:
        missing.append(f"pvt/preparation exited {preparation_rc}")
    probe = getattr(args, "probe", False)
    if probe:
        if envelopes:
            raise ValueError("local probes and fleet submissions must be recorded separately")
        version, logs, provenance_hash = probe_record.read(
            rec, control, args.pdk_rev, missing, archive=getattr(args, "read", False))
        if getattr(args, "ngspice", None) not in (None, version):
            raise ValueError("standalone probe engine version disagrees with execution provenance")
        for name, (rc, stdout, stderr, deck) in logs.items():
            if rc:
                missing.append(f"{name}/ngspice exited {rc}")
                continue
            if re.search(r"singular matrix|error|failed", stderr, re.I):
                missing.append(f"{name}/ngspice reported a diagnostic on stderr")
                continue
            try:
                if deck is None:  # hash-pinned historical archive
                    require_binding_extraction(networks.control, "controls")
                    decks[name] = measure(stdout)
                else:
                    if deck != networks.expected_deck("controls", name).encode():
                        raise ValueError("probe deck disagrees with its extracted network and bench")
                    decks[name] = simulator_measurements(deck, stdout)
            except ValueError as exc:
                missing.append(f"{name}/{exc}")
        env["engines"].add(version)
        env["backends"].add(json.dumps({"mode": "local control probes"}))
    if historical:
        print("Reading superseded controls with a floating selected column.", file=sys.stderr)
    expected = {f"{c}_{b}_{s}": BINDING_STIMULUS
                for c, b in PAIRS for s in ("local", "ideal", "local_w4")}
    ctl = dict(cases("controls", decks.get("controls", {}), expected, missing, historical=historical))
    schematic_cases = dict(cases("schematic20", decks.get("schematic20", {}),
                                 {"route20": BINDING_STIMULUS}, missing, historical=historical))
    other_address = {}
    if control_addr != REFERENCE_ADDRESS:
        # Retain what was measured, but count none of it toward the verdict.
        other_address, ctl = ctl, {}
        missing.append(f"controls/address {control_addr} is not the reference address {REFERENCE_ADDRESS}")
    schematic = schematic_cases.get("route20", {}).get("current_ma")
    undersized = {
        f"{c}_{b}": ctl[f"{c}_{b}_local_w4"]["current_ma"]
        for c, b in PAIRS if f"{c}_{b}_local_w4" in ctl
    }
    missing.extend(calibration_errors(schematic, undersized))
    survey = address_rows(decks, missing)
    grids, grid_addresses = grid_rows(decks, missing)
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
                net = networks.refined[addr].data
                info["refined_network"] = net["networks"][corner][f"{addr[0]},{addr[1]}"]
            addr = grid_addresses.get(pair, winner)
            if addr is not None:
                try:
                    refinement = networks.refinement(addr)
                    if refinement:
                        info["refined_mesh_cell_um"] = refinement.data.get("mesh_cell_um")
                except ValueError as exc:
                    missing.append(f"{key}/{exc}")
            if info:
                result["by_body_connection"][body] = info
            coverage[key] = {"all_address_sweep": address_status, "worst_address_135_point_grid": grid_status}

    complete = not missing and all(s == "complete" for pair in coverage.values() for s in pair.values())
    case, description, group, current, margin = None, None, None, None, None
    taps = {}
    if measured:
        binding, (corner, body), group = min(measured, key=lambda item: item[0]["current_ma"])
        current = binding["current_ma"]
        margin = round((current - TARGET_MA) * 1000, 2)
        taps = voltages(binding)
        case = dict(location(binding), process=binding["process"], temp_c=binding["temp_c"],
                    vdd33_v=binding["vdd33"], vprog_v=binding["vprog"], fuse_ohm=binding["fuse_ohm"],
                    interconnect=corner, body_connection=body)
        description = (f"row {case['row']}, logical bit {case['logical_bit']}, "
                       f"physical column {case['physical_column']}, {corner} interconnect, "
                       f"{case['process']}, {case['temp_c']} C, VDD33 {case['vdd33_v']} V, "
                       f"VPROG {case['vprog_v']} V, {case['fuse_ohm']} ohm, {body}-tied bodies, "
                       "local driver supplies")
    minima = {"binding_case": current}
    for source, name in (("all_address_sweep", "all_address_sweep"),
                         ("worst_address_program_grid", "worst_address_135_point_grid"),
                         ("unverified_address_program_grid", "unverified_address_grid")):
        value = min((r["current_ma"] for r, _, kind in measured if kind == source), default=None)
        if value is not None or name != "unverified_address_grid":
            minima[name] = value
    status = "pass" if complete else "incomplete"
    if current is not None and current < TARGET_MA:
        status = "shortfall"
    model = {
        "binding": "local_tap_driver_supplies",
        "status": f"{status}_against_10_ma_with_local_driver_supplies",
        "binding_group": group,
        "binding_case": description,
        "local_supply_nodes_v": taps,
        "margin_ua_vs_10_ma": margin,
        "shortfall_ua_vs_10_ma": max(0., -margin) if margin is not None else None,
        "minimum_with_local_supplies_ma": minima,
        "ideal_supply_note": "external_pin_driver_supplies is a control that bypasses the shared rails.",
        "tracking": "https://github.com/2AMLogic/gf180-efuse-otp/issues/407",
    }
    for c, label in (("nom", "nominal_corner_ma"), ("high", "high_corner_ma")):
        model[label] = {
            f"{supply}_driver_supplies": {b: ctl[f"{c}_{b}_{mode}"]["current_ma"]
                                          for b in BODIES if f"{c}_{b}_{mode}" in ctl}
            for supply, mode in (("external_pin", "ideal"), ("local_tap", "local"))}
    if ctl.keys() == expected.keys() and control["sha256"] == JUDGE_STREAM:
        model["judge_review_of_pr_422_on_this_stream"] = comparison(ctl)

    out = {
        "gds": "layout/efuse_otp_array.gds", "sha256": control["sha256"],
        "method": "Linear 2-D sheet conductance on M1-M5 (" + control["mesher"] +
                  "), finite via and device contact resistances, Schur-reduced multiport networks "
                  "in the archived selected-state bench (sim/corner-verification 20261123T205019Z-f6eeac7). "
                  "Gate drivers use the solved local supplies. Independent DC diagnostic.",
        "reproduction": "bash sim/program-current-routed/run.sh" + (" --controls-only" if allnet is None else "")
                        + (" --probe-controls" if probe else ""),
        "pdk_revision": args.pdk_rev,
        "ngspice_version": next(iter(env["engines"])) if len(env["engines"]) == 1 else sorted(env["engines"]),
        "klt_version": None if probe else args.klt,
        "record": str(rec.relative_to(args.root)) if args.root else str(rec),
        "extraction": {k: control.get(k) for k in ("mesh_cell_um", "nodes", "mesher", "via_cuts_in_stream",
                                               "coefficients_ohm", "coefficient_source", "probe_um",
                                               "terminal_contacts", "local_taps_um")},
        "body_connections": BODY_TEXT,
        "driver_supply_model": model,
        "coverage": coverage, "missing_units": missing, "complete": complete,
        "worst_case": case, "results": results,
        "controls": {
            "address": location({"row": control_addr[0], "col": control_addr[1]}),
            "schematic_20ohm_route_ma": schematic, "schematic_record_ma": SCHEMATIC_RECORD_MA,
            "undersized_4um_select_local_supplies_ma": undersized,
            "driver_supply_effect_ma": {
                f"{c}_{b}": {supply: ctl[f"{c}_{b}_{mode}"]["current_ma"]
                             for supply, mode in (("external_pin", "ideal"), ("local_tap", "local"))
                             if f"{c}_{b}_{mode}" in ctl}
                for c, b in PAIRS if f"{c}_{b}_ideal" in ctl or f"{c}_{b}_local" in ctl}},
    }
    if other_address:
        out["controls"]["other_address_diagnostic_ma"] = {k: v["current_ma"] for k, v in other_address.items()}
    if preparation_rc:
        out["pvt_preparation_exit_code"] = preparation_rc
    if submission_exit_codes:
        out["submission_exit_codes"] = submission_exit_codes
    if probe and provenance_hash is not None:
        out["probe_provenance_sha256"] = provenance_hash
    if allnet:
        out["extraction_all_address"] = {"mesh_cell_um": allnet.get("mesh_cell_um"), "nodes": allnet["nodes"]}
    return out, env


def observations(result):
    """Counts and minima that a subsequent same-stream diagnostic must retain."""
    groups = {}
    for pair, control in result["controls"]["driver_supply_effect_ma"].items():
        if "local_tap" in control:
            groups[pair, "controls"] = (1, control["local_tap"])
    for corner, body in PAIRS:
        pair = f"{corner}_{body}"
        entry = result["results"][corner]["by_body_connection"].get(body, {})
        if "all_address_cases" in entry:
            groups[pair, "survey"] = entry["all_address_cases"], entry["all_address_minimum_ma"]
        for field in ("worst_address_program_grid", "unverified_address_program_grid"):
            for fuse, point in entry.get(field, {}).items():
                groups[pair, field, fuse] = point["cases"], point["minimum_current_ma"]
    return groups


def preserve_shortfall(primary, other):
    """Keep the primary coverage and the lowest observed binding failure.

    A rejected rerun can increase one minimum while finding a lower one
    elsewhere. Keep the failure and its record reference without mixing
    measurements or grid counts from different campaigns.
    """
    primary_min = primary["driver_supply_model"]["minimum_with_local_supplies_ma"]["binding_case"]
    source = other["driver_supply_model"]
    observed = source["minimum_with_local_supplies_ma"]["binding_case"]
    if observed is None or observed >= TARGET_MA or observed >= primary_min:
        return primary
    combined = copy.deepcopy(primary)
    combined["retained_shortfall"] = other.get("retained_shortfall", {
        "record": other["record"], "minimum_current_ma": observed,
    })
    combined["worst_case"] = other["worst_case"]
    model = combined["driver_supply_model"]
    for field in ("status", "binding_group", "binding_case", "local_supply_nodes_v",
                  "margin_ua_vs_10_ma", "shortfall_ua_vs_10_ma"):
        model[field] = source[field]
    model["minimum_with_local_supplies_ma"]["binding_case"] = observed
    print(f"Retained binding shortfall {observed} mA from {combined['retained_shortfall']['record']}.",
          file=sys.stderr)
    return combined


def publish(path, result, replace, *, complete_controls=True):
    """Serialize the comparison and atomic rename across concurrent reruns."""
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        primary = result
        old = load(path) if path.exists() else None
        if not complete_controls:
            if old is None or old["sha256"] != result["sha256"] or "coverage" not in old:
                print("Partial controls saved in the record. Keeping the layout diagnostic.", file=sys.stderr)
                return
            primary = preserve_shortfall(old, result)
        elif old is not None and old["sha256"] == result["sha256"] and not replace:
            if "coverage" not in old:
                print(f"Kept {path}: the previous diagnostic predates per-pair coverage. "
                      "Use --replace-diagnostic to supersede it.", file=sys.stderr)
                return
            new = observations(result)
            for group, (count, minimum) in observations(old).items():
                if group not in new or new[group][0] < count or new[group][1] > minimum:
                    print(f"Kept {old['record']} as the primary diagnostic: it retains more cases "
                          f"or a lower minimum for {'/'.join(group)}. New record: {result['record']}",
                          file=sys.stderr)
                    primary = preserve_shortfall(old, result)
                    break
            else:
                primary = preserve_shortfall(result, old)
        if primary is old:
            return
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
            try:
                json.dump(primary, tmp, indent=2)
                tmp.write("\n")
                tmp.flush()
                os.chmod(tmp.name, path.stat().st_mode & 0o777 if path.exists() else 0o644)
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
    finally:
        os.close(directory)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("record")
    ap.add_argument("--set-report", action="append", help="default: every <record>/set-report*.json")
    ap.add_argument("--select", help="write survey winners for the refined PVT decks and exit")
    ap.add_argument("--write", help="write the result here (layout/program-current.json)")
    ap.add_argument("--controls-only", action="store_true", help="require only the control cases for success")
    ap.add_argument("--replace-diagnostic", action="store_true",
                    help="allow a same-stream diagnostic to supersede more cases or a lower minimum")
    replay = ap.add_mutually_exclusive_group()
    replay.add_argument("--read", action="store_true", help="replay a saved record, including historical archives")
    replay.add_argument("--verify", action="store_true",
                        help="replay a saved record for publication with current evidence requirements")
    ap.add_argument("--root", default=".", help="repository root, for a repo-relative record path")
    ap.add_argument("--probe", action="store_true", help="read standalone control probes")
    ap.add_argument("--ngspice", help="optional cross-check of the captured standalone engine version")
    ap.add_argument("--pdk-rev")
    ap.add_argument("--stamp")
    ap.add_argument("--klt")
    args = ap.parse_args(argv)
    rec = Path(args.record).resolve()
    root = Path(args.root).resolve()
    args.root = root
    if not rec.is_relative_to(root):
        ap.error("the record must live inside the repository")
    paths, envelopes, submission_errors = read_submissions(rec, args.set_report)
    if args.read or args.verify:
        if args.select or args.write:
            ap.error("replay cannot write a selection or a result")
        saved = load(rec / "record.json")
        args.pdk_rev = saved["pdk_revision"]
        if args.pdk_rev != bench.PDK_REVISION:
            ap.error("the archived run does not use the pinned PDK revision")
        args.klt = saved["klt_version"]
        args.probe = (rec / "probes").is_dir()
        if args.probe:
            args.ngspice, = saved["engine_versions"]
        out, _ = summarize(rec, envelopes, args, submission_errors)
        if args.probe and out.get("probe_provenance_sha256") != saved.get("result", {}).get("probe_provenance_sha256"):
            raise ValueError("standalone probe manifest disagrees with the saved record")
        if args.verify and (saved.get("result") != out or saved.get("complete") is not out["complete"]):
            detail = next(iter(out["missing_units"]), None)
            message = "recorded result or coverage disagrees with replay"
            ap.error(f"{message}: {detail}" if detail else message)
        print(json.dumps(out, indent=2))
        return
    if args.select:
        if args.pdk_rev not in (None, bench.PDK_REVISION):
            ap.error("selection requires the pinned PDK revision")
        decks, _, missing = units(rec, envelopes, RecordNetworks(rec))
        selection = select_addresses(address_rows(decks, missing))
        Path(args.select).write_text(json.dumps(selection, indent=2) + "\n")
        return
    if not args.pdk_rev or not args.stamp or (not args.probe and not args.klt):
        ap.error("a new record requires --pdk-rev, --stamp and, for fleet submissions, --klt")
    if args.pdk_rev != bench.PDK_REVISION:
        ap.error("a new record requires the pinned PDK revision")
    if args.probe:
        args.klt = None
    out, env = summarize(rec, envelopes, args, submission_errors)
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
    missing_controls = any(unit.split("/")[0] in ("controls", "schematic20") for unit in out["missing_units"])
    if args.write:
        publish(Path(args.write), out, args.replace_diagnostic, complete_controls=not missing_controls)
    print(json.dumps({"status": out["driver_supply_model"]["status"],
                      "minimum_with_local_supplies_ma": out["driver_supply_model"]["minimum_with_local_supplies_ma"],
                      "coverage": out["coverage"]}, indent=2))
    requested_complete = not out["missing_units"] if args.controls_only or args.probe else out["complete"]
    if not requested_complete:
        print(f"Requested measurements incomplete. See {rec / 'record.json'}.", file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
