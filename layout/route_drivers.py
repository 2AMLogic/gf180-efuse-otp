#!/usr/bin/env python3
"""efuse_rowdrv / efuse_coldrv routing, built from efuse_ls and leaf devices.

rowdrv_cell and coldrv_cell draw the driver rows (see layout/README.md,
"efuse_rowdrv / efuse_coldrv routing"). coldrv_cell shares its pin and
channel routing with efuse_comp and efuse_sense (route_sense.py).
efuse_otp_array's top routing (route_array.py) taps the rails at CD_RAIL_Y.
"""

import klayout.db as kdb

from analog_core import DBU_UM, GAP_UM, LS_M2, LS_M3, LS_PAD2, LS_W2, LS_W3N, SUPPLY, gs
from route_ls import _ls_vstrip
from route_sense import _row_channels, _unit_pins

# efuse_coldrv routing (see coldrv_cell and layout/README.md, "efuse_coldrv routing").
CD_RAIL_Y = {"vss": -1.5, "vdd33": -2.22, "vprog": -2.94}  # M2 supply rails below the row
CD_LANE_PITCH = 0.72  # M3 lanes added beside the efuse_ls instance
CD_LS_RAIL_END = 16.0  # east end of efuse_ls's vss rail (ls_cell)


def rowdrv_cell(b, subckt):
    """efuse_rowdrv: the routed efuse_ls instance at the origin; the five
    ports are labels on the instance's own M1 pads (nothing else to draw)."""
    insts = b.netlist[subckt]
    assert [(i["master"], i["nodes"]) for i in insts] == [
        ("efuse_ls", ["row_sel", "wl", "vdd33", "vprog", "vss"])], \
        f"efuse_rowdrv netlist changed: {insts}"
    cell = b.layout.create_cell(subckt)
    cell.insert(kdb.CellInstArray(b.cells["efuse_ls"].cell_index(), kdb.Trans(0, 0)))
    lp = b.ls_ports
    for net, iname, port in (("row_sel", "XMni", "U0_G"), ("wl", "XMn2", "U0_D"),
                             ("vdd33", "XMpi", "TAP_W"), ("vprog", "XMp1", "TAP_S"),
                             ("vss", "XMn1", "TAP_S")):
        b._label(cell, net, lp[iname][port][0], lp[iname][port][1])
    b.cells[subckt] = cell
    return cell


def _coldrv_lane(b, cell, x, y0, y1, land0, land1):
    _ls_vstrip(b, cell, x, y0, y1, LS_W3N, land0=land0, land1=land1)


def coldrv_cell(b, subckt):
    """efuse_coldrv: one routed efuse_ls at the origin and a row of leaf
    devices east of it (Mdrv as m=3 parallel units), all 13 nets drawn.

    Every signal pin gets via1 + an M2 pad + via2 and a vertical M3 lane
    (S lane CD_SHIFT west of its pin, G on it, D CD_SHIFT east, so a
    device's three lanes are 0.59 um apart) up to its net's M2 track in a
    channel above everything; the M3 lanes only meet M2 at their own via2.
    A source whose net is its body net is merged into the guard ring with
    the ls_cell M1 bridge; each ring then leaves at TAP_S, down an M3 lane
    to that supply's M2 rail below the row. efuse_ls is entered through
    shapes it already exposes: `in` by an M3 run west off its in strip,
    `out` by an M3 run east off its out vertical, vdd33 at the west end of
    its M2 stub, vprog by extending its M2 run east, vss by extending its
    rail east.
    """
    insts = b.netlist[subckt]
    cell = b.layout.create_cell(subckt)
    ls, lp = b.cells["efuse_ls"], b.ls_ports
    cell.insert(kdb.CellInstArray(ls.cell_index(), kdb.Trans(0, 0)))
    lsb = b.extent(ls)
    lsr, lst = lsb.right * DBU_UM, lsb.top * DBU_UM
    net_pins, taps = {}, []  # net -> [(lane_x, y0, has_m2_pad)]; [(net, x, y, with_pad)]
    label_at = {}

    # -- efuse_ls attachments
    inn = insts[[i["name"] for i in insts].index("Xls")]["nodes"]
    n_in, n_out, n_vdd, n_vprog, n_vss = inn
    assert (n_vdd, n_vprog, n_vss) == SUPPLY, "efuse_ls supply nets changed"
    gni, gpi = lp["XMni"]["U0_G"], lp["XMpi"]["U0_G"]
    y_in = gpi[1] - 0.3
    x_w = -1.7
    b._box(cell, LS_M3, x_w - LS_W3N / 2, y_in - LS_W3N / 2, gni[0], y_in + LS_W3N / 2)
    net_pins.setdefault(n_in, []).append((x_w, y_in, False))  # M3-to-M3 tie-in: no M2 below
    tw = lp["XMpi"]["TAP_W"]
    taps.append((n_vdd, -0.9, tw[1], False))
    dn2, dp2 = lp["XMn2"]["U0_D"], lp["XMp2"]["U0_D"]
    mx = dp2[0] + 0.06
    x_o = gs(lsr + 1.0)
    x_v = gs(x_o + CD_LANE_PITCH)
    y_out = 14.4
    b._box(cell, LS_M3, mx - LS_W3N / 2, y_out - LS_W3N / 2, x_o + LS_W3N / 2, y_out + LS_W3N / 2)
    net_pins.setdefault(n_out, []).append((x_o, y_out, False))  # M3-to-M3 tie-in: no M2 below
    ts1, ts2 = lp["XMp1"]["TAP_S"], lp["XMp2"]["TAP_S"]
    b._box(cell, LS_M2, ts2[0], ts1[1] - LS_W2 / 2, x_v + LS_PAD2 / 2, ts1[1] + LS_W2 / 2)
    taps.append((n_vprog, x_v, ts1[1], False))

    # -- leaf devices
    units = []  # (iname, inst, child, rep, x)
    x = gs(x_v + CD_LANE_PITCH + 1.5)
    for inst in insts:
        if inst["master"] == "efuse_ls":
            continue
        child = b.leaf(subckt, inst)
        rep = b.reports[f"{subckt}__{inst['name'][1:]}"]
        if inst["name"] == "XMdrv":
            b.add_program_diffusion_contacts(child, rep["ports"])
        for k in range(int(inst["params"].get("m", "1"))):
            units.append((inst["name"], inst, child, rep, x, k))
            x = gs(x + b.extent(child).width() * DBU_UM + GAP_UM + 0.01)
    rail_x = {n: [] for n in SUPPLY}
    mdrv_straps = []
    for iname, inst, child, rep, col, k in units:
        dx, dy = b.place(cell, child, col, 0.0)
        pt = {p["name"]: (gs(dx + p["x_um"]), gs(dy + p["y_um"]), p["width_um"])
              for p in rep["ports"]}
        if iname == "XMdrv":
            mdrv_straps.append((pt["TAP_S"][0], pt["U0_S"][1], pt["U0_D"][1]))
        for net, port in zip(inst["nodes"][:2], ("U0_D", "U0_G")):
            assert net not in SUPPLY, f"{iname}: supply on {port}"
        _unit_pins(b, cell, {"iname": iname, "inst": inst, "pt": pt}, net_pins, taps, label_at)

    # -- tracks above, rails below
    rail_x["vss"].append(CD_LS_RAIL_END - 1.0)  # overlap the efuse_ls rail
    track_y = _row_channels(b, cell, net_pins, taps, rail_x, gs(lst + 1.5),
                            rails=CD_RAIL_Y, lane=_coldrv_lane)
    for net, (lx, ly) in label_at.items():
        b._label(cell, net, lx, ly)
    b.cd_ports = {"net_pins": net_pins, "label_at": label_at,
                  "track_y": track_y, "rail_x": rail_x, "mdrv_straps": mdrv_straps}
    b.cells[subckt] = cell
    return cell
