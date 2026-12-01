#!/usr/bin/env python3
"""Derive a rows x cols efuse_otp_array netlist from the committed 32 x 8 one (stdlib only).

design/efuse_otp_array.spice is xschem's netlist of the committed schematics
(design/regen-netlist.sh): a commented top header (**.subckt efuse_otp_array,
its *+ pin line and the *.ipin / *.opin / *.iopin declarations), the top-level
instances, then one .subckt block per cell. No cell depends on the array size;
only the top's instance lists and efuse_row's bitcell list do. This script
copies every cell block byte for byte, except efuse_row, and regenerates the
top and efuse_row at the requested size, taking each line's form from the
committed netlist itself (its index-0 instances):

  Xrd[r]    row_sel[r] wl[r] vdd33 vprog vss efuse_rowdrv
  Xcd[c]    col_sel[c] prog_strobe sense_en bl[c] sbl vdd33 vprog vss efuse_coldrv
  Xarr[r]   bl[cols-1] .. bl[0] wl[r] vss efuse_row
  Xb[c]     bl[c] wl vss efuse_bitcell          (inside efuse_row)
  Xsa       unchanged

so a pin-order change in a cell propagates. Instances are listed high index
first, as xschem writes them, and bit c of a row is column c (decision 0001).
The header pin list and the row_sel / col_sel pin declarations are regenerated
the same way. Before writing, the script checks that every committed instance
follows these rules and that 32 x 8 regenerates the committed netlist
statement for statement (continuation lines joined; the provenance comment
lines differ): that round trip is what shows the templates were read
correctly. The regenerated file says what derived it; it is not an xschem
netlist.

    python3 -I design/variant-2x2/gen_netlist.py --rows 2 --cols 2 \
        -o design/variant-2x2/efuse_otp_array.spice
    python3 -I design/variant-2x2/gen_netlist.py --rows 2 --cols 2 \
        -o design/variant-2x2/efuse_otp_array.spice --check

Exit 0 = written, or current with --check; 2 = usage; 3 = drift with --check;
1 = the committed netlist is not shaped as this script expects.
"""

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = Path("design/efuse_otp_array.spice")
TOP, ROW, BITCELL = "efuse_otp_array", "efuse_row", "efuse_bitcell"
ROW_BUS, COL_BUS = "row_sel", "col_sel"
DECL = ("*.ipin", "*.opin", "*.iopin")
PROVENANCE = ("* ", "** ")  # comment lines: xschem's and this script's; *.ipin and **.subckt stay


def join_continuations(lines):
    """`+` and `*+` continuation lines merged into the line they continue."""
    out = []
    for raw in lines:
        if raw.startswith("+") and out:
            out[-1] += " " + raw[1:]
        elif raw.startswith("*+") and out:
            out[-1] += " " + raw[2:]
        else:
            out.append(raw)
    return out


def tokens_of(line):
    """A line's tokens with commas read as separators, as SPICE does."""
    return tuple(line.replace(",", " ").split())


def statements(text):
    """Token tuples of every statement: non-blank, non-provenance, continuations joined."""
    out = []
    for line in join_continuations(text.splitlines()):
        s = line.strip()
        if s and not s.startswith(PROVENANCE):
            out.append(tokens_of(s))
    return out


def indexed(token):
    """(name, index) for `name[i]`, else None."""
    if token.endswith("]") and "[" in token:
        name, _, i = token[:-1].partition("[")
        if i.isdigit():
            return name, int(i)
    return None


def bus_run(tokens, bus):
    """(first, last) of the contiguous run of `bus[i]` tokens, else None."""
    hits = [k for k, t in enumerate(tokens) if (indexed(t) or ("", None))[0] == bus]
    if not hits or hits != list(range(hits[0], hits[-1] + 1)):
        return None
    return hits[0], hits[-1]


def with_run(tokens, span, items):
    """tokens with the run at `span` replaced by `items`."""
    return tuple(tokens[:span[0]]) + tuple(items) + tuple(tokens[span[1] + 1:])


def descending(bus, n):
    """`bus[n-1] .. bus[0]`, the order xschem lists a bus in."""
    return [f"{bus}[{i}]" for i in range(n - 1, -1, -1)]


def one_bus(tokens):
    """The bus name if `tokens` are exactly one descending run of it, else None."""
    for bus in (ROW_BUS, COL_BUS, "bl"):
        if tokens and tokens == tuple(descending(bus, len(tokens))):
            return bus
    return None


def at_index(tokens, i):
    """The index-0 instance at index i: every name[0] takes index i, the rest is kept."""
    return tuple(f"{indexed(t)[0]}[{i}]" if indexed(t) and indexed(t)[1] == 0 else t for t in tokens)


def row_instance(xarr0, i, cols):
    """Xarr[i] from Xarr[0]: the instance name and wl follow i, the bl run is `cols` wide."""
    span = bus_run(xarr0, "bl")
    blinded = with_run(xarr0, span, ["bl?"] * (span[1] - span[0] + 1))  # the run is blind to at_index
    return with_run(at_index(blinded, i), span, descending("bl", cols))


def header(text):
    """The committed top: its lines through **.ends, continuations joined."""
    lines = join_continuations(text.splitlines())
    return lines[: lines.index("**.ends") + 1]


def cell_blocks(text):
    """([(subckt name, block lines)], epilogue lines): each block runs in file
    order from its `* expanding` line to its .ends; xschem's blank lines between
    blocks are dropped, nothing else is. The epilogue is whatever follows the
    last .ends (xschem's closing .end)."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("* expanding")]
    assert starts, "no `* expanding   symbol:` block in the committed netlist"
    blocks = []
    for n, i in enumerate(starts):
        sub = next(k for k in range(i, len(lines)) if lines[k].startswith(".subckt "))
        end = next(k for k in range(sub, len(lines)) if lines[k] == ".ends")
        assert all(line.strip() for line in lines[i:end]), f"{lines[sub].split()[1]} block has a blank line inside"
        blocks.append((lines[sub].split()[1], lines[i:end + 1]))
        if n + 1 < len(starts):
            assert all(not line.strip() for line in lines[end + 1:starts[n + 1]]), "non-blank line between cell blocks"
    epilogue = lines[end + 1:]
    while epilogue and not epilogue[0].strip():
        epilogue.pop(0)
    while epilogue and not epilogue[-1].strip():
        epilogue.pop()
    return blocks, epilogue


def read_top(text):
    """(rows, cols, scalar top pins, {Xrd|Xcd|Xarr: {index: tokens}}, Xsa tokens)."""
    head = [tokens_of(line) for line in header(text)]
    decl = [s for s in head if s[0] == "**.subckt"]
    assert len(decl) == 1 and decl[0][1] == TOP, "no single commented **.subckt efuse_otp_array header"
    pins = decl[0][2:]
    r_span, c_span = bus_run(pins, ROW_BUS), bus_run(pins, COL_BUS)
    assert r_span is not None and c_span is not None, "top pins carry no row_sel / col_sel bus"
    assert r_span[0] == 0 and r_span[1] + 1 == c_span[0], "top pins do not open with row_sel then col_sel"
    rows, cols = r_span[1] + 1, c_span[1] - c_span[0] + 1
    scalars = pins[c_span[1] + 1:]
    assert not any(indexed(p) for p in scalars), f"indexed top pin beyond the two buses: {scalars}"
    inst, xsa = {}, None
    for s in head:
        if not s[0].startswith("X"):
            continue
        if s[0] == "Xsa":
            xsa = s
            continue
        name = indexed(s[0])
        assert name and name[0] in ("Xrd", "Xcd", "Xarr"), f"unexpected top-level instance {s[0]}"
        inst.setdefault(name[0], {})[name[1]] = s
    assert sorted(inst) == ["Xarr", "Xcd", "Xrd"] and xsa is not None, f"top instances: {sorted(inst)}"
    assert sorted(inst["Xrd"]) == sorted(inst["Xarr"]) == list(range(rows)), "row instances != row_sel count"
    assert sorted(inst["Xcd"]) == list(range(cols)), "column instances != col_sel count"
    assert bus_run(inst["Xarr"][0], "bl") == (1, cols), "Xarr[0] does not carry every column's bl after its name"
    for name in ("Xrd", "Xcd"):
        for i, s in inst[name].items():
            assert s == at_index(inst[name][0], i), f"committed {name}[{i}] does not follow its index-0 form"
    for i, s in inst["Xarr"].items():
        assert s == row_instance(inst["Xarr"][0], i, cols), f"committed Xarr[{i}] does not follow Xarr[0]'s form"
    return rows, cols, scalars, inst, xsa


def declaration(s, rows, cols):
    """A *.ipin / *.opin / *.iopin line, its bus re-sized if it is exactly one bus."""
    bus = one_bus(s[1:])
    if bus is None:
        assert not any(indexed(p) for p in s[1:]), f"pin declaration mixes a bus with other pins: {' '.join(s)}"
        return " ".join(s)
    return s[0] + " " + ",".join(descending(bus, rows if bus == ROW_BUS else cols))


def regenerate_top(text, rows, cols):
    """The top: commented header, pin declarations and instances through **.ends."""
    _, _, scalars, inst, xsa = read_top(text)
    out = ["**.subckt " + TOP,
           "*+ " + " ".join([",".join(descending(ROW_BUS, rows)), ",".join(descending(COL_BUS, cols))]
                            + list(scalars))]
    out += [declaration(tokens_of(line), rows, cols) for line in header(text)[1:] if tokens_of(line)[0] in DECL]
    for name, n in (("Xrd", rows), ("Xcd", cols)):
        out += [" ".join(at_index(inst[name][0], i)) for i in range(n - 1, -1, -1)]
    out += [" ".join(row_instance(inst["Xarr"][0], i, cols)) for i in range(rows - 1, -1, -1)]
    return out + [" ".join(xsa), "**.ends"]


def regenerate_row(block, cols):
    """The efuse_row block at cols bitcells, from the committed one."""
    joined = join_continuations(block)
    assert joined[1].startswith("** sym_path") and joined[2].startswith("** sch_path"), \
        f"{ROW} block does not carry xschem's sym_path / sch_path lines"
    stmts = [tokens_of(line) for line in joined[3:]]
    sub = stmts[0]
    pins = sub[2:]
    rbl = bus_run(pins, "bl")
    assert sub[:2] == (".subckt", ROW) and rbl == (0, len(pins) - 3) and pins[-2:] == ("wl", "vss"), \
        f"{ROW} pins are not bl[..] wl vss: {' '.join(sub)}"
    t_cols = rbl[1] + 1
    bits = {indexed(s[0])[1]: s for s in stmts if s[0].startswith("X")}
    assert sorted(bits) == list(range(t_cols)) and bits[0][-1] == BITCELL, \
        f"{ROW} does not hold one {BITCELL} per column"
    for c, s in bits.items():
        assert s == at_index(bits[0], c), f"committed Xb[{c}] does not follow Xb[0]'s form"
    out = [joined[0],
           f"** regenerated at {cols} bitcells by design/variant-2x2/gen_netlist.py from the",
           f"** committed {ROW} block of {TEMPLATE}: same pins, form and cell; the bl",
           "** list and the Xb instances are this wide",
           ".subckt " + ROW + " " + " ".join(descending("bl", cols) + ["wl", "vss"])]
    out += [declaration(s, t_cols, cols) for s in stmts[1:] if s[0] in DECL]
    out += [" ".join(at_index(bits[0], c)) for c in range(cols - 1, -1, -1)]
    return out + [".ends"]


def regenerate(text, rows, cols):
    """The netlist text for a rows x cols array, derived from `text` (the committed one)."""
    blocks, epilogue = cell_blocks(text)
    body = []
    for name, block in blocks:
        body += (regenerate_row(block, cols) if name == ROW else block) + [""]
    return "\n".join(regenerate_top(text, rows, cols) + [""] + body[:-1] + [""] + epilogue) + "\n"


def derive(template_text, rows, cols):
    """The derived netlist: a provenance header, then the regenerated text."""
    assert statements(regenerate(template_text, 32, 8)) == statements(template_text), \
        "regenerating 32 x 8 does not reproduce the committed netlist"
    sha = hashlib.sha256(template_text.encode()).hexdigest()
    lead = [
        f"** Derived by design/variant-2x2/gen_netlist.py at rows {rows}, cols {cols} from",
        f"** {TEMPLATE} (sha256 {sha}): the top and {ROW} are regenerated at this size from",
        "** that file's own instance forms; every other cell block is copied byte for byte.",
        "** Not an xschem netlist: design/regen-netlist.sh does not write this file.",
    ]
    return "\n".join(lead) + "\n" + regenerate(template_text, rows, cols)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rows", type=int, required=True)
    ap.add_argument("--cols", type=int, required=True)
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--check", action="store_true", help="exit 3 if the output differs")
    a = ap.parse_args()
    if a.rows < 1 or a.cols < 1:
        print("gen_netlist: rows and cols must be at least 1", file=sys.stderr)
        return 2
    text = derive((ROOT / TEMPLATE).read_text(), a.rows, a.cols)
    out = Path(a.output)
    if a.check:
        if not out.is_file() or out.read_text() != text:
            print(f"{a.output} drifted from {TEMPLATE} at rows {a.rows}, cols {a.cols}", file=sys.stderr)
            return 3
        print(f"{a.output} is current")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(f"{a.output}: rows {a.rows}, cols {a.cols}, {len(text.splitlines())} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
