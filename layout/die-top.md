# 2 × 2 demo variant: die-level assembly (`die_top`)

Die-level assembly of the 2 × 2 eFuse OTP array (`layout/variant-2x2/efuse_otp_array.gds`,
#466), its placed-and-routed 2 × 2 controller (`layout/variant-2x2/efuse_otp_ctrl.gds`,
#467), and the foundry `gf180mcu_fd_io` pad ring for the smallest wafer.space slot
(`0.5 × 0.5`, `1936 × 2531 µm`) from `wafer-space/gf180mcu-project-template` at
`01a69b1d2581e11bb1fa3cdd433ccd70d85929be` (`librelane/slots/slot_0p5x0p5.yaml`).

> **Scope of pre-silicon claims.** No simulation of fuse programming or of the
> 2 × 2 array's routed program current is claimed here. Every device and metal
> rating below cites its primary PDK/template source, and unverified operating
> targets (A1, A2, A3) are marked as assumptions.

## 1. Regeneration and artifacts

One committed command builds and checks the stream through the pinned `klt`
(`signoff/klt-pin.txt`) and pinned PDK (`sim/pdk.json`,
`open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`):

```sh
./layout/die-top.sh            # regenerate die_top.gds, .sha256, .report.json, .spice
./layout/die-top.sh --verify   # also regenerate the top-level DRC and LVS reports
./layout/die-top.sh --check    # verify byte-identical GDS/report/spice + report hashes
```

| Artifact | Purpose |
|---|---|
| `layout/die_top_pinmap.json` | Machine-readable pin map (11 assigned pads, all 56 ring slots, `vprog`/DV3 rating analysis, §8 status, precheck checklist) |
| `layout/gen_die_top.py`, `layout/route_die_top.py` | KLayout assembly, pad and macro routing, and conductor extraction |
| `layout/die-top.sh` | Single-command build, `--verify`, and `--check` driver |
| `layout/die_top.gds` | Top-level GDSII stream (`die_top`, `0.001 µm` DBU, `0,0 → 1936,2531 µm`) |
| `layout/die_top.gds.sha256` | Routed GDS for #523, SHA-256 `e9dfe3daa06c083e3dd80709739f7ccbe13e02069ea92d0b10df8050e8ea6074` |
| `layout/die_top.report.json` | Placement, probed ports by net and metal layer, and measured program-trunk sections |
| `layout/die_top.spice` | Island reference circuit (`die_top` port list, North[5] DVDD pad and both breakers) |
| `layout/drc-die-top.native.report.json` | Native PDK `gf180mcu.drc` (`decks=all,-density,-antenna,-cup`), 0 violations, 27 `EF.*` rules checked |
| `layout/drc-die-top.antenna.report.json` | Native PDK `gf180mcu.drc` (`decks=antenna`), 0 violations |
| `layout/drc-die-top.density.report.json` | Native PDK `gf180mcu.drc` (`decks=density`), 3 violations (`M1.4`, `M2.4`, `PL.8`) |
| `layout/lvs-die-top-ctrl.report.json` | In-die `klt lvs` of `efuse_otp_ctrl` extracted from `die_top.gds`: `match`, `power_connectivity: match` |
| `layout/lvs-die-top.report.json` | Top-level `klt lvs` (`engine: klayout-runset`, `gf180mcu.lvs`) probe on `die_top` (13 checked device classes including `efuse`) |

## 2. Floorplan and placement

- **Slot outline:** `DIE_AREA = [0, 0, 1936, 2531] µm`, `dbu = 0.001 µm`, `PR_bndry (0/0)` drawn at `(0, 0) → (1936, 2531) µm`.
- **Seal-ring keepout:** `26.0 µm` on all four edges (`PAD_EDGE_SPACING = 26`).
- **Pad ring (`gf180mcu_fd_io`):** 4 corner cells (`gf180mcu_fd_io__cor`, `355 × 355 µm`) + 56 pads (`75 × 350 µm`: 11 South, 17 East, 11 North, 17 West) + 2 breakers + 361 abutted ring fillers (`fill10`, `fill5`, `fill1`, `fillnc`) closing every corner-to-pad and pad-to-pad span to `0.1 µm` using LibreLane's `pad_cfg.tcl` placement (`start_h = 410.5 µm`, `pitch_h = 104.0 µm`; `start_v = 412.0 µm`, `pitch_v = 102.0 µm`). All 56 bondpad openings on layer `(37/0)` match `wafer-space/gf180mcu-precheck`'s `mask_0p5x0p5.gds` with `XOR = 0`.
- **Core placement (`CORE_AREA = [442, 442, 1494, 2089] µm`):**
  - `efuse_otp_array` placed at origin `(820.0, 1360.0) µm` → bbox `(799.11, 1238.00) → (1089.42, 1401.84) µm` (`290.31 × 163.84 µm`).
  - `efuse_otp_ctrl` placed at origin `(880.0, 1060.0) µm` → bbox `(880.00, 1060.00) → (1001.43, 1181.43) µm` (`121.43 × 121.43 µm`), leaving a `56.57 µm` routing channel between the controller's north-edge signal pins and the array's south-edge pins and `> 350 µm` clearance to every `CORE_AREA` boundary.
- **Hierarchy hygiene:** Both `layout/variant-2x2/efuse_otp_array.gds` and `layout/variant-2x2/efuse_otp_ctrl.gds` define a subcell named `density_fill`. `layout/gen_die_top.py` renames them to `efuse_otp_array__density_fill` and `efuse_otp_ctrl__density_fill` during import so neither partition's dummy metal merges into the other (un-disambiguated import causes controller fill to overlap `PLFUSE` and violate `EF.18`/`EF.19`).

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

| Check | Command / Engine | Report | Verdict | Notes |
|---|---|---|---|---|
| Native DRC (geometry + `EF.*`) | `klt drc --engine klayout` (`gf180mcu.drc`, `decks=all,-density,-antenna,-cup`, `run_mode=deep`) | `layout/drc-die-top.native.report.json` | **`clean`** (0 violations) | All **27 `EF.*` rules** (`EF.01`..`EF.22b`) verified checked |
| Native Antenna | `klt drc --engine klayout` (`gf180mcu.drc`, `decks=antenna`, `run_mode=deep`) | `layout/drc-die-top.antenna.report.json` | **`clean`** (0 violations) | 24 antenna categories checked |
| Native Density | `klt drc --engine klayout` (`gf180mcu.drc`, `decks=density`, `run_mode=deep`) | `layout/drc-die-top.density.report.json` | **`violations`** (3) | `M1.4`, `M2.4`, `PL.8` (no die-level dummy fill across empty core) |
| In-die Controller LVS | `klt lvs` (curated, `--top efuse_otp_ctrl` from `die_top.gds`) | `layout/lvs-die-top-ctrl.report.json` | **`match`** (`power: match`) | Verifies placed controller inside `die_top.gds` against `efuse_otp_ctrl.asbuilt.v` |
| Die-top LVS probe | `klt lvs` (`engine: klayout-runset`, `gf180mcu.lvs`, `run_mode=deep`) | `layout/lvs-die-top.report.json` | **`mismatch`** | 13 checked device classes including `efuse`. The runset reports unmatched pad devices, nets and pins, and skips the die_top comparison. #524 tracks full die LVS. |

**`klayout-tools` gaps observed and tracked (generic issues filed without design detail):**
1. **Curated `klt drc --deck gf180mcu`:** Does not include `EF.*` rules (only native `gf180mcu.drc` checks `EF.01`..`EF.22b`), and flattens all ~50M contact/via shapes across the 56 foundry pad cells (timing out past 180 s; tracked in `2AMLogic/klayout-tools#8307`). Native `klt drc --engine klayout` in `run_mode=deep` completes cleanly in ~2m22s.
2. **Curated `klt lvs` with `abstract_cells: ["gf180mcu_fd_io__*"]`:** Resolves pad pins from labels on small samples, but retains internal routing/via shapes (~900k raw contact/via polygons per foundry pad cell) and times out in `_detect_dead_metal` on a full 56-pad ring (tracked in `2AMLogic/klayout-tools#8419`).
3. **Native `klt lvs --engine klayout-runset`:** Completes extraction on the full 56-pad die in ~95 s (recognizing all 4 `efuse` devices), but has no `abstract_cells` / black-box option for foundry IO pad cells, and raw pad extraction mismatches `gf180mcu_fd_io.cdl` even on a single unmodified pad cell (`$[cap_nmos_06v0]`, `diode_nd2ps_06v0`). Filed generically as **`2AMLogic/klayout-tools#8427`**.

## 6. `spec/demo-variant.md` §8 status

| Item (`spec/demo-variant.md` §8) | Status | Detail |
|---|---|---|
| Pad ring | **handled** | 56 pads, four corners, two breakers and 361 fillers. All 56 bond openings match the slot mask. North[5] supplies an isolated 5 V segment. |
| Seal ring | **not handled** | The 26 µm perimeter margin is reserved. #523 tracks the seal ring and GUARD_RING_MK. |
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

The CoB mask, ID insertion, render, density, zero-area, antenna, Magic/KLayout DRC and output stages were downstream of that stop. Running the upstream mask deck directly returned exit 1 and `Error: Pad mask does not match!` on both GDS files. With golden mask SHA-256 `5b206693fcb5d56b714ee2284c064f32658fead0132d77a5f1c77214dc58cc65`, the 56 individual 60 × 60 µm bond polygons on 37/0 have zero XOR on both designs. The full-layer XOR gives the same single missing perimeter glass polygon on each, area 79,736 µm² and bbox (3, 3)–(1933, 2528) µm. The checker has yet to run end to end. #521 tracks the missing perimeter and remaining die integration.

| Requirement | Status | Evidence |
|---|---|---|
| Single top-level cell matching `--top` (`check_top.py`) | **met** | Exactly 1 top cell named `die_top` |
| Origin `(0, 0)` and DBU `0.001 µm` (`check_size.py`) | **met** | `bbox = (0.0, 0.0) → (1936.0, 2531.0) µm`, `dbu = 0.001 µm` |
| Slot `0p5x0p5` dimensions `1936.0 × 2531.0 µm` (`check_size.py`) | **met** | Exact match; all 425 instances contained inside |
| Max metal `Metal5`; no `Via5 (82/0)`, `MetalTop (53/0)`, `ESD (24/0)`, `FuseWindow_D`/`POLYFUSE (96/0)` | **met** | Shape count `0` for all four forbidden layers (eFuse uses `PLFUSE 80/5` and `EFUSE_MK 125/5`; IO pads use `ESD_MK 24/5`) |
| Required seal ring layer `GUARD_RING_MK (167/5)` (`check_size.py`) | **not met** | Shape count `0` (seal ring not inserted) |
| CoB ID & marker cells (`qrcode_id`, `shuttle_id`, `project_id`, `marker`) (`generate_id.py --cob`) | **not met** | None of the four wafer.space IP cells instantiated yet |
| CoB pad mask match against `mask_0p5x0p5.gds` (`check_mask.drc`) | **not met** | All 56 bondpad openings match (`XOR = 0`), but perimeter seal-ring glass opening `(3, 3; 1933, 2528)` is absent without seal ring |
| Zero-area polygons (`zero_area.drc`) | **met** | 0 markers from a direct run of the upstream deck on the island GDS |
| KLayout DRC (`gf180mcu.drc`, `all,-density,-antenna,-cup`, incl. 27 `EF.*` rules) | **met** | `layout/drc-die-top.native.report.json`: `clean`, `0` violations |
| KLayout Antenna (`gf180mcu.drc`, `decks=antenna`) | **met** | `layout/drc-die-top.antenna.report.json`: `clean`, `0` violations |
| KLayout Density (`gf180mcu.drc`, `decks=density`) | **not met** | `layout/drc-die-top.density.report.json`: 3 violations (`M1.4`, `M2.4`, `PL.8`) — no die-level dummy fill |
| Magic DRC (`Magic.DRC`, advisory `ERROR_ON_MAGIC_DRC=False`) | **not checked** | Magic not run in this repo's `klt` flow |
| `precheck.py` under `PDK=gf180mcuD` | **met** | Ran with gf180mcuD and CoB on both GDS files. CheckSize stopped at the missing guard-ring marker |
| Core-to-pad routing, core power ring, and 5 V `vprog` domain (DV3) | **met** | All signal, tie and supply endpoints share the intended clusters. The island clamp return reaches the North[2] ground bond. |
