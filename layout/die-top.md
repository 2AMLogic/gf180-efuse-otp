# 2 × 2 demo variant: die-level assembly (`die_top`)

Die-level assembly of the 2 × 2 eFuse OTP array (`layout/variant-2x2/efuse_otp_array.gds`,
#466), its placed-and-routed 2 × 2 controller (`layout/variant-2x2/efuse_otp_ctrl.gds`,
#467), and the foundry `gf180mcu_fd_io` pad ring for the smallest wafer.space slot
(`0.5 × 0.5`, `1936 × 2531 µm`) from `wafer-space/gf180mcu-project-template` at
`01a69b1d2581e11bb1fa3cdd433ccd70d85929be` (`librelane/slots/slot_0p5x0p5.yaml`).
The wafer.space perimeter is closed (#523): the PDK generator's seal ring in the
reserved 26 µm band, the template's four CoB ID/marker cells, and dummy fill
over the empty core (§ 2, "Seal ring, CoB ID cells and die fill").

> **Scope of pre-silicon claims.** No simulation of fuse programming or of the
> 2 × 2 array's routed program current is claimed here. Every device and metal
> rating below cites its primary PDK/template source, and unverified operating
> targets (A1, A2, A3) are marked as assumptions.

## 1. Regeneration and artifacts

One committed command builds and checks the stream through the pinned `klt`
(`signoff/klt-pin.txt`) and pinned PDK (`sim/pdk.json`,
`open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`). It needs the vendored
wafer.space assets in `layout/wafer-space/` beside the sources. Three of the
reports have another producer than that pin, recorded in each report and in
§ 5.

```sh
./layout/die-top.sh            # regenerate die_top.gds, .sha256, .report.json, .spice
./layout/die-top.sh --verify   # also regenerate the top-level DRC and LVS reports
./layout/die-top.sh --check    # byte-identical GDS/report/spice, every report's hashes
                               # replayed, their verdicts and die digest re-asserted
./layout/die-top.sh --negative-control  # two scratch faults must lose the die-level match
```

| Artifact | Purpose |
|---|---|
| `layout/die_top_pinmap.json` | Machine-readable pin map (11 assigned pads, all 56 ring slots, `vprog`/DV3 rating analysis, §8 status, precheck checklist, seal ring, wafer.space assets and die fill) |
| `layout/gen_die_top.py`, `layout/route_die_top.py` | KLayout assembly, seal ring, ID cells, die fill, pad and macro routing, conductor extraction, the checks of each, and the die-level reference netlist |
| `layout/die-top.sh` | Single-command build, `--verify`, `--check` and `--negative-control` driver |
| `layout/wafer-space/` | Vendored wafer.space assets at the pinned template and precheck revisions: the golden 37/0 mask and the four CoB ID/marker cells, SHA-256 pinned in the pin map |
| `layout/die_top.gds` | Top-level GDSII stream (`die_top`, `0.001 µm` DBU, `0,0 → 1936,2531 µm`) |
| `layout/die_top.gds.sha256` | Sealed die with ID cells, die fill and bond-pad plates, SHA-256 `9d2737ccbdbfdc8e53b677eb9fbb02cf734f058cdb12c0169a605a2756aaf6a3` |
| `layout/die_top.report.json` | Placement, seal ring, ID-cell boxes, pad-mask XOR, bond-pad plates, probed ports by net and metal layer, measured program-trunk sections, and die-fill shape counts and layer densities |
| `layout/die_top.spice` | Populated die-level reference: all 425 instances of `die_top` (423 ring cells, the controller, the array) as pin-only black boxes, wired as the pin map intends (§ 5) |
| `layout/drc-die-top.native.report.json` | Native PDK `gf180mcu.drc` (`decks=all,-density,-antenna`, the `cup` deck included), 0 violations, 27 `EF.*` rules checked |
| `layout/drc-die-top.antenna.report.json` | Native PDK `gf180mcu.drc` (`decks=antenna`), 0 violations |
| `layout/drc-die-top.density.report.json` | Native PDK `gf180mcu.drc` (`decks=density`), 0 findings; klt reports the finding-free deck as `coverage_unknown` (§ 5) |
| `layout/drc-die-top-array.native.report.json` | Native PDK DRC of the array as placed (`top: efuse_otp_array`, recorded in the report; `decks=all`): `clean`, 763 rules checked, the 27 `EF.*` rules among them (producer klayout-tools 0.10.0, not the signoff pin; § 5) |
| `layout/lvs-die-top-ctrl.report.json` | In-die `klt lvs` of `efuse_otp_ctrl` extracted from `die_top.gds`: `match`, `power_connectivity: match` |
| `layout/lvs-die-top.report.json` | Die-level `klt lvs` of `die_top` against `die_top.spice`, every cell abstracted to its in-cell labels: `match`, 0 errors (producer klayout-tools 0.10.0, not the signoff pin; § 5) |
| `layout/lvs-die-top-array.report.json` | Fuse-aware `klt lvs` of the placed array against its netlist: `match`, four fuses compared (candidate producer; § 5) |
| `layout/lvs-die-top-probe.report.json` | Die-level probe through the PDK's own `gf180mcu.lvs` at the pinned klt: a probe, not the compare. It records the four placed eFuses and the die's supply-pin audit (§ 5) |
| `layout/lvs-die-top-power.refusal.json` | Not a report: the pinned klt's verbatim refusal of `options.power_connectivity` on the runset engine, the declaration the power audit asks for (§ 5) |

## 2. Floorplan and placement

- **Slot outline:** `DIE_AREA = [0, 0, 1936, 2531] µm`, `dbu = 0.001 µm`, `PR_bndry (0/0)` drawn at `(0, 0) → (1936, 2531) µm`.
- **Seal ring:** the pinned PDK's own generator fills the 16 µm band inside the `26.0 µm` perimeter margin (`PAD_EDGE_SPACING = 26`), which is also the `GR.2` keep-out (10 µm) from its marker. See "Seal ring, CoB ID cells and die fill" below.
- **Pad ring (`gf180mcu_fd_io`):** 4 corner cells (`gf180mcu_fd_io__cor`, `355 × 355 µm`) + 56 pads (`75 × 350 µm`: 11 South, 17 East, 11 North, 17 West) + 2 breakers + 361 abutted ring fillers (`fill10`, `fill5`, `fill1`, `fillnc`) closing every corner-to-pad and pad-to-pad span to `0.1 µm` using LibreLane's `pad_cfg.tcl` placement (`start_h = 410.5 µm`, `pitch_h = 104.0 µm`; `start_v = 412.0 µm`, `pitch_v = 102.0 µm`). All 56 bondpad openings on layer `(37/0)` match `wafer-space/gf180mcu-precheck`'s `mask_0p5x0p5.gds` with `XOR = 0`. Under every opening `die_top` draws the foundry pad plate's outline on Metal2, Metal3 and Metal4, closing the foundry bond pad's rail slots (§ 5, "Bond-pad slots: CUP.3").
- **Core placement (`CORE_AREA = [442, 442, 1494, 2089] µm`):**
  - `efuse_otp_array` placed at origin `(820.0, 1360.0) µm` → bbox `(799.11, 1238.00) → (1089.42, 1401.84) µm` (`290.31 × 163.84 µm`).
  - `efuse_otp_ctrl` placed at origin `(880.0, 1060.0) µm` → bbox `(880.00, 1060.00) → (1001.43, 1181.43) µm` (`121.43 × 121.43 µm`), leaving a `56.57 µm` routing channel between the controller's north-edge signal pins and the array's south-edge pins and `> 350 µm` clearance to every `CORE_AREA` boundary.
- **Hierarchy hygiene:** Both `layout/variant-2x2/efuse_otp_array.gds` and `layout/variant-2x2/efuse_otp_ctrl.gds` define a subcell named `density_fill`. `layout/gen_die_top.py` renames them to `efuse_otp_array__density_fill` and `efuse_otp_ctrl__density_fill` during import so neither partition's dummy metal merges into the other (un-disambiguated import causes controller fill to overlap `PLFUSE` and violate `EF.18`/`EF.19`).

### Seal ring, CoB ID cells and die fill (#523)

**Seal ring.** LibreLane's `KLayout.SealRing` step instantiates the PDK's `gf180mcu_sealring` PCell at the `DIE_AREA` size through `libs.tech/klayout/tech/scripts/sealring.py`. `layout/gen_die_top.py --write-sealring` places that generator's own edge and corner cells the same way, with the PCell's defaults (`Metal5`, `bonding`), into one cell `sealring` at the origin. The generator then flattens its ring, which turns the contact and via cuts into about 305,000 shapes (19.5 MB); the committed stream keeps them as array instances (7 kB) and the build returns the ring only after every layer XORs empty against `draw_sealring`'s flattened output. What the ring carries, checked against the pin map's `seal_ring.layers` table on every build:

| Layer | Content | Area |
|---|---|---|
| `GUARD_RING_MK` (167/5), `COMP` (22/0), `Pplus` (31/0) | one closed band, 16 µm wide on all four edges with chamfered corners, enclosing `(16, 16) → (1920, 2515) µm` | 141,758 µm² each |
| Glass opening (37/0) | a 9 µm band from 4 to 13 µm from the die edge | 79,736 µm², bbox `(3, 3) → (1933, 2528) µm` |
| `Metal2`, `Metal4` | 0 to 16 µm | 141,758 µm² |
| `Metal1`, `Metal3`, `Metal5` | 1 to 16 µm | 132,950 µm² |
| Contact, `Via1`, `Via2`, `Via3`, `Via4` | the stack that ties the bands together | 66,978 / 55,016 / 64,184 / 55,016 / 64,184 cuts |

The glass opening is the golden mask's perimeter polygon exactly. All recursive 37/0 geometry, the 56 bond openings plus the perimeter, XORs empty against `mask_0p5x0p5.gds` on every build (`check_pad_mask`; the pinned deck only fails on mask openings the die lacks). Removing the ring from a copy leaves all 56 openings and brings back one 79,736 µm² XOR polygon. The ring adds 2.71 % of the die area in Metal1 and 2.89 % in Metal2.

**CoB ID cells.** The template's `librelane/macros/macros_3v3.yaml` places four cells; the pinned precheck's `scripts/klayout/generate_id.py --cob` requires each instantiated exactly once at a named bounding box and then replaces its content from `--id`. The die instantiates the template's placeholder cells from `layout/wafer-space/`. **Open item:** no wafer.space slot or ID is assigned as of 2026-12-05, so the qrcode, shuttle and project ID cells hold placeholder content (`generate_id.py` defaults to `FFFFFFFF`) and must be regenerated once an ID is assigned (§ 7; tracked on #525). A LEF/DEF location is the lower-left corner of the oriented macro, so orientation `E` is 90° counter-clockwise with the cell origin at the box's lower-right corner. `check_id_cells` replays the precheck's assertions on every build.

| Cell | Template instance, location (µm), orientation | Required box (µm) |
|---|---|---|
| `gf180mcu_ws_ip__qrcode_id` | `qrcode_id`, `(26, 26)`, N | `(26, 26) → (168.8, 168.8)` |
| `gf180mcu_ws_ip__shuttle_id` | `shuttle_id`, `(26, 175.6)`, E | `(26, 175.6) → (85.5, 371.1)` |
| `gf180mcu_ws_ip__project_id` | `project_id`, `(175.6, 26)`, N | `(175.6, 26) → (371.1, 85.5)` |
| `gf180mcu_ws_ip__marker` | `marker`, `$DIE_AREA − (245 + 36)` = `(1655, 2250)`, N | `(1655, 2250) → (1900, 2495)` |

**Die fill.** One cell, `die_top__density_fill`, over the slot's `CORE_AREA` and nowhere else: the pad ring, seal ring and ID cells are untouched, and the fill keeps 6 µm from each macro's bounding box because both macros carry their own fill. It draws only what the routed die leaves short of `density.rb`'s global floors, with `fill_partitions`' pattern and rule-derived keep-outs plus the 6 µm fuse keep-out: COMP dummy (22/4) with a Poly2 dummy (30/4) square over each COMP square (6 µm at 8 µm pitch, cover 6.6 µm, `DPF.1`), and Metal1 (34/4) and Metal2 (36/4) dummy (6 µm at 7 µm, then 3 µm at 4 µm; Metal2 also 2 µm at 3 µm). Circuit metal keeps `DM.n.3`'s 2 µm on its own layer, which also holds every square off the vias that metal encloses, so no fill shape can land on a net. Metal3 to Metal5 need none: they already clear 30 %.

| Layer (`density.rb` rule) | Before fill, drawn and macro fill | Die fill | Total |
|---|---|---|---|
| COMP (`DCF.1b` ≥ 25 %, `DCF.1d` ≤ 70 %) | 27.52 % + 0.45 % | 18.71 % | 46.68 % |
| Poly2 (`PL.8` ≥ 14 %) | 10.44 % + 0.51 % | 22.64 % | 33.59 % |
| Metal1 (`M1.4` ≥ 30 %) | 28.36 % + 0.62 % | 24.80 % | 53.79 % |
| Metal2 (`M2.4` ≥ 30 %) | 30.43 % + 0.59 % | 24.14 % | 55.16 % |
| Metal3, Metal4, Metal5 (`M3.4`, `M4.4`, `M5.4` ≥ 30 %) | 47.54 %, 46.09 %, 45.36 % | none | unchanged |

The die fill holds 25,470 COMP, 25,470 Poly2, 33,784 Metal1 and 34,206 Metal2 shapes. Without it the sealed die still misses `M1.4` (28.99 %) and `PL.8` (10.95 %), while the seal ring and the bond-pad plates carry Metal2 to 31.02 %; without ring and fill it misses `M1.4`, `M2.4` and `PL.8`, the three baseline categories. `check_die_density` measures the deck's ratios on every build and refuses a layer outside its bounds.

## 3. Pad list and pin map (11 assigned pads on the 56-pad ring)

Full machine-readable table (including all 56 ring slots): `layout/die_top_pinmap.json`.

| # | Die Net | Group | Dir | Ring Slot (`slot_0p5x0p5.yaml`) | Edge[idx] | Pad Cell | Core Targets / Notes |
|---|---|---|---|---|---|---|---|
| 1 | `clk` | control | in | `clk_pad` | South[0] | `gf180mcu_fd_io__in_s` | `efuse_otp_ctrl/clk`, `efuse_otp_array/clk` (10 MHz, 0006; `PU=PD=VSS`) |
| 2 | `rst` | control | in | `rst_n_pad` | South[1] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/rst` (active-high in RTL; template slot named `rst_n_pad`, no inverter inserted) |
| 3 | `vss` | supply | inout | `dvss_pads[0].pad` | South[2] | `gf180mcu_fd_io__dvss` | `efuse_otp_ctrl/VSS`, `efuse_otp_array/vss`; shared via ring with `dvss_pads[1..2]`, `vss_pads[0]` |
| 4 | `vdd33` | supply | inout | `dvdd_pads[0].pad` | South[3] | `gf180mcu_fd_io__dvdd` | `efuse_otp_ctrl/VDD`, `efuse_otp_array/vdd33`; shared via ring with `dvdd_pads[1..2]`, `vdd_pads[0]` (3.3 V ±10%) |
| 5 | `dout` | output | out | `bidir[0].pad` | South[4] | `gf180mcu_fd_io__bi_24t` | `efuse_otp_ctrl/dout` (`OE=VDD`, `IE=CS=SL=PU=PD=VSS`) |
| 6 | `busy` | output | out | `bidir[1].pad` | South[5] | `gf180mcu_fd_io__bi_24t` | `efuse_otp_ctrl/busy` (`OE=VDD`, `IE=CS=SL=PU=PD=VSS`) |
| 7 | `vprog` | supply | inout | `analog[0].pad` | North[5] | `gf180mcu_fd_io__dvdd` | Isolated DVDD bond, 5.0 V ±10%. Dedicated Metal4 trunk to the array program bus. |
| 8 | `rd_en` | control | in | `inputs[3].pad` | West[11] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/rd_en` (`PU=PD=VSS`) |
| 9 | `prog_en` | control | in | `inputs[2].pad` | West[12] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/prog_en` (`PU=PD=VSS`) |
| 10 | `addr[1]` | address | in | `inputs[1].pad` | West[15] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/addr[1]` (`row = addr / 2`, `PU=PD=VSS`) |
| 11 | `addr[0]` | address | in | `inputs[0].pad` | West[16] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/addr[0]` (`col = addr % 2`, `PU=PD=VSS`) |

The remaining 6 power/ground pads (`dvss_pads[1..2]`, `vss_pads[0]`, `dvdd_pads[1..2]`, `vdd_pads[0]`) share the continuous ring rails; the remaining 39 signal pads (`bidir[2..37]`, `analog[1..3]`) stay placed in the default CoB ring slots and are unused.

### Routed signals and supplies

Each external signal meets its IO cell at the Metal2 core port. Metal2 pad escapes and Metal4 tracks carry the eight signals to the controller's north edge. The clock track also feeds the array. Seven internal tracks connect the indexed row and column selects, program strobe, sense enable and array sense output. The sense output lands on the controller's `sense_in`. Metal5 drops contact existing array conductors above the device metal. The assembly removes macro dummy-metal tiles within the 2 µm DM.n.3 clearance of new same-layer routes.

Separate Metal3 rings carry `vss` (16 µm wide) and `vdd33` (6 µm wide). Each takes six Metal2 feeds from its south supply pad. Metal5 straps reach the controller supply ports and Metal4 straps reach the array supply buses. The assigned input pads have PU and PD tied low. The output pads have OE tied high and IE, CS, SL, PU and PD tied low.

The generator reopens the GDS and extracts connectivity from Metal1–Metal5 and Via1–Via4 polygons. It uses the placed pin texts to locate the probe points and Metal5 at the center of each supply bond opening to identify its rail. The routing report gives all 69 endpoint coordinates across 18 distinct nets, including the array's Metal1 pins, the controller's Metal2/Metal5 pins, and the shared supply bonds. The regression deletes the array clock drop while preserving the pad-to-controller connection and separately bridges the program and logic buses. Each change fails its corresponding check.

## 4. `vprog` 5 V path and DV3 / A2 rating check

### Operating targets (assumptions)
- **A1 (assumption, no PDK source):** `vprog = 5.0 V ±10%` (`4.5–5.5 V`), `spec/efuse-otp.md` §2.
- **A2 (assumption, no PDK source):** `I_prog ≥ 10 mA` during the programming pulse, `spec/efuse-otp.md` §2.
- **A3 (assumption, no PDK source):** pulse width `1–100 µs` (default `10 µs`), `spec/efuse-otp.md` §2.

### Baseline failure on the original shared ring
Reading `gf180mcu_fd_io__asig_5p0` directly from the pinned PDK (`open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`, `libs.ref/gf180mcu_fd_io/cdl/gf180mcu_fd_io.cdl` and `spice/gf180mcu_fd_io.spice`):

```spice
.SUBCKT gf180mcu_fd_io__asig_5p0 ASIG5V DVDD DVSS VDD VSS
D0 DVSS DVDD diode_nd2ps_06v0 m=4.0 AREA=40e-12 PJ=82e-6
C1 DVDD DVSS $[cap_nmos_06v0] m=36.0 l=15e-6 w=15e-6
D2 DVSS ASIG5V diode_nd2ps_06v0 m=4.0 AREA=150e-12 PJ=106e-6
D3 ASIG5V DVDD diode_pd2nw_06v0 m=4.0 AREA=150e-12 PJ=106e-6
.ENDS
```

1. **ESD diode `D3` clamps `ASIG5V` to `DVDD`.** `D3` (`diode_pd2nw_06v0`, `m=4`, `AREA=150e-12 m²`, `PJ=106e-6 m`) has its anode on `ASIG5V` and cathode on `DVDD`. From `libs.tech/ngspice/sm141064.ngspice`, `diode_pd2nw_06v0` has `bv = 10.5 V`, `pb = 0.76836 V`, `n = 1.0058`, and `rs = 2.0e-10 Ω·m²` (giving `R_s ≈ 0.333 Ω` across `m=4 × 150 µm²`).
2. **Single-domain foundry ring.** In `gf180mcu_fd_io`, `VDD` and `DVDD` are shorted into a single ring domain (`wafer-space/gf180mcu-project-template` `src/chip_top.sv`: `assign VDD = DVDD`). With the core and ring at `vdd33 = 3.3 V ±10%` (`2.97–3.63 V`) and `vprog = 5.0 V ±10%` (`4.50–5.50 V`), the forward bias across `D3` is `V(ASIG5V) − V(DVDD) = +0.87 V` (least severe: `4.50 − 3.63 V`) to `+2.53 V` (worst case: `5.50 − 2.97 V`).
3. **Result:** Across **every** supply corner, `D3` forward-biases past turn-on (`~0.7–0.8 V`), clamping `vprog` near `DVDD + 0.8 V` and dumping large current into the 3.3 V `DVDD`/`VDD` rail. **The 3.3 V logic supply and 5 V `vprog` cannot share one `gf180mcu_fd_io` ring domain.**

### Placed North[5] island and ESD return

The power pad `gf180mcu_fd_io__dvdd` bonds its Metal5 opening directly to DVDD. Its three SPICE pins are DVDD, DVSS and VSS. The VDD-position stripes on this power pad also belong to DVDD. The west `brk2` spans x = 928.5–930.5 µm and the east `brk5` spans x = 1005.5–1010.5 µm. Each abuts the R180 pad. Ordinary fillers occupy the remaining 27 and 24 µm outside the island. Both breakers declare only VSS in the pinned IO CDL and SPICE.

At the midpoint of each placed breaker the only M3, M4 and M5 buses are the two VSS stripes at die y = 2180–2187 and 2252–2259 µm. The DVDD, VDD and DVSS stripes terminate. The local Metal5 strap at (989.5, 2258)–(1001.5, 2261) µm connects island DVSS to VSS. The generator extracts M1 through M5 with all four via layers, ignoring labels. It probes three distinct nets:

| Bond probe in µm | Other conductors on the extracted net |
|---|---|
| North[5] program (968, 2475) | Island DVDD, local VDD-position stripe and core-facing DVDD Metal2 exit |
| North[2] ground (656, 2475) | Island clamp DVSS and both VSS buses on each side of the island |
| North[3] logic supply (760, 2475) | DVDD and VDD of both neighboring pads, North[4] and North[6] |

For a positive discharge the path is the program bond → X17 drain → X17 source (DVSS) → strap → VSS → North[2] ground bond. D20 provides the reverse-polarity path. The power pad already supplies the DVSS-referenced clamp and trigger, so this island adds no second clamp. Removing the strap from a copy of the placed GDS opens the return. Replacing `brk5` with `fill5` fails the isolation check on 42/0. Pulse current, return impedance and die-level ESD withstand remain unqualified.

### DC operating points and island device stress

The bench uses the generated island subcircuit and the unmodified pinned foundry device models at typical process, 25 °C, with unloaded ideal supplies. The two external logic rails share the North[3] net, so their combined island contribution is measured at V33. Reproduce the sweep with ngspice 42 from the repository root:

```sh
. sim/lib/pdk_env.sh
bench="$PWD/layout/vprog-island.cir"
(cd "$PDK_VARIANT_DIR/libs.tech/ngspice" && ngspice -n -b "$bench")
```

| vprog (V) | vdd33 (V) | Original D3 A−K (V) | Island D20 A−K (V) | X17 gate (nV) | Current supplied to island (pA) | Current into 3.3 V rails (A) |
|---:|---:|---:|---:|---:|---:|---:|
| 4.50 | 2.97 | +1.53 | −4.50 | 1.32 | 102.95 | 0 |
| 4.50 | 3.63 | +0.87 | −4.50 | 1.32 | 102.95 | 0 |
| 5.50 | 2.97 | +2.53 | −5.50 | 1.45 | 137.10 | 0 |
| 5.50 | 3.63 | +1.87 | −5.50 | 1.45 | 137.10 | 0 |

At 5.50 V the trigger node n8 and inverter node n6 are at 5.50 V to the displayed precision, n7 is at 3.38 nV, and the clamp is off. D20 connects from ground to the program rail. No island diode terminates on either 3.3 V rail. The following bounds cover all devices in the foundry island reference at both 5.50 V supply combinations. The single-pin breakers contain no SPICE devices.

| Devices | Worst DC stress at 5.50 V | Comparison |
|---|---|---|
| X0–X2 PFETs, X16–X19 NFETs | ≤5.500 V between any two terminals, rounded to 1 mV. X17 has 5.50 V drain-to-source and 1.45 nV gate-to-source. | All use 06v0 models. GF180MCU DRM §14.1.2 gives 6 V nominal for the 6 V option. §14.1.4.2 gives 6 V maximum DC gate-to-node stress. |
| X3, X21 MOS capacitors | 5.500 V across the 06v0 oxide | Below the same 6 V thick-oxide DC limit. |
| D20 and MOS body junctions | Up to 5.50 V reverse bias | The 6 V N+/P− and P+/N− junctions have a specified minimum breakdown magnitude of 8.5 V. D20's typical `diode_nd2ps_06v0` model has BV = 11 V. |
| X4–X15 unsalicided P+ poly resistors | All terminals follow DVDD to within 0.03 nV. Largest end-to-end drop <0.004 nV. | Across ~30 kΩ this is below 1 fA, well below the PL.10 limit of 1 mA/µm at width 0.8 µm. |

Sources for these comparisons are the [GF180MCU operating limits](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_1.html), [electrical specification §5.5](https://gf180mcu-pdk.readthedocs.io/en/latest/analog/spice/elec_specs/elec_specs_5_5.html) and [Poly2 rule PL.10](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_07_08.html).

### Pad current capacity versus A2

The North[5] DVDD pad connects through all six Metal2 exits to a common header. Stacked Via2 and Via3 banks take the program net to Metal4. The trunk passes east of the array and enters its 24 µm Metal4 program bus. The following measurements come from the generated GDS. The comparison uses the 125 °C unidirectional limits of 0.67 mA/µm for Metal2–Metal4 and 0.18 mA per via cut. [GF180MCU electromigration rules](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_2.html)

| Section | Measured geometry | DC limit |
|---|---|---:|
| Foundry Metal5 bond port | 60 µm at 1.21 mA/µm | 72.6 mA |
| Six Metal2 exits in parallel | 2 × 9.5 µm + 4 × 10.25 µm | 40.2 mA aggregate |
| Metal2 header and Metal4 trunk through its junction with the array bus | 18 µm minimum on each | 12.06 mA |
| Intermediate Metal3 landing | 16.5 × 16.5 µm | 11.055 mA across its width |
| Via2 and Via3 | 26 × 26 cuts on each level | 121.68 mA per bank with equal sharing |

The width check merges the streamed trunk with the placed array's Metal4 program bus. A shifted tap with a 1 µm shared edge still passes connectivity, but its 0.67 mA rating fails the 10 mA target. On the routed die the Metal3 landing sets the smallest calculated metal limit, 1.055 mA above target. Delivered fuse current still depends on the pad, internal array resistance and pulse conditions.

### On-die program-path device ratings (`layout/variant-2x2/efuse_otp_array.report.json`)
| Device | Model | Sizing | Rating vs A1 (`≤ 5.5 V`) | Source |
|---|---|---|---|---|
| `efuse_coldrv__Mdrv` | `pfet_06v0` | `W=100 µm × m=3`, `L=0.55 µm` | 6.0 V thick-oxide: OK | PDK `sm141064.ngspice`, array report |
| `efuse_bitcell__Xsel` | `nfet_06v0` | `W=60 µm` (6×10 µm), `L=0.70 µm` | 6.0 V thick-oxide: OK | PDK `sm141064.ngspice`, array report |
| `efuse_ls` HV stage | `nfet_06v0`, `pfet_06v0` | `Mn1/2 W=4 µm`, `Mp1/2 W=1 µm` | 6.0 V thick-oxide: OK | PDK `sm141064.ngspice`, array report |
| Sense isolation (`Mrs`, `Msw`, `Msel`) | `nfet_06v0` | `W=4 µm` / `W=60 µm`, `L=0.70 µm` | 6.0 V thick-oxide: OK | PDK `sm141064.ngspice`, array report |
| `efuse_bitcell__Xf` | `efuse` primitive | `PLFUSE 0.18 × 1.26 µm` | **Assumption** (no PDK blow-current/voltage spec) | PDK `efuse.gds`; `CLAUDE.md` |

## 5. Top-level DRC and LVS results (and `klayout-tools` findings)

Layout DRC and LVS read geometry. They have no PVT corner and claim none. Every report in this section names the same stream, `layout/die_top.gds` SHA-256 `9d2737cc…`, and `layout/die-top.sh --check` fails if the input digest any of them records is another. `scripts/ci/check_report_inputs.py` gates the same digest in CI.

| Check | Producer | Report | Verdict | Notes |
|---|---|---|---|---|
| Native DRC (geometry + `EF.*` + `CUP.*`) | klt 0.9.2 (pin) | `layout/drc-die-top.native.report.json` | **`clean`** (0 violations) | All **27 `EF.*` rules** (`EF.01`..`EF.22b`) verified checked, together with the seal ring's `GR.1`..`GR.11`, the dummy-metal `DM1.2b`..`DM5.8`, the dummy COMP and Poly2 `DCF.*`/`DPF.*` rules, the `ndmy`/`pmndmy` grid rules the ID cells fall under and the circuit-under-pad rules `CUP.2`/`CUP.3` (below) |
| Native Antenna | klt 0.9.2 (pin) | `layout/drc-die-top.antenna.report.json` | **`clean`** (0 violations) | 24 antenna categories checked |
| Native Density | klt 0.9.2 (pin) | `layout/drc-die-top.density.report.json` | **0 findings** (`coverage_unknown`) | klt cannot report this deck `clean` (gap 4 below). `layout/die-top.sh --verify` gates the run on zero findings after a negative control: the same stream without seal ring and die fill draws `M1.4`, `M2.4` and `PL.8`. |
| In-die Controller LVS | klt 0.9.2 (pin) | `layout/lvs-die-top-ctrl.report.json` | **`match`** (`power: match`) | Verifies the placed controller inside `die_top.gds` against `efuse_otp_ctrl.asbuilt.v` |
| **Die-level LVS** | klt 0.10.0 (not the pin) | `layout/lvs-die-top.report.json` | **`match`** (0 errors) | 425 black-box instances against `layout/die_top.spice`; every pin of every cell compared, supplies included. `power_connectivity: unchecked` for this reference form (below) |
| **Placed-array DRC** | klt 0.10.0 (not the pin) | `layout/drc-die-top-array.native.report.json` | **`clean`** (0 violations) | The report names the cell it checked (`top: efuse_otp_array`), `decks=all`: the standalone baseline's 763 rules, none skipped, the same 27 `EF.*` rules |
| **Placed-array LVS** | klt `0.9.3.dev5717+g25da22a11805` (candidate) | `layout/lvs-die-top-array.report.json` | **`match`** (0 errors) | 53 nets and 84 devices paired, 4 layout and 4 reference fuses, against `design/variant-2x2/efuse_otp_array.spice` |
| Die-level runset probe | klt 0.9.2 (pin) | `layout/lvs-die-top-probe.report.json` | `mismatch` (a probe) | The PDK runset recognizes the 4 placed eFuses; its supply-pin walk records the two `DVDD` nets (below) |
| Power-audit declaration | klt 0.9.2 (pin) | `layout/lvs-die-top-power.refusal.json` | refused (exit 1) | The probe's request with `options.power_connectivity.expected_nets`: the runset engine takes no such option (below) |

### Bond-pad slots: CUP.3 (#536)

**What the rule checks.** `rule_decks/cup.rb` of the pinned deck (lines 48–51): for each metal level, the drawn metal that interacts with `pad` and not with `guard_ring_mk`, then `notch(1.um)` on it, and every notch edge pair that still interacts with `pad` is a `CUP.3` marker. Metal carrying a bond opening may have no slot narrower than 1 µm, and metal under a `guard_ring_mk` is the rule's only exemption. `CUP.2`, the 1 µm width check on the same metal (lines 43–46), fired neither before the change nor after.

**Cause: the foundry cell itself.** Every marker sits inside `Bondpad_5LM`, the bond pad that each of the six pad cells of `gf180mcu_fd_io` instantiates. The cell is a solid Metal5 plate (81/0, `(-2, 0) → (66, 65.325) µm` in its own coordinates) over Metal2, Metal3 and Metal4 drawn as rails: 1.7 µm stripes on a 2 µm pitch, so 0.3 µm slots, under the 60 × 60 µm `pad` opening (37/0) at `(2, 2) → (62, 62) µm`. Under the opening each of the three metals leaves 29 open pieces narrower than 1 µm: 28 of 0.3 µm between stripes and one of 0.96 µm to the last rail. The 1.34 µm gap to the first rail passes the rule. The foundry cells carry no `167/5`. No die-level metal of this design lay under any opening before the change, and the library file alone draws the same markers: `libs.ref/gf180mcu_fd_io/gds/gf180mcu_fd_io.gds` (SHA-256 `74c7932a…`), top `gf180mcu_fd_io__bi_24t`, `decks=cup`: 87 markers, 29 per metal.

**Baseline.** Build base `00571531f1aa`, `layout/die_top.gds` SHA-256 `a387541597fe…`, KLayout 0.30.12, deck SHA-256 `e7c7d259…` (open_pdks `f6eeac7d…`), measured 2026-12-06:

```sh
klayout -b -r "$PDK_ROOT/gf180mcuC/libs.tech/klayout/tech/drc/gf180mcu.drc" \
  -rd input="$PWD/layout/die_top.gds" -rd report="$PWD/check.lyrdb" \
  -rd topcell=die_top -rd variant=gf180mcuC -rd decks=cup \
  -rd threads=1 -rd workers=2 -rd run_mode=deep
```

| Run mode | Metal2 | Metal3 | Metal4 | Total |
|---|---:|---:|---:|---:|
| `deep`, the command above | 377 | 29 | 29 | **435** |
| `flat` | 1624 | 1624 | 1624 | 4872 |

`flat` is the geometric count: 56 pads × 29 slots × 3 metals. `deep` counts one item per cell context, not per placed instance, and attributes them 261 to `die_top`, 29 to each of `gf180mcu_fd_io__bi_24t`, `__asig_5p0`, `__in_c` and `__in_s`, and 58 to `Bondpad_5LM` (Metal3 and Metal4), whatever each cell's instance count. The per-metal counts come from the same deck run with `cup.rb`'s category suffixed per level in a scratch copy; the shipped deck merges the levels into `CUP.3`.

**Fix: the die closes the slots; the pad cells stay as released.** Under each of the 56 bond openings `layout/gen_die_top.py` (`add_pad_plates`) draws the foundry plate's outline, `68 × 65.325 µm`, on Metal2, Metal3 and Metal4 in `die_top`: 168 boxes. Each lies inside its pad cell and is the bounding box of the foundry metal it closes, so no metal moves outside the outline the pad already had on that layer. The plate is solid over its opening and at least 1 µm around it, so no edge a `CUP.3` marker needs is left under any opening. `check_pad_plates` asserts this on the streamed GDS at every build (each pad solid on all three metals, the plate drawn by the die itself, the same 29 foundry slots under every pad) and records it as `pad_plates` in `layout/die_top.report.json`. The plates add 0.73 % of the die area to each of the three metals (§ 2).

**Evidence on the repaired die** (`layout/die_top.gds` SHA-256 `9d2737cc…`):

| Check | Result |
|---|---|
| `layout/drc-die-top.native.report.json`, `decks=all,-density,-antenna` | `clean`, 0 violations, 739 rules checked: the previous 737 plus `CUP.2` and `CUP.3` |
| CUP negative control, `layout/die-top.sh --verify` step 1b | A scratch copy without its 168 plates is refused by `check_pad_plates`, and the `cup` deck on it draws `CUP.3` 435 times, the baseline count |
| Publish selection `all`: the command above with `-rd decks=all`, one run | `DRC RESULT: SUCCESS (0 violations)`; `CUP.3`, `M1.4`, `M2.4` and `PL.8`: 0 each |
| Density negative control, unchanged | The stream without seal ring and die fill still draws `M1.4`, `M2.4` and `PL.8` |
| `layout/test_die_top.py` `PadPlateTests` | The 29 slots per metal in every pad cell as committed, the solid plates and the report, and the refusal of an unplated pad, whether it keeps its slots or is plated inside the foundry cell |

### Die-level LVS against the populated reference (#524)

**The reference.** `write_top_spice` derives `layout/die_top.spice` from `layout/die_top_pinmap.json` alone; it reads no GDS, so a wiring fault in the stream cannot write itself into the reference. It instantiates everything the assembler places: the 423 ring cells (56 pads, 2 breakers, 361 fillers and 4 corners, enumerated by the assembler's own placement arithmetic), the controller (its as-built ports and its `VDD`/`VSS`) and the array (its netlist header and the five internal nodes it labels: `bl[0]`, `bl[1]`, `wl[0]`, `wl[1]`, `sbl`). Every cell is a pin-only stub carrying the foundry library's own pin order, wired pin by pin as the pin map intends:

- An assigned signal reaches its pad's bond (`PAD`) as `<net>_bond` and its core pin and macro pins as `<net>`. Each input pad's `PU` and `PD` are on `vss`; each output pad has `OE` on `vdd33` and `IE`, `CS`, `SL`, `PU` and `PD` on `vss`.
- Every ring cell's `DVDD` and `VDD` are on `vdd33`, its `DVSS` and `VSS` on `vss`, with one exception: the North[5] DVDD pad, the 5 V island, has `DVDD` on `vprog`.
- The 39 unused signal pads keep their signal pins open, each on a net of its own, as do the output pads' `Y` and the array's five labelled internal nodes.
- `die_top` has no ports: the die draws no top-level label, so its terminals are the `PAD` pins of its pad cells.

**The IO-cell abstraction.** The compare abstracts every cell the die instantiates (`layout.abstract_cells`: `gf180mcu_fd_io__*`, `efuse_otp_ctrl`, `efuse_otp_array`). A cell's device layers are erased, its metal stays so that the die's wiring reaches its pins, and its pins are its in-cell labels, which for the IO library are exactly the foundry pin lists. The pad cells are therefore not compared against their CDL (gap 3 below); their pins and everything the die wires to them are.

**Result: `match`, 0 errors.** 361 extracted nets (the reference's 360 and the deck's substrate pin `vsubs`), 425 instances of 15 abstracted cell types. The 42 warnings are 39 notes that interchangeable single-pin nets were paired arbitrarily (the open pins of the unused pads) and 3 device classes with no device on either side. What the correspondences establish (reference net to extracted net):

| Reference net | Extracted net carries |
|---|---|
| `clk` | the `in_s` pad's `Y`, the controller's `clk` and the array's `clk` |
| `rst`, `prog_en`, `rd_en`, `addr[1]`, `addr[0]` | each `in_c` pad's `Y` and its one controller pin |
| `dout`, `busy` | each controller output and its `bi_24t` pad's `A` |
| `row_sel[1:0]`, `col_sel[1:0]`, `prog_strobe`, `sense_en` | the controller pin and the array pin of each §5 signal |
| `sense_out` | the array's `sense_out` and the controller's `sense_in` |
| `vdd33` | the `DVDD` of the four ring `dvdd` pads, the `DVDD` and `VDD` of the four `dvss` pads, every filler and corner, the output pads' `OE`, the controller's `VDD` and the array's `vdd33` |
| `vss` | every `DVSS` and `VSS` pin of the ring, the island's `DVSS` and `VSS` included, the input and output tie-offs, the controller's `VSS` and the array's `vss` |
| `vprog` | exactly two pins: the island pad's `DVDD` and the array's `vprog`, on a net of its own |

So the pad supplies reach the intended macro pins, and the 5 V and 3.3 V rails are distinct nets.

**What the compare can and cannot see.** Circuits and pins are matched by name and nets by topology. A wire that lands on the wrong named pin is a mismatch: with `clk` and `rst` cross-wired at their two pads the compare reports both pads without a counterpart and both nets paired despite a name conflict. Two pads of one cell type are interchangeable to it: a reference with `dout` and `busy` exchanged at the two `bi_24t` pads still matches. Which pad of one type carries which net is `check_routes`' evidence (§ 3): it probes the conductor at each named pin position on every build, and `layout/die-top.sh --check` rebuilds and runs it.

**Producer.** klayout-tools 0.10.0 (`9152898a2cde84ba0ec2d95b1053ba3274053108`), KLayout 0.30.14. The pinned 0.9.2 cannot run this extraction: its dead-metal count is quadratic in the clusters the abstracted ring leaves behind (gap 2 below). Measured on this host, 2026-12-05: at 0.9.2 the full die is still in device extraction when stopped at 600 s, with nothing written; at 0.10.0 device extraction takes 30 s and the whole extraction about five minutes. `layout/die-top.sh` pins that producer for the two reports that need it, this one and the placed-array DRC below, and replays their hashes with it. The signoff pin is unchanged.

**Controls.** `layout/die-top.sh --negative-control` runs two scratch faults through the same compare and requires each to lose the match:

| Fault | Result |
|---|---|
| A 2 µm cut through the array's `vdd33` strap on Metal4, where it runs from the core ring to the array's bus | `mismatch`. `VDD33` is the one unmatched net while the controller's `clk`, `rst`, `dout` and `busy` nets keep theirs. With that net unpaired the comparer also reshuffles the interchangeable open-pin nets, so the report carries many further net errors; the control asserts the two facts named here |
| `clk` and `rst` cross-wired at their two pads in the reference | `mismatch`, 4 errors: both pads (`SOUTH_0`, `SOUTH_1`) without a counterpart, and `clk` and `rst` paired despite a name conflict |

### Power audit: open

`klt lvs`' dedicated power audit cannot return `match` on this die, and no reference changes that. Three requests were made, at the pinned klt unless named:

- **Curated engine, the die-level compare** (`layout/lvs-die-top.report.json`): the audit runs only for a `gate-level-verilog` reference. For this pin-only SPICE reference the report says `power_connectivity: unchecked`, in its own words because the audit "needs a library-derived power/ground pin universe, which only the 'gate-level-verilog' form has", and the stub pins, "power/ground pins included, were compared as ordinary subcircuit-pin connectivity".
- **Runset engine, the probe** (`layout/lvs-die-top-probe.report.json`): its power walk does run, and it is keyed by pin *name* across instances: every instance's `DVDD` must reach one net. This die puts the `DVDD` pin of one `gf180mcu_fd_io__dvdd` on `vprog` by design and the other four on `vdd33`, so the walk reports `power.inconsistent_pin_net` on `DVDD`: 59 instances on one net and one on the other, across a 241-instance walk in which every other supply pin name reaches a single net.
- **The audit's own remedy, refused.** The finding's text says to declare `options.power_connectivity.expected_nets`. The pinned klt refuses that option on the runset engine, exit 1 before anything runs: `options.power_connectivity is not supported by engine 'klayout-runset'`. `layout/lvs-die-top-power.refusal.json` is the answer verbatim, and `--check` draws it again. klayout-tools 0.10.0 refuses the same request the same way. Where an engine does take the option, `expected_nets` names one net per pin name, so on this die it would turn the finding into `power.unexpected_pin_net` for the island pad (the two-instance reproducer in the filed issue).

Filed generically as gap 5 below.

Supply connectivity is nevertheless compared here, pin by pin and against intent, in the die-level LVS above: the reference states the net of every supply pin of every cell, the island's included, and the compare pairs them. `layout/die-top.sh --check` re-asserts that `vprog`, `vdd33` and `vss` are three different extracted nets.

### The array as placed

The two placed-array reports select the `efuse_otp_array` cell inside `layout/die_top.gds`; the die-level metal that lands on the array belongs to `die_top` and is the die's own DRC and LVS. The standalone array reports under `layout/variant-2x2/` are their baselines, not this evidence.

- **DRC** (`layout/drc-die-top-array.native.report.json`, klayout-tools 0.10.0): native PDK `gf180mcu.drc`, `decks=all`, the baseline's own deck options. `clean`, 0 violations, 763 rules checked and none skipped, the same rule set as the standalone array, the 27 `EF.*` rules among them. The report records the cell it checked, `top: efuse_otp_array`. Its producer is not the signoff pin for that reason: klt 0.9.2 does not echo `--top` in a report (2AMLogic/klayout-tools#7000, fixed for 0.10.0), and the baseline `layout/variant-2x2/drc-array.native.report.json` names its top only through its file name.
- **LVS** (`layout/lvs-die-top-array.report.json`): `layout/check_fuse_lvs.py --placed` runs the fuse-aware candidate, klayout-tools commit `25da22a118053b44429be544e0ff0573250f8170`, against `design/variant-2x2/efuse_otp_array.spice` with the standalone variant's reference top, boundary pairings and four-fuse check. `match`, 0 errors, 53 nets and 84 devices paired, 4 layout and 4 reference fuses. As on the standalone array, the fuse class is paired on topology alone: its `R` is a placeholder and its geometry parameters are not compared. Its two controls run on scratch copies of the die: a Metal1 bridge over one fuse is a `mismatch` naming the bridged fuse and its merged net, and interchanged boundary pairings are a `mismatch`. The producer is candidate evidence, not the signoff pin (#32).

### Replay

`layout/die-top.sh --check` rebuilds the stream, the report and the reference and compares all three byte for byte. It then replays all eight reports of this section with the producer that wrote it, with no file-existence guard: `klt drc --check` or `klt lvs --check` names a missing report and exits nonzero itself. The placed-array LVS is replayed by fresh compares of the intact die and both of its controls (`layout/check_fuse_lvs.py --placed`). It then asks the pinned klt for the power-audit declaration again and requires the recorded refusal, byte for byte. Last it re-asserts, on the committed reports, the die digest each one names and what each verdict is: the three die DRC decks (the native one with `CUP.2` and `CUP.3` among the rules it checked) and the placed array's top and 27 `EF.*` rules; the controller's `match` with power `match`; the die-level compare's `match` with both tops resolved, every reference net paired once, the controller and the array among the compared instances, and `vprog`, `vdd33` and `vss` on three different extracted nets; the placed array's `match` with four layout and four reference fuses; and the probe's diagnostic, one `power.inconsistent_pin_net` finding on `DVDD` whose single-instance net is a `gf180mcu_fd_io__dvdd`. Negative control: with any one of the eight reports moved aside, `--check` exits 1 and names the file; restored, it exits 0.

**`klayout-tools` gaps observed and tracked (generic issues filed without design detail):**
1. **Curated `klt drc --deck gf180mcu`:** Does not include `EF.*` rules (only native `gf180mcu.drc` checks `EF.01`..`EF.22b`), and flattens all ~50M contact/via shapes across the 56 foundry pad cells (timing out past 180 s; tracked in `2AMLogic/klayout-tools#8307`). Native `klt drc --engine klayout` in `run_mode=deep` completes cleanly in ~2m22s.
2. **Curated `klt lvs` with `abstract_cells` on a full pad ring (the pinned 0.9.2):** resolves pad pins from in-cell labels on small samples, but keeps the abstracted cells' routing and via shapes, and its dead-metal count spends quadratic time on them. Fixed for klayout-tools 0.10.0 (`2AMLogic/klayout-tools#8419`, `#8429`), the producer of `layout/lvs-die-top.report.json`. The signoff pin stays at 0.9.2 until #32 moves it.
3. **Native `klt lvs --engine klayout-runset`:** extracts the full die in under a minute and recognizes all 4 placed `efuse` devices, but has no abstract-cell option for foundry IO cells, and raw pad extraction mismatches `gf180mcu_fd_io.cdl` even on a single unmodified pad cell (`$[cap_nmos_06v0]`, `diode_nd2ps_06v0`). A pin-only reference cannot pair with it either: KLayout flattens a circuit that has neither devices nor subcircuits, so every extracted layout circuit is left without a counterpart. Filed generically as **`2AMLogic/klayout-tools#8427`**.
4. **Native `klt drc` on a deck that declares a rule category only on a finding (`density.rb`):** a finding-free run is `status: coverage_unknown`, exit 4, never `clean`; `--expect-rule-categories` needs a positive count while the clean run declares none; `--negative-control` passes but leaves the status unchanged. `layout/die-top.sh --verify` therefore accepts exit 4 for this deck only with `violation_count == 0` and runs the control itself. Filed generically as **`2AMLogic/klayout-tools#8979`**.
5. **`klt lvs` power audit on a design with two supply domains on one pin name:** `power_connectivity` is keyed by pin name with at most one expected net, so a second domain on one instance of a shared cell type can only be reported as `mismatch` or opted out of (`unchecked`); there is no per-instance or per-domain declaration. The audit also runs only for a `gate-level-verilog` reference, and the one engine whose power walk does run on a SPICE reference, `klayout-runset`, refuses `options.power_connectivity` outright (`layout/lvs-die-top-power.refusal.json`). Filed generically as **`2AMLogic/klayout-tools#8996`**.

## 6. `spec/demo-variant.md` §8 status

| Item (`spec/demo-variant.md` §8) | Status | Detail |
|---|---|---|
| Pad ring | **handled** | 56 pads, four corners, two breakers and 361 fillers. All 56 bond openings match the slot mask. North[5] supplies an isolated 5 V segment. |
| Seal ring | **handled** | The PDK generator's ring fills the 16 µm band inside the 26 µm margin on all four edges, with `GUARD_RING_MK` (167/5) and its glass opening. The complete 37/0 mask XORs empty against the slot mask (#523). |
| ESD | **not handled** | X17 has a bonded ground return as traced in §4. Die-level ESD withstand and secondary core protection remain open. |
| Power ring (core PDN) | **handled** | Separate Metal3 rings and macro straps are connected. The Metal4 program trunk reaches the array. |

## 7. wafer.space precheck readiness checklist

Both the original GDS (`4ac6db8ff0cf56a8bce3af26c85e6bd3d16b38e7a3de44b9d314dec6689580c0`) and the pre-routing island GDS (`dcc93551c7164cb3d0d6675725c6e3f4fdd4d0313ea1ca0cc5f8af7f5c3fc821`) were run through precheck revision `493be696a6573dc3ff0431f2c5eca061cdbe3733`, with LibreLane from its flake lock (`525d3b4a`) and the pinned gf180mcuD PDK. From the checker checkout, run the following commands once per layout with `GDS` set to its absolute path. [Upstream precheck](https://github.com/wafer-space/gf180mcu-precheck/tree/493be696a6573dc3ff0431f2c5eca061cdbe3733)

```sh
PDK=gf180mcuD PDK_ROOT="$HOME/.ciel" python3 precheck.py --input "$GDS" --top die_top --slot 0p5x0p5 --cob
klayout -b -r scripts/klayout/check_mask.drc -rd input="$GDS" \
  -rd mask=assets/golden_masks/mask_0p5x0p5.gds -rd output=mask-difference.gds
```

Both runs passed ReadLayout and CheckTopLevel and stopped at stage 3 of 17, CheckSize, with the same diagnostic:

```text
[Error]: GUARD_RING_MK: Layer 'GUARD_RING_MK' is not used. wafers.space requires a seal ring (guard ring) around the die.
```

The CoB mask, ID insertion, render, density, zero-area, antenna, Magic/KLayout DRC and output stages were downstream of that stop. Running the upstream mask deck directly returned exit 1 and `Error: Pad mask does not match!` on both GDS files. With golden mask SHA-256 `5b206693fcb5d56b714ee2284c064f32658fead0132d77a5f1c77214dc58cc65`, the 56 individual 60 × 60 µm bond polygons on 37/0 have zero XOR on both designs. The full-layer XOR gives the same single missing perimeter glass polygon on each, area 79,736 µm² and bbox (3, 3)–(1933, 2528) µm.

The sealed die (`a3875415…`) was then checked with the same precheck revision's own scripts, outside the `precheck.py` flow (#525 owns that end-to-end run): `check_top.py` and `check_size.py` pass, `generate_id.py --cob` accepts the four cells and inserts the test ID `FEEDFACE`, changing only the three ID cells' contents (the marker is redrawn identical), and `check_mask.drc` prints `Success: Pad mask matches!` — and `Error: Pad mask does not match!` on a copy without the seal ring. The three Python steps ran with KLayout 0.30.14 (`click`, `qrcode`, `pillow` importable), the two decks with klayout 0.30.12. From the checker checkout:

```sh
python3 scripts/klayout/check_top.py "$GDS" --top die_top
python3 scripts/klayout/check_size.py "$GDS" --slot 0p5x0p5
python3 scripts/klayout/generate_id.py "$GDS" id.gds --id FEEDFACE --cob True
klayout -b -zz -r scripts/klayout/zero_area.drc -rd input="$GDS" -rd topcell=die_top -rd report=zero-area.lyrdb
```

| Requirement | Status | Evidence |
|---|---|---|
| Single top-level cell matching `--top` (`check_top.py`) | **met** | Exactly 1 top cell named `die_top` |
| Origin `(0, 0)` and DBU `0.001 µm` (`check_size.py`) | **met** | `bbox = (0.0, 0.0) → (1936.0, 2531.0) µm`, `dbu = 0.001 µm` |
| Slot `0p5x0p5` dimensions `1936.0 × 2531.0 µm` (`check_size.py`) | **met** | Exact match; all 431 instances contained inside |
| Max metal `Metal5`; no `Via5 (82/0)`, `MetalTop (53/0)`, `ESD (24/0)`, `FuseWindow_D`/`POLYFUSE (96/0)` | **met** | Shape count `0` for all four forbidden layers (eFuse uses `PLFUSE 125/5` and `EFUSE_MK 80/5`; IO pads use `ESD_MK 24/5`) |
| Required seal ring layer `GUARD_RING_MK (167/5)` (`check_size.py`) | **met** | One closed band, 16 µm wide on all four edges (141,758 µm²); `check_size.py` passes |
| CoB ID & marker cells (`qrcode_id`, `shuttle_id`, `project_id`, `marker`) (`generate_id.py --cob`) | **met** (placement); **open** (contents) | Each instantiated once at its required box (§ 2); the ID step passes with test ID `FEEDFACE`. **Open item:** no wafer.space slot or ID is assigned as of 2026-12-05, so the three ID cells carry the template's placeholder content. They must be regenerated with the assigned ID before submission; a passing precheck with the placeholder in place is not a final result (tracked on #525) |
| CoB pad mask match against `mask_0p5x0p5.gds` (`check_mask.drc`) | **met** | `Success: Pad mask matches!`; XOR empty on all 57 polygons, also on every build |
| Zero-area polygons (`zero_area.drc`) | **met** | 0 items from the upstream deck run on the sealed die |
| KLayout DRC (`gf180mcu.drc`, `all,-density,-antenna`, incl. 27 `EF.*` rules and `CUP.2`/`CUP.3`) | **met** | `layout/drc-die-top.native.report.json`: `clean`, `0` violations |
| KLayout Antenna (`gf180mcu.drc`, `decks=antenna`) | **met** | `layout/drc-die-top.antenna.report.json`: `clean`, `0` violations |
| KLayout Density (`gf180mcu.drc`, `decks=density`) | **met** | `layout/drc-die-top.density.report.json`: 0 findings (reported `coverage_unknown`, § 5); the stream without seal ring and die fill draws `M1.4`, `M2.4` and `PL.8` |
| Magic DRC (`Magic.DRC`, advisory `ERROR_ON_MAGIC_DRC=False`) | **not checked** | Magic not run in this repo's `klt` flow |
| `precheck.py` under `PDK=gf180mcuD` | **met** | `precheck.py` at 493be696 ran with gf180mcuD and CoB on the two earlier streams and stopped at the missing guard-ring marker; the flow's own scripts now pass one by one on the sealed die, and the end-to-end run is #525's |
| Core-to-pad routing, core power ring, and 5 V `vprog` domain (DV3) | **met** | All signal, tie and supply endpoints share the intended clusters. The island clamp return reaches the North[2] ground bond. |
