"""Build the routed program-current SPICE decks from extracted networks (#407).

    python3 -I sim/program-current-routed/bench.py --networks <net.json> --only all --out <dir>
    python3 -I sim/program-current-routed/bench.py --worst <net.json> --only controls --out <dir>
    python3 -I sim/program-current-routed/bench.py --selection <selection.json> --only pvt --out <dir>

The archived selected-state bench
(sim/corner-verification/records/20261123T205019Z-f6eeac7/prog_rf260.cir) is
rewired exactly as the published replay: the three parallel Mdrv units become
three devices on their own extracted contact groups, the lumped 20 ohm route
resistor is removed in favour of the extracted multiport network, and the
cell's fuse and select terminals are the extracted contact groups. Each
address is one isolated subcircuit, so a deck holds many addresses, both body
connections and both driver-supply models at once:

  body    source: each program PMOS and the select NMOS body on its own source
         rail:   PMOS bodies on the external VPROG pin, select body on ground
  supply  local: Xrd and Xcd take VPROG/VSS from their solved rail taps
                (rdvprog/rdvss/cdvprog/cdvss ports of the network)
         ideal: Xrd and Xcd take them from the external pins (a control that
                bypasses the shared rails; the taps are left open)

Decks are for `klt sim` deck-list requests: `.include`/`.lib` name the
runner's PDK through $PDK_ROOT (gf180mcuD, byte-identical device files to the
pinned C variant per sim/pdk.json). --local rewrites them to the pinned
variant on this host for a single debugging operating point. stdlib only.
"""
import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parent / "corner-verification/records/20261123T205019Z-f6eeac7/prog_rf260.cir"
PDK_CONFIG = json.loads((HERE.parent / "pdk.json").read_text())
PDK_REVISION = PDK_CONFIG["open_pdks_revision"]
PDK = "gf180mcuD"
DESIGN = f"$PDK_ROOT/{PDK}/libs.tech/ngspice/design.ngspice"
LIB = f"$PDK_ROOT/{PDK}/libs.tech/ngspice/sm141064.ngspice"
CORNERS = ("nom", "high")
BODIES = ("source", "rail")
SUPPLIES = ("local", "ideal")
PVT_PROCESS = ("typical", "ff", "ss", "fs", "sf")
PVT_TEMP_C = (-40, 25, 125)
PVT_SUPPLY = ((2.97, 4.5), (3.30, 5.0), (3.63, 5.5))  # vdd33, vprog step together
FUSE_OHM = (140, 200, 260)
PVT_STIMULI = {f"v{str(vprog).replace('.', 'p')}_r{fuse}": (vdd, vprog, fuse)
               for (vdd, vprog), fuse in product(PVT_SUPPLY, FUSE_OHM)}
BINDING = {"process": "ss", "temp_c": 125, "vdd33": 2.97, "vprog": 4.5, "fuse_ohm": 260}
W_SELECT = "60u"
W_CONTROL = "4u"


@dataclass
class Extraction:
    data: dict
    sha256: str

    @classmethod
    def read(cls, path):
        raw = Path(path).read_bytes()
        return cls(json.loads(raw), hashlib.sha256(raw).hexdigest())

    def deck_stamp(self, unit):
        return f"* {unit} GDS SHA256 {self.data['sha256']} network SHA256 {self.sha256}"


def cells():
    """The four cell definitions of the archived bench, rewired for the replay.

    Body nodes and the fuse resistance are subcircuit parameters so one
    definition serves every body connection and fuse value in a deck."""
    bench = ARCHIVE.read_text()
    m = re.search(r"^XMdrv bl pg vprog vprog (.*\n\+ .*?m=3)$", bench, re.MULTILINE)
    assert m, "archived bench: XMdrv card not found"
    cards = "\n".join(f"XMdrv{i} mdd{i} pg mds{i} pb{i} " + m[1].replace("m=3", "m=1")
                      for i in range(3))
    bench = bench.replace(m[0], cards)
    bench = bench.replace(
        ".subckt efuse_coldrv col_sel prog_strobe sense_en bl sbl vdd33 vprog vss",
        ".subckt efuse_coldrv col_sel prog_strobe sense_en bl sbl vdd33 vprog vss "
        "pb0 pb1 pb2 mds0 mds1 mds2 mdd0 mdd1 mdd2").replace(
        ".subckt efuse_bitcell bl wl vss",
        ".subckt efuse_bitcell bl n sd wl vss sb params: rf=260 w=" + W_SELECT).replace(
        "RXf bl n 260", "RXf bl n {rf}").replace(
        "XXsel n wl vss vss nfet_06v0 L=0.7u W=60u", "XXsel sd wl vss sb nfet_06v0 L=0.7u W={w}")
    blocks = re.findall(r"^\.subckt .*?^\.ends[^\n]*", bench, re.MULTILINE | re.DOTALL)
    names = [re.match(r"\.subckt (\S+)", b).group(1) for b in blocks]
    assert names == ["efuse_bitcell", "efuse_rowdrv", "efuse_coldrv", "efuse_ls"], names
    assert "Rroute" not in "".join(blocks), blocks
    return "\n\n".join(blocks)


def resistors(edges):
    lines = []
    for i, (pair, value) in enumerate(sorted(edges.items())):
        a, b = pair.split()
        lines.append(f"Rpath{i} {'0' if a == 'vss' else a} {'0' if b == 'vss' else b} {value:.9g}")
    return "\n".join(lines)


def address(name, edges, body, supply, vdd33, vprog, fuse, select_w, control=None):
    """One isolated selected-state instance of one address.

    control="route20" restores the archived lumped 20 ohm route instead of the
    extracted network (the schematic control)."""
    rd_v, rd_g = ("rdvprog", "rdvss") if supply == "local" else ("vprog", "0")
    cd_v, cd_g = ("cdvprog", "cdvss") if supply == "local" else ("vprog", "0")
    pb = [f"mds{i}" for i in range(3)] if body == "source" else ["vprog"] * 3
    sb = "ss" if body == "source" else "0"
    lines = [f".subckt a_{name} p", "Rdmy_p p 0 1G",
             f"Vdd33 vdd33 0 DC {vdd33}", f"Vprog vprog 0 DC {vprog}",
             "Rrow row_sel vdd33 1", "Rcol col_sel vdd33 1", "Rstb prog_strobe vdd33 1",
             "Rsen sense_en 0 1", "Rsbl sbl 0 1G",
             f"Xrd row_sel wl vdd33 {rd_v} {rd_g} efuse_rowdrv"]
    if control == "route20":
        # Archived topology: three driver units on one node per side, the
        # lumped route into the fuse, the select on ground.
        lines += [("Xcd col_sel prog_strobe sense_en bl sbl vdd33 vprog 0 vprog vprog vprog "
                   "vprog vprog vprog bl bl bl efuse_coldrv"),
                  "Rroute bl fi 20",
                  f"Xcell fi fo fo wl 0 0 efuse_bitcell params: rf={fuse} w={select_w}"]
    else:
        lines += [("Xcd col_sel prog_strobe sense_en mdd0 sbl vdd33 "
                   f"{cd_v} {cd_g} {' '.join(pb)} mds0 mds1 mds2 mdd0 mdd1 mdd2 efuse_coldrv"),
                  f"Xcell fi fo sd wl ss {sb} efuse_bitcell params: rf={fuse} w={select_w}",
                  resistors(edges)]
    lines.append(".ends")
    return "\n".join(lines)


# The reader requires the same observations the deck requests.
SELECTED_NODES = {"fi": "fi", "fo": "fo", "wl": "wl", "col_sel": "col_sel"}
TAP_NODES = {"rdvprog": "rdvprog", "rdvs": "rdvss", "cdvprog": "cdvprog", "cdvs": "cdvss"}


def measurements(name, fuse, prefix, routed):
    """Per-instance measurements, addressed through the hierarchy: the fuse
    current from the voltage across the extracted fuse element, the solved
    local supply taps, and the word-line drive."""
    n = f"v({prefix}."
    nodes = SELECTED_NODES | TAP_NODES if routed else SELECTED_NODES
    lines = [f".meas dc i_{name} find par('({n}fi)-{n}fo))/{fuse}') at=0"]
    lines.extend(f".meas dc v_{key}_{name} find {n}{node}) at=0" for key, node in nodes.items())
    return "\n".join(lines)


def deck(unit, title, process, temp_c, instances, local, source):
    """A complete ngspice batch deck: cell definitions, every instance, the
    measurements. instances: list of (name, subckt text)."""
    design, lib = DESIGN, LIB
    if local:
        import os
        root = Path(os.environ.get("CIEL_ROOT", Path.home() / ".ciel"))
        pin = json.loads(Path("sim/pdk.json").read_text())["open_pdks_revision"]
        design = f"{root}/ciel/gf180mcu/versions/{pin}/{PDK}/libs.tech/ngspice/design.ngspice"
        lib = f"{root}/ciel/gf180mcu/versions/{pin}/{PDK}/libs.tech/ngspice/sm141064.ngspice"
    out = []
    if source is not None:
        out.append(source.deck_stamp(unit))
    out += [f".include {design}", f".lib {lib} {process}", f".temp {temp_c}",
           "Vdmy dmy 0 0", "Rdmy dmy 0 1k", "", cells(), ""]
    for name, text in instances:
        out += [text, f"X_{name} n_{name} a_{name}", f"Rn_{name} n_{name} 0 1G", ""]
    out += ["", ".dc Vdmy 0 1 1"]
    for name, inst in instances:
        fuse = re.search(r"rf=(\d+)", inst).group(1)
        out.append(measurements(name, fuse, f"x_{name}", routed="Rroute " not in inst))
    out += [".end", ""]
    body = "\n".join(out)
    # ngspice echoes its first input line as "Circuit:" in batch stdout.
    # The body includes the portable stimulus, unit ID and extraction stamp.
    identity = hashlib.sha256(body.encode()).hexdigest()
    return unit, f"* {title} | {unit} {identity}\n{body}"


def net_of(network, addr, corner):
    return network.data["networks"][corner][addr]["reduced_edge_ohm"]


def survey_deck(network, corner, body, col, local):
    inst = []
    for row in range(32):
        addr = f"{row},{col}"
        name = f"r{row}c{col}"
        inst.append((name, address(name, net_of(network, addr, corner), body, "local",
                                   BINDING["vdd33"], BINDING["vprog"], BINDING["fuse_ohm"], W_SELECT)))
    return deck(f"all_{corner}_{body}_c{col}", f"all addresses column {col}, {corner}, {body}-tied bodies",
                BINDING["process"], BINDING["temp_c"], inst, local, network)


def build_all(network, local):
    """The binding stimulus for all addresses, one deck per column, corner and body."""
    return [survey_deck(network, corner, body, col, local)
            for corner, body, col in product(CORNERS, BODIES, range(8))]


def pvt_deck(network, addr, corner, body, process, temp, local):
    row, col = addr.split(",")
    edges = net_of(network, addr, corner)
    inst = []
    for name, (vdd, vprog, fuse) in PVT_STIMULI.items():
        inst.append((name, address(name, edges, body, "local", vdd, vprog, fuse, W_SELECT)))
    return deck(f"pvt_{corner}_{body}_{process}_{temp}_r{row}c{col}",
                f"PVT grid {addr}, {corner}, {body}", process, temp, inst, local, network)


def build_pvt(networks, selection, local):
    """The 135-point PVT/fuse grid at each pair's survey minimum."""
    decks = []
    for corner, body in product(CORNERS, BODIES):
        addr = selection[f"{corner}_{body}"]
        decks.extend(pvt_deck(networks[addr], addr, corner, body, process, temp, local)
                     for process, temp in product(PVT_PROCESS, PVT_TEMP_C))
    return decks


def build_controls(network, addr, local):
    """At the reference address and binding stimulus: the ideal-supply control next
    to the local-tap case for every corner and body connection, and the 4 um
    select negative control."""
    inst = []
    for corner in CORNERS:
        for body in BODIES:
            for supply in SUPPLIES:
                name = f"{corner}_{body}_{supply}"
                inst.append((name, address(name, net_of(network, addr, corner), body,
                                          supply, BINDING["vdd33"], BINDING["vprog"], BINDING["fuse_ohm"],
                                          W_SELECT)))
            name = f"{corner}_{body}_local_w4"
            inst.append((name, address(name, net_of(network, addr, corner), body, "local",
                                       BINDING["vdd33"], BINDING["vprog"], BINDING["fuse_ohm"], W_CONTROL)))
    return [deck("controls", f"driver-supply and select-width controls at {addr}", "ss", 125, inst, local, network)]


def build_schematic(local, network=None):
    """The November 23 schematic control through the same bench: the archived
    circuit with its lumped 20 ohm route and ideal driver supplies."""
    name = "route20"
    inst = [(name, address(name, {}, "source", "ideal", BINDING["vdd33"], BINDING["vprog"],
                           BINDING["fuse_ohm"], W_SELECT, control="route20"))]
    return [deck("schematic20", "schematic control: 20 ohm lumped route", "ss", 125, inst, local, network)]


MEMBER_DECKS = 4      # decks per batch member: small jobs fit the fleet's
DECK_TIMEOUT_S = 300  # shared vCPU budget (#407); a 32-address deck takes ~1 min
# A nonempty request creates a unit-local .spiceinit, shadowing the worker's
# home file. Its echo in stdout confirms ngspice actually read that file.
INIT_MARKER = "routed-program-current default ngspice settings"
NGSPICE_INIT = [f"echo {INIT_MARKER}"]


def pdk_stamp(revision):
    """klt sources-sha256 uses the normalized open_pdks SOURCES text."""
    return hashlib.sha256(f"open_pdks {revision}".encode()).hexdigest()


def write_request(decks, out, stem):
    """Write the decks and one deck-list request per MEMBER_DECKS decks beside
    them (<stem>.partNN.request.json): returns the member request paths."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    entries = []
    for deck_id, text in decks:
        path = out / f"{deck_id}.spice"
        path.write_text(text)
        entries.append({"id": deck_id, "deck": path.name, "timeout_s": DECK_TIMEOUT_S})
    members = []
    for n, start in enumerate(range(0, len(entries), MEMBER_DECKS)):
        request = {"backend": "batch",
                   "models": {"pdk": PDK, "pdk_expect": {"stamp_sha256": pdk_stamp(PDK_REVISION)}},
                   "decks": entries[start:start + MEMBER_DECKS],
                   "options": {"timeout_s": DECK_TIMEOUT_S, "max_workers": 2, "require_pdk_match": True,
                               "ngspice_init": NGSPICE_INIT},
                   "batch": {"capacity_wait_s": 600}}
        member = out / f"{stem}.part{n:02d}.request.json"
        member.write_text(json.dumps(request, indent=1) + "\n")
        members.append(member)
    return members


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--networks", help="all-address extraction (mode all)")
    ap.add_argument("--worst", help="single-address extraction for the controls (mode address)")
    ap.add_argument("--worst-address", help="check the control address against the extraction")
    ap.add_argument("--selection", help="survey winners from summarize.py --select")
    ap.add_argument("--out", required=True)
    ap.add_argument("--local", action="store_true", help="absolute PDK paths on this host")
    ap.add_argument("--only", choices=["all", "pvt", "controls", "schematic"], action="append")
    args = ap.parse_args(argv)
    out = Path(args.out)
    groups = args.only or (["all", "controls"] if args.networks else ["controls"])
    for key in groups:
        if key == "all":
            if not args.networks:
                ap.error("all requires --networks")
            decks = build_all(Extraction.read(args.networks), args.local)
        elif key == "pvt":
            if not args.selection or not args.networks:
                ap.error("pvt requires the measured --selection and --networks")
            selection = json.loads(Path(args.selection).read_text())
            if selection.keys() != {f"{c}_{b}" for c in CORNERS for b in BODIES}:
                ap.error("selection requires one measured address per interconnect corner and body")
            survey = Extraction.read(args.networks).data
            networks = {}
            for addr in sorted(set(selection.values())):
                network = Extraction.read(out / "networks" / f"refined-{addr}.json")
                if (network.data["mode"] != "address" or network.data["sha256"] != survey["sha256"]
                        or network.data["address"] != list(map(int, addr.split(",")))):
                    ap.error(f"refined network for {addr} does not match the survey")
                networks[addr] = network
            decks = build_pvt(networks, selection, args.local)
        elif key == "controls":
            if not args.worst:
                ap.error("controls require --worst")
            control = Extraction.read(args.worst)
            addr = ",".join(map(str, control.data["address"]))
            if args.worst_address and args.worst_address != addr:
                ap.error("control address does not match --worst")
            decks = build_controls(control, addr, args.local) + build_schematic(args.local, control)
        else:
            decks = build_schematic(args.local)
        members = write_request(decks, out / key, f"{key}.decks")
        print(f"{key}: {len(decks)} decks in {len(members)} batch members -> {members[0].parent}")


if __name__ == "__main__":
    main()
