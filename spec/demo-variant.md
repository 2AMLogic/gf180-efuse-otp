# Minimum demo-size variant: sizing

Status: **sizing of the shuttle demonstrator variant** (2 × 2, four bits; not the
product target, see decision 0009). The 2 × 2 controller has been placed
and routed (PR #473); the 2 × 2 array has its netlist, layout, DRC and
candidate LVS (#466), and the generated top is exactly the outline scaled
below (section 7, DV4). Every figure below comes from the committed artifacts through
[`layout/demo_variant_size.py`](../layout/demo_variant_size.py) (stdlib only,
reads no stream): the 32 × 8 reports, plus the `layout/variant-2x2/` DEF and
report for the measured 2 × 2 controller. Regenerated 2026-11-30 at
`690447f`, the commit that holds those artifacts (PR #473):

```sh
python3 -I layout/demo_variant_size.py --measured-controller 2x2=layout/variant-2x2   # section 3
python3 -I layout/demo_variant_size.py --measured-controller 2x2=layout/variant-2x2 --format json
python3 -I layout/demo_variant_size.py --sizes 32x8,2x4,2x2                            # upper bounds only
```

The 2 × 2 array is a **demonstrator sized for a shared shuttle slot**, recorded
in decision [0009](decisions/0009-minimum-demo-size.md) as a variant. It is not
the product target: the 256-bit Array row of [`efuse-otp.md`](efuse-otp.md)
stays as ratified (operator ruling 2026-11-30, round 20261130-r22, q9), and
this report changes nothing in it. The variant rows, the evidence that exists
and is owed for 2 × 2 (#466, #467, #468), the conservatism argument tying it
to the committed 32 × 8 evidence, and the disposition of the program-current
shortfall against A2 (#407) are in that record.

## 1. Baseline: the committed 256-bit target, re-verified

| Part | Figure | Read from |
|---|---|---|
| Array top `efuse_otp_array`, 32 rows × 8 columns | bbox −20.89, −122.00 → 1083.68, 699.44 µm: 1104.57 × 821.44 µm, 0.9073 mm² | `layout/efuse_otp_array.report.json` |
| Column pitch, row pitch | 135.71 µm, 21.92 µm | same |
| Controller `efuse_otp_ctrl` (`ROWS` 32, `COLS` 8, `AW` 8) | DIEAREA 330710 × 330710 DBU at 2000 DBU/µm: 165.355 µm square, 0.0273 mm²; core 20468 µm²; 59 pins | `layout/efuse_otp_ctrl.def`, `layout/pnr-report.json` |
| Die-level pads | The 32 × 8 design would need 17 (9 + 8 address bits). The committed die assembly is for the 2 × 2 demonstrator (#468). | — |

These reproduce the issue's 0.907 mm² and 0.0273 mm².

**Width follows columns, height follows rows.** `layout/gen_efuse_otp.py`
places one row driver per row west of the rows, one column driver per column
and one sense block south of them, and three supply buses at fixed y below
those. The pitches are `max(bitcell, column driver width) + 2 µm` and
`max(row, row driver height) + 2 µm`, so that bit lines and word lines line up
with their drivers. Cell sizes, measured 2026-11-29 from the committed stream
with the pinned klt (command below):

| Cell | Size (µm) | One per |
|---|---|---|
| `efuse_bitcell` | 23.845 × 16.27 | bit |
| `efuse_rowdrv` | 18.29 × 19.92 | row |
| `efuse_coldrv` | 133.71 × 29.55 | column |
| `efuse_sense` (holds `efuse_comp`, 42.16 × 18.56) | 173.99 × 31.07 | array |
| `efuse_row` (8 bitcells at the column pitch) | 973.815 × 16.27 | row |

A column therefore costs 135.71 µm of width, 6.2 × what a row costs in height,
and the column driver is 5.6 × wider than the bitcell it serves. The fixed
periphery is 154.60 µm of width (the row-driver column with its supply rails,
and the first column driver) and 141.92 µm of height (the first row's driver,
the column-driver row, the sense block and the buses down to y = −122 µm). An
R × C array is

    width  = 154.60 + (C − 1) × 135.71 µm        height = 141.92 + (R − 1) × 21.92 µm

which is what the script computes, for 1 ≤ R ≤ 32 and 2 ≤ C ≤ 8.

```sh
. signoff/klt.sh && klt_python - <<'EOF'
import klayout.db as kdb
ly = kdb.Layout(); ly.read("layout/efuse_otp_array.gds")
for name in ("efuse_bitcell", "efuse_ls", "efuse_rowdrv", "efuse_coldrv", "efuse_comp", "efuse_sense", "efuse_row"):
    bb = ly.cell(name).bbox()
    print(f"{name} {(bb.right - bb.left) * ly.dbu:.3f} x {(bb.top - bb.bottom) * ly.dbu:.3f} um")
EOF
```

## 2. Shuttle floor

Read 2026-11-29 from public sources: the wafer.space GF180MCU slot page and
its project template `wafer-space/gf180mcu-project-template` at
`01a69b1d2581e11bb1fa3cdd433ccd70d85929be` (2026-11-26), and the gf180mcu PDK
at `open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`.

| Constraint | Value | Source |
|---|---|---|
| Smallest slot | 0.5 × 0.5: die 1936 × 2531 µm (4.90 mm²) | `librelane/slots/slot_0p5x0p5.yaml`, `DIE_AREA [0, 0, 1936, 2531]` |
| Seal ring | 26 µm per edge, inside the die size; usable silicon 1884 × 2479 µm | `librelane/slots/slot_1x1.yaml` header comment; slot page ("Seal ring (26µm)") |
| Core, inside the default pad ring | `CORE_AREA [442, 442, 1494, 2089]`: 1052 × 1647 µm = 1.7326 mm²; the ring is 442 µm wide on every side | `slot_0p5x0p5.yaml`; slot page ("Core Area 1.05 × 1.65mm (1.73mm²)") |
| Pad ring | Default ring fixed at 56 pads: 48 IO (38 bidirectional, 6 input, 4 analog) and 8 power (4 DVDD, 4 DVSS), 11 / 17 / 11 / 17 on the south / east / north / west edge | `slot_0p5x0p5.yaml` `PAD_*` lists; `src/slot_defines.svh`; slot page |
| Pad pitch | Pad cells 75 µm wide and 350 µm deep (`gf180mcu_fd_io__in_c`, `__in_s`, `__bi_24t`, `__asig_5p0`, `__dvdd`, `__dvss`); corner cell 355 µm | PDK `libs.ref/gf180mcu_fd_io/lef/*.lef` |
| Supply domains | With the foundry pad library the core and IO supplies are one domain (`assign VDD = DVDD`) | `src/chip_top.sv` |
| Core power ring | The template's PDN draws a 25 µm core ring inside the core | `librelane/config.yaml` |

The slot page is <https://mithro.github.io/gf180mcu-project-template/>
(generated 24 Oct 2026). The template `README.md` asks that the pad count and
the power and ground pads stay as they are for the default bonding, and allows
changing the type of the signal pads.

**The floor is the slot, not the array.** The die outline is 1936 × 2531 µm
whatever the bit count, the default ring places 56 pads whether or not the
design uses them, and the seal ring is the shuttle's. The array and controller
only have to fit the 1052 × 1647 µm core.

## 3. Candidates

Output of
`python3 -I layout/demo_variant_size.py --measured-controller 2x2=layout/variant-2x2`
at `690447f`. "Controller" is the committed 32 × 8 die in the first row and
the placed-and-routed 2 × 2 die in the last (DV1); for every other row it is
the committed die as an upper bound. "Block" abuts array and controller with
no gap (DV2). "Pads" is 9 + AW, the die-level pad list of section 5.

Baseline, committed: array 32 × 8 = 1104.57 × 821.44 µm = 0.9073 mm² (`layout/efuse_otp_array.report.json`); controller 165.35 × 165.35 µm = 0.0273 mm², core 20468 µm², 59 pins (`layout/efuse_otp_ctrl.def`, `layout/pnr-report.json`).

Measured, 2 × 2 (placed and routed): controller 121.43 × 121.43 µm = 0.0147 mm², core 9878 µm², 38.2 % placed, 17 pins (`layout/variant-2x2/efuse_otp_ctrl.def`, `layout/variant-2x2/pnr-report.json`).

Shuttle floor (read 2026-11-29; cited, not a measurement of this repo): wafer.space GF180MCU 0.5x0.5 slot, die 1936.00 × 2531.00 µm including a 26 µm seal ring per edge, core 1052.00 × 1647.00 µm = 1.7326 mm², default ring 48 IO + 8 power pads, 75 µm pad cell. Sources:

- wafer-space/gf180mcu-project-template 01a69b1d2581e11bb1fa3cdd433ccd70d85929be (2026-11-26): librelane/slots/slot_0p5x0p5.yaml (DIE_AREA [0, 0, 1936, 2531], CORE_AREA [442, 442, 1494, 2089], PAD_SOUTH/EAST/NORTH/WEST = 56 pads), librelane/slots/slot_1x1.yaml header comment (26 um seal ring on all sides), src/slot_defines.svh (48 IO, 8 power)
- https://mithro.github.io/gf180mcu-project-template/ slot page, generated 24 Oct 2026 (seal ring 26 um per edge; default ring 48 IO + 8 power pads)
- open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7, libs.ref/gf180mcu_fd_io/lef: pad cells SIZE 75.000 BY 350.000

| Rows × cols | Bits | AW | Row select | Col select | Array outline (µm) | Array area (mm²) | Array vs committed | Controller | Block outline (µm, no gap) | Block area (mm²) | Pads | Share of slot core |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 32 × 8 | 256 | 8 | 1 of 32 | 1 of 8 | 1104.57 × 821.44 | 0.9073 | 100.0 % | committed | 1269.93 × 821.44 | 1.0432 | 17 | 60.2 %, rotated |
| 1 × 8 | 8 | 3 | 1 of 1 | 1 of 8 | 1104.57 × 141.92 | 0.1568 | 17.3 % | upper bound | 1269.93 × 165.35 | 0.2100 | 12 | 12.1 %, rotated |
| 4 × 4 | 16 | 4 | 1 of 4 | 1 of 4 | 561.73 × 207.68 | 0.1167 | 12.9 % | upper bound | 727.09 × 207.68 | 0.1510 | 13 | 8.7 % |
| 8 × 2 | 16 | 4 | 1 of 8 | 1 of 2 | 290.31 × 295.36 | 0.0857 | 9.5 % | upper bound | 290.31 × 460.72 | 0.1338 | 13 | 7.7 % |
| 4 × 2 | 8 | 3 | 1 of 4 | 1 of 2 | 290.31 × 207.68 | 0.0603 | 6.6 % | upper bound | 455.67 × 207.68 | 0.0946 | 12 | 5.5 % |
| 2 × 4 | 8 | 3 | 1 of 2 | 1 of 4 | 561.73 × 163.84 | 0.0920 | 10.1 % | upper bound | 727.09 × 165.35 | 0.1202 | 12 | 6.9 % |
| 2 × 2 | 4 | 2 | 1 of 2 | 1 of 2 | 290.31 × 163.84 | 0.0476 | 5.2 % | measured | 411.74 × 163.84 | 0.0675 | 11 | 3.9 % |

Columns are expensive and rows cheap: 8 × 2 holds 16 bits in less array than
2 × 4 holds 8. The 0001 fallback 1 × 8 is the largest of the small candidates
because it keeps all eight column drivers.

## 4. The minimum: 2 × 2

| | 2 × 2 variant | 256-bit target |
|---|---|---|
| Bits | 4 (2 rows × 2 columns) | 256 (32 × 8) |
| Controller parameters | `ROWS` 2, `COLS` 2, `AW` 2 | `ROWS` 32, `COLS` 8, `AW` 8 |
| Array top | 290.31 × 163.84 µm, 0.0476 mm² | 1104.57 × 821.44 µm, 0.9073 mm² |
| Controller | 121.43 µm square, 0.0147 mm², measured (DV1) | 165.355 µm square, 0.0273 mm² |
| Array and controller, no gap | 411.74 × 163.84 µm, 0.0675 mm² | 1269.93 × 821.44 µm, 1.0432 mm² |
| Die outline | Slot: 1936 × 2531 µm | Slot: 1936 × 2531 µm |
| Share of the slot core | 3.9 % | 60.2 %, fits only rotated |
| Pads used | 11 | 17 |
| Pads placed by the default ring | 56 | 56 |

**Why 2 × 2.** It is the smallest array in which both selects are
non-degenerate: four addresses, each driving exactly one of two word lines and
one of two column drivers. That is the criterion the curated issue sets: one
row is excluded because it has no row select, one column symmetrically has no
column select, and 0001 lists "a single row only" among its rejected
alternatives. The variant uses the committed bitcell, row driver, column
driver, sense block and controller RTL unchanged; only `ROWS`, `COLS`, `AW`
and the netlist's instance counts change. Its pin map allocates 9 of the ring's
48 IO pads (eight signals and `vprog`) and 2 of its 8 power pads. Area
does not separate it from 2 × 4 or 4 × 4 (6.9 % and 8.7 % of the same core on
the same die), so those stay open: each
adds a 2-to-4 column decoder (4 × 4 on both axes) for 2 to 4 more percentage
points of a core that is otherwise empty.

## 5. Pads

Die-level pads of the 2 × 2 variant, from the controller's external pins
(`rtl/efuse_otp_ctrl.v`, `layout/pnr-report.json`) and the array's supplies
(`design/efuse_otp_array.spice`):

| Pads | Count | Note |
|---|---|---|
| `vdd33`, `vss` | 2 | 3.3 V logic and sense supply and return (spec section 2). The controller's `VDD` and the array's `vdd33` are treated as one domain. |
| `vprog` | 1 | 5.0 V ±10 % program supply (A1). The assigned analog pad forward-biases its ESD diode on the default 3.3 V ring (DV3). |
| `clk`, `rst` | 2 | 10 MHz clock (0006) and synchronous reset |
| `prog_en`, `rd_en` | 2 | Rising-edge requests |
| `addr[1:0]` | 2 | row = `addr / COLS` = `addr[1]`; column = `addr % COLS` = `addr[0]` |
| `dout`, `busy` | 2 | Last read result; operation in progress |
| Total | 11 | |

`row_sel[1:0]`, `col_sel[1:0]`, `prog_strobe`, `sense_en` (controller to
array), `sense_in` (the array's `sense_out`) and the clock's fan-out to the
comparator stay on die.

## 6. What it demonstrates, and what it cuts

What the 2 × 2 variant is for, with the pre-silicon claims limited as
`CLAUDE.md` requires. The 2 × 2 controller has been synthesized, run through
its bench, placed and routed and timed at `ROWS` 2, `COLS` 2, `AW` 2 (PR #473:
`rtl/variant-2x2/`, `verification/variant-2x2/`, `layout/variant-2x2/`,
`sta/variant-2x2/`). The 2 × 2 array has its netlist, layout, DRC and
candidate LVS (#466) but no simulation, so no claim below is a result for the
variant's array.

- **Program path.** Select device, column driver, row driver and supply
  routing delivering at least A2 (≥ 10 mA, an assumption with no PDK source)
  into an intact fuse at the worst PVT corner. The evidence today is the 32 × 8
  schematic corner verification (135 points, minimum 10.8722 mA with an assumed
  20 Ω route resistance; `layout/efuse_otp_array.report.json`). The cells are
  the same ones, the variant's routed path exists (#466) but has not been
  simulated, and its shorter trunks are not evidence for the 256-bit array (#407).
- **Sense path.** Clocked comparison against the 400 Ω reference (A6) with
  positive margin over the A4/A5 ranges at every corner, as recorded under
  `sim/sense-margin` and `sim/sense-mc`, on the assumed ranges A4/A5. The
  sense block is unchanged.
- **Controller sequencing and protection.** The 12-check bench passes for the
  32 × 8 and 1 × 8 parameter sets (`sim/controller-fv`) and for the 2 × 2 set
  at minimum, nominal and maximum pulse width: 12 of 12 in each of `2x2_min`,
  `2x2_nom` and `2x2_max` (`verification/variant-2x2/`), programming and
  reading all four addresses.
- **Row and column select.** Four addresses, four distinct word-line and
  bit-line pairs. Each select is one address bit: no decoder combines two
  address bits.

Cut relative to the 256-bit target:

- 252 of 256 bits (98.4 %); address width 8 → 2.
- Tiling at scale. The 32-row bit-line trunk (690 µm) and return trunk
  (779 µm) and the south supply buses (vprog up to 1029 µm, vss up to 999 µm)
  that carry the open routed-resistance question (#407) span 31 row pitches
  (679.52 µm) and 7 column pitches (949.97 µm) today. At 2 × 2 they span one
  row pitch (21.92 µm) and one column pitch (135.71 µm), so that worst case is
  no longer exercised.
- Evidence. Every array-level artifact (top-level route, DRC, LVS probes) and
  every controller result at 32 × 8 (synthesis, bench, place and route, STA)
  is evidence of the scale-up design and is regenerated for the variant's
  parameters; nothing carries over by assertion. The controller part of that
  regeneration is committed: `rtl/variant-2x2/run.sh` has run synthesis, the
  bench, place and route and STA at `ROWS` 2, `COLS` 2, `AW` 2 (PR #473), and
  the array part's netlist, top-level route, DRC and candidate LVS with its
  controls are too: `design/variant-2x2/run.sh` (#466). Its simulation is not.
- The 1 kbit stretch is unchanged and later.

## 7. Assumptions

Not in `spec/efuse-otp.md`; working values for this report only.

- **DV1.** The variant's controller die is the measured 2 × 2 place and route
  of PR #473 (artifacts at `690447f`): the same RTL with 2 + 2 select
  registers and a 2-bit address, `DIEAREA ( 0 0 ) ( 242860 242860 )` at
  2000 DBU/µm in `layout/variant-2x2/efuse_otp_ctrl.def`, 121.43 µm square;
  `die_area_um2` 14745.2 and `core_area_um2` 9878.4 in
  `layout/variant-2x2/pnr-report.json`. That run lowered `utilization_pct` to
  30 from the 32 × 8 run's 40, because at 40 % the derived core is too short
  for the PDN preset's Metal5 strap pair and klt refuses the floorplan
  (`layout/README.md`); the 121.43 µm die is what that target produced, not a
  minimum. It replaces the earlier upper bound, the committed 165.355 µm die,
  which still stands for every other size in section 3.
- **DV2.** Array and controller abut with no gap. The block figure is a lower
  bound: no power ring (the template draws a 25 µm core ring), keep-out,
  top-level routing, fill or decap is sized.
- **DV3.** `vprog` leaves the die through one of the default ring's four
  analog pads (`gf180mcu_fd_io__asig_5p0`) and that pad carries the program
  current of A2. Checked against `open_pdks f6eeac7` (`layout/die-top.md`,
  `layout/die_top_pinmap.json`): **fails on a 3.3 V ring** —
  `gf180mcu_fd_io__asig_5p0` contains ESD clamp diode `D3` (`ASIG5V -> DVDD`,
  `diode_pd2nw_06v0`, `m=4`, `AREA=150e-12 m²`, `R_s ≈ 0.333 Ω`), which
  forward-biases by `+0.87` to `+2.53 V` across all supply corners when
  `vprog = 5.0 V ±10 %` and `DVDD = 3.3 V ±10 %` share one `gf180mcu_fd_io`
  ring domain. Its 8 parallel core-side Metal2 ports (`20.32 µm` total width
  in `gf180mcu_fd_io__asig_5p0.lef`) satisfy `13.61 mA > 10 mA` (A2) under
  GF180 DRM §14.2 DC EM at 125 °C (`.lib` gives no explicit current rating),
  but carrying external 5 V requires either a separate 5 V ring island
  (`gf180mcu_fd_io__brk2`/`__brk5`), the dual-domain `gf180mcu_ocd_io`
  library (marked experimental in the template), or internal generation via
  `gf180-charge-pump`.
- **DV4.** The committed cells and the fixed periphery are reused unchanged at
  2 × 2, and the top-level router's absolute constants (`TOP_BUS_Y`,
  `TOP_SIG_Y`, the column-local trunk positions in `layout/route_array.py`)
  stay valid at two rows and two columns. Checked by generating the layout
  (#466): the 2 × 2 top is 290.31 × 163.84 µm, this model's figure exactly,
  DRC-clean under the curated and native decks, and every cell it shares with
  the 32 × 8 stream is identical (`layout/README.md`, "2 × 2 demo variant").

## 8. Not sized here

Pad ring, seal ring, ESD, power delivery, top-level assembly, and the 2 × 2
array's own simulation (#466 excluded it). See decision 0009 for the variant
record and the [die assembly report](../layout/die-top.md) for the pad ring,
placement and outstanding integration work.

The 2 × 2 controller's synthesis, bench, place and route and STA are committed
(PR #473, section 6), and so are the array's netlist, layout, DRC and candidate
LVS (#466, section 6); the array's simulation is what remains.
