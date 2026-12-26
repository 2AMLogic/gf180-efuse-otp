#!/usr/bin/env python3
"""Check that each gated layout report still describes the stream beside it
(stdlib only).

Over layout/**/*report*.json -- layout/ itself and every committed subtree
beneath it, so layout/variant-2x2/pnr-report.json is gated exactly like
layout/pnr-report.json -- for each report carrying
provenance.input.content_hash:
  1. resolve the input stream the report names, through the explicit
     role->field table ROLE_FIELDS below (provenance.input.role selects
     which top-level field holds the path);
  2. require that field to carry a string "path" with scope "repo", and
     the named file to exist in the tree;
  3. compare the stream's sha256 against the recorded content_hash (the
     "sha256:" prefix is optional). Several reports name one stream, so
      each stream is read and hashed once per run and its digest reused;
      every report is still judged on its own recorded hash, and nothing
      is kept between runs.

The selected program-current diagnostic has a separate schema. When
layout/program-current.json is present, its gds must name the delivered
analog array and its sha256 must match the bytes of that GDS.

Fail closed: a gated report whose stream path cannot be resolved (unknown
role, none of the role's fields carrying a string path, non-"repo" scope,
named file absent) is a defect, not a skip -- that is what keeps a future
layout report from silently escaping the gate. A report with no
provenance.input.content_hash is skipped without complaint (e.g.
layout/efuse_otp_array.report.json carries no provenance block at all, and
the fill-*.report.json files -- under layout/ and layout/variant-2x2/ alike
-- record no input hash: their input is the generators' unwritten
intermediate, and the filled streams are held by the flow scripts' own byte
compares instead, #310).
An unparseable or non-object report is a defect, not a traceback.

The recursive glob stops at the gitignored klt scratch trees: layout/.klt/,
layout/.pnr.*/ and layout/variant-2x2/.klt/ exist only on a host that ran
the flows, never in the checkout CI sees, and no report beneath a
dot-prefixed directory is read (no committed layout/ path has one). Scratch
is not evidence, and gating it would fail a local check:ci with nothing
committed having changed.

Scope note (deliberate and explicit, not an emergent property of
path-reading): the glob covers layout/ and every subtree beneath it, because
the defect guarded here -- a report rewritten in place beside a stream that
is separately regenerated -- is specific to reports that live beside their
streams in a regenerated tree, and layout/variant-2x2/ has exactly that
shape: pnr-report.json sits beside efuse_otp_ctrl.gds, and
rtl/variant-2x2/run.sh regenerates both in place. This checker verifies the
P&R report's netlist hash; the variant DEF, as-built Verilog and GDS
published beside it are gated by bytes in
scripts/ci/check_variant_outputs.py (#479, #541).
sim/**/records/**/report.json bundle their own netlist
inside their own append-only record directory, so a record's
report<->stream pair cannot drift once written (all such pairs match as of
8dc72be). sim/controller-sta/*.report.json may refer to historical routes. The current
100 ns report cited by the manifest is bound to the retained DEF by
sta/check_route.py.

The deck hash is deliberately NOT checked: it is engine-dependent while
signoff/klt-pin.txt does not constrain the engine
(2AMLogic/klayout-tools#5601, open; the committed drc-array report already
carries klayout_version_mismatch: true), so gating it would fail on a
fresh runner with nothing changed. Only the engine-independent input hash
is gated.

Exit 0 = clean, 1 = defects found.
"""
import argparse
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[2] / "sim/program-current-routed"))
from current_spec import REFERENCE_ADDRESS  # noqa: E402  (stdlib-only constants)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sim/program-current-routed"))
from current_spec import TARGET_MA as TARGET_A2_MA, calibration_errors

# provenance.input.role -> ordered tuple of candidate top-level fields, each
# carrying {"path": ..., "scope": "repo"} naming the report's input stream,
# tried in order (first field carrying a string "path" wins). Where each
# field comes from:
#   "file"    -- layout/drc.sh's parts=(array:efuse_otp_array
#                ctrl:efuse_otp_ctrl) writes layout/drc-$part.report.json
#                from layout/$top.gds; the report records that GDS in
#                .file.path.
#   "layout"  -- layout/lvs-ctrl.report.json (added in 2c4ca64) names its
#                as-built stream in .layout.path.
#   "netlist" -- layout/pnr.sh routes rtl/efuse_otp_ctrl.gl.v per
#                layout/pnr-request.json's "netlist"; the report records it
#                in .netlist.path. rtl/variant-2x2/run.sh records
#                rtl/variant-2x2/efuse_otp_ctrl.gl.v the same way in
#                layout/variant-2x2/pnr-report.json.
# An explicit enumeration, not a "any *_path field" heuristic:
# sim/controller-sta/*.report.json (role "layout", out of the glob) and
# the two pnr-report.json files (role "netlist", in the glob) both carry
# def_path / gds_path / verilog_path entries pointing into the uncommitted
# layout/**/.klt/ working directories, which a heuristic would follow or
# mis-resolve.
ROLE_FIELDS = {
    "layout": ("file", "layout"),
    "netlist": ("netlist",),
}

REPORT_GLOB = "layout/**/*report*.json"
PROGRAM_CURRENT = "layout/program-current.json"
ARRAY_GDS = "layout/efuse_otp_array.gds"
HASH_PREFIX = "sha256:"


def committed_reports(root):
    """Sorted reports under layout/ that the checkout CI sees: the recursive
    glob, less anything beneath a dot-prefixed directory (the gitignored klt
    scratch trees, which only a host that ran the flows carries)."""
    return sorted(p for p in root.glob(REPORT_GLOB)
                  if not any(part.startswith(".") for part in
                             p.relative_to(root).parts[:-1]))


def normalize_hash(value):
    """Drop the optional 'sha256:' prefix so either spelling compares equal."""
    value = value.strip()
    if value.lower().startswith(HASH_PREFIX):
        value = value[len(HASH_PREFIX):]
    return value


def resolve_stream(data, role):
    """Return (path, None) for the stream the report names, else (None, reason)."""
    for field in ROLE_FIELDS[role]:
        node = data.get(field)
        if not isinstance(node, dict):
            continue
        path = node.get("path")
        if not isinstance(path, str):
            continue
        if node.get("scope") != "repo":
            return None, (f"names its input stream in .{field}.path with scope "
                          f"{node.get('scope')!r}, not \"repo\"")
        return path, None
    fields = " or ".join(f".{f}.path" for f in ROLE_FIELDS[role])
    return None, (f"role {role!r} but none of {fields} carries a string path "
                  f"(provenance.input.role requires one)")


def current_ma(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def check_counts(path, cases, passing, minimum, limit, problems, maximum=None):
    """A complete measurement group may still contain failing cases."""
    if type(cases) is not int or not 1 <= cases <= limit:
        problems.append(f"{path}: cases must be an integer from 1 through {limit}")
        return
    if type(passing) is not int or not 0 <= passing <= cases:
        problems.append(f"{path}: passing must be an integer from 0 through {cases}")
        return
    if current_ma(minimum) and (passing == cases) != (minimum >= TARGET_A2_MA):
        problems.append(f"{path}: passing count {passing} of {cases} contradicts minimum {minimum} mA")
    if maximum is not None:
        if not current_ma(maximum) or (current_ma(minimum) and maximum < minimum):
            problems.append(f"{path}: maximum current must be finite and at least the minimum")
        elif (passing == 0) != (maximum < TARGET_A2_MA):
            problems.append(f"{path}: passing count {passing} of {cases} contradicts maximum {maximum} mA")


def measured_minima(results, problems):
    """Read the per-body measurements independently of their summary copies."""
    minima = {"all_address_sweep": [], "worst_address_135_point_grid": [],
              "unverified_address_grid": []}
    for corner, result in results.items():
        bodies = result.get("by_body_connection", {}) if isinstance(result, dict) else None
        if not isinstance(bodies, dict):
            problems.append(f"results.{corner}.by_body_connection must be an object")
            continue
        for body, entry in bodies.items():
            path = f"results.{corner}.by_body_connection.{body}"
            if not isinstance(entry, dict):
                problems.append(f"{path} must be an object")
                continue
            if any(field in entry for field in ("all_address_cases", "all_address_passing", "all_address_minimum_ma")):
                value = entry.get("all_address_minimum_ma")
                check_counts(f"{path}.all_address", entry.get("all_address_cases"),
                             entry.get("all_address_passing"), value, 256, problems,
                             entry.get("all_address_maximum_ma"))
                if current_ma(value):
                    minima["all_address_sweep"].append(value)
                else:
                    problems.append(f"{path}.all_address_minimum_ma must be a finite current")
            for field, key in (("worst_address_program_grid", "worst_address_135_point_grid"),
                               ("unverified_address_program_grid", "unverified_address_grid")):
                grid = entry.get(field, {})
                if not isinstance(grid, dict):
                    problems.append(f"{path}.{field} must be an object")
                    continue
                if grid and entry.get("refined_mesh_cell_um") != 0.5:
                    problems.append(f"{path}.refined_mesh_cell_um must be 0.5 for measured grid cases")
                for fuse, point in grid.items():
                    value = point.get("minimum_current_ma") if isinstance(point, dict) else None
                    if current_ma(value):
                        check_counts(f"{path}.{field}.{fuse}", point.get("cases"),
                                     point.get("passing"), value, 45, problems, point.get("maximum_current_ma"))
                        minima[key].append(value)
                    else:
                        problems.append(f"{path}.{field}.{fuse}.minimum_current_ma must be a finite current")
    return {key: min(values, default=None) for key, values in minima.items()}


CORNER_FIELDS = {"nom": "nominal_corner_ma", "high": "high_corner_ma"}
BODY_CONNECTIONS = ("source", "rail")
PAIRS = [(corner, body) for corner in CORNER_FIELDS for body in BODY_CONNECTIONS]


def object_at(data, *keys):
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def record_file(root, record):
    """Resolve a repo-relative simulation record without following it outside the tree."""
    root = Path(root).resolve()
    if not isinstance(record, str) or not record:
        raise ValueError("missing record reference")
    path = Path(record)
    resolved = (root / path / "record.json").resolve()
    if path.is_absolute() or ".." in path.parts or not resolved.is_relative_to(root):
        raise ValueError("record must be inside the repository")
    return resolved


# These fields describe the limiting observation. A retained shortfall
# supplies them from its own verified record, while the primary supplies the
# per-corner results, coverage and remaining model fields.
BINDING_FIELDS = ("status", "binding_group", "binding_case", "local_supply_nodes_v",
                  "margin_ua_vs_10_ma", "shortfall_ua_vs_10_ma")


def read_campaign(root, record):
    """Return observations recomputed from the cited record's execution evidence."""
    file = record_file(root, record)
    reader = Path(__file__).resolve().parents[2] / "sim/program-current-routed/summarize.py"
    proc = subprocess.run([sys.executable, "-I", str(reader), str(file.parent), "--verify",
                           "--root", str(Path(root).resolve())], capture_output=True, text=True, timeout=30)
    if proc.returncode:
        raise ValueError(f"program-current replay failed: {proc.stderr.strip()}")
    replay = json.loads(proc.stdout)
    if replay["record"] != record:
        raise ValueError("campaign record path disagrees with replay")
    return replay


def campaign_problems(data, root):
    """Check the publication against the records that supply its measurements."""
    record = data.get("record")
    if "--probe-controls" in str(data.get("reproduction", "")) and "probe_provenance_sha256" not in data:
        return ["standalone program-current record requires probe_provenance_sha256"]
    if root is None:
        return []
    try:
        primary = read_campaign(root, record)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return [f"cannot verify primary record {record}: {exc}"]
    if "retained_shortfall" in data:
        retained = object_at(data, "retained_shortfall").get("record")
        try:
            other = read_campaign(root, retained)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return [f"cannot verify retained shortfall record {retained}: {exc}"]
        if any(primary[field] != other[field] for field in ("gds", "sha256", "pdk_revision")):
            return [f"retained shortfall record {retained} uses a different stream or PDK"]
        source = other["driver_supply_model"]
        current = source["minimum_with_local_supplies_ma"]["binding_case"]
        primary["retained_shortfall"] = {"record": retained, "minimum_current_ma": current}
        primary["worst_case"] = other["worst_case"]
        model = primary["driver_supply_model"]
        model.update({field: source[field] for field in BINDING_FIELDS})
        model["minimum_with_local_supplies_ma"]["binding_case"] = current
    return [f"published field {field} disagrees with campaign evidence"
            for field in sorted(data.keys() | primary.keys())
            if field not in data or field not in primary or data[field] != primary[field]]


def fixed_currents(data, model, problems):
    """Cross-check the fixed-address table against the corner summaries."""
    effects = object_at(data, "controls", "driver_supply_effect_ma")
    row, col = REFERENCE_ADDRESS
    if effects and object_at(data, "controls", "address") != {"row": row, "physical_column": col,
                                                             "logical_bit": 7 - col}:
        problems.append("fixed control currents count only at the reference address "
                        f"row {row}, physical column {col} (controls.address)")
    if {key for key in model if key.endswith("_corner_ma")} != set(CORNER_FIELDS.values()):
        problems.append("driver_supply_model requires the nominal and high interconnect corners")
    for field in CORNER_FIELDS.values():
        for supply in ("local_tap_driver_supplies", "external_pin_driver_supplies"):
            bodies = set(object_at(model, field, supply))
            if bodies != set(BODY_CONNECTIONS):
                problems.append(f"{field}.{supply} requires both body connections")
    pairs = {f"{c}_{b}" for c, b in PAIRS}
    if set(effects) != pairs:
        problems.append("controls.driver_supply_effect_ma requires all four interconnect/body pairs")
    measured = {}
    for corner, body in PAIRS:
        key = f"{corner}_{body}"
        entry = object_at(effects, key)
        for supply in ("local_tap", "external_pin"):
            value = entry.get(supply)
            path = f"controls.driver_supply_effect_ma.{key}.{supply}"
            field = CORNER_FIELDS[corner]
            copies = object_at(model, field, f"{supply}_driver_supplies")
            if not current_ma(value):
                problems.append(f"{path} must be a finite current in mA")
                continue
            if supply == "local_tap":
                measured[key] = value
            copy = copies.get(body)
            if not current_ma(copy) or copy != value:
                problems.append(f"{field}.{supply}_driver_supplies.{body} must match {path} ({value} mA)")
    return measured


def full_coverage(data):
    """Require 256 addresses and 45 PVT cases at each fuse for every pair."""
    coverage = object_at(data, "coverage")
    pairs = {f"{c}_{b}" for c, b in PAIRS}
    controls = object_at(data, "controls")
    widths = object_at(controls, "undersized_4um_select_local_supplies_ma")
    effects = object_at(controls, "driver_supply_effect_ma")
    if (set(coverage) != pairs or data.get("missing_units") != []
            or not current_ma(controls.get("schematic_20ohm_route_ma"))
            or set(widths) != pairs or not all(current_ma(v) for v in widths.values())
            or set(effects) != pairs or any(
                not current_ma(object_at(effects, pair).get(supply))
                for pair in pairs for supply in ("local_tap", "external_pin"))):
        return False
    if calibration_errors(controls["schematic_20ohm_route_ma"], widths):
        return False
    for corner, body in PAIRS:
        if coverage[f"{corner}_{body}"] != {"all_address_sweep": "complete",
                                            "worst_address_135_point_grid": "complete"}:
            return False
        entry = object_at(data, "results", corner, "by_body_connection", body)
        if (entry.get("all_address_cases") != 256 or not current_ma(entry.get("all_address_minimum_ma"))
                or entry.get("refined_address_is_sweep_worst") is not True
                or not object_at(entry, "all_address_worst")
                or entry["all_address_worst"] != entry.get("grid_address")):
            return False
        grid = object_at(entry, "worst_address_program_grid")
        if set(grid) != {"140", "200", "260"} or entry.get("unverified_address_program_grid"):
            return False
        for fuse in grid:
            point = object_at(grid, fuse)
            if point.get("cases") != 45 or not current_ma(point.get("minimum_current_ma")):
                return False
    return True


def retained_current(data, measured, problems):
    """Validate an overriding shortfall from a separate same-stream run.

    The primary campaign supplies its own coverage and measurement groups.
    The reference supplies a lower binding observation without conflating the
    two campaigns' survey/grid counts.
    """
    if "retained_shortfall" not in data:
        return
    retained = object_at(data, "retained_shortfall")
    minimum = retained.get("minimum_current_ma")
    record = retained.get("record")
    if (not current_ma(minimum) or minimum >= TARGET_A2_MA
            or minimum >= min(measured.values(), default=math.inf)
            or not isinstance(record, str) or not record or record == data.get("record")):
        problems.append("retained_shortfall must name a separate record with a lower, sub-10 mA minimum")
        return
    measured["retained_shortfall"] = minimum


def replay_currents(data, model, problems):
    """Collect observed minima. The binding claim never enters this set."""
    measured = fixed_currents(data, model, problems)
    results = data.get("results")
    if not isinstance(results, dict):
        problems.append("results must be an object")
        results = {}
    sweeps = measured_minima(results, problems)
    if measured and object_at(data, "extraction").get("mesh_cell_um") != 0.5:
        problems.append("fixed control measurements require a 0.5 µm mesh")
    survey_pitch = object_at(data, "extraction_all_address").get("mesh_cell_um")
    if sweeps["all_address_sweep"] is not None and (type(survey_pitch) is bool or survey_pitch != 1.0):
        problems.append("all-address survey measurements require a 1 µm mesh")
    minima = object_at(model, "minimum_with_local_supplies_ma")
    for key, value in sweeps.items():
        if value is not None:
            measured[key] = value
        if key == "unverified_address_grid" and value is None and key not in minima:
            continue
        claimed = minima.get(key)
        if key not in minima or (claimed is not None and not current_ma(claimed)):
            problems.append(f"minimum_with_local_supplies_ma.{key} must be a finite current or an explicit null")
        elif claimed != value:
            problems.append(f"minimum_with_local_supplies_ma.{key} is {claimed!r}, "
                            f"measured minimum in results is {value!r}")
    if set(minima) - (sweeps.keys() | {"binding_case"}):
        problems.append("minimum_with_local_supplies_ma contains an unknown measurement group")
    retained_current(data, measured, problems)
    lowest = min(measured.values(), default=None)
    claimed = minima.get("binding_case")
    if not current_ma(claimed) or claimed != lowest:
        problems.append("minimum_with_local_supplies_ma.binding_case must equal the lowest "
                        f"measured local-tap current ({lowest} mA)")
    if lowest is not None:
        margin = round((lowest - TARGET_A2_MA) * 1000, 2)
        for key, value in (("margin_ua_vs_10_ma", margin), ("shortfall_ua_vs_10_ma", max(0, -margin))):
            if key in model and (not current_ma(model[key]) or model[key] != value):
                problems.append(f"driver_supply_model.{key} must be {value} for {lowest} mA")
    return measured


def legacy_currents(model, problems):
    """Earlier fixed-address diagnostics recorded only corner tables."""
    measured = {}
    if "high_corner_ma" not in model:
        problems.append("driver_supply_model.high_corner_ma.local_tap_driver_supplies is required")
    for key in model:
        if not key.endswith("_corner_ma"):
            continue
        taps = object_at(model, key, "local_tap_driver_supplies")
        if not taps or not all(current_ma(v) for v in taps.values()):
            problems.append(f"driver_supply_model.{key}.local_tap_driver_supplies "
                            "must map each body connection to a finite current in mA")
        else:
            measured.update({f"{key}.{body}": v for body, v in taps.items()})
    return measured


def driver_supply_problems(data, *, root=None):
    """Determine A2 from fixed local taps, measured sweep minima and coverage."""
    model = data.get("driver_supply_model")
    if not isinstance(model, dict):
        return ["driver_supply_model is missing: the local-tap case must be recorded"]
    problems = []
    replay = ("minimum_with_local_supplies_ma" in model
              or any(key in data for key in ("coverage", "complete", "controls", "results")))
    if replay:
        measured = replay_currents(data, model, problems)
        complete = full_coverage(data)
        if data.get("complete") is not complete:
            problems.append(f"complete must be {complete} for the measured program-current coverage")
        problems.extend(campaign_problems(data, root))
    else:
        measured = legacy_currents(model, problems)
        complete = False
    status = model.get("status")
    verdict = status.split("_")[0] if isinstance(status, str) else None
    if verdict == "pass" and not complete:
        problems.append("incomplete program-current coverage cannot claim an A2 pass")
    if measured:
        where = min(measured, key=measured.get)
        lowest = measured[where]
        if lowest < TARGET_A2_MA:
            if verdict != "shortfall":
                problems.append(f"local-tap driver-supply current {lowest} mA at {where} is below 10 mA "
                                f"but driver_supply_model.status is {status!r}, not a shortfall")
        elif verdict == "shortfall":
            problems.append(f"every measured local-tap current is at or above 10 mA (lowest {lowest} mA "
                            f"at {where}) but driver_supply_model.status is {status!r}")
        elif replay and verdict != ("pass" if complete else "incomplete"):
            problems.append("driver_supply_model.status disagrees with the measured current and coverage")
    return problems


def check(root):
    root = Path(root)
    problems = []
    gated = 0
    skipped = 0
    checked = []
    digests = {}
    reports = committed_reports(root)
    current = root / PROGRAM_CURRENT
    if current.exists():
        reports.append(current)
    for path in reports:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError) as e:
            problems.append(f"{path}: unparseable JSON ({e})")
            continue
        if not isinstance(data, dict):
            problems.append(f"{path}: top level must be a JSON object")
            continue
        if path == current:
            gated += 1
            stream = ARRAY_GDS
            if data.get("gds") != stream:
                problems.append(f"{path}: gds must name {stream}")
                continue
            content_hash = data.get("sha256")
            if not isinstance(content_hash, str):
                problems.append(f"{path}: sha256 must be a string")
                continue
            problems.extend(f"{path}: {m}" for m in driver_supply_problems(data, root=root))
        else:
            provenance = data.get("provenance")
            content_hash = None
            if isinstance(provenance, dict) and isinstance(provenance.get("input"), dict):
                content_hash = provenance["input"].get("content_hash")
            if content_hash is None:
                skipped += 1
                continue
            gated += 1
            if not isinstance(content_hash, str):
                problems.append(f"{path}: provenance.input.content_hash must be a "
                                f"string, got {type(content_hash).__name__}")
                continue
            role = provenance["input"].get("role")
            if not isinstance(role, str) or role not in ROLE_FIELDS:
                problems.append(f"{path}: unknown provenance.input.role {role!r}, "
                                f"expected one of {sorted(ROLE_FIELDS)}")
                continue
            stream, problem = resolve_stream(data, role)
            if problem is not None:
                problems.append(f"{path}: {problem}")
                continue
        stream_file = root / stream
        if not stream_file.is_file():
            problems.append(f"{path}: names input stream {stream}, which is "
                            f"not present in the tree")
            continue
        if stream not in digests:
            digests[stream] = hashlib.sha256(
                stream_file.read_bytes()).hexdigest()
        actual = digests[stream]
        if normalize_hash(content_hash) != actual:
            problems.append(f"{path}: recorded input {content_hash} does not "
                            f"match stream {stream} (actual "
                            f"sha256:{actual}) -- was the report re-run after "
                            f"the stream was regenerated?")
            continue
        checked.append((path, stream))
    return problems, gated, skipped, checked


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    args = ap.parse_args(argv)
    problems, gated, skipped, checked = check(args.root)
    for p in problems:
        print(f"FAIL: {p}")
    if problems:
        return 1
    # Name every pair that was checked, so the CI log shows a report's
    # coverage instead of leaving it to be inferred from the count.
    for report_path, stream in checked:
        print(f"{report_path} -> {stream}")
    note = f"; {skipped} skipped (no provenance.input.content_hash)" if skipped else ""
    if gated == 0:
        print(f"OK: no report carries a recorded input hash, "
              f"report-input check passes vacuously{note}")
    else:
        print(f"OK: {gated} report input hash(es) match the streams they "
              f"name{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
