# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "klayout-tools==0.10.9",
#   "klayout==0.30.14",
# ]
# ///
"""Run and replay the fuse-aware LVS on the unchanged routed arrays and their netlists.

    uv run --script layout/check_fuse_lvs.py
      Both committed streams, in signoff order, then the array as placed in
      the die. The 32 x 8 array (layout/efuse_otp_array.gds against
      design/efuse_otp_array.spice): the intact compare must match, the
      bridge and boundary-swap controls must mismatch, and the fresh compare
      must equal the committed layout/lvs-array.report.json; its controls
      run on a scratch stream and are not written. Then the
      2 x 2 demo variant (layout/variant-2x2/efuse_otp_array.gds against
      design/variant-2x2/efuse_otp_array.spice, four fuses from its header),
      whose controls are committed beside its intact report and replayed
      against them: the swap as lvs-array.swap.report.json (on
      the intact stream) and the bridge as one-fuse-bridge.gds -- the
      fault-injected stream, which the check re-derives from the intact one --
      with lvs-array.bridge.report.json. Then the same variant
      as placed in the die (cell efuse_otp_array of layout/die_top.gds, the
      same netlist): the intact compare must equal the committed
      layout/lvs-die-top-array.report.json, and its two controls run on
      scratch copies of the die and are not written. --write refreshes every
      report and the bridge stream.

    uv run --script layout/check_fuse_lvs.py --dir layout/variant-2x2 \
        --netlist design/variant-2x2/efuse_otp_array.spice [--write]
      The variant alone.

    uv run --script layout/check_fuse_lvs.py --placed [--write]
      The placed array in the die alone (layout/die-top.sh --verify/--check).

Producer: the released klayout-tools pinned below, not the signoff pin. The
signoff pin's curated deck has no fuse device: under it the layout fuse reads
as a short between its terminals and the reference call as an unresolved
placeholder (layout/lvs-array-probe.report.json). The 32 x 8 intact report is
cited for T1 item 4 (analog) and as the LVS member of item 11 (analog). Why the
signoff pin itself is not bumped to this release: signoff/README.md, "Pin".
Exit 0 = every verdict and replay held; any failure raises.
"""
import argparse
import filecmp
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import klayout.db as kdb

ROOT = Path(__file__).resolve().parents[1]
STREAM = Path("layout/efuse_otp_array.gds")
NETLIST = Path("design/efuse_otp_array.spice")
REPORT = Path("layout/lvs-array.report.json")
CONTROLS = ("swap", "bridge")  # a variant's control reports: <stem>.<control>.report.json
BRIDGE = "one-fuse-bridge.gds"  # the committed fault-injected stream of the variant's bridge control
VARIANT = Path("layout/variant-2x2")  # the 2 x 2 demo variant (design/variant-2x2/run.sh)
VARIANT_NETLIST = Path("design/variant-2x2/efuse_otp_array.spice")
DIE = Path("layout/die_top.gds")  # the die stream that carries the placed array
DIE_REPORT = Path("layout/lvs-die-top-array.report.json")
TOP = "efuse_otp_array"
KLT = Path(sys.executable).with_name("klt")


def boundary_pairs(netlist):
    # The xschem file comments the top header. Read its pin list, then
    # compare its unmodified devices in .TOP with hard name correspondences.
    # The row_sel / col_sel widths in that list are the array's shape.
    lines = netlist.read_text().splitlines()
    i = lines.index("**.subckt efuse_otp_array") + 1
    pins = []
    while lines[i].startswith("*+ "):
        pins.extend(lines[i][3:].replace(",", " ").split())
        i += 1
    rows = 1 + max(int(p[len("row_sel["):-1]) for p in pins if p.startswith("row_sel["))
    cols = 1 + max(int(p[len("col_sel["):-1]) for p in pins if p.startswith("col_sel["))
    layout_names = {f"row_sel[{n}]": f"in,row_sel,row_sel[{n}]" for n in range(rows)}
    layout_names.update({f"col_sel[{n}]": f"col_sel,col_sel[{n}]" for n in range(cols)})
    for name in ("clk", "sense_en", "prog_strobe", "sense_out", "vdd33", "vprog", "vss"):
        layout_names[name] = name
    if len(pins) != len(layout_names) or set(pins) != set(layout_names):
        raise ValueError(f"schematic boundary differs from the {len(layout_names)} named layout nets")
    return [[drawn, pin.upper()] for pin, drawn in layout_names.items()], rows, cols


def compare(stream, netlist, pairs, expected, fuses):
    request = {
        "layout": {"file": str(stream), "top": TOP, "deck": "gf180mcu"},
        "reference": {"netlist": str(netlist), "form": "subckt-call", "deck": "gf180mcu",
                      "top": ".TOP"},
        "options": {"anchor_top_level_pins": True, "flatten_reference": [".TOP"],
                    "combine_devices": ["nfet", "pfet"], "compare_parameters": {"ppolyf_u": ["R"]}},
        "hints": {"same_nets": pairs},
        "portable_paths": True,
    }
    run = subprocess.run([KLT, "lvs", "-", "--format", "json"], input=json.dumps(request),
                         capture_output=True, text=True)
    expected_rc = 0 if expected == "match" else 3
    if run.returncode != expected_rc:
        raise RuntimeError(f"{stream}: LVS exit {run.returncode}: {run.stderr or run.stdout[:500]}")
    result = json.loads(run.stdout)
    if result["status"] != expected:
        raise ValueError(f"{stream}: unexpected {result['status']} LVS verdict")
    fuse = [m["details"] for m in result["mismatches"] if
            m["category"] == "device.geometry_not_compared" and m["device"]["class"] == "efuse"]
    if len(fuse) != 1 or (fuse[0]["layout_devices"], fuse[0]["reference_devices"]) != (fuses, fuses):
        raise ValueError(f"LVS must identify all {fuses} layout and reference fuses")
    print(f"{stream.name}: {expected}, {result['error_count']} errors, {result['counts']}")
    return result, run.stdout


def short_one_fuse(path, stream):
    """Bridge BL and N over one fuse of the array cell `stream` carries,
    whether that cell is the stream's top (a standalone array) or placed in
    a die, and write the fault-injected stream to `path`."""
    layout = kdb.Layout()
    layout.read(str(stream))
    top = layout.cell(TOP)
    row = next(i for i in top.each_inst() if i.cell.name == "efuse_row")
    bit = next(i for i in row.cell.each_inst() if i.cell.name == "efuse_bitcell")
    # Place one shape on the array top, over BL and N in one repetition.
    # Modifying the shared bitcell master would short every fuse.
    bridge = row.trans * bit.trans * kdb.DBox(5.0, 2.1, 7.0, 2.3).to_itype(layout.dbu)
    m1 = layout.layer(34, 0)
    metal = kdb.Region(top.begin_shapes_rec(m1)).merged()
    if (metal & kdb.Region(bridge)).merged().count() != 2:
        raise ValueError("single-fuse bridge must reach two separate Metal1 shapes")
    top.shapes(m1).insert(bridge)
    options = kdb.SaveLayoutOptions()
    options.gds2_write_timestamps = False
    layout.write(str(path), options)


def name_devices_by_wiring(report):
    """Replace the layout's `$N` device handles, which KLayout allocates per
    run, with names taken from each device's wiring: the (drawn net anchor,
    terminal) pairs the report lists it on. Rewiring a terminal, or moving a
    net, still changes the report. A mismatch's `device.layout` carries the
    handle escaped (`\\$N`); a device listed on no anchored net (the fuse the
    bridge control shorts out) has no wiring to go by and is `$unwired`."""
    wiring, nets, devices = {}, [], []

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            if node.get("layout_structural_id"):
                nets.append(node)
                if node["layout_anchor"]:
                    anchor = json.dumps(node["layout_anchor"], sort_keys=True)
                    for attachment in node["layout_structural_id"].split(","):
                        handle, terminal = attachment.rsplit(".", 1)
                        wiring.setdefault(handle, set()).add((anchor, terminal))
            device = node.get("device")
            if isinstance(device, dict) and (device.get("layout") or "").lstrip("\\").startswith("$"):
                devices.append(device)
            for child in node.values():
                walk(child)

    walk(report)
    order = {key: n for n, key in enumerate(sorted({tuple(sorted(w)) for w in wiring.values()}))}
    names = {handle: f"$wired{order[tuple(sorted(w))]}" for handle, w in wiring.items()
             if handle.startswith("$")}
    for net in nets:
        attachments = (a.rsplit(".", 1) for a in net["layout_structural_id"].split(","))
        net["layout_structural_id"] = ",".join(sorted(f"{names.get(h, h)}.{t}" for h, t in attachments))
    for device in devices:
        device["layout"] = names.get(device["layout"].lstrip("\\"), "$unwired")


def normalize_run_order(report):
    """Remove what differs between two runs of one compare: the device
    handles, the numbers KLayout gives extracted nets, and the order of the
    entries, which follows both. Every entry is preserved, including which
    net entries share one ID, under a bijective renaming."""
    name_devices_by_wiring(report)

    def without_id(entry):
        net = entry.get("net", entry)
        if isinstance(net, dict):
            net = {k: v for k, v in net.items() if k != "layout_id"}
        return json.dumps({**entry, "net": net} if "net" in entry else net, sort_keys=True)

    ids = {}
    for key in ("net_correspondence", "mismatches"):
        report[key].sort(key=without_id)
        for entry in report[key]:
            net = entry.get("net", entry)
            if isinstance(net, dict) and net.get("layout_id") is not None:
                net["layout_id"] = ids.setdefault(net["layout_id"], len(ids))
    return report


def replay_fields(report):
    # Imported here: the layout unit tests run under the signoff pin, which
    # does not ship this module.
    from klayout_tools.evidence_canonicalize import canonicalize

    return normalize_run_order(canonicalize(report, "lvs"))


def replay(stream, netlist, report, bridge=None, write=False):
    """The intact compare, then the bridge and boundary-swap controls on one
    stream. Without `write`, every report the compares produce must equal its
    committed one. `bridge` is a variant's committed fault-injected stream
    (None: the bridge control runs on a scratch stream and writes nothing)."""
    pairs, rows, cols = boundary_pairs(netlist)
    fuses = rows * cols

    intact, output = compare(stream, netlist, pairs, "match", fuses)
    counts = intact["counts"]
    for name in ("nets", "devices"):
        c = counts[name]
        if c["layout"] != c["reference"] or c["matched"] != c["layout"]:
            raise ValueError(f"intact array did not pair every {name} entry: {c}")
    correspondence = {(n["layout"], n["reference"]) for n in intact["net_correspondence"]}
    if intact["error_count"] or any((a.replace(",", "|"), b) not in correspondence for a, b in pairs):
        raise ValueError("intact array did not confirm every named boundary pair")

    with TemporaryDirectory() as scratch:
        scratch_bridge = Path(scratch) / "one-fuse-short.gds"
        if bridge is None:
            short_one_fuse(scratch_bridge, stream)
            faulted = scratch_bridge
        elif write:
            short_one_fuse(bridge, stream)
            faulted = bridge
        else:
            # The committed fault-injected stream must be what this stream
            # regenerates to, and the compare runs on it so the report names a
            # file the tree holds.
            short_one_fuse(scratch_bridge, stream)
            if not filecmp.cmp(bridge, scratch_bridge, shallow=False):
                raise ValueError(f"{bridge} is not the bridge this stream regenerates to")
            faulted = bridge
        short, short_output = compare(faulted, netlist, pairs, "mismatch", fuses)
    errors = [m for m in short["mismatches"] if m["severity"] == "error"]
    if (short["counts"]["nets"]["layout"] != counts["nets"]["layout"] - 1 or
            not any(m["category"] == "device.unmatched" and m["device"]["class"] == "efuse" and
                    m["device"]["reference"] == f"ARR[0]_B[{cols - 1}]_XF" for m in errors) or
            not any(m["category"] == "net.merged" and
                    m["net"]["reference"] == f"ARR[0]_B[{cols - 1}]_N" for m in errors)):
        raise ValueError("the physical bridge must identify the affected fuse and its merged net")

    swap = {"SENSE_EN": "PROG_STROBE", "PROG_STROBE": "SENSE_EN"}
    wrong, wrong_output = compare(stream, netlist, [[a, swap.get(b, b)] for a, b in pairs],
                                  "mismatch", fuses)
    rejected = {(m["net"]["layout"], m["net"]["reference"]) for m in wrong["mismatches"]
                if m["category"] == "hints.rejected"}
    if rejected != {(a.lower(), b) for a, b in swap.items()}:
        raise ValueError("LVS must reject both swapped boundary constraints")

    replayed = [(report, intact, output)]  # (committed report, fresh verdict, fresh text)
    if bridge is not None:
        stem = report.name[:-len(".report.json")]
        replayed += [(report.with_name(f"{stem}.{control}.report.json"), fresh, text)
                     for control, fresh, text in zip(CONTROLS, (wrong, short), (wrong_output, short_output),
                                                     strict=True)]
    for path, fresh, text in replayed:
        if write:
            path.write_text(text)
        elif replay_fields(fresh) != replay_fields(json.loads(path.read_text())):
            raise ValueError(f"{path.name} differs from the fresh comparison")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="refresh the report(s)")
    parser.add_argument("--dir", help="replay only the variant in this directory (it holds "
                        "efuse_otp_array.gds, its reports and one-fuse-bridge.gds)")
    parser.add_argument("--netlist", help="with --dir: the variant's reference netlist")
    parser.add_argument("--placed", action="store_true",
                        help="replay only the array as placed in the die (layout/die_top.gds)")
    args = parser.parse_args()
    if (args.dir is None) != (args.netlist is None):
        parser.error("--dir and --netlist go together")
    if args.placed and args.dir:
        parser.error("--placed replays the die alone; it takes no --dir")
    os.chdir(ROOT)
    if args.dir:
        if Path(args.dir) == STREAM.parent:
            parser.error("the committed 32 x 8 stream's controls are not committed: run without --dir")
        replay(Path(args.dir) / STREAM.name, Path(args.netlist), Path(args.dir) / REPORT.name,
               Path(args.dir) / BRIDGE, args.write)
        return
    if not args.placed:
        # Both committed streams, in signoff order: the 32 x 8 array (its controls
        # in scratch, as before), then the 2 x 2 demo variant (its controls
        # committed beside its report).
        replay(STREAM, NETLIST, REPORT, write=args.write)
        replay(VARIANT / STREAM.name, VARIANT_NETLIST, VARIANT / REPORT.name, VARIANT / BRIDGE, args.write)
    # The placed array: its controls run on scratch copies of the die.
    replay(DIE, VARIANT_NETLIST, DIE_REPORT, write=args.write)


if __name__ == "__main__":
    main()
