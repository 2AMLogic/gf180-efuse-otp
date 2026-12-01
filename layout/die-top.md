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
| `layout/gen_die_top.py` | Deterministic KLayout assembly script and validation helpers |
| `layout/die-top.sh` | Single-command build, `--verify`, and `--check` driver |
| `layout/die_top.gds` | Top-level GDSII stream (`die_top`, `0.001 µm` DBU, `0,0 → 1936,2531 µm`) |
| `layout/die_top.gds.sha256` | SHA-256 digest (`4ac6db8ff0cf56a8bce3af26c85e6bd3d16b38e7a3de44b9d314dec6689580c0`) |
| `layout/die_top.report.json` | Placement summary, macro bboxes, instance counts |
| `layout/die_top.spice` | Structural top-level reference netlist (`die_top`, 11 external nets) |
| `layout/drc-die-top.native.report.json` | Native PDK `gf180mcu.drc` (`decks=all,-density,-antenna,-cup`), 0 violations, 27 `EF.*` rules checked |
| `layout/drc-die-top.antenna.report.json` | Native PDK `gf180mcu.drc` (`decks=antenna`), 0 violations |
| `layout/drc-die-top.density.report.json` | Native PDK `gf180mcu.drc` (`decks=density`), 3 violations (`M1.4`, `M2.4`, `PL.8`) |
| `layout/lvs-die-top-ctrl.report.json` | In-die `klt lvs` of `efuse_otp_ctrl` extracted from `die_top.gds`: `match`, `power_connectivity: match` |
| `layout/lvs-die-top.report.json` | Top-level `klt lvs` (`engine: klayout-runset`, `gf180mcu.lvs`) probe on `die_top` (12 device classes including `efuse`) |

## 2. Floorplan and placement

- **Slot outline:** `DIE_AREA = [0, 0, 1936, 2531] µm`, `dbu = 0.001 µm`, `PR_bndry (0/0)` drawn at `(0, 0) → (1936, 2531) µm`.
- **Seal-ring keepout:** `26.0 µm` on all four edges (`PAD_EDGE_SPACING = 26`).
- **Pad ring (`gf180mcu_fd_io`):** 4 corner cells (`gf180mcu_fd_io__cor`, `355 × 355 µm`) + 56 pads (`75 × 350 µm`: 11 South, 17 East, 11 North, 17 West) + 364 abutted ring fillers (`fill10`, `fill5`, `fill1`, `fillnc`) closing every corner-to-pad and pad-to-pad span to `0.1 µm` using LibreLane's `pad_cfg.tcl` placement (`start_h = 410.5 µm`, `pitch_h = 104.0 µm`; `start_v = 412.0 µm`, `pitch_v = 102.0 µm`). All 56 bondpad openings on layer `(37/0)` match `wafer-space/gf180mcu-precheck`'s `mask_0p5x0p5.gds` with `XOR = 0`.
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
| 7 | `vprog` | supply | inout | `analog[0].pad` | North[5] | `gf180mcu_fd_io__asig_5p0` | `efuse_otp_array/vprog` (5.0 V ±10%, A1, A2 ≥ 10 mA) — **blocked by DV3 finding below** |
| 8 | `rd_en` | control | in | `inputs[3].pad` | West[11] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/rd_en` (`PU=PD=VSS`) |
| 9 | `prog_en` | control | in | `inputs[2].pad` | West[12] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/prog_en` (`PU=PD=VSS`) |
| 10 | `addr[1]` | address | in | `inputs[1].pad` | West[15] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/addr[1]` (`row = addr / 2`, `PU=PD=VSS`) |
| 11 | `addr[0]` | address | in | `inputs[0].pad` | West[16] | `gf180mcu_fd_io__in_c` | `efuse_otp_ctrl/addr[0]` (`col = addr % 2`, `PU=PD=VSS`) |

The remaining 6 power/ground pads (`dvss_pads[1..2]`, `vss_pads[0]`, `dvdd_pads[1..2]`, `vdd_pads[0]`) share the continuous ring rails; the remaining 39 signal pads (`bidir[2..37]`, `analog[1..3]`) stay placed in the default CoB ring slots and are unused.

## 4. `vprog` 5 V path and DV3 / A2 rating check

### Operating targets (assumptions)
- **A1 (assumption, no PDK source):** `vprog = 5.0 V ±10%` (`4.5–5.5 V`), `spec/efuse-otp.md` §2.
- **A2 (assumption, no PDK source):** `I_prog ≥ 10 mA` during the programming pulse, `spec/efuse-otp.md` §2.
- **A3 (assumption, no PDK source):** pulse width `1–100 µs` (default `10 µs`), `spec/efuse-otp.md` §2.

### Critical finding — DV3 FAILS on a 3.3 V ring (voltage-domain conflict)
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

**Resolution options (separate domain or on-chip generation required before tapeout):**
- **Separate 5 V IO ring island:** Flank a dedicated 5 V `vprog` pad (`gf180mcu_fd_io__dvdd` or `asig_5p0` in a 5 V `DVDD_PROG` segment) with `gf180mcu_fd_io__brk2`/`__brk5` breaker cells (which break `DVDD`/`VDD` while keeping `VSS` continuous, per `.SUBCKT gf180mcu_fd_io__brk2 VSS`). Note: breaks single-domain default CoB power-ring compatibility.
- **Dual-domain IO library (`gf180mcu_ocd_io`):** Keeps IO `DVDD` at 5.0 V and core `VDD` at 3.3 V (`DVDD ≥ VDD`), keeping `D3` reverse-biased (`bv = 10.5 V`); marked experimental in the template `README.md` and requires 5 V-compatible digital IO signaling.
- **On-chip charge pump (`gf180-charge-pump`):** Generates `vprog` internally from 3.3 V `vdd33`, avoiding an external 5 V pad on the 3.3 V ring.
- Raising `vdd33` to 5.0 V is **not valid** because `efuse_otp_array` contains 3.3 V thin-oxide devices (`pfet_03v3`, `nfet_03v3` in `efuse_ls`, `efuse_coldrv`, `efuse_comp`, `efuse_sense`).

### Pad current-carrying capacity vs A2 (≥ 10 mA)
- **Liberty (`.lib`) rating:** `gf180mcu_fd_io__tt_025C_3v30.lib` lists `drive_current : 0` (passive analog pad); no explicit DC or pulsed current limit is stated in the open PDK `.lib` or `.lef` (**undocumented in PDK**).
- **LEF / GDS geometry (`gf180mcu_fd_io__asig_5p0.lef`, `gf180mcu_fd_io.gds`):**
  - Bondpad Metal5 port: `60.0 × 60.0 µm`.
  - Core-side Metal2 exit: **8 parallel strips × `2.540 µm` = `20.32 µm` total Metal2 width**.
  - Vias under bondpad: `4,872` Via4, `4,872` Via3, `9,744` Via2.
- **EM check (GF180MCU DRM §14.2 Tables 14.3–14.4, 125 °C unidirectional DC limits cited in `layout/variant-2x2/efuse_otp_array.report.json`):**
  - Metal2 (`0.67 mA/µm`): `20.32 µm × 0.67 mA/µm = 13.61 mA` continuous DC (> `10 mA` A2 even at 100% duty cycle; programming is pulsed per A3).
  - Metal5 bondpad (`1.21 mA/µm`): `60 × 1.21 = 72.6 mA` DC.
  - Vias (`0.18 mA/via`): `> 4,800` parallel cuts per layer (`>> 56` vias needed for 10 mA DC).
  - *Caveat:* Steady-state metal EM passes A2, while peak/ESD-metal limits beyond DRM §14.2 are not stated in the open PDK.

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
| Die-top LVS probe | `klt lvs` (`engine: klayout-runset`, `gf180mcu.lvs`, `run_mode=deep`) | `layout/lvs-die-top.report.json` | **`mismatch`** | Extracts all 12 device classes including `efuse`; placement-only top + `klayout-runset` has no pad-cell black-boxing |

**`klayout-tools` gaps observed and tracked (generic issues filed without design detail):**
1. **Curated `klt drc --deck gf180mcu`:** Does not include `EF.*` rules (only native `gf180mcu.drc` checks `EF.01`..`EF.22b`), and flattens all ~50M contact/via shapes across the 56 foundry pad cells (timing out past 180 s; tracked in `2AMLogic/klayout-tools#8307`). Native `klt drc --engine klayout` in `run_mode=deep` completes cleanly in ~2m22s.
2. **Curated `klt lvs` with `abstract_cells: ["gf180mcu_fd_io__*"]`:** Resolves pad pins from labels on small samples, but retains internal routing/via shapes (~900k raw contact/via polygons per foundry pad cell) and times out in `_detect_dead_metal` on a full 56-pad ring (tracked in `2AMLogic/klayout-tools#8419`).
3. **Native `klt lvs --engine klayout-runset`:** Completes extraction on the full 56-pad die in ~95 s (recognizing all 4 `efuse` devices), but has no `abstract_cells` / black-box option for foundry IO pad cells, and raw pad extraction mismatches `gf180mcu_fd_io.cdl` even on a single unmodified pad cell (`$[cap_nmos_06v0]`, `diode_nd2ps_06v0`). Filed generically as **`2AMLogic/klayout-tools#8427`**.

## 6. `spec/demo-variant.md` §8 status

| Item (`spec/demo-variant.md` §8) | Status | Detail |
|---|---|---|
| Pad ring | **handled** | 56 `gf180mcu_fd_io` pads, 4 corners, and 364 ring fillers placed for `slot_0p5x0p5`; all 56 bondpad openings match `mask_0p5x0p5.gds` (`XOR = 0`). `vprog` 5 V voltage-domain conflict (DV3) documented as blocking finding. |
| Seal ring | **not handled** | `26 µm` perimeter margin reserved inside `[0, 0, 1936, 2531] µm`; seal-ring geometry and `GUARD_RING_MK (167/5)` not inserted. |
| ESD | **not handled** | Foundry pad cells include cell-internal ESD structures, but die-level ESD verification, secondary core protection, and isolated 5 V `vprog` ESD architecture (resolving `asig_5p0` `D3`) are not handled. |
| Power ring (core PDN) | **not handled** | Pad-ring `DVDD`/`DVSS`/`VDD`/`VSS` rails are abutted via corners and fillers; the template's `25 µm` `Metal3`/`Metal4` core power ring (`PDN_CORE_RING`), pad-to-core supply straps, and `vprog` trunk are not drawn. |

## 7. wafer.space precheck readiness checklist

Checked against `wafer-space/gf180mcu-precheck` (`precheck.py`, `check_top.py`, `check_size.py`, `generate_id.py`, `check_mask.drc`, `zero_area.drc`). Machine-readable copy in `layout/die_top_pinmap.json`.

| Requirement | Status | Evidence |
|---|---|---|
| Single top-level cell matching `--top` (`check_top.py`) | **met** | Exactly 1 top cell named `die_top` |
| Origin `(0, 0)` and DBU `0.001 µm` (`check_size.py`) | **met** | `bbox = (0.0, 0.0) → (1936.0, 2531.0) µm`, `dbu = 0.001 µm` |
| Slot `0p5x0p5` dimensions `1936.0 × 2531.0 µm` (`check_size.py`) | **met** | Exact match; all 426 instances contained inside |
| Max metal `Metal5`; no `Via5 (82/0)`, `MetalTop (53/0)`, `ESD (24/0)`, `FuseWindow_D`/`POLYFUSE (96/0)` | **met** | Shape count `0` for all four forbidden layers (eFuse uses `PLFUSE 80/5` and `EFUSE_MK 125/5`; IO pads use `ESD_MK 24/5`) |
| Required seal ring layer `GUARD_RING_MK (167/5)` (`check_size.py`) | **not met** | Shape count `0` (seal ring not inserted) |
| CoB ID & marker cells (`qrcode_id`, `shuttle_id`, `project_id`, `marker`) (`generate_id.py --cob`) | **not met** | None of the four wafer.space IP cells instantiated yet |
| CoB pad mask match against `mask_0p5x0p5.gds` (`check_mask.drc`) | **not met** | All 56 bondpad openings match (`XOR = 0`), but perimeter seal-ring glass opening `(3, 3; 1933, 2528)` is absent without seal ring |
| Zero-area polygons (`zero_area.drc`) | **met** | `0` zero-area polygons across all layers |
| KLayout DRC (`gf180mcu.drc`, `all,-density,-antenna,-cup`, incl. 27 `EF.*` rules) | **met** | `layout/drc-die-top.native.report.json`: `clean`, `0` violations |
| KLayout Antenna (`gf180mcu.drc`, `decks=antenna`) | **met** | `layout/drc-die-top.antenna.report.json`: `clean`, `0` violations |
| KLayout Density (`gf180mcu.drc`, `decks=density`) | **not met** | `layout/drc-die-top.density.report.json`: 3 violations (`M1.4`, `M2.4`, `PL.8`) — no die-level dummy fill |
| Magic DRC (`Magic.DRC`, advisory `ERROR_ON_MAGIC_DRC=False`) | **not checked** | Magic not run in this repo's `klt` flow |
| `precheck.py` under `PDK=gf180mcuD` | **not checked** | Native DRC/LVS ran on `sim/pdk.json` pinned `gf180mcuC` (same `f6eeac7` revision and 5LM stack); full `precheck.py` under `gf180mcuD` not executed |
| Core-to-pad routing, core power ring, and 5 V `vprog` domain (DV3) | **not met** | Placement assembly only; `vprog` on `asig_5p0` with 3.3 V `DVDD` ring blocked by `D3` forward-bias finding |
