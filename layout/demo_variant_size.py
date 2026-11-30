#!/usr/bin/env python3
"""Size small-array variants of the eFuse OTP from the committed reports (stdlib only).

spec/demo-variant.md quotes this script's output; no figure there is typed by
hand. It reads three committed files and no stream:

  layout/efuse_otp_array.report.json   array rows, cols, column and row pitch, top bbox
  layout/efuse_otp_ctrl.def            controller DIEAREA and UNITS
  layout/pnr-report.json               controller pin names, die and core area

and, for every --measured-controller RxC=DIR, the placed-and-routed controller
of that size under DIR:

  DIR/efuse_otp_ctrl.def               that controller's DIEAREA and UNITS
  DIR/pnr-report.json                  its pin names, die and core area, utilization

Model. gen_efuse_otp.py places one efuse_rowdrv column west of the rows, one
efuse_coldrv row and one efuse_sense block south of them, and three supply
buses at fixed y below those; none of that changes with the row or column
count, so an R x C array has

  width  = W8 - (8 - C) * pitch_x          height = H32 - (32 - R) * pitch_y

with W8 x H32 the committed 32 x 8 top bbox and the committed pitches. The
domain is 1 <= R <= 32 and 2 <= C <= 8: the model scales the committed array
down, and a one-column array is refused because its width would be set by
efuse_sense, which the report JSON does not carry.

Controller. For the committed 32 x 8 size the controller die is the committed
one. For a size given a measured controller it is that die, and the report's
pins must carry the widths of the size: addr clog2(R * C) bits, row_sel R and
col_sel C (rtl/efuse_otp_ctrl.v). For any other size it is an upper bound, the
committed die: the same RTL with fewer select registers and address bits was
not placed and routed at that size. The block footprint puts array and
controller beside or above each other with no gap: a lower bound that sizes
no assembly (power ring, keep-out, top-level routing).

Pads. The die-level pad list is the controller's external pins, the address
clog2(R * C) bits wide, plus the three array supplies. The nets the controller
exchanges with the array (row_sel, col_sel, prog_strobe, sense_en, sense_in)
stay on die.

Shuttle floor. SLOT is the smallest wafer.space GF180MCU slot, read from the
public project template and PDK at the revisions its "sources" name: cited,
not measured here.

    python3 -I layout/demo_variant_size.py                   # markdown table
    python3 -I layout/demo_variant_size.py --format json
    python3 -I layout/demo_variant_size.py --sizes 32x8,2x4,2x2
    python3 -I layout/demo_variant_size.py --measured-controller 2x2=layout/variant-2x2

Exit 0 = sized, 1 = a size outside the domain, an unreadable report, or a
measured controller that is not the size it is named for.
"""

import argparse
import json
import re
import sys
from pathlib import Path

SLOT = {
    "name": "wafer.space GF180MCU 0.5x0.5 slot",
    "read": "2026-11-29",
    "sources": [
        "wafer-space/gf180mcu-project-template "
        "01a69b1d2581e11bb1fa3cdd433ccd70d85929be (2026-11-26): "
        "librelane/slots/slot_0p5x0p5.yaml (DIE_AREA [0, 0, 1936, 2531], "
        "CORE_AREA [442, 442, 1494, 2089], PAD_SOUTH/EAST/NORTH/WEST = 56 "
        "pads), librelane/slots/slot_1x1.yaml header comment (26 um seal "
        "ring on all sides), src/slot_defines.svh (48 IO, 8 power)",
        "https://mithro.github.io/gf180mcu-project-template/ slot page, "
        "generated 24 Oct 2026 (seal ring 26 um per edge; default ring "
        "48 IO + 8 power pads)",
        "open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7, "
        "libs.ref/gf180mcu_fd_io/lef: pad cells SIZE 75.000 BY 350.000",
    ],
    "note": "cited, not a measurement of this repo",
    "die_um": [1936.0, 2531.0],
    "core_um": [1052.0, 1647.0],
    "seal_ring_um": 26.0,
    "pad_cell_pitch_um": 75.0,
    "ring_io_pads": 48,
    "ring_power_pads": 8,
}

CTRL_SUPPLIES = ("VDD", "VSS")
CTRL_CONTROL = ("clk", "rst", "prog_en", "rd_en")
CTRL_OUTPUT = ("dout", "busy")
CTRL_EXTERNAL = CTRL_CONTROL + CTRL_OUTPUT
CTRL_TO_ARRAY = ("prog_strobe", "sense_en")
ARRAY_TO_CTRL = ("sense_in",)
CTRL_BUSES = ("addr", "row_sel", "col_sel")
DIE_SUPPLIES = ("vdd33", "vss", "vprog")
DEFAULT_SIZES = "32x8,1x8,4x4,8x2,4x2,2x4,2x2"
CTRL_FILES = ("efuse_otp_ctrl.def", "pnr-report.json")


def clog2(n):
    """The RTL's clog2 (rtl/efuse_otp_ctrl.v): bits needed to index n items."""
    bits = 0
    i = 1
    while i < n:
        bits += 1
        i *= 2
    return bits


def parse_def_die(text):
    """Controller die (width, height) in um from a DEF's UNITS and DIEAREA."""
    units = re.search(r"^UNITS\s+DISTANCE\s+MICRONS\s+(\d+)\s*;", text, re.M)
    die = re.search(
        r"^DIEAREA\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*;", text, re.M
    )
    if not units or not die:
        raise ValueError("DEF carries no UNITS DISTANCE MICRONS or DIEAREA line")
    x0, y0, x1, y1 = (int(v) for v in die.groups())
    per_um = int(units.group(1))
    return ((x1 - x0) / per_um, (y1 - y0) / per_um)


def load_baseline(root):
    """Read the three committed reports under root into one dict."""
    root = Path(root)
    array = json.loads((root / "layout/efuse_otp_array.report.json").read_text())
    ctrl_w, ctrl_h = parse_def_die((root / "layout/efuse_otp_ctrl.def").read_text())
    pnr = json.loads((root / "layout/pnr-report.json").read_text())
    bbox = array["bbox_um"]
    if len(bbox) != 4 or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        raise ValueError("efuse_otp_array.report.json: bbox_um is not [left, bottom, right, top]")
    rows, cols = array["array"]["rows"], array["array"]["cols"]
    if not (isinstance(rows, int) and isinstance(cols, int) and rows >= 1 and cols >= 2):
        raise ValueError("efuse_otp_array.report.json: array rows/cols are not a sized array")
    if array["array"]["pitch_x_um"] <= 0 or array["array"]["pitch_y_um"] <= 0:
        raise ValueError("efuse_otp_array.report.json: pitch is not positive")
    return {
        "root": root,
        "top_cell": array["top_cell"],
        "rows": rows,
        "cols": cols,
        "pitch_x": array["array"]["pitch_x_um"],
        "pitch_y": array["array"]["pitch_y_um"],
        "bbox_um": [float(v) for v in bbox],
        "array_w": float(bbox[2] - bbox[0]),
        "array_h": float(bbox[3] - bbox[1]),
        "ctrl_w": ctrl_w,
        "ctrl_h": ctrl_h,
        "ctrl_directory": "layout",
        "die_area_um2": pnr["die_area_um2"],
        "core_area_um2": pnr["core_area_um2"],
        "utilization_pct": pnr.get("utilization_pct"),
        "pins": [p["name"] for p in pnr["pins"]],
    }


def array_outline(rows, cols, base):
    """(width, height) in um of a rows x cols array top, scaled from the committed one."""
    if not (isinstance(rows, int) and 1 <= rows <= base["rows"]):
        raise ValueError(
            f"rows {rows} outside 1..{base['rows']}: the model scales the committed array down"
        )
    if not (isinstance(cols, int) and 2 <= cols <= base["cols"]):
        raise ValueError(
            f"cols {cols} outside 2..{base['cols']}: the model scales the "
            "committed array down and does not size a one-column array"
        )
    width = base["array_w"] - (base["cols"] - cols) * base["pitch_x"]
    height = base["array_h"] - (base["rows"] - rows) * base["pitch_y"]
    return (width, height)


def decompose_pins(names):
    """Sort the controller pins into the groups the pad list is built from."""
    bus_index = re.compile(r"^(addr|row_sel|col_sel)\[(\d+)\]$")
    groups = {
        "supplies": [],
        "external": [],
        "controller_to_array": [],
        "array_to_controller": [],
        "addr": [],
        "row_sel": [],
        "col_sel": [],
    }
    for name in names:
        m = bus_index.match(name)
        if m:
            groups[m.group(1)].append((int(m.group(2)), name))
        elif name in CTRL_SUPPLIES:
            groups["supplies"].append(name)
        elif name in CTRL_EXTERNAL:
            groups["external"].append(name)
        elif name in CTRL_TO_ARRAY:
            groups["controller_to_array"].append(name)
        elif name in ARRAY_TO_CTRL:
            groups["array_to_controller"].append(name)
        else:
            raise ValueError(f"unclassified controller pin {name!r}: extend the pin groups")
    for bus in CTRL_BUSES:
        groups[bus] = [n for _, n in sorted(groups[bus])]
    for key, order in (
        ("supplies", CTRL_SUPPLIES),
        ("external", CTRL_EXTERNAL),
        ("controller_to_array", CTRL_TO_ARRAY),
        ("array_to_controller", ARRAY_TO_CTRL),
    ):
        groups[key] = [n for n in order if n in groups[key]]
        if len(groups[key]) != len(order):
            raise ValueError(f"controller pins carry no {key} pin of {order}")
    for bus in CTRL_BUSES:
        if not groups[bus]:
            raise ValueError(f"controller pins carry no {bus}")
    return groups


def parse_measured_controllers(tokens, base):
    """Parse the --measured-controller tokens "RxC=DIR" into {(rows, cols): DIR}."""
    directories = {}
    for token in tokens:
        m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*=\s*(\S+)\s*", token)
        if not m:
            raise ValueError(f"measured controller {token!r} is not RxC=directory")
        size = (int(m.group(1)), int(m.group(2)))
        array_outline(*size, base)
        if size == (base["rows"], base["cols"]):
            raise ValueError(
                f"{size[0]}x{size[1]} is the committed size: its controller is the baseline, "
                "not a measured input"
            )
        if size in directories:
            raise ValueError(f"a measured controller is given twice for {size[0]}x{size[1]}")
        directories[size] = m.group(3)
    return directories


def load_measured_controller(root, rows, cols, directory):
    """Read the placed-and-routed rows x cols controller under directory into one dict.

    directory is relative to root unless absolute. The pins must be a rows x
    cols controller's: addr clog2(rows * cols) bits, row_sel rows, col_sel cols.
    """
    path = Path(directory)
    if not path.is_absolute():
        path = Path(root) / path
    def_file, report_file = CTRL_FILES
    ctrl_w, ctrl_h = parse_def_die((path / def_file).read_text())
    pnr = json.loads((path / report_file).read_text())
    pins = [p["name"] for p in pnr["pins"]]
    groups = decompose_pins(pins)
    for bus, width in (("addr", clog2(rows * cols)), ("row_sel", rows), ("col_sel", cols)):
        if len(groups[bus]) != width:
            raise ValueError(
                f"{directory}: the controller pins carry a {len(groups[bus])}-bit {bus} bus, "
                f"not the {width} of a {rows} x {cols} array"
            )
    return {
        "rows": rows,
        "cols": cols,
        "ctrl_directory": Path(directory).as_posix(),
        "ctrl_w": ctrl_w,
        "ctrl_h": ctrl_h,
        "die_area_um2": pnr["die_area_um2"],
        "core_area_um2": pnr["core_area_um2"],
        "utilization_pct": pnr.get("utilization_pct"),
        "pins": pins,
    }


def pad_list(aw):
    """Die-level pads of a variant whose address is aw bits wide."""
    pads = {
        "supplies": list(DIE_SUPPLIES),
        "control": list(CTRL_CONTROL),
        "address": [f"addr[{i}]" for i in range(aw)],
        "output": list(CTRL_OUTPUT),
    }
    pads["count"] = sum(len(v) for v in pads.values())
    return pads


def block_footprint(array_w, array_h, ctrl_w, ctrl_h):
    """Bounding box of array and controller abutted, in the smaller arrangement (no gap)."""
    arrangements = {
        "beside": (array_w + ctrl_w, max(array_h, ctrl_h)),
        "stacked": (max(array_w, ctrl_w), array_h + ctrl_h),
    }
    arrangement = min(arrangements, key=lambda k: arrangements[k][0] * arrangements[k][1])
    width, height = arrangements[arrangement]
    return {
        "arrangement": arrangement,
        "width": width,
        "height": height,
        "area_um2": width * height,
    }


def floor_fit(width, height, core_w, core_h):
    """Whether a width x height footprint fits the slot core, as placed or rotated."""
    if width <= core_w and height <= core_h:
        orientation = "as placed"
    elif width <= core_h and height <= core_w:
        orientation = "rotated"
    else:
        orientation = None
    return {
        "fits": orientation is not None,
        "orientation": orientation,
        "occupancy": width * height / (core_w * core_h),
    }


def size_variant(rows, cols, base, measured=None):
    """Every figure the sizing report states for one rows x cols variant.

    measured is what load_measured_controller returned for this size when it
    has a placed-and-routed controller; without one the committed die stands
    in as an upper bound.
    """
    if measured is not None and (measured["rows"], measured["cols"]) != (rows, cols):
        raise ValueError(
            f"the measured controller is for {measured['rows']} x {measured['cols']}, "
            f"not {rows} x {cols}"
        )
    width, height = array_outline(rows, cols, base)
    bits = rows * cols
    aw = clog2(bits)
    committed = (rows, cols) == (base["rows"], base["cols"])
    if committed:
        controller = "committed"
    elif measured is not None:
        controller = "measured"
    else:
        controller = "upper bound"
    ctrl = measured if measured is not None else base
    block = block_footprint(width, height, ctrl["ctrl_w"], ctrl["ctrl_h"])
    return {
        "rows": rows,
        "cols": cols,
        "bits": bits,
        "aw": aw,
        "row_select": f"1 of {rows}",
        "col_select": f"1 of {cols}",
        "both_selects": rows >= 2 and cols >= 2,
        "array_um": [width, height],
        "array_um2": width * height,
        "array_vs_committed": width * height / (base["array_w"] * base["array_h"]),
        "controller": controller,
        "controller_um": [ctrl["ctrl_w"], ctrl["ctrl_h"]],
        "controller_um2": ctrl["ctrl_w"] * ctrl["ctrl_h"],
        "controller_core_um2": ctrl["core_area_um2"],
        "controller_utilization_pct": ctrl["utilization_pct"],
        "controller_pins": len(ctrl["pins"]),
        "controller_source": [f"{ctrl['ctrl_directory']}/{name}" for name in CTRL_FILES],
        "arrangement": block["arrangement"],
        "block_um": [block["width"], block["height"]],
        "block_um2": block["area_um2"],
        "pads": pad_list(aw),
        "slot": floor_fit(block["width"], block["height"], *SLOT["core_um"]),
    }


def parse_sizes(text, base):
    sizes = []
    for token in text.split(","):
        m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", token)
        if not m:
            raise ValueError(f"size {token!r} is not RxC")
        rows, cols = int(m.group(1)), int(m.group(2))
        array_outline(rows, cols, base)
        sizes.append((rows, cols))
    if not sizes:
        raise ValueError("no size given")
    return sizes


def _um(values):
    return " × ".join(f"{v:.2f}" for v in values)


def format_markdown(base, variants):
    core = SLOT["core_um"]
    core_area = core[0] * core[1] / 1e6
    lines = [
        "Baseline, committed: "
        f"array {base['rows']} × {base['cols']} = {_um([base['array_w'], base['array_h']])} µm = "
        f"{base['array_w'] * base['array_h'] / 1e6:.4f} mm² "
        "(`layout/efuse_otp_array.report.json`); "
        f"controller {_um([base['ctrl_w'], base['ctrl_h']])} µm = "
        f"{base['ctrl_w'] * base['ctrl_h'] / 1e6:.4f} mm², core {base['core_area_um2']:.0f} µm², "
        f"{len(base['pins'])} pins (`layout/efuse_otp_ctrl.def`, `layout/pnr-report.json`).",
        "",
    ]
    for v in variants:
        if v["controller"] != "measured":
            continue
        placed = v["controller_utilization_pct"]
        lines.append(
            f"Measured, {v['rows']} × {v['cols']} (placed and routed): "
            f"controller {_um(v['controller_um'])} µm = {v['controller_um2'] / 1e6:.4f} mm², "
            f"core {v['controller_core_um2']:.0f} µm², "
            + (f"{placed:.1f} % placed, " if placed is not None else "")
            + f"{v['controller_pins']} pins (`{v['controller_source'][0]}`, "
            f"`{v['controller_source'][1]}`)."
        )
        lines.append("")
    lines += [
        f"Shuttle floor (read {SLOT['read']}; {SLOT['note']}): {SLOT['name']}, die "
        f"{_um(SLOT['die_um'])} µm including a {SLOT['seal_ring_um']:.0f} µm seal ring per "
        f"edge, core {_um(core)} µm = {core_area:.4f} mm², default ring "
        f"{SLOT['ring_io_pads']} IO + {SLOT['ring_power_pads']} power pads, "
        f"{SLOT['pad_cell_pitch_um']:.0f} µm pad cell. Sources:",
        "",
        *[f"- {s}" for s in SLOT["sources"]],
        "",
        "| Rows × cols | Bits | AW | Row select | Col select | Array outline (µm) "
        "| Array area (mm²) | Array vs committed | Controller "
        "| Block outline (µm, no gap) | Block area (mm²) | Pads | Share of slot core |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for v in variants:
        slot = f"{100 * v['slot']['occupancy']:.1f} %"
        if not v["slot"]["fits"]:
            slot = "does not fit"
        elif v["slot"]["orientation"] == "rotated":
            slot += ", rotated"
        lines.append(
            f"| {v['rows']} × {v['cols']} | {v['bits']} | {v['aw']} | {v['row_select']} "
            f"| {v['col_select']} | {_um(v['array_um'])} | {v['array_um2'] / 1e6:.4f} "
            f"| {100 * v['array_vs_committed']:.1f} % | {v['controller']} | {_um(v['block_um'])} "
            f"| {v['block_um2'] / 1e6:.4f} | {v['pads']['count']} | {slot} |"
        )
    return "\n".join(lines) + "\n"


def format_json(base, variants):
    def rounded(value):
        if isinstance(value, float):
            return round(value, 6)
        if isinstance(value, dict):
            return {k: rounded(v) for k, v in value.items()}
        if isinstance(value, list):
            return [rounded(v) for v in value]
        return value

    report = {
        "baseline": {k: v for k, v in base.items() if k != "root"},
        "slot": SLOT,
        "variants": variants,
    }
    return json.dumps(rounded(report), indent=2) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root holding the reports (default: this repo)",
    )
    ap.add_argument(
        "--measured-controller",
        action="append",
        default=[],
        metavar="RxC=DIR",
        help=(
            "a placed-and-routed RxC controller: DIR (relative to --root) holds its "
            "efuse_otp_ctrl.def and pnr-report.json, used as that size's measured die "
            "instead of the upper bound (repeatable; default: none)"
        ),
    )
    ap.add_argument(
        "--sizes",
        default=DEFAULT_SIZES,
        help="comma-separated RxC array sizes (default: %(default)s)",
    )
    ap.add_argument("--format", choices=("markdown", "json"), default="markdown")
    a = ap.parse_args(argv)
    try:
        base = load_baseline(a.root)
        decompose_pins(base["pins"])
        directories = parse_measured_controllers(a.measured_controller, base)
        measured = {
            size: load_measured_controller(a.root, *size, directory)
            for size, directory in directories.items()
        }
        variants = [
            size_variant(r, c, base, measured.get((r, c))) for r, c in parse_sizes(a.sizes, base)
        ]
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if a.format == "json":
        sys.stdout.write(format_json(base, variants))
    else:
        sys.stdout.write(format_markdown(base, variants))
    return 0


if __name__ == "__main__":
    sys.exit(main())
