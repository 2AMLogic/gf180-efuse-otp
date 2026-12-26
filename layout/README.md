# layout

### Digital partition

Routed layout of the digital partition (`efuse_otp_ctrl`), produced by
`klt place-and-route` from the mapped netlist `rtl/efuse_otp_ctrl.gl.v`. The
analog partition is below.

| File | Role |
|---|---|
| `pnr-request.json` | The `klt place-and-route` request: `gf180mcu_fd_sc_mcu7t5v0`, 40 % utilization, 10 µm core margin, PDN by platform recipe (`power.preset: gf180mcu_7t_6M`; see DRC below), `power.tapcell.distance_um` 15, I/O pins on Metal3 (horizontal) / Metal2 (vertical), `target_stage: route`, seed 1, `portable_paths`, and `post_route_spef` + `post_route_sdf` (#305: the post-route extraction pass and its SDF, below). The straps and connects were spelled out by hand until #154, for klt 0.8.0, whose preset emitted `-split_cuts {Metal3 0.128}`; the pinned 0.9.0 preset carries `split_cuts: null`, so the hand copy was redundant. `power.preset` and explicit `power.straps` are mutually exclusive, which is why the override had to be a full copy rather than a patch. |
| `pnr.sh` | Stages the P&R response, checks the route and antenna counts and PDN, exports at 0.001 µm, then applies density fill. After all checks pass it publishes the response, as-built netlist, filled GDS, checksum and `fill-ctrl.report.json`; with `post_route_spef` / `post_route_sdf` requested (read as JSON booleans, in both modes) it also copies the extracted SPEF and the SDF out of the scratch tree with a sha256 sidecar each, and publishes nothing unless `spef_sta.annotation_complete` is `true` and `spef_sta.timing_status` is `constrained`. Successful publication removes any unrequested timing files and their sidecars. `--check` verifies the input hashes, GDS checksum and database unit. It checks the requested timing files against their sidecars and requires the report to show complete, constrained extraction with the requested output paths. It rejects leftover timing files and sidecars. `--check --rerun` also replays P&R. |
| `pnr-report.json` | Committed `--format json` response. Route stage reached, 0 route DRC and 0 antenna violations, `spef_sta` with 287 / 287 design nets annotated (`annotation_complete: true`, constrained, 84.4299 ns worst setup slack at 100 ns), `power.pdn: true`, `power.preset: gf180mcu_7t_6M`, `power.connects_overridden: false`, `power.connects[].split_cuts: null`, `power.tapcell_master: gf180mcu_fd_sc_mcu7t5v0__filltie`, `power.placed.tapcells: 166`, `def_net_names.single_pin_markers: 0` with no unresolved single-pin nets. It stays the verbatim response and is truthful about the flow's own intermediate stream: `gds_dbu_um: 0.0005`, `gds_path` in the gitignored `layout/.klt/` scratch — not the committed stream, which carries density fill after the DBU export. |
| `dbu_export.py` | The checked final export at the foundry database unit, shared by both partitions (#311): gf180mcu's `geom.rb` requires 0.001 µm and klt's working grid is 0.0005 µm (`klt gen`, #5721), while klt 0.9.2's `output_dbu_um` refines only (#4482). Every integer the stream stores must be even — an odd one fails with its cell and layer and nothing is published. The one exception, `--pin-markers`: the P&R single-pin net markers (2-DBU boxes carrying their DEF net name in GDS property 1) are re-drawn on the target grid inside the remaining metal of their layer, each checked for coverage. `--assert-dbu` reads a stream and fails unless it declares the target unit. |
| `efuse_otp_ctrl.gds` | Routed GDS (standard-cell GDS views merged in by klt), exported by `dbu_export.py` at 0.001 µm per database unit: coordinates halved exactly, preserving the routed metal (klt 0.10.10 writes no single-pin net markers, so none is re-drawn). The final stream also contains the dummy layers from `fill_partitions.py`. Its sha256 is in `efuse_otp_ctrl.gds.sha256`; the sidecar and `pnr.attest.json` are what identify the final stream, the response above the intermediate one. |
| `efuse_otp_ctrl.asbuilt.v` | `verilog_path` output: the as-built gate-level netlist (CTS buffers, resizes, antenna diodes included). This, not `rtl/efuse_otp_ctrl.gl.v`, is the reference for the controller LVS run. |
| `efuse_otp_ctrl.spef`, `efuse_otp_ctrl.sdf` | The post-route extraction and its SDF, written by the `post_route_spef` / `post_route_sdf` pass of the same seed-1 run that produced the files above (klt 0.10.10, OpenROAD `26Q3-1510-g6cb3f2b704`): parasitics from the merged routed GDS (`klt extract`, deck `gf180mcu`, standard cells abstracted, net names from the routed DEF), SDF from the OpenSTA session seeded from the route-stage checkpoint at the flow's own liberty corner `gf180mcu_fd_sc_mcu7t5v0__tt_025C_1v80`. `(TIMESCALE 1ns)`, 700 `INTERCONNECT` entries (all 0.000: one series R into a lumped C per net), 963 `IOPATH`. Each has a sha256 sidecar. The re-run that produced them left the GDS, DEF, as-built netlist and `fill-ctrl.report.json` byte-identical. Consumer and result: [`../sim/controller-post-route-fv/`](../sim/controller-post-route-fv/README.md) (#305; uncited). |
| `attest.sh` | Writes both T1 item 2 envelopes with the pinned klt's own producer, `klt signoff --attest 2 --input <stream>`: `pnr.attest.json` (digital) and `../signoff/item2-analog.attest.json` (analog). `--check` re-attests and fails (exit 3) if either committed envelope has drifted. The digital regeneration claim is a geometry digest, read from `klt stats --geometry-digest --format json`'s `geometry_digest`; every field is the producer's. |
| `efuse_otp_ctrl.def` | Routed controller DEF from the same P&R run. The three standalone STA requests read it directly. [Timing replay and input hash](../sta/README.md) |
| `pnr.attest.json` | The T1 item 2 (digital) envelope: `klt signoff --attest 2` bound to the routed GDS (readable, non-empty top cell, dbu on grid), with a `layout/pnr.sh` regeneration claim (geometry digest, so GDS write times do not matter). |
| `export_ctrl_views.sh` | Writes the controller's `efuse_otp_ctrl.lef` and `.lib` in the two hard-macro packages from the committed routed DEFs with OpenROAD (tt_025C_3v30, 100 ns, placement-estimated wire RC). `--check` exits 3 on drift. |
| `lvs.sh` | Runs `klt lvs` with the pinned klt (`signoff/klt-pin.txt`) on `efuse_otp_ctrl.gds` against `efuse_otp_ctrl.asbuilt.v` and keeps the JSON report as found. `--check` re-hashes the stream, the netlist and the deck against the committed report; `--rerun` re-runs the compare — klt's own rerun for the analog parts, and for `lvs-ctrl` a fresh portable regeneration from the same shared request diffed against the committed evidence with the pinned klt's verdict-field rules (its report records `reference_conversion.pdk_root` as the `$PDK_ROOT` token, which pinned klt's own rerun resolves as a cwd-relative path, klayout-tools#7589). Checks leave the committed reports untouched. The gate-level reference resolves each standard cell's pin order from the library's own spice/cdl under `<PDK_ROOT>/gf180mcuD/libs.ref` (`PDK_ROOT`, default `~/.ciel`, passed to klt as `reference.pdk_root` and re-resolved from the environment at replay, so a relocated root verifies too), so CI (which installs no PDK) cannot run it. |
| `lvs-ctrl.report.json` | Committed `--format json` LVS report (T1 item 4, digital): `status: match`, `power_connectivity.status: match` — see "LVS" below. |
| `erc.sh` | Runs `klt erc` with the pinned klt on `efuse_otp_ctrl.gds` with `erc-ctrl.spec.json` (T1 item 11, digital), `--findings-only --omit-antenna-tables --deck gf180mcu`, and keeps the JSON report as found. `--check` re-hashes the stream, the spec and the deck against the committed report (`--rerun` re-runs the finding pass; the report does not echo `--top`, which replays only because the stream has a single top cell). `--negative-control` drops the Metal4 strap layer (and the vias naming it) from a scratch copy of the spec and requires both supplies to fragment. Needs no PDK and no OpenROAD — CI runs both. |
| `erc-ctrl.spec.json` | The ERC supply spec: `VDD`/`VSS` as `kind: "supply"` nets, a stackup through every `power.straps[].layer` of `pnr-report.json` (Metal1, Metal4, Metal5 — and the rest of the routing stack, so nothing the supply touches is invisible to the graph), and the two well/substrate ties: each merged `Nwell` shape must hold an n-well tap (`Comp ∩ Nplus`, the gf180mcu tap boolean) reaching VDD, and the p-substrate (top-cell extent minus `Nwell` — gf180mcu bulk is a p-type substrate with no drawn p-well) must hold p-taps (`Comp ∩ Pplus`) reaching VSS, both through `Contact` up to the Metal1 rails. The `VNW`/`VPW` texts inside the library cells are tap pin names, not separate domains, so no `islands`/`same_net_as` declarations. |
| `erc-ctrl.report.json` | Committed `--format json` ERC report (T1 item 11, digital, the `erc` part of the compound `11.digital` citation in `signoff/block-manifest.json`): `erc_status: clean`, zero findings, `VDD`/`VSS` each one island, both ties checked (no degenerate skips), `erc.supply_short.substrate` checked (the deck's `DNWELL` isolation layer makes the substrate-continuity pass decidable; the n-well taps stay in their well bodies, the p-taps in `vsubs`, so no cross-join). `status: not_checked` and exit 4 are the antenna half, deliberately ungraded. `erc_coverage.layers_in_stream_without_declaration` (quoted, claimant-enforced by item 11): `21/10`, `63/63`, `204/10`. Measured on the committed stream: all three carry text only and no polygons, so none is conductor or strap geometry and none is a declared stackup layer (Poly, Metal1-Metal5). `21/10` holds 1178 `VNW` texts and `204/10` 1178 `VPW` texts (the foundry cells' well-pin names), `63/63` holds 5684 foundry-library comment texts (`& Vendor`, `& Product`, `& Version`, `& Metric`, 1421 each). The list is a strict subset of the digital DRC `layers_in_stream_without_rules` row: the four that drop out are `34/10`, `36/10`, `81/10` (the spec's three `label_layers`) and `0/0` (1422 polygons, bounding boxes equal to cell pitch by row height, e.g. 560x3920 nm for `fill_1`, consistent with a cell outline); why klt's ERC list omits `0/0` was not investigated. The well ties are declared in the spec (`nwell_vdd`, `psub_vss`), not derived from these texts. |

## Reproduce

```sh
layout/pnr.sh --check            # cheap: input netlist and deck hashes, GDS sha256, declared dbu, SDF/SPEF sidecars
layout/pnr.sh --check --rerun    # full: re-runs OpenROAD and the SPEF pass (about 4 minutes)
layout/pnr.sh && layout/attest.sh   # regenerate, then re-attest (both item 2 envelopes)
layout/attest.sh --check         # exit 3 = an item 2 envelope has drifted (CI runs this)
layout/lvs.sh --check            # LVS report input hashes current (exit 3 = drifted)
layout/lvs.sh --check --rerun    # full replay, controller included (needs the PDK; exit 3 = drift)
layout/erc.sh --check            # ERC report input/spec/deck hashes current
layout/erc.sh --negative-control # supply spec fails when a strap layer is missing
```

Needs `openroad` on `PATH` and the gf180mcuD PDK (`PDK_ROOT`, default `~/.ciel`).
`layout/.klt/` is scratch and is gitignored.

## Assumptions

- **Clock period 100 ns** (`constraints.clock_period_ns`) is a P&R target chosen
  to drive CTS and timing-driven steps, not a requirement from the spec: the spec
  states no clock frequency. The `worst_slack_ns` in the report is against this
  assumed period, so it is not evidence of a timing margin (STA is a separate
  item).
- The controller uses 40 % target utilization, a 10 µm core margin and seed 1.
  Its 165.355 µm square die accommodates the fill described below.
- Only the typical-corner liberty is used for the P&R timing figures; the
  report's `corners` are not a PVT sign-off.

### 2 × 2 demo variant

`layout/variant-2x2/` holds the routed controller at `ROWS` 2, `COLS` 2, `AW`
2, produced by `rtl/variant-2x2/run.sh` through `layout/pnr.sh`'s gate and
post-route steps (`spec/demo-variant.md`; decision 0009 records it as a variant and does not change the spec row, so
none of it is cited under `signoff/`). `variant-2x2/pnr-request.json` is
`pnr-request.json` with one change, `utilization_pct` 30 instead of 40: at
40 % the 131-cell netlist mapped by klt 0.9.2 derives an 87.84 µm core height and klt refuses the
floorplan, because the `gf180mcu_7t_6M` preset's Metal5 strap pair needs
94.08 µm (`offset_um` 44.8 plus 49.28 for the stripe pair). At 30 % the core
of the current 98-cell netlist (klt 0.10.10) is 9061.79 µm² (38.2 % placed) in
a 116.55 µm square die (DIEAREA 233100 × 233100 DBU at 2000 DBU/µm; the
32 × 8 die is 162.845 µm); the 40 % floorplan was not retried on it, with the same PDN
preset, `power.tapcell.distance_um` 15, seed 1 and I/O layers. Route stage
reached, 0 route DRC, 0 antenna violations, `power.pdn: true`, 78 tapcells,
48 endcaps, 325 fillers, no single-pin markers and 17 pins (all 15 signal
pins on the north edge; the 32 × 8 puts its 57 on the south). `pnr-report.json`
is the verbatim response; `efuse_otp_ctrl.gds` is the 0.001 µm export after
density fill (`fill-ctrl.report.json`, all seven rules pass), sha256 in the
sidecar; two consecutive runs on one host produced the same bytes.
`efuse_otp_ctrl.gds`, `efuse_otp_ctrl.def` and `efuse_otp_ctrl.asbuilt.v` are
gated by bytes in `check:ci` (#479, #541):
`scripts/ci/check_variant_outputs.py` hashes the DEF against the digest
`sta/variant-2x2/sta-100ns.report.json` records for it, and the as-built
netlist and the GDS against the `.sha256` sidecars published beside them.

The 2 × 2 **array** sits beside it (#466), produced by
`design/variant-2x2/run.sh` through the 32 × 8 flow's own stage scripts
pointed at these directories: `design/variant-2x2/gen_netlist.py` derives the
2 × 2 netlist from the committed 32 × 8 one (`design/README.md`);
`layout/regen-gds.sh --dir layout/variant-2x2` generates the stream from it
with the same routers, whose array shape is the netlist's now
(`gen_efuse_otp.array_shape`; the 32 × 8 stream still regenerates byte for
byte); `layout/drc.sh --dir` runs the array top through the curated and native
decks; `layout/check_fuse_lvs.py` replays the fuse-aware LVS and its
controls. Top cell `efuse_otp_array`, bbox −20.86, −122.00 → 268.36, 41.84 µm:
**289.22 × 163.84 µm**, `demo_variant_size.py`'s figure for 2 × 2 on the
committed reports exactly (`spec/demo-variant.md`, DV4: the fixed periphery
and the router's absolute constants hold at two rows and two columns; that
report is the snapshot at `690447f` and records 290.31 µm for the column
pitch the array had before #581). All 101 cells the two streams
share are identical in their own shapes, texts and instances; `efuse_row`
holds two bitcells instead of eight. Evidence, none of it cited under
`signoff/`:

| File | Result |
|---|---|
| `drc-array.report.json` | Curated deck, array top: `status: clean`, 0 violations, 87 rules checked (the 32 × 8's count). |
| `drc-array.native.report.json` | Native deck (`gf180mcuC`, `decks=all`): `status: clean`, 0 violations, 763 rules checked, the same 27 `EF.*` rules as the 32 × 8. |
| `lvs-array.report.json` | Intact 2 × 2 against its netlist: **match**, 0 errors, 53 nets and 84 devices paired, 4 layout / 4 reference fuses. Released-tool evidence (the producer pinned in `check_fuse_lvs.py`, not the signoff pin). |
| `lvs-array.swap.report.json` | SENSE_EN / PROG_STROBE pairings interchanged: **mismatch**, both swapped pairs rejected. |
| `one-fuse-bridge.gds`, `lvs-array.bridge.report.json` | One Metal1 bridge over BL and N at one fuse, placed on the top: **mismatch**, the unmatched `ARR[0]_B[1]_XF` and its select, and the merged `ARR[0]_B[1]_N`. The bridge stream is committed so its report names a file the tree holds; the replay re-derives it from the intact stream and requires the same bytes. |
| `efuse_otp_array.report.json`, `fill-array.report.json`, `efuse_otp_array.gds.sha256` | Generator report (its `caveat` and `program_path` texts claim nothing that was recorded for the 32 × 8), the fill (every rule passes) and the stream's sha256. |

```sh
design/variant-2x2/run.sh           # regenerate every stage
design/variant-2x2/run.sh --check   # netlist, stream (sha256 too), both DRC reports replayed, three LVS reports replayed
```

The five physical stages, netlist to the via2 landing gate, are one sequence,
`array_stages` in `design/lib/array_stages.sh`, which this driver and
`design/variant-8x8/run.sh` each run on their own rows, columns and
directories; the 8 × 8 driver's hard-macro export and its separate via2 gate
follow it.

### 8 × 8 statistical variant & hard-macro integration packages

`design/variant-8x8/`, `layout/variant-8x8/`, `rtl/variant-8x8/`,
`sta/variant-8x8/` and `verification/variant-8x8/` hold an intermediate 64-bit
(`ROWS` 8, `COLS` 8, `AW` 6) array and controller variant built through the same
parameterized generators and stage gates as the 32 × 8 target and 2 × 2 variant
(none of it cited under `signoff/`):

- **64-bit array (`layout/variant-8x8/efuse_otp_array.gds`)**: raw bbox
  −20.86, −122.00 → 1079.20, 173.36 µm (**1100.06 × 295.36 µm**), curated DRC
  `clean` (0 violations), native `gf180mcu` DRC `clean` (0 violations, 27 `EF.*`
  rules), 0 unlanded `Via2` (of 4703), and fuse-aware LVS **match** (197 nets,
  348 devices, 64 eFuses paired; single-fuse Metal1 bridge and
  `SENSE_EN`/`PROG_STROBE` swap negative controls both caught).
- **64-bit controller (`layout/variant-8x8/efuse_otp_ctrl.gds`)**: `ROWS=8`,
  `COLS=8`, `AW=6` synthesized and placed-and-routed at 35 % utilization into a
  **138.160 × 138.160 µm** square die (`0` route DRC, `0` antenna violations,
  `0` stock `gf180mcuD` `11K` DRC violations, `PR_bndry 0/0` matching LEF
  `SIZE`), 5-corner routed STA at 100 ns (`+89.41 ns` worst setup slack at
  `ss_125C_3v00`, `+0.64 ns` worst hold slack at `ff_n40C_3v60`), 13/13 cocotb
  tests across `PULSE_US ∈ {1, 10, 100}` (exhaustive 64-address one-hot
  `(row_sel[7:0], col_sel[7:0])` decode), and 5/5 per-behaviour RTL mutants
  killed.
- **Origin-normalized hard-macro packages (`layout/export_macro_views.py`)**:
  shifts `efuse_otp_array` to `(0, 0)` on the `0.56 × 3.92 µm` standard-cell
  site grid, brings perimeter routing pins out on `Metal3` (`row_sel[*]`, West)
  and `Metal4` (`col_sel[*]`, `clk`, `prog_strobe`, `sense_en`, `sense_out`,
  South; `VPROG`, West/East; `VDD`/`VSS`, North `Metal4` + East `Metal5`),
  draws `PR_bndry (0/0)` `(0, 0 .. W, H)` matching LEF `SIZE`, asserts zero
  `Pad (37/0)` shapes, and exports `GDS`, `LEF 5.8` (exact complement `OBS`),
  `Liberty (.lib)`, blackbox `Verilog (.v)`, and CDL `SPICE (.spice)` (plus
  companion `efuse_otp_ctrl.{lef,lib,v}`):
  - `layout/variant-8x8/macro/`: **1126.720 × 321.440 µm** (`0.362173 mm²`, 23 pins, 64 bits).
  - `layout/macro-32x8/`: **1126.720 × 850.640 µm** (`0.958433 mm²`, 47 pins, 256 bits).
  The collar is drawn at the array's own pitch (`STEP_X_UM`, 135.14 µm since
  #581) and tap coordinates; the packager checks the number and displacement
  of the streamed column drivers and bit rows against the SPICE shape and
  expected pitch (`check_pitches`), including individually referenced cells.
  It also refuses a tap whose via is not wholly on the array metal under it
  (`require_metal_under`: the `col_sel`
  lanes, 0.30 µm wide and centred 36.28 µm east of the column origin, moved
  0.03 µm west when `efuse_ls` narrowed, and a via3 on the old coordinate
  hung 0.01 µm off its lane, which the foundry deck reports as `V3.3b`).
  Both packages are verified to **0 violations** under stock `gf180mcuD`
  (`metal_top=11K`, `decks=all,-cup`, `run_mode=deep`) KLayout DRC, **match**
  under hierarchical Foundry KLayout `gf180mcu.lvs` (`5LM`, `11K`,
  `top_lvl_pins=true`), and **match** under fuse-aware anchored `klt lvs` (with
  pin-swap and single-fuse-short negative controls).

```sh
design/variant-8x8/run.sh --check   # 8 x 8 netlist, stream, curated/native DRC, fuse LVS, macro views
rtl/variant-8x8/run.sh --check      # 8 x 8 synthesis, P&R, 5-corner STA, functional & mutation reports
```

### Analog partition

Analog-partition layout (T1 item 2): `efuse_otp_array.gds`, generated from the
netlist `design/efuse_otp_array.spice`. All eight cells of the analog hierarchy
are routed: `efuse_ls`, `efuse_rowdrv`, `efuse_coldrv`, `efuse_comp` and
`efuse_sense` (LVS `match`; see "efuse_ls routing", "efuse_rowdrv /
efuse_coldrv routing" and "efuse_comp / efuse_sense routing" below), plus
`efuse_bitcell`, `efuse_row` and the array top `efuse_otp_array` (LVS `match`
under pinned klt 0.10.10, the fuse compared by topology only; see
"efuse_bitcell / efuse_row routing", "efuse_otp_array top-level routing" and
"efuse_otp_array LVS probe & PDK runset probe" below).

| File | Role |
|---|---|
| `gen_efuse_otp.py` | Generator entry point: the CLI, `build`, hierarchy assembly, fuse verification, export and reporting (#340 split it out of the former single file). Reads the netlist; one cell per subcircuit, named as the subcircuit. The routing itself is drawn by the per-cell router modules below, which `build` calls in dependency order with one shared `Builder`. The working grid stays klt's 0.0005 µm (the 0.005 µm rule grid and the import rescale are stated in source dbu); at the final write `dbu_export.coarsen` exports at the foundry 0.001 µm (#311), the emitted stream is read back, the fuse comparison re-run on it and its actual dbu reported. |
| `analog_core.py` | The shared core: the SPICE parser, `masters` and `Klt`; the grid and shared routing-layer constants; and `Builder` — leaf generation (MOS from `klt gen mos_array` at the netlist W and L; the fuse as the PDK primitive; the resistors as `klt gen res_array` strips at the netlist's stated `r_length`/`r_width`, see "Resistors" below), implant growth, the placement contract (`extent`, `footprint`, `place`, `size`: a cell's extent is its bounding box without the layers `klt gen` sizes to the deck, `OVERHANG_LAYERS`, so their reach overhangs the floorplan and moves no cursor, #581) and the shared box/cut/label/stack drawing primitives. |
| `route_ls.py` | Router module: draws `efuse_ls` (`ls_cell`) — the level-shifter floorplan and its signal, supply and label helpers. |
| `route_drivers.py` | Draws `efuse_rowdrv` and `efuse_coldrv` from the routed `efuse_ls` and leaf devices. The column driver supplies its rail positions and via-dependent lane ends to the shared row router. |
| `route_sense.py` | Draws `efuse_comp` and `efuse_sense`. Its `_unit_pins` and `_row_channels` helpers connect pins to tracks above the row and taps to supply rails below it for both cells and `efuse_coldrv`. |
| `route_array.py` | Router module: draws `efuse_bitcell` and `efuse_row` (`bitcell_cell`, `array_row_cell`, M1–M3) and wires the array top `efuse_otp_array` (`route_array_top`, M2–M5, connecting the rows, as many row drivers, the column drivers and the sense block). `rows` and `cols` are arguments, the netlist's shape (`gen_efuse_otp.array_shape`): 32 × 8 here, 2 × 2 for the demo variant above. |
| `regen-gds.sh` | Reproduce the files below with the pinned klt (`signoff/klt-pin.txt` through `signoff/klt.sh`; #581 moved the generator off its own 0.9.2 pin) and the pinned PDK (`sim/pdk.json`); `--check` exits 3 on drift and also verifies the sha256 sidecar. `--dir DIR --netlist PATH` generates DIR's stream from another netlist the same way (`design/variant-2x2/run.sh`). After density fill, `order_gds.py` sorts complete GDSII boundary elements within each consecutive run. This makes contact and fill polygon order reproducible across KLayout builds. |
| `fill_partitions.py` | The density-fill generator (#310): adds COMP/Poly2/Metal1–Metal5 dummy shapes (datatype 4, the layers the PDK density rules count) inside the design extent, respecting every dummy keep-out the native deck checks. Refuses (exit 5) when any of the eight density rules would still fail; writes `fill-array.report.json` / `fill-ctrl.report.json`. See "Density fill (#310)" under DRC. |
| `fill-array.report.json` | The analog fill report: extent, per-layer drawn/fill/total percentages against each rule's bound, shape counts and the keep-out values used. |
| `efuse_otp_array.gds` | The committed stream, at 0.001 µm per database unit. Top cell `efuse_otp_array`. Every coordinate of the working layout is even (checked), so the 2:1 coarsening preserves the micron geometry exactly; the fuse cell lands back on the PDK stream's own 0.001 µm grid. |
| `efuse_otp_array.gds.sha256` | sha256 of the stream (below). |
| `efuse_otp_array.report.json` | Every device cell with its model, W, L and fingers, the array pitch and bounding box, the `routed` block naming all eight routed cells and their M1–M5 planes, the `program_path` block recording the full supply-to-return program path's layers, widths, via counts and limiting segments against the ≥ 10 mA target (A2, #407), and the resistors' disposition block. `efuse_coldrv__Mdrv` carries `m: 3` (drawn as three placed units). |
| `drc-ls.report.json` | Committed `klt drc` report of the routed `efuse_ls` cell (top `efuse_ls` of this stream), written by `layout/drc.sh`; `status: clean` under the same curated deck as the partition reports (see "DRC" below). |
| `drc-rowdrv.report.json`, `drc-coldrv.report.json` | The same for the routed `efuse_rowdrv` and `efuse_coldrv` cells (tops of this stream); `status: clean`. |
| `drc-comp.report.json`, `drc-sense.report.json` | The same for the routed `efuse_comp` and `efuse_sense` cells (tops of this stream); `status: clean`. |
| `drc-bitcell.report.json`, `drc-row.report.json` | The same for the routed `efuse_bitcell` and `efuse_row` cells (tops of this stream); `status: clean`. |
| `lvs-rowdrv.report.json`, `lvs-coldrv.report.json` | Committed `klt lvs` reports of the routed `efuse_rowdrv` and `efuse_coldrv` cells against their `.subckt`s, written by `layout/lvs.sh`; both `status: match` — see "efuse_rowdrv / efuse_coldrv LVS" below. |
| `lvs-bitcell.report.json`, `lvs-row.report.json` | Committed `klt lvs` reports of the routed `efuse_bitcell` and `efuse_row` cells against their `.subckt`s, written by `layout/lvs.sh`; both `status: match` with the fuse as a two-terminal device (under klt 0.9.2, which has no fuse model, both were `mismatch`) — see "efuse_bitcell / efuse_row LVS probes" below. |
| `lvs-array.report.json` | Committed fuse-aware `klt lvs` report of the routed `efuse_otp_array` against `.TOP` of `design/efuse_otp_array.spice`, written by `layout/check_fuse_lvs.py` with released `klayout-tools==0.10.9`; `status: match`, 485/485 nets and 876/876 devices paired including 256 eFuses, `power_connectivity.status: unchecked` — cited for item 4 (analog) and as the LVS member of `11.analog`; see "Fuse-aware LVS" below. |
| `lvs-array-probe.report.json` | Committed pinned-klt top-level `klt lvs` probe of the routed `efuse_otp_array` against `.TOP` of `design/efuse_otp_array.spice`, written by `layout/lvs.sh`; `status: match` (separately named probe, not cited), 485/485 nets and 876/876 devices paired including 256 eFuses — see "efuse_otp_array LVS probe & PDK runset probe" below. |
| `lvs-ls.report.json` | Committed `klt lvs` report of the routed `efuse_ls` cell against its `.subckt` in `design/efuse_otp_array.spice`, written by `layout/lvs.sh`; `status: match` — see "efuse_ls LVS" below. |
| `lvs-comp.report.json`, `lvs-sense.report.json` | Committed `klt lvs` reports of the routed `efuse_comp` and `efuse_sense` cells against their `.subckt`s, written by `layout/lvs.sh`; both `status: match` — see "efuse_comp / efuse_sense LVS" below. |
| `demo_variant_size.py` | Sizes small-array variants of the array top from the committed reports (stdlib only, reads no stream): scales the committed 32 × 8 bbox by the column and row pitch for 1 ≤ rows ≤ 32 and 2 ≤ cols ≤ 8, adds the committed controller die as an upper bound (or, per `--measured-controller RxC=DIR`, a placed-and-routed variant's own die as a measurement), the die-level pad list and the fit against the smallest wafer.space slot. [`spec/demo-variant.md`](../spec/demo-variant.md) quotes its output (#447); unit tests in `test_demo_variant_size.py`. |

```sh
layout/regen-gds.sh           # rewrite the files
layout/regen-gds.sh --check   # exit 3 = drifted
layout/drc.sh                 # rewrite curated DRC for nine tops and native DRC for the two partitions
layout/lvs.sh                 # rewrite the LVS reports (lvs-ctrl needs the PDK; the analog parts do not)
layout/attest.sh              # re-attest afterwards (writes ../signoff/item2-analog.attest.json)
```

The filled array hashes to `3daff4ff07b9d53c37cdff658369d07d7dd033dbc23575ffe9222bd6d2f583e5`.
The #407 program-current repair (#407, 2026-12-26) changed it from
`1115cba4f106757efb6c2046c5d51591ddffefbafacc65687425f51bff052c53` without
moving a cell or a pin: the top-level router widened the bl jumper from 4.0 to
6.0 µm and the vprog jumper from 1.60 to 2.40 µm, and added via cuts inside
existing metal (via4 ×96 at the bl jumper, ×144 at each M5-to-M4 supply bus
tap, ×30 at each vprog feeder-to-jumper landing; 15 via2/via3/via4 at each
row return tap). The routed selected-cell current at the worst corner rose
from 9.98459 mA to the value recorded under "Complete selected program-current
path" below.
Re-routing the array at the signoff pin (#581) changed the filled stream from
`40f7f4cd0fd6f97c9a767584c14fed588ea781d6087a6a27e367e9dddcbf9841`: `klt gen` 0.10.x draws the
6 V Dualgate 0.11 µm wider per side, the 6 V PMOS Nwell 0.01 µm and the short
resistor's salicide block 0.51 µm wider across the body, which stopped the
generator in `bitcell_cell` (the rotated select's drain strap no longer faced
the fuse out pad). Every floorplan anchor, cursor and size is now taken on a
cell's extent without those layers (`Builder.extent`, `OVERHANG_LAYERS`), so
they overhang it instead of moving it; the fuse geometry is unchanged
(`verify_fuse` guards it). The drawn geometry that moves is the reverse of the
#376 shifts below, measured on the leaf instances: the three `Mdrv` units in
`efuse_coldrv` step back west by 0.12/0.30/0.48 µm and `Mrs` by 0.57 µm (the
cell 0.57 µm narrower, so the array column pitch returns from 135.71 to
135.14 µm, the top-level stream 4.48 µm narrower east and the row drivers
0.03 µm further east), the two 6 V PMOS in `efuse_ls` step back 0.09 µm each
(the cell 0.03 µm narrower east), and the two `ppolyf_u` resistors in
`efuse_sense` sit 0.22 µm lower in their rows (the salicide block klt gen
draws past the body is no longer in the footprint). `efuse_bitcell` moves
nothing but the select's Dualgate, which now overhangs its guard ring by
0.08 µm (0.20 µm on a 6 V PMOS, where 0.9.2's grown layer reached 0.09 µm);
the routing follows the pads (all LVS reports still match) and every DRC
report stays clean. The routed program-current measurement is not carried
over to this stream (see the program-current path below).
Top-level array integration (#307: wiring the 32 rows, 32 row drivers, 8 column
drivers and `efuse_sense` on M2–M5 without modifying any constituent cell, see
below) changed the filled stream from
`5e553ab4dd5bf90555423260ff6f40e9f4bd611277fe37d775b22963559a51c9`; the fuse
geometry is unchanged (`verify_fuse` guards it). Before that, the `efuse_bitcell` / `efuse_row` routing (#306, PR #312: select NFET placed rotated 180° with the bitcell's four nets drawn, plus the row's shared wl/vss rails and per-column bl lanes, see below) changed the filled stream from `0ba0e28ab9a9efd531d5c190863b96c9edda5a6770c3e8f6e3c8c356ba16d806`.
At open_pdks `f6eeac7`, `regen-gds.sh --check` rebuilds and byte-compares
the filled 0.001 µm stream and its fill report. Before that, the grown-left placement fix (#376) changed the filled stream from `fb7df824035300e7f4bf01d05a45970f911c5034eaa32b0c1c96cec07df3f25d`:
`place()` now lands a grown leaf's west (grown) bbox edge at the cursor x — the same
extent the row cursors step on — instead of its pre-growth west edge, so a grown leaf
after an ungrown neighbour keeps the full `GAP_UM` grown separation. The drawn geometry
that moves is every grown leaf shifting east by its west overhang: the two 6 V PMOS in
`efuse_ls` (+0.09 µm each, the cell 0.03 µm wider east), the three `Mdrv` units in
`efuse_coldrv` (+0.12/+0.30/+0.48 µm, the cell 0.57 µm wider, so the array column pitch
grows 135.14 -> 135.71 µm, the top-level stream 4.56 µm wider east and the row drivers
0.03 µm further west), and the two `ppolyf_u` resistors in `efuse_sense` (+0.30 µm each,
interior to that cell's bbox); `efuse_comp` and `efuse_bitcell` move nothing (no grown
leaves), the routing follows the pads (all LVS reports still match), and every DRC
report stays clean. The third Metal2 fill pass (#365) changed the filled stream from `48c590fc6095311d9c286d3d2093e004952aef7585eb2ac28c18dfa5f8918d9c`: 1404
2 µm Metal2 dummy squares were added where the 6 µm and 3 µm passes left free area, and
no other layer moved. Before that, the via2 Metal3-enclosure fix (#308) changed the filled stream from `02994974b6b89ea8c17bb94a665f79eaf1f926072717c500980dad79320fc4f0`: every M3 end
that lands a via2 cut in `efuse_ls` (the six marked `LS_W3N` strip ends) and `efuse_coldrv` (every
lane end) now reaches 0.06 µm past the cut edge, closing V2.4b/V2.4c there while lane widths,
positions and spacings are unchanged. Before fill and that fix, the stream
(after routing `efuse_comp` and `efuse_sense`, replacing the two ideal
resistors with PDK `ppolyf_u` devices sized for their terminal resistance
(5.08 µm x 1 µm and 0.8 µm x 1.05 µm, see "Resistors"), and ending every
narrow Metal3 lane in those two cells 0.20 µm past its via2 centre so
V2.4b/V2.4c report zero markers there) hashed to
`96034f41c9fda63a9c49e602ded0899c5021852d4236b5aca254ecef1631dff4`.
The previous unfilled hash
`b93cb3be5a0e34f2a1741107995170a1f148f27564be696284f1523a87340c11` was the
stream exported at the foundry 0.001 µm database unit (#311) before those cells
were routed. Before it
`133922ed156c68534147da03101307feff268163c732b4b3c3cbf997b6293b98` was the same layout at
0.0005 µm after the via2-landing fix: via2
cuts with no M3 above them were dropped, and pin-level via2 is cut only where an M2 pad exists.
Before that, `4cf5b69431e9523935b18eb4d04ef5227884bf5d885ff20bde165628dfa9ec7f` was the
stream the `efuse_rowdrv` / `efuse_coldrv` routing produced (#273), still carrying the unlanded
via2; before it
`bf79985e4a0a15aaad4eeb56d8bbbb9652a9dd5de1c8bda8ddbebed56a36a0dc` was the stream with only
`efuse_ls` routed; before that `a48866157cd4753e17e112eab70e1e39128ee1c0085e3d311d890a6aaee8fafc` was the
placed-only stream at the same pin (itself a re-run of the 0.8.0 stream
`186be6b6e0ba5200154a20b6e66bda85b629aea378d76b6e683918dd0d412224`, byte-different
only in GDS record order — klayout-tools#5499 stopped writing KLayout's
`$$$CONTEXT_INFO$$$` structure; streams carry no write time, so the check is a
byte compare). CI runs `layout/check_via2_landing.sh` on both streams (the via2 overlap
check) and verifies the report input hashes, but neither re-measures the enclosure: a
fresh report can carry V2.4b/V2.4c markers and still pass both. The enclosure result is the
V2.4b/V2.4c count in the native array report, replayed locally with
`layout/drc.sh --check --rerun`.

## efuse_ls routing

`efuse_ls` (the program-path level shifter, 6 MOS, no fuse) is routed by
`route_ls.py` (`ls_cell`) — the one cell in the analog stream that is a
circuit rather than a placement.

- **Floorplan (stated).** Two device rows: NMOS at y = 0 (`XMni` x = 0,
  `XMn1` x = 6.24, `XMn2` x = 12.90), PMOS at y = 12.0 (`XMpi`, `XMp1`,
  `XMp2` at the same column origins). The 3.3 V input inverter
  (`XMpi`/`XMni`) holds column 0; the cross-coupled 6 V latch inverters hold
  columns 1 and 2 — each voltage family stays in one row, and within a column
  a device's source, drain and gate pads land near-vertically aligned.
- **Planes.** M1 carries the device pads and the guard-ring taps (all `klt
  gen` ports are M1). M2 carries everything horizontal: the `vss` rail below
  the NMOS row, the `vprog` wire joining the two 6 V PMOS rings across the
  channel top, and per-net channel runs. M3 carries everything vertical:
  one stub per connected pad. Via1/via2 are the deck's fixed 0.26 µm squares
  on 0.4 µm M2 landing pads.
- **Supplies tie through the rings.** Every source pad is merged into its own
  guard ring with an M1 bridge (source and body are one net per device), and
  each ring leaves the island at one tap: `TAP_S` for the NMOS row and the 6 V
  PMOS pair, `TAP_W` for `XMpi` (`vdd33` exits west; it has a single
  connection, so it needs no rail).
- **What is connected.** All 7 nets of the `.subckt`: `in`, `inb`, `x1`,
  `out`, `vdd33`, `vprog`, `vss` — including the internal `inb`/`x1`, so the
  extracted cell's net names are the netlist's (each net also carries a text
  label on the Metal1 label layer 34/10, which is how `klt lvs` anchors the
  five `.subckt` pins by name below).
- **`gen-compose` is not used.** Re-probed at the pin before committing to
  hand-drawn routing (klayout-tools 0.9.2, two-row floorplan, per-net planes,
  via-drop routing): the same 4 of 7 nets the #73 note measured on 0.8.0
  (`inb`, `vss`, `vdd33`, `vprog`) still come back unrouted ("crosses
  already-routed net"), so every net here is drawn by the generator instead.

## efuse_ls LVS (first analog compare at the pinned klt)

`layout/lvs.sh`'s `ls` part extracts `efuse_ls` from this stream (layout top
`efuse_ls`, curated `gf180mcu` deck) and compares it against the `.subckt
efuse_ls` block of `design/efuse_otp_array.spice`. The reference is in
simulation form (X cards calling the PDK device subcircuits), so the request
sets `reference.form: "subckt-call"` for klt's automatic conversion; no PDK
or library install is needed (unlike the `ctrl` part). The report is
`layout/lvs-ls.report.json`:

**`status: match`**, with the five `.subckt` pins (`in out vdd33 vprog vss`)
anchored by name (`options.anchor_top_level_pins: true`) — which is what
settles the cross-coupled latch's two-fold automorphism: `XMn1`/`XMp1` and
`XMn2`/`XMp2` are device-for-device interchangeable, so `x1` and `out` could
pair swapped on topology alone. The three report entries are warnings-only
(the subckt-call conversion's `bjt`/`RES` classes with no devices on either
side, and the pin-anchoring note itself); none affects the verdict. What the
`match` reaches is the same pin-to-net correctness as the digital run below —
not rail continuity or current capability.

## efuse_rowdrv / efuse_coldrv routing

Both cells are drawn by `route_drivers.py` (`rowdrv_cell`, `coldrv_cell`), not
by `gen-compose` (the `efuse_ls` section above records why).

**`efuse_rowdrv`** is one `efuse_ls` instance (18.26 × 19.92 µm — `efuse_ls`'s
extent in the committed stream, guard rings included and the layers `klt
gen` sizes to the deck left out, #581,
`x = −1.20..17.06 µm`, `y = −1.71..18.21 µm`) at the cell origin with the five
ports landed as M1 labels on the instance's own pads (`row_sel` = `in`,
`wl` = `out`, `vdd33`, `vprog`, `vss`); there is nothing else to draw.

**`efuse_coldrv`** (133.14 × 29.55 µm — the cell's extent in the committed
stream, guard rings included and the layers `klt gen` sizes to the deck left
out, `x = −1.91..131.23 µm`, `y = −3.15..26.40 µm`: the
extent `gen_efuse_otp.py` reads as `cd_w`, the wider term of `max(bit_w, cd_w)`
against the 23.845 µm bitcell, so it sets the column pitch at `cd_w + GAP_UM` =
135.14 µm): `efuse_ls` at the origin and the twelve MOS devices in one row east
of it, in netlist order (`Mppa Mppb Mnpa Mnpb`, three `Mdrv` units, `Mpra Mprb
Mnra Mnrb Mpr Mnr Mrs`), 2 µm between extents. All 13 nets are drawn:

- **`Mdrv` as `m=3`.** `leaf()` still reads only `W` and `L`; `coldrv_cell`
  reads the instance's `m` and places that many copies of the one `Mdrv` leaf
  cell (each the 10-finger 100 µm unit), so the layout carries 3 × 100 µm in
  parallel like the reference's `m=3` expansion. Their S, G and D are tied by
  the routing below (`bl`, `pg`, `vprog`). `efuse_otp_array.report.json` lists
  `efuse_coldrv__Mdrv` once, with `"m": 3`.
- **Signals.** Every non-supply pin gets via1, a 0.4 µm M2 pad and via2, then a
  vertical M3 lane up to its net's M2 track in a channel above `efuse_ls`'s
  top (0.72 µm track pitch). A device's S lane sits 0.16 µm west of its pin,
  G on it, D 0.16 µm east, so the three lanes are 0.59 µm apart (0.30 µm M3,
  0.29 µm space). M3 meets M2 only at a net's own via2. Nets with one pin
  (`sbl`) need no track and get no via2 either (nothing would land on it; the
  net stays reachable through its M1 label and M2 pad).
- **Supplies.** A source on its body net (all the supply-source devices) is
  merged into its guard ring with the same M1 bridge as `ls_cell`; each ring
  leaves at `TAP_S`, down an M3 lane to its supply's M2 rail below the row
  (`vss` y = −1.5 µm, shared with `efuse_ls`'s own rail; `vdd33` −2.22;
  `vprog` −2.94). Sources off their body (`Mnpa`, `Mnra`, `Mrs`: `mp`, `mr`,
  `sbl`) are signals; their rings still tap `vss`.
- **Entering `efuse_ls` without touching its internals.** `in` by an M3 run
  west off the existing `in` vertical, then up; `out` by an M3 run east off the
  `out` vertical at its drop above `XMp2.D`, then up; `vdd33` at the west end
  of its M2 stub (via2, M3 down); `vprog` by extending its M2 run east (via2,
  M3 down); `vss` by extending its rail east. `efuse_ls` itself changed
  only by dropping its five unlanded D-pad via2 cuts (see the gate below).
- **Via2 landing gate.** via2 rules `V2.3c`, `V2.3d`, `V2.4b` and `V2.4c` are
  unmodeled in the deck, and `metal3.enclosing.via2.1` / `metal2.enclosing.via2.1`
  pass a via2 with no M3 over it or no M2 under it (and LVS cannot see a dead
  cut), so neither DRC nor LVS can catch an unlanded via2.
  `layout/check_via2_landing.sh` counts, per cell, via2 shapes with no merged M3
  above them and via2 shapes with no merged M2 below them (exit 1 on any of
  either); it reports 0 for both in `efuse_ls`, `efuse_rowdrv`, `efuse_coldrv`,
  `efuse_bitcell` (9 via2 under the bl M3 lane), `efuse_row` (72, the
  eight per-bitcell stacks seen flat) and the top. Before the fix the
  M3-above counts were 5, 5, 6 and 208 (the
  D-pad cuts in `_ls_pad3` and `sbl`'s lane cut in `_stack`); an interim
  version that cut at every `net_pins` entry left 2 / 16 with no M2 below in
  `efuse_coldrv` / the top (the two `efuse_ls` M3-to-M3 tie-ins), which the
  one-sided gate did not see. `net_pins` now records whether a pin has an M2
  pad and only those get a pin-level cut. A cell's via2 is judged against the
  metal in that cell's own hierarchy. CI runs the gate on both committed streams,
  the array and `layout/efuse_otp_ctrl.gds` (pass the ctrl stream as the argument);
  as of 2026-11-18 the ctrl stream reports 0 / 0 in each of its three via2-bearing
  cells (`VIA_Via2_VH` of 1, `VIA_via2_3_8960_1200_1_5_1040_1040` of 5,
  `efuse_otp_ctrl` of 1429).

## efuse_comp / efuse_sense routing

`comp_cell` and `sense_cell` in `route_sense.py` use the same pin and channel
routing helpers as `coldrv_cell`. Their M3 lanes extend 0.20 µm past each
end and their M2 supply rails carry `vss` and `vdd33`. The `efuse_ls`
section above explains the choice of routing generator.

- **`efuse_comp`** (42.16 × 18.56 µm — the cell's bounding box in the committed
  stream, guard rings included, `x = 0..42.16 µm`, `y = −2.43..16.13 µm`): the
  seven MOS in netlist order in one row (`XMt XM1 XM2 XMx1 XMx2 XMr1 XMr2`, the
  PMOS trio west, the NMOS quad east), 2 µm between bounding boxes. Every
  non-supply pin gets via1, a 0.4 µm M2 pad, via2 and a vertical M3 lane (S lane
  0.16 µm west of its pin, G on it, D 0.16 µm east) up to its net's M2 track in
  the channel above the row: four tracks (`tail`, `outp`, `outn`, `clkn`).
  Supplies: `XMt`'s source merges into its ring (M1 bridge) and the ring leaves
  at `TAP_S`, down an M3 lane to the `vdd33` rail at y = −2.22 µm; the four NMOS
  rings tap `vss` at y = −1.5 µm the same way.
- **Pin exports.** The five signal-pin nets' lanes (`inp`, `inn` on the input
  pair's gates; `clkn`, `outp`, `outn` on their tracks) extend 0.9 µm above
  the channel, out of the cell's routing, so `efuse_sense` can tie into them
  by overlapping M3 without touching `efuse_comp`'s internals.
- **`efuse_sense`** (173.99 × 31.07 µm — the cell's bounding box in the
  committed stream, guard rings included, `x = 0..173.99 µm`,
  `y = −2.43..28.64 µm`): the twenty leaf instances in netlist order in one
  row (mirror and bias `XMb XRb XMbs XMbp`, legs `XMf XMrf XRref XMsw XMsel`,
  clock gating `XMpca XMpcb XMnca XMncb`, then the `efuse_comp` instance, then
  the latch `XMpqa…XMnbb`), same lane/track/rail scheme with sixteen tracks
  (`vbp nb sref rn1 rn2 mc clkn sbl cp cn mq qb mb sense_en clk sense_out`).
  `vprog` has one pin (`XMsel`'s gate): an M2 pad and label only, no track.
  The `efuse_comp` instance sits in the row unshifted in y, so its rails (same
  two y values) merge with `efuse_sense`'s where the row's rail boxes cross it,
  and its five exported lanes are extended (overlapping M3) up to their nets'
  tracks in this cell's channel — the comparator is entered only through
  shapes it already exposes, the same rule `coldrv_cell` follows for
  `efuse_ls`.
- **Via2 landing gate.** Both cells report 0 / 0 (44 via2 in `efuse_comp`,
  177 in `efuse_sense`; the regenerated top reports 1649).

## Resistors (the `ppolyf_u` disposition)

The schematic's two resistors are no longer ideal `R` cards.
`design/efuse_sense.sch` instantiates the PDK's own resistor symbol
(`symbols/ppolyf_u.sym`, `sm141064.ngspice`'s `.subckt ppolyf_u 1 2 3`), so
the netlist carries `XRb nb vbp vss ppolyf_u r_width=1e-6 r_length=5.08e-6`
and `XRref rn1 sref vss ppolyf_u r_width=1.05e-6 r_length=0.8e-6`, and the
generator draws `klt gen res_array` strips at exactly those dimensions — the
same `SAB`/`RES_MK`/`Pplus`-marked geometry the deck's extraction recognises
as one `ppolyf_u` device per strip at 350 Ω/sq.

- **Which 350 Ω/sq.** `.param rsh_ppolyf_u` in `sm141064.ngspice` (the model
  library) and the curated deck's own `ppolyf_u` entry (module docstring of
  the pinned klt's `decks/gf180mcu.py`, cross-citing the official KLayout LVS
  deck and the magic tech file's `resist (rpp)/active 350000`).
- **The two resistance values.** The model card subtracts per-side deltas
  (`r_dw` = 2.55e-8 m, `r_dl` = 2e-11 m, so `r_l = r_length - 2*r_dl`) from the
  drawn width/length and puts a terminal resistor (`rt1`, `rt2`,
  `.model ppolyf_u_t`, 60 Ω/sq, l = 1 µm, w = `r_w`) in series with the body
  at each end. The *simulated* terminal-to-terminal resistance of a 1 µm-wide
  strip is therefore drawn L/W × 350 plus ≈ 126 Ω of terminals, scaled by the
  width delta. The netlist's lengths are solved for the design's nominal
  values under that complete model (2 kΩ and 400 Ω, decision 0003's
  reference), snapped to the 0.005 µm grid: drawn 5.08 µm x 1 µm (`XRb`) and 0.8 µm x 1.05 µm (`XRref`) give
  2000.0 Ω and 400.39 Ω nominal; `XRref` is drawn 0.8 µm long because the native
  `PRES.1` rule puts the Poly2 resistor's minimum width at 0.8 µm, which the
  0.74 µm solution for 1 µm width violated. Measured, not only computed: both
  `XR` cards from the committed netlist, second terminal and bulk grounded,
  1 V across each, ngspice `.op` at 25 °C with the pinned `typical` and
  `res_typical` sections, read 1999.985 Ω and 400.386 Ω (the generator's
  `ohms_sim_nominal` reports 1999.99 and 400.39; XRref was measured at
  0.74 µm / 1 µm as 399.353 Ω before the PRES.1 change, XRb unchanged). The previous lengths
  (5.425 µm and 1.085 µm) omitted the terminals and read 2127.22 Ω and
  526.59 Ω. The deck's LVS extraction compares the *drawn-geometry* R
  (1778.00 Ω and 266.67 Ω); both
  compare sides compute it from the same stated `r_length`/`r_width`, so they
  agree by construction (`device_parameter_coverage` in `lvs-sense` records
  `R` as compared for both instances; `L`/`W`/`A`/`P` are secondary and not
  compared — disclosed there as `device.geometry_not_compared`).
- **Width.** The two drawn widths are 1 µm (`Rb`) and 1.05 µm (`Rref`). The
  1 µm is an assumption (no sourced minimum beyond the DRC deck's own checks,
  which the strips pass); the 1.05 µm is rule-driven (native `PRES.1`), not
  assumed.
- **Benches.** `sim/sense-margin` and `sim/sense-mc` are value-parametric
  studies of the reference, so their sweep and control deck copies replace `XRref` with a plain
  `R` at the swept value (the same standing as the fuse stand-in; the
  committed netlist is untouched) and `XRb` stays the real device — the decks
  therefore include the model library's `res_*` sections beside the MOS corner
  (`fs`/`sf` have no resistor section in the PDK; those corners keep the
  typical sheet rho, recorded as an assumption in the bench). The probes
  (`sim/sense-margin/probe/gen_probe.sh`) include the same `res_*` section.
  `sim/sense-margin/run.sh` also submits `phys_*` requests that leave the
  committed `XRref` in the deck, so its terminal resistance and corner
  dependence are in the nominal evidence. Re-running the two campaigns
  (including `sim/sense-mc`, which centres its injected variation on a fixed
  reference value) against the real `XRb` and the real `XRref` (whose sheet
  rho moves with the resistor corners, ±20 % at ss/ff) is follow-up scope
  (#321), not done here; the recorded evidence stands as generated with the
  ideal resistors.

## efuse_comp / efuse_sense LVS

`layout/lvs.sh`'s `comp` and `sense` parts extract each cell from this stream
and compare it with its `.subckt` in `design/efuse_otp_array.spice`
(`reference.form: "subckt-call"`, `anchor_top_level_pins: true`, as `ls`).

- `comp` needs no extra options: the cell's seven devices extract one-for-one
  (all single-finger), and the cross-coupled pair's two-fold automorphism is
  settled by anchoring `outp`/`outn` (top-level pins).
- `sense` carries the `rowdrv`/`coldrv` pair of options —
  `flatten_reference: ["efuse_sense"]` (`efuse_comp` compared as its devices,
  not as an instance; `lvs-comp` is the check of that cell) and
  `combine_devices: true` (the W = 60 µm select extracts as six W = 10 µm
  fingers, and the flattened comparator's cross-coupled pair is
  terminal-set-parallel) — plus two the resistors need:
  `reference.deck: "gf180mcu"`, so the subckt-call conversion resolves the
  `ppolyf_u` calls against the deck's device table, and
  `compare_parameters: {"ppolyf_u": ["R"]}`, the documented opt-in that
  replaces the conversion's `0` placeholder with the deck-derived value and
  puts `R` into the compare (without it the class pairs on topology alone and
  the report says so).

| Cell | status | nets (layout / ref / matched) | devices | warnings |
|---|---|---|---|---|
| `efuse_comp` | **`match`** | 8 / 8 / 8 | 7 / 7 / 7 | 3 (`bjt`/`RES` no-device classes, pin anchoring) |
| `efuse_sense` | **`match`** | 20 / 20 / 20 | 28 / 28 / 28 | 4 (adds flatten; and the `ppolyf_u` geometry-not-compared disclosure) |

As with the drivers, `match` is pin-to-net correctness of the placed wires,
not rail continuity or current capability.

## efuse_rowdrv / efuse_coldrv LVS

`layout/lvs.sh`'s `rowdrv` and `coldrv` parts extract each cell from this
stream and compare it with its `.subckt` in `design/efuse_otp_array.spice`
(`reference.form: "subckt-call"`, `anchor_top_level_pins: true`, as `ls`).
Two options beyond `ls`, both klt's documented ones:

- `options.flatten_reference: ["<top>"]` — **`efuse_ls` is compared as its six
  devices, not as a hierarchical instance.** klt's layout extraction is flat,
  so the layout side has one circuit while the reference has `EFUSE_LS` as a
  subcircuit; with no option the compare answers "circuit could not be
  matched" and its hint names this option. Flattening the reference under the
  top (the list keeps only the top circuit) is the supported way, and the
  report discloses it (`topology.flattened`). The `efuse_ls` boundary is
  therefore not separately asserted here; `lvs-ls` is the check of that cell.
- `options.combine_devices: true` — the extractor otherwise reports each of
  the 30 `Mdrv` fingers as its own W = 10 µm device against the reference's
  three W = 100 µm copies. Combining merges
  parallel devices on both sides, so the layout's three units and the
  reference's `m=3` copies meet as one W = 300 µm device.

| Cell | status | nets (layout / ref / matched) | devices | warnings |
|---|---|---|---|---|
| `efuse_rowdrv` | **`match`** | 7 / 7 / 7 | 6 / 6 / 6 | 4 (`bjt`/`RES` no-device classes, flatten, pin anchoring) |
| `efuse_coldrv` | **`match`** | 16 / 16 / 16 | 18 / 18 / 18 | 4 (same) |

(18 devices = the 11 single MOS, the combined `Mdrv`, and `efuse_ls`'s six.)
As with `ls`, `match` is pin-to-net correctness of the placed wires, not rail
continuity or current capability: nothing here says the 300 µm `Mdrv` and its
rails carry the programming current (that is the simulated program-path
claim, not a layout one).

## efuse_bitcell / efuse_row routing

Both cells are drawn by `route_array.py` (`bitcell_cell`,
`array_row_cell`), not by `gen-compose` (the `efuse_ls` section above records
why). The reference is the `.subckt efuse_bitcell bl wl vss` block of
`design/efuse_otp_array.spice`: `XXf bl n efuse` and `XXsel n wl vss vss
nfet_06v0` (W = 60 µm, L = 0.7 µm, drawn as 6 fingers of 10 µm).

**`efuse_bitcell`** (23.845 × 16.27 µm, bbox y −1.35..14.92): the PDK fuse
primitive at the origin (bbox 11.28 × 4.38 µm, geometry untouched —
`verify_fuse` compares it with the PDK stream on every run) and the select
NFET east of it, **rotated 180°**, so its 0.42 µm drain-strap exit faces west
at the same height as the fuse's `out` pad. All 4 nets are drawn:

- **`n` (fuse `out` to select drain).** Nine via1 cuts connect the output pad
  to M2, east of the `EFUSE_MK` boundary at x = 8.49 µm. Twelve via1 cuts
  distribute the return into the 8.1 × 0.42 µm select drain strap.
- **`bl` (fuse `in`).** A 3 × 3 array of via1 and via2 at 0.64 µm pitch
  connects the west end of the fuse input pad to its 1.70 µm M3 bit line.
  The metal landing and cuts clear the fuse marker. The M3 line extends
  south to y = −1.35 µm.
- **`wl` (the cell's word-line pin, select gate).** via1 on the gate pad (R180
  puts it at the select's south edge, (18.565, 1.44) µm) and an M2 stub down
  to y = −1.24 µm, where the row's wl rail picks it up.
- **`vss` (source and body).** The source strap is merged into the device's
  guard ring with an M1 bridge (1.49 × 0.42 µm, source and body are both
  `vss`, the same bridge as `ls_cell`), and the ring leaves east through
  ten via1 cuts on its east strap into M2. A separate nine-cut source
  landing in the array connects directly to the adjacent column return.

**`efuse_row`** (969.825 × 16.27 µm): 8 `efuse_bitcell` instances at the
column pitch (135.14 µm, set by the wider column driver, so bit lines line
up with `efuse_coldrv`), plus two shared M2 rails drawn in the row: **wl**
at y = −1.24..−0.82 µm under the bitcells (each gate stub drops into it)
and **vss** at y = 7.25..7.67 µm through the select row (each bitcell's
ring-east via1s land on it; the rail clears each fuse's bbox by 2.87 µm, so
no M2 crosses a fuse). Both rails span the full row and exit west. The
eight **bl lanes** are the bitcells' own M3 lanes (one per column, 135.14
µm apart), crossing the wl rail on M3.

**Pin access points for top-level routing (#307)** (row-cell coordinates;
column k's bitcell origin is at x = k · 135.14 µm, k = 0 west):

| Pin | Where | Shape |
|---|---|---|
| `bl[i]` | south edge, x = k · 135.14 + 1.24 µm, y = −1.35 µm | 1.70 µm M3 lane with a label on the fuse M1 pad |
| `wl` | west edge, y = −1.03 µm | M2 rail end (label `wl` on bitcell 0's gate pad); the row driver sits west of the array. |
| `vss` | west edge, y = 7.46 µm | M2 rail end (label `vss` on bitcell 0's ring-east tap); shared return. |

### Program-current path record (A2)

Spec §2 assumption A2 requires ≥ 10 mA through the selected fuse during the
program pulse at the worst corner. The schematic sweep with 20 Ω of assumed
route resistance passed all 135 points. Its minimum was 10.8722 mA at SS,
125 °C, VDD33 = 2.97 V, VPROG = 4.5 V and 260 Ω, leaving 0.8722 mA above
A2. The table traces the path inside one selected bitcell.
[November 23 corner record](../sim/corner-verification/records/20261123T205019Z-f6eeac7/record.json)

| Segment | Layer / width | Via counts |
|---|---|---|
| `bl` entry | PDK M1 input pad to M3 line | 9 via1 and 9 via2 |
| fuse element | PDK primitive compared by `verify_fuse` | — |
| `n` | PDK output pad to M2, then select drain | 9 and 12 via1 respectively |
| select device | `nfet_06v0` W = 60 µm (six 10 µm fingers) | — |
| `vss` exit | select source to the neighboring M5 trunk, in parallel with the ring and M2 row rail | 9 source via1, 15 each via2/via3/via4 from each of the two M2 taps (source strap and row return rail) to M5, 10 ring via1 |

At 125 °C the GF180 unidirectional electromigration limits for this stack
are **0.67 mA/µm** of drawn width on M1–M4, **1.21 mA/µm** on 9 kÅ
MetalTop (M5), and **0.18 mA per 0.26 µm via**. The manual averages
same-direction pulses over time. For rectangular pulses with zero idle
current, the average on each segment is its pulse current times its duty
cycle. A2 specifies the current during the pulse. A3 gives its width, so
applying the limits also requires the pulse repetition rate on each segment.
For example, two vias sharing a 10 mA pulse equally carry 5 mA each during
the pulse. Their 0.18 mA limit corresponds to a duty cycle of at most 3.6%
under those assumptions.
[GF180 design manual §14.2, tables 14.3–14.4](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_2.html)

## efuse_bitcell / efuse_row LVS probes

`layout/lvs.sh`'s `bitcell` and `row` parts extract each cell from this
stream and compare it with its `.subckt` in `design/efuse_otp_array.spice`
(`reference.form: "subckt-call"`, `anchor_top_level_pins: true`,
`flatten_reference`, `combine_devices` — the rowdrv/coldrv options, for the
same reasons: the layout extracts flat, and the select's six 10 µm fingers
must meet the reference's one W = 60 µm copy as one device). Reports:
`layout/lvs-bitcell.report.json`, `layout/lvs-row.report.json`.

Both verdicts are **`status: mismatch`**, and every discrepancy is the
**missing fuse model**, on the fuse's own two nets — nothing else:

- **`reference.unresolved_subckt_call`** (error, both reports): the
  reference instance `XF` calls the subcircuit `efuse`, which is not
  defined in the design netlist — the efuse compact model lives in the
  PDK's `sm141064.ngspice`, outside `design/efuse_otp_array.spice` (whose
  text is out of scope for this slice), and the curated klt deck has no
  fuse device class to map the call onto (spec §1.3's tool survey; the
  klayout-tools friction item already filed). The reader substitutes an
  empty placeholder, so the fuse instances are never compared: the missing
  fuse instance, reference side.
- **The missing fuse device, layout side, merges exactly the fuse's two
  nets.** With no fuse device extraction, the fuse's Poly2 conducts between
  its two M1 pads, so the layout net is `bl|n` (one net, both labels)
  against the reference's separate `BL`/`N` (bitcell: 3 layout nets vs 4
  reference; row: 10 vs 18). Every net correspondence row that differs
  names only these: bitcell `bl|n` ↔ `N` with `BL` unpaired; row — eight
  `bl|bl[i]|n` ↔ `B[i]_N` pairs, each flagged "paired ambiguously; the
  comparer resolved it structurally" (the eight merged nets are
  topologically interchangeable). `wl` and `vss` correspond on both sides,
  anchored by name; the `BL[i]`/`N` pins cannot anchor because each is half
  of a merged layout net (the pin-anchoring warning lists them as
  `layout_only_pins`).
- **Devices all match**: bitcell 1/1/1 (the six fingers combined to the
  W = 60 µm nfet), row 8/8/8. No unaccounted short, open or select-device
  mismatch appears — the acceptance condition for these probes.
- Warnings only otherwise: the `bjt`/`RES` no-device classes (same as the
  ls/rowdrv/coldrv reports), the `flatten_reference` disclosure, and the
  pin-anchoring note.

**Sensitivity check (scratch, not committed).** Opening one row bit-line
connection — a scratch stream with column 3's fuse west contacts deleted
(instance-swapped so only that column changes; column 3 carries `bl[4]`) —
and re-running the row probe moves exactly that column's nets: the layout
goes from 10 to 11 nets, the split being `bl|bl[4]` (the isolated fuse
`in` pad island, both its labels) and the remainder `n` (fuse `out` pad +
drain strap); devices stay 8/8/8 and no other net changes identity. The
other seven merged nets re-pair one column over because they are
structurally interchangeable (the ambiguity the warnings name), not
because their connectivity changed. The extracted connectivity is
sensitive to the bit-line connection, which a changed stream hash alone
would not have shown.

## efuse_otp_array top-level routing (#307)

`route_array.py` (`route_array_top`) wires the placed 32 × 8 array top
(`efuse_otp_array`, bbox −20.86, −122.00 → 1079.20, 699.44 µm) — connecting all
32 `efuse_row` instances (`Xarr[0..31]`, 256 bitcells), 32 `efuse_rowdrv`
instances (`Xrd[0..31]`), 8 `efuse_coldrv` instances (`Xcd[7..0]`, column `k`
west-to-east carries index `c = 7 − k` matching `efuse_row`'s pin order) and 1
`efuse_sense` instance (`Xsa`) strictly as wired in
`design/efuse_otp_array.spice`, without modifying any constituent cell.

Because every constituent cell uses M1–M3 only, M4 and M5 (MetalTop on 5LM
`gf180mcuC`) are unobstructed across the entire hierarchy:

- **Word lines `wl[0..31]` (M2):** 32 short 0.42 µm L-shaped M2 bridges in the
  2 µm `efuse_rowdrv`-to-`efuse_row` gap (`x = −1.00 µm`, 1.88 µm east of
  `efuse_rowdrv`'s `vss` rail end), connecting each `Xrd[r]` output to
  `Xarr[r]`'s `wl` rail with zero vias.
- **Bit lines `bl[7..0]` (M4/M5):** per column `k`, a 6.0 µm horizontal M4
  jumper taps `efuse_coldrv[k]`'s `bl` M2 track beside all three `Mdrv` drains
  (3 × 4 = 12 via2 + M3 + via3 cuts in M3-free windows) and feeds a 10.0 µm
  vertical M5 trunk (via4 ×96, twelve cuts along the trunk by eight across the
  jumper) running north across all 32 rows. At every row
  `r`, a 3 × 4 array of via3 + M4 pad + via4 (12 cuts per layer) drops
  directly onto the bitcell's 1.70 µm M3 `bl` lane.
- **Shared control and sense buses (`prog_strobe`, `sense_en`, `sbl`):** 0.50 µm
  horizontal M4 buses across all 8 column drivers (`prog_strobe` at y = −15.0 µm
  and `sense_en` at y = −18.0 µm via direct `via3` onto each driver's vertical
  M3 lane; `sbl` at y = −25.17 µm via `via2` + M3 pad + `via3` on each driver's
  `Mrs.S` M2 pad). Dedicated 0.80 µm vertical M5 drops connect `sense_en`
  (x = 17.07 µm) and `sbl` (x = 102.14 µm) down into `efuse_sense`'s M3 lanes.
- **Supplies (`vss`, `vprog`, `vdd33`):**
  - **Row drivers (west):** three 2.0 µm vertical M4 rails (`vdd33`, `vss`,
    `vprog`) tap all 32 `efuse_rowdrv` instances in verified M3-free windows
    (`via2` + M3 pad + `via3`) and transition to M5 at y = −4..−2 µm down to
    the south horizontal M4 main buses.
  - **Column `vss` trunks:** eight 10.0 µm vertical M5 trunks (one per column,
    x = k · 135.14 + 24.0..34.0 µm, directly beside every bitcell's `vss` exit
    at +23.475 µm; row `vss` M2 is extended east under column 7) tap every row's
    `vss` rail and select source strap with 15 stacked via2/via3/via4 cuts each, every `efuse_coldrv` with 6
    cuts, `efuse_sense` (col 0) with 4 cuts, and land on the 24.0 µm horizontal
    M4 `vss` main bus (y = −90..−66 µm) with 12 × 12 = 144 via4 cuts per column.
  - **Column `vprog` feeders:** eight 10.0 µm vertical M5 feeders rise from the
    24.0 µm horizontal M4 `vprog` main bus (y = −116..−92 µm, via4 ×144) into a
    2.40 µm local M4 jumper (via4 ×30) tapping `efuse_coldrv[k]`'s `vprog` M2
    rail beside all three `Mdrv` units. An additional twelve-cut stack connects
    each driver source strap directly to the M4 bar. Column 0 feeds the
    external M1 `vprog` label through eleven parallel cuts on each via layer
    and thirty via4 into the feeder.
  - **Column `vdd33` feeders:** eight 1.20 µm vertical M5 feeders connect the
    4.0 µm horizontal M4 `vdd33` main bus (y = −122..−118 µm, via4 ×4) to every
    `efuse_coldrv` (`via2`/`via3`/`via4` ×2) and `efuse_sense` (col 0, ×2).
- **Top-level port labels:** every top-level port (`row_sel[31..0]`,
  `col_sel[7..0]`, `prog_strobe`, `sense_en`, `clk`, `sense_out`, `vdd33`,
  `vprog`, `vss`) plus internal top-level buses (`wl[31..0]`, `bl[7..0]`, `sbl`)
  is labeled on M1 label layer `34/10` at a subcell M1 pad.
- **Via2 landing gate:** `layout/check_via2_landing.sh` reports **0 / 0** on
  every cell, including `efuse_otp_array` (0 with no M3 above, 0 with no M2
  below, of 12695 via2 cuts).

### Complete selected program-current path (supply `vprog` to return `vss`, A2)

The external M1 labels are at (55.54, −48.71) µm for `vprog` and
(17.07, −61.82) µm for `vss`. The selected electrical path starts at the
first label, passes through three parallel driver devices, the M4/M5 bit
line, fuse and select device, and returns to the second label. The M1
supply and return now have eleven and fourteen stacked cuts respectively. The
driver has twelve direct cuts per source and drain on each layer, and the
select source has its own return to M5 in parallel with the row rail.

On the original GDS `7657f02a`, an all-address selected-state survey found
that physical column 7, row 31 (`bit 0`) delivered the lowest current.
At SS, 125 °C, 2.97 V logic, 4.5 V programming and 260 Ω fuse, the old
route delivered 9.434 mA at nominal resistance and 7.318 mA at high
resistance. The 20 Ω schematic control delivered 10.8722 mA. The sheet
model uses 0.090/0.104 Ω/square for M1–M4, 0.040/0.049 Ω/square for M5
and 4.5/15 Ω per via at nominal/high resistance. The external M1 contacts
are 0.20 µm square. Fuse and transistor fingers use the actual contact
footprints with ideal contact-to-device resistance. [Original address and
corner sweep](https://github.com/2AMLogic/gf180-efuse-otp/issues/407#issuecomment-7185144585) · [Executable extraction and bench](https://github.com/2AMLogic/gf180-efuse-otp/issues/407#issuecomment-7185048631)

**Historical results on `40f7f4cd…`.** The repaired stream with fifteen
contacts per 10 µm program-MOS finger had SHA-256
`40f7f4cd0fd6f97c9a767584c14fed588ea781d6087a6a27e367e9dddcbf9841`.
The [historical report](program-current.40f7f4cd.json) records 256 addresses
and 135 PVT/fuse points at row 31, bit 0 with external driver supplies. With
the drivers on their local taps at high interconnect, the #422 review measured
10.0433 mA with source-tied bodies and 9.97635 mA with rail-tied bodies,
23.65 µA below A2. The corrected replay on that stream gave 10.0494 and
9.98294 mA. The [replay notes](../sim/program-current-routed/README.md)
compare the meshes and document the superseded run.

**Stream after #581, before the #407 repair.** The column pitch changed to
135.14 µm and the routing moved with the devices. The
[record](../sim/program-current-routed/records/20261226T091555Z-f6eeac7/record.json)
on SHA-256 `1115cba4f106757efb6c2046c5d51591ddffefbafacc65687425f51bff052c53`
includes the freshly extracted network, decks, ngspice 47 output and
execution provenance; the
[earlier archive](../sim/program-current-routed/records/20261226T044339Z-f6eeac7/record.json)
contains the prepared survey extraction and decks. At row 31, logical bit 0
(physical column 7), SS, 125 °C, VDD33 2.97 V, VPROG 4.5 V and 260 Ω, the
selected fuse drew

| Interconnect | Driver supplies | Source-tied bodies | PMOS at VPROG, NMOS at VSS |
| --- | --- | ---: | ---: |
| Nominal | Local taps | 10.6347 mA | 10.5927 mA |
| Nominal | External pins (control) | 10.6602 mA | 10.6184 mA |
| High | Local taps | 10.0509 mA | **9.98459 mA** |
| High | External pins (control) | 10.1030 mA | 10.0378 mA |

The high-interconnect, rail-tied case was **15.41 µA below A2**. The row
driver saw 4.44030 V / 0.0332783 V and the column driver 4.38216 V /
0.0595345 V at their VPROG/VSS taps. The 4 µm select control drew 1.04143 mA
and the schematic control with a 20 Ω route reproduced the archived
10.8722 mA.

**Repair stream (#407).** The top-level router (`route_array_top`) widened
the per-column M4 `bl` jumper from 4.0 to 6.0 µm and the M4 `vprog` jumper
from 1.60 to 2.40 µm, and added cuts inside existing metal: via4 ×96 at the
bl jumper into its M5 trunk (was 15), via4 ×144 at every M5-to-M4 supply bus
tap (was 36), via4 ×30 at each `vprog` feeder-to-jumper landing (was 20) and
15 via2/via3/via4 at each of the two row return taps from the `vss` rail and
the select source strap into the column `vss` trunk (was 8). No cell, pin or
the fuse primitive moved; the bitcell and its keep-outs are unchanged. At
row 31, column 7 the high-corner effective branch resistances are now
15.66 Ω (`fi` to the three `Mdrv` drains), 8.42 Ω (fuse out to select drain,
unchanged), 11.66 Ω (VPROG pin to the `Mdrv` sources) and 10.68 Ω (select
source to the VSS pin), 46.43 Ω against 50.37 Ω before.
[program-current.json](program-current.json) records the standalone controls
on SHA-256
`3daff4ff07b9d53c37cdff658369d07d7dd033dbc23575ffe9222bd6d2f583e5`
([record](../sim/program-current-routed/records/20261226T124116Z-f6eeac7/record.json),
ngspice 47, 0.5 µm extraction) at the same address and stimulus:

| Interconnect | Driver supplies | Source-tied bodies | PMOS at VPROG, NMOS at VSS |
| --- | --- | ---: | ---: |
| Nominal | Local taps | 10.6786 mA | 10.6389 mA |
| Nominal | External pins (control) | 10.7020 mA | 10.6625 mA |
| High | Local taps | 10.1452 mA | **10.0840 mA** |
| High | External pins (control) | 10.1937 mA | 10.1334 mA |

Every local-tap case meets A2; the binding case, high interconnect with
rail-tied bodies, is **84.0 µA above A2**. The row driver sees
4.44684 V / 0.0336330 V and the column driver 4.39464 V / 0.0589450 V at their
VPROG/VSS taps. The 4 µm select control draws 1.04232 mA at this corner, the
schematic control with a 20 Ω route reproduces 10.8722 mA and every selected
column measures 2.97 V.

Run `bash sim/program-current-routed/run.sh --controls-only --probe-controls` for the
standalone controls or omit both options for the batch campaign. The
[batch campaign attempt on the repair stream](../sim/program-current-routed/records/20261226T122448Z-f6eeac7/record.json)
holds the reference and all-address extractions and the survey decks; the
fleet refused nearly every survey launch (`batch_no_capacity`: the shared
224 vCPU budget was over-reserved by stale launches) for 45 minutes, and
the two members collected before the runner was stopped cannot be counted
without their batch-set envelope. The 256-address survey and the 135-point
grid at each pair's survey minimum therefore remain open under #407. The
survey determines which address to
refine for each interconnect corner and body connection. The batch requests
require the pinned worker PDK. CI checks the stream and probe hashes, passing
counts, reported minima and any retained shortfall from another run. The
generator's `program_path.simulated` text carries this diagnostic; changing
it requires a new item 8 attestation. Qualified PEX (#61) remains necessary
to resolve the well and substrate paths.

## Array supply ties and physical fault controls

Run `uv run --script layout/check_supply_ties.py` from the repo root. The
script replays the committed ERC report with released
`klayout-tools==0.10.10`, the signoff pin, which carries the sparse-n-well fix
of [klayout-tools #7944](https://github.com/2AMLogic/klayout-tools/pull/7944),
and KLayout 0.30.14. The signoff grader uses `signoff/klt-pin.txt`. Pass
`--write` to regenerate the intact array report after checking the controls.

| Stream | Physical change | Findings |
|---|---|---|
| Committed array | None | Zero. VDD33, VPROG and VSS each form one island. Both n-well ties and the VSS substrate tie are checked. |
| Flattened copy | Flatten hierarchy | Same result as the committed array. |
| Substrate tap removal | Remove the 437 `Comp ∩ Pplus` tap footprints outside `Nwell` in the flattened copy. The 3,496 contact cuts and their metal remain. | One `erc.missing_tie` on VSS in `psub_vss`. |
| VDD33 well contacts | Remove only the 744 contact cuts under the VDD33 taps. | 93 VDD33 missing ties, one at each affected n-well. |
| VPROG well contacts | Remove only the 832 contact cuts under the VPROG taps. | 104 VPROG missing ties, one at each affected n-well. |
| VSS substrate contacts | Remove only the 3,496 cuts under the substrate taps. | One VSS missing tie on the substrate body. |
| Supply short | Add a 1 × 3 µm Metal4 bridge across the 2 µm gap between VPROG and VSS in the original hierarchy. | One `erc.supply_short` between VPROG and VSS through metal. |

All seven runs check the same supply spec and all three tie classes.
Each tap must include active, the matching implant and a drawn 33/0 cut
under Metal1. With the original active-and-implant spec, all three
cut-only faults passed ERC. The
substrate body is the spec's top extent minus drawn n-wells, which the
producer discloses under `checked_by_well_assertion` for `psub_vss`.
The tap footprints come from the drawn active and implant layers.
Each faulty stream still shows one island per rail. The committed
`erc-array-ties.report.json` contains 204 checked rules, zero skipped or
inapplicable entries and an empty `layers_in_stream_without_declaration`.
The findings-only command omits antenna analysis. The pinned 0.10.10 grader
pairs this ERC evidence with `lvs-array.report.json` ("Fuse-aware LVS", above)
and returns `11.analog: met`. The routed supply ties pass ERC.

The controller uses the pinned 0.10.10 producer and a 33/0 contact
requirement on both ties. `layout/erc.sh --negative-control` also replays
the pristine and flattened controller. Opening only its 708 n-well contacts
yields 18 VDD missing ties at the disconnected wells' bounding boxes.
Opening only its 472 substrate contacts yields one VSS missing tie. Both
rails have 236 tap footprints. Each faulty run retains one island per rail.

## efuse_otp_array LVS probe & PDK runset probe

### Fuse-aware LVS (T1 item 4, analog): the routed array matches its schematic

`uv run --script layout/check_fuse_lvs.py` compares the actual array stream
against the unmodified xschem SPICE file, then runs two independent failure
controls, then does the same for the 2 × 2 demo variant's stream and netlist,
whose controls are committed beside its report ("2 × 2 demo variant"), and for
that variant as placed in the die. Use `--write` to regenerate the reports. The
script pins released `klayout-tools==0.10.9` (which carries the eFuse extractor,
[klayout-tools#4312](https://github.com/2AMLogic/klayout-tools/issues/4312)) and
KLayout 0.30.14; it replaced the source commit the candidate reports were made
with. `layout/lvs-array.report.json` is the signoff input of record for
`4.analog` and the LVS member of `11.analog`. The producer is not the signoff
pin, which has since moved to 0.10.10 and reproduces the match in its own probe
below (`lvs-array-probe.report.json`): `signoff/README.md`, "Pin".

The checker restricts device combination to `nfet` and `pfet`. That is a
choice, not a workaround of the pinned release. With `combine_devices: true`
each of its three intact compares also matches: 876 / 876 devices, 256 of
them eFuses, for the full array, and 84 / 84, four of them eFuses, for the
2 × 2 variant and its die placement. After the replay's renaming below, each
pair of reports differs only in the recorded option. Not re-run with `true`:
the bridge and swap controls. The restriction began as a workaround on the
unreleased klayout-tools source commit `25da22a1` (#32), where unrestricted
combination stopped both the real eight-bit row and the full array at
`device.combine_incomplete`. Released 0.10.9 does not reproduce that abort,
on the full array or on the real eight-bit row compared alone (`efuse_row`
the top on both sides, flattened in the reference, 16 / 16 devices). Which
change removed it was not identified; as the abort is not reproducible on a
released producer, no upstream issue was filed. The restriction stays
because the committed reports, including the cited
`lvs-array.report.json`, were made with it.
The xschem top header is commented, so the SPICE reader's `.TOP` has zero
formal pins. The checker reads all 47 published names from that header and
requires their exact electrical correspondences with `hints.same_nets`.
The hard-pair checks include the 32 row selects, eight column selects,
CLK, SENSE_EN, PROG_STROBE, SENSE_OUT, VDD33, VPROG and VSS. The
checker verifies each pair occurs in the final `net_correspondence`.
On macOS and Linux the 485 correspondence rows have identical names,
reference IDs and pin flags. Twelve rows use different process-local layout
net numbers. The replay renumbers those IDs bijectively, preserving which
rows share an ID, then compares the producer's canonical verdict fields.
`layout_structural_id` and some mismatch rows also name layout devices by
KLayout's `$N` handles, which are allocated per run. For the comparison only,
the replay renames each handle from the drawn net anchors and terminals the
report lists that device on, so a renumbering replays clean and a rewired
terminal still differs (`layout/test_check_fuse_lvs.py`).

| Input | Result |
|---|---|
| Intact layout and boundary | All 485 nets and 876 devices match, including 256 eFuses. All 47 boundary pairs match. Zero errors. |
| One Metal1 bridge over BL and N at (5.0, 3.45)–(7.0, 3.65) µm, placed on the array top | Mismatch. 484 layout / 485 reference nets, 874 of 876 devices paired. The compare identifies the merged `ARR[0]_B[7]_N` and the unmatched eFuse and select transistor in that cell. |
| Original layout with the SENSE_EN / PROG_STROBE pairings interchanged | Mismatch. Both incorrect hard pairs are rejected. |

The fuse class is compared by topology. Its R is a placeholder, and the
A/L/P/W geometry parameters are ungraded. The 256-fuse result concerns
device recognition and terminal wiring. The `subckt-call` reference reports
`power_connectivity.status: unchecked`. Each of the three actual supplies
has an explicit name-to-name match in the ordinary comparison.

`signoff/block-manifest.json` cites `lvs-array.report.json` for `4.analog` and
as the LVS member of `11.analog`. The pinned grader reads both rows `met`
(`check_status: match`, `input_verified: true`), which makes the record 19/22
met and one N/A; only the two item 7 rows remain unmet. The grader verifies the
stream hash and the report's `status` and, for item 11, the supply
participation; it does not re-run the compare. The replay is
`uv run --script layout/check_fuse_lvs.py` (CI); the producer's own hash gate is
`uvx --from klayout-tools==0.10.9 klt lvs --check layout/lvs-array.report.json`.
The `.TOP` reference and the 47 header-name hints are kept: whether 0.10.9 reads
the commented top header as a real subcircuit (klayout-tools#7918) was not
tested.

### Pinned-klt top-level probe (`layout/lvs-array-probe.report.json`)

`layout/lvs.sh`'s `array-probe` part extracts `efuse_otp_array` from
`layout/efuse_otp_array.gds` (curated `gf180mcu` deck, pinned
`klayout-tools==0.10.10`) and compares it against
`design/efuse_otp_array.spice` (`reference.form: "subckt-call"`,
`reference.deck: "gf180mcu"`, `reference.top: ".TOP"`,
`combine_devices: ["nfet", "pfet"]`,
`compare_parameters: {"ppolyf_u": ["R"]}`, and the header's 47 names as
`hints.same_nets`). It reports `status: match`, 485/485 nets and 876/876
devices paired including 256 eFuses, `power_connectivity.status: unchecked`.
The fuse is compared by topology only. It is separately named and is **not**
cited: item 4 (analog) cites `lvs-array.report.json` above. Its negative
controls are the fuse-aware checker's, not this probe's.

The hints and the restricted device combination are needed once the fuses are
recognized: the array is symmetric and `.TOP` declares no pins
([klayout-tools#7918](https://github.com/2AMLogic/klayout-tools/issues/7918)),
and without them the compare was stopped after 35 minutes. Under klt 0.9.2 the
deck had no fuse device and this probe was a `mismatch` (each fuse read as a
short).

### PDK runset route probe

Exercised `klt lvs` (`klayout-tools==0.9.2`, standalone `klayout 0.30.12`, pip
`klayout 0.30.14`) with `engine: "klayout-runset"` and `--deck-file` pointing
to the pinned PDK runset
`gf180mcuC/libs.tech/klayout/tech/lvs/gf180mcu.lvs` (open_pdks `f6eeac7`, which
includes `rule_decks/efuse_extraction.lvs`), with `--deck-var metal_level=5LM`,
`metal_top=9K`, `poly_res=1k`, `mim_option=B`, `mim_cap=2`, `combine=true`:

| Target / options | Verdict | Diagnostic |
|---|---|---|
| `efuse_bitcell` (`form: subckt-call`, explicit `device_map` incl. `efuse: {kind: resistor, class: efuse}`) | `mismatch` (exit 3) | Layout extracts `efuse` + `nfet_06v0`; **4/4 nets & 2/2 devices match**. Only mismatch is top-level pin count: `simplify=true` promotes internal M1 label `n` to a layout pin (1 unmatched layout pin); `simplify=false` emits 0 layout pins (3 unmatched reference pins). |
| `efuse_row` (same `device_map`) | `mismatch` (exit 3) | **18/18 nets & 16/16 devices match** (8× `efuse` + 8× `nfet_06v0`); mismatch is pin count only (8 internal `n` pins with `simplify=true`, 10 ref pins with `simplify=false`). |
| `efuse_bitcell` (`form: subckt-call`, `deck: gf180mcu`, no `device_map`) | `mismatch` (exit 3) | `subckt-call` rewrites MOS to generic `NFET` (unmatched against runset's `nfet_06v0`) and drops `XXf ... efuse` (existing upstream [klayout-tools#5796](https://github.com/2AMLogic/klayout-tools/issues/5796), [#7836](https://github.com/2AMLogic/klayout-tools/issues/7836)). |
| `efuse_otp_array` (`form: subckt-call`, `device_map`, `reference.top: ".TOP"` or omitted) | error (exit 1) | Extraction succeeds and recognizes all 256 fuses (`plfuse: 256`, `efuse_mk: 256`, `lvs_source: 256`), then `gf180mcu.lvs:420` (`align`) aborts with `Can't find a schematic counterpart for the top cell efuse_otp_array - use 'same_circuit' to establish a correspondence`: `rename_top_subckt` does not unwrap xschem's commented `**.subckt` header (filed generically as [klayout-tools#7918](https://github.com/2AMLogic/klayout-tools/issues/7918)). |
| `efuse_bitcell` / `efuse_otp_array` (`schematic_translate=true`) | error (exit 1) | PDK script `gf180_xschem_klayout_spice_convert.py` strips the leading `X` from `Xrd[31] ... efuse_rowdrv` into `rd[31] ...`, which KLayout's SPICE reader rejects at `gf180mcu.lvs:274` as a malformed resistor card (`Too many specs (nodes, value, model) for a R, C or L device`). |

The runset runs above were made at `klayout-tools==0.9.2` and have not been
re-run at the current pin. This runset route is kept as a probe and is not the
producer of record.


## What is in the stream

- Hierarchy: `efuse_otp_array` (32 × 8) contains `efuse_row` (an array of 32),
  `efuse_rowdrv` (array of 32), `efuse_coldrv` (array of 8) and `efuse_sense`;
  `efuse_row` is an array of 8 `efuse_bitcell`; `efuse_rowdrv` and `efuse_coldrv`
  contain `efuse_ls`; `efuse_sense` contains `efuse_comp`. Leaf device cells are
  named `<subcircuit>__<instance>`.
- **All eight cells of the analog hierarchy are routed:** `efuse_ls`,
  `efuse_rowdrv`, `efuse_coldrv`, `efuse_comp`, `efuse_sense`, `efuse_bitcell`
  and `efuse_row` on M1–M3, and the array top `efuse_otp_array` on M2–M5 (see
  the routing sections above). All eight LVS-match their
  `.subckt`s under pinned klt 0.10.10; in `efuse_bitcell`, `efuse_row` and
  `efuse_otp_array` the fuse is compared by topology only.
- Array pitch follows the wider of the bitcell and column driver (x) and the
  taller of the row and row driver (y), so word lines and bit lines line up
  with their drivers.
- **Fuse**: the PDK `efuse_cell` from `libs.ref/gf180mcu_fd_pr/gds/efuse.gds`,
  copied without modification (only the database unit is rescaled by the exact
  integer 2 onto the working grid, and the final export halves it back — the
  PDK stream is itself 0.001 µm, so the emitted fuse cell sits on its native
  grid again). `gen_efuse_otp.py` compares it with the PDK stream, per layer and
  flattened, on every run — on the working layout before the write and on the
  read-back emitted stream after it — and exits 4 on any difference, so the
  geometry the
  `EF.02` (0.18 µm), `EF.03` (1.26 µm) and `EF.21` (5.53 µm) values describe
  is the PDK's by construction. The cell's own `in`/`out` port texts on 34/10
  are the one thing dropped: they would rename the `bl`/`n` pad nets at
  extraction (`verify_fuse`'s Region sides ignore text shapes by
  construction, and its layer-set check now compares geometry layers only, so
  dropping labels cannot mask a geometry difference). This is a
  geometry-equality check, not an `EF.*` rule run. `klt gen --list-pdk-pcells`
  finds no PCell library for this PDK (klayout-tools#4247), so the stream is
  read directly.
- **Select device**: `nfet_06v0`, W = 60 µm, L = 0.7 µm, drawn as 6 fingers of
  10 µm (same total W; the netlist has `nf=1`), placed rotated 180° in the
  bitcell so its drain exit faces the fuse. Wide devices are folded into
  fingers of at most 10 µm the same way (e.g. the 100 µm column driver).
- Other device sizes are the netlist's placeholders (`design/README.md`,
  2026-10-27); the layout carries that caveat.
- Resistors: the schematic instantiates the PDK `ppolyf_u` devices, and the
  layout draws one `klt gen res_array` strip per instance at exactly the
  netlist's `r_length`/`r_width` — see "Resistors (the `ppolyf_u`
  disposition)" above for the values, their sources and the bench re-pointing.

## DRC (T1 item 3)

### PDK-native results

The controller passes the full foundry deck, and so does the array: 0 findings. Each partition clears the eight
global-density rules and all 27 `EF.*` checks. The controller contains no
fuse markers. T1 item 3 is cited for both partitions (#60): the
`[curated, native]` compound evidence lists in `signoff/block-manifest.json`
(`3.analog`/`3.digital`) grade `met` with both members `status: clean` and
`input_verified`. Each graded citation copies three coverage fields from its
report (`layers_in_stream_without_rules`, `rules_skipped` and `deck_scope`).
The native citations have three empty arrays. The native reports below list
the 27 foundry `EF.*` rule IDs in `coverage.rules_checked`. For the curated
values, the controller's lack of fuse geometry and the array's placement-only
extent, see the [item 3 disclosure](../signoff/README.md#t1-item-3-disclosure-drc-coverage-quoted-from-the-cited-envelopes).

| Stream | Native report | Checked categories | `EF.*` markers | All markers |
|---|---|---:|---:|---:|
| Array | [drc-array.native.report.json](drc-array.native.report.json) | 763 | 0 | 0 |
| Controller | [drc-ctrl.native.report.json](drc-ctrl.native.report.json) | 763 | 0 | 0 |

At the original 0.0005 µm database unit, #313 recorded 253 array and 9
controller markers. The 0.001 µm export in #311 cleared one DBU marker per
stream. Fill cleared the eight density markers on each of those exports.

`layout/drc.sh` uses the Ciel revision in `sim/pdk.json` (`f6eeac7`,
`CIEL_ROOT` defaults to `~/.ciel`). The array takes `gf180mcuC` from its
generator pin, the controller takes `gf180mcuD` from its place-and-route
report. Both select five metal levels and MIM option B. C selects 9K top
metal and D selects 11K. The controller's PDK layer map puts Metal5 on
81/0. Each run passes the corresponding `variant` to the PDK main script
`tech/drc/gf180mcu.drc`, with `decks=all` (including metal slotting) and
`threads=1`. These measurements were first taken at klt 0.9.2 and re-run at 0.10.10, with
`--min-klayout-version 0.30.9`. The engine a report records in
`provenance.klayout_version` is the Python `klayout` package that pin
resolves (0.30.14 in both native reports, since
[#345](https://github.com/2AMLogic/gf180-efuse-otp/issues/345)), not the
standalone `klayout` binary on `PATH` (0.30.12 on the provisioned worker)
— see "Engine changes" below.

For each variant, an empty-layout `--list-rule-categories` run independently
declared 763 categories. The script requires the 27 foundry IDs in that
set of expectations and adds any finding-producing categories from a first
pass over the stream. The deck emits a density category only on a finding.
The density table below gives the fill generator's ratios for the array and
the native deck's logged ratios for the controller. Both reports
record `coverage_assertion.satisfied: true`, all 27
IDs in `coverage.rules_checked`, and zero `EF.*` markers. The native list
includes EF.14, EF.17 and EF.20 in addition to the 24 IDs the curated deck
lists as unmodeled.

| Finding | Array | Controller | Follow-up |
|---|---:|---:|---|
| Metal3 enclosure of via2 (V2.4b, V2.4c) | 0 | 0 | fixed ([#308](https://github.com/2AMLogic/gf180-efuse-otp/issues/308)): every M3 end landing a via2 in `efuse_ls` and `efuse_coldrv` reaches 0.06 µm past the cut edge (it was 94 each of V2.4b / V2.4c in `efuse_coldrv` and 6 each in `efuse_ls`) |
| ~~PMOS (DF.4d_MV, DV.6, PL.2_MV) and resistor geometry (PP.9, PRES.5, PRES.6, SB.13)~~ 44 → 0 | 0 | 0 | Resolved by [#309](https://github.com/2AMLogic/gf180-efuse-otp/issues/309): Mdrv/Mp1/Mp2 at L = 0.55 µm (operator ruling, 6 V rule PL.2_MV); the leaf generator widens the 6 V PMOS guard-ring Nwell (+0.01 µm) and Dualgate (+0.12 µm), and gives each `ppolyf_u` core Pplus 0.3 µm past the poly, a salicide block 0.28 µm past it in width (and ≥ 2 µm²) and head contacts 0.22 µm from the block |
| Global density (DCF.1b, PL.8, M1.4 through M5.4, MT.3) | 0 | 0 | [Density #310](https://github.com/2AMLogic/gf180-efuse-otp/issues/310) |
| ~~DBU (0.0005 µm, required 0.001 µm)~~ 1 → 0 per stream | — | — | Resolved by [#311](https://github.com/2AMLogic/gf180-efuse-otp/issues/311): both producers export at 0.001 µm ([klt generator default #5721](https://github.com/2AMLogic/klayout-tools/issues/5721) stays open upstream) |

`layout/drc.sh --check` verifies the input and deck hashes. The seven
per-cell reports each record their own `top` and scope `coverage.*` to it.
klt 0.10.10 replays the top named in the report. On the committed stream
at `9e76c1b`, changing only `top` from
`efuse_comp` to `efuse_sense` gave `drifted` because their coverage differs.
Removing an entry from `coverage.rules_checked`, `layers_checked` or
`rules_skipped` also gave `drifted`. Changing only `efuse_ls` to
`efuse_rowdrv`, or `efuse_bitcell` to `efuse_row`, gave `match` because
each pair has identical results.

For each per-cell report, `layout/drc.sh --check --rerun` takes the expected
`--top` from its `parts=` entry and byte-compares the fresh report with the
committed one. This detects a report filed under the wrong cell even when klt
replay passes. The following check uses a **disposable checkout** and the
recorded Python KLayout engine (0.30.14).

```bash
. signoff/klt.sh
cp layout/drc-rowdrv.report.json layout/drc-ls.report.json
klt drc --check layout/drc-ls.report.json --rerun  # match (exit 0)
layout/drc.sh --check --rerun                      # differs at top in drc-ls (exit 3)
```

The script uses klt's own `--rerun` for the two partition reports. For the
two native reports it replays the invocation, including the variant and
coverage assertion, and compares the reports after excluding the two
volatile fields below.
The script binds the pinned PDK to the relative `pdk/` path recorded by
klt in a temporary directory so both operations work across installations.

#### Engine changes: when and how to re-record the native reports

`--check --rerun` compares the native report with `cmp` after sorting its
JSON keys and excluding `deck_output.stdout` (elapsed times and memory use)
and `provenance.pdk.install.synced` (the local PDK installation's sync time).
Both fields remain in the published report; all other values, including the
PDK revision and digest, must match. That is deliberately stricter than klt's own
`--rerun`, which diffs verdict-bearing fields and excludes
`provenance.klt_version`/`klayout_version`/`pdk.version`, and which the
native loop cannot use anyway (klt 0.9.2's native `--rerun` omits the
original deck variables). The rule is **re-record on every engine bump
and keep the normalized byte comparison**; the version field is not stripped.
The report then keeps the engine that produced the evidence, and adopting
a version forces a review of the whole diff, so a change in markers,
coverage or input that rides along with an engine change is seen rather
than masked
([#345](https://github.com/2AMLogic/gf180-efuse-otp/issues/345)).

`signoff/klt-pin.txt` pins klt. The installed KLayout engine can change
under that pin. If the native reports differ only in
`provenance.klayout_version` after normalization, the hash check passes
and the native replay's `cmp` reports `differ: byte N, line L` at that field.

For the seven per-cell reports, `cmp` checks every byte.
klt's own `--rerun` returns `match` when changes are confined to the
`klt_version`, `klt_git_commit`, `klt_reinstall_spec` or `klayout_version`
fields in `provenance`. For example, replaying an `efuse_comp` report from
Python KLayout 0.30.12 with 0.30.13 on the same GDS and klt 0.10.10
returned `match` (exit 0), while `cmp` detected the engine version change.
Replaying the 0.30.13 report with 0.30.14 returned `drifted` (exit 3)
because `provenance.klayout_version_mismatch` changed from true to false.

The two partition reports (`array`, `ctrl`) use klt's verdict. A change to
`provenance.klayout_version` alone passes. A change to the deck content
hash can still exit 3 with or without `--rerun`
(`[DRIFTED] provenance.deck.content_hash`). See "Curated results" below for
the other fields that changed with the deck.

To adopt an engine version:

1. Run `layout/drc.sh` in a disposable checkout; it rewrites all eleven
   reports, nine curated and two native. Keep the reports the replay
   byte-compares — the two native reports and the seven per-cell reports,
   which share the `cmp` contract — and `git checkout --` the two partition
   reports unless regenerating them is part of the same change.
2. Read `git diff -- 'layout/*.native.report.json'` in full. On an
   unchanged stream, after applying `layout/lib/native_drc_replay.jq`,
   the only difference should be the engine version metadata. Anything
   else — a new or vanished marker, a changed `rule_counts` entry or
   category count, a changed `provenance.input.content_hash`,
   `provenance.deck.content_hash` or `provenance.deck.tree.content_hash` —
   is a finding to investigate before the baseline is accepted, not a
   refresh.
3. On each new native report confirm `status`, `violation_count` (array
   0, controller 0, clean),
   every `violations[]` entry, `coverage.rules_checked` (763; the eight global-density rules are not
   counted once fill clears them, as explained under the declared-categories
   paragraph above) and
   `coverage.rules_skipped` (`[]`), and `coverage_assertion.satisfied:
   true`.
4. `layout/drc.sh --check` and `layout/drc.sh --check --rerun` must both
   exit 0.

`layout/lvs.sh --check --rerun` cannot fail this way: it delegates to
`klt lvs --check --rerun`, whose diff excludes
`provenance.klayout_version` (the cheap `--check` prints the difference
as a non-fatal `[DRIFT]` line). A copy of `lvs-ls.report.json` edited to
record 0.30.13 replays `status: match`, exit 0. Its controller part still
stops before any compare on the recorded literal `$PDK_ROOT`
([#349](https://github.com/2AMLogic/gf180-efuse-otp/issues/349)).

The committed native reports use `--engine klayout`. Before fill, pinned
klt graded both native reports `check_failed` in a scratch manifest. A separate
`--engine both` run returned `comparison.state: not_comparable`, and the
same grader returned `unrecognized_envelope` for that report shape.
[Comparison issue #5720](https://github.com/2AMLogic/klayout-tools/issues/5720)
and [grader fix #5815](https://github.com/2AMLogic/klayout-tools/issues/5815).

### Density fill (#310)

`layout/fill_partitions.py` adds the dummy geometry the eight global-density
rules count (`density.rb` at open_pdks `f6eeac7` divides each layer's
merged drawn+dummy area by the design extent): COMP 22/0+22/4 at 25–70 %
(DCF.1b/1d), Poly2 30/0+30/4 at 14 % (PL.8), Metal1–Metal5 (34, 36, 42, 46,
81 /0+/4) at 30 % each (M1.4–M5.4), and on the 5-level stack MetalTop is
Metal5, so the Metal5 fill serves M5.4 and MT.3 together. The fill runs
inside each generator (`layout/regen-gds.sh` after `gen_efuse_otp.py`,
`layout/pnr.sh` after the 0.001 µm DBU export), refuses to write the stream
when any of the eight would still fail, and writes its own report
(`fill-array.report.json`, `fill-ctrl.report.json`). The verification
context is each partition's own stream — the repo has no die-level
integration top, so no integrated result exists to publish alongside.

What it draws, all on the 0.005 µm rule grid:

- **FEOL**: one Poly2-dummy annulus at the die edge (per side, the widest
  strip inside the dummy-poly2 keep-outs) with its comp annulus underneath —
  the comp annulus is the poly2 annulus eroded 0.3 µm, so the merged poly2
  polygon strictly covers the merged comp polygon. That covering relation is
  what the deck's DPF.1 actually checks (`poly2_dummy.not_covering(comp_dummy)`
  flags any poly2 dummy that covers no comp dummy); the PDK's own fill
  scripts use the same 5.0/5.6 relation. Over the remaining comp free area:
  a lattice of 6 µm comp squares at 8 µm pitch, each optionally carrying a
  6.6 µm poly2 square concentrically (0.3 µm larger per side, same covering
  relation).
- **Metals**: per layer, a frame strip along the die edge plus a lattice of
  6 µm squares at 7 µm pitch, then a second pass of 3 µm squares at 4 µm
  pitch over what remains, each pass kept 1.0 µm from the last (DM.n.2b asks
  0.98; 1.0 stays on grid). Metal2 alone then gets a third pass of 2 µm
  squares at 3 µm pitch over what still remains (#365): the `efuse_bitcell`
  / `efuse_row` routing (#312) keeps 2 µm from drawn Metal2, which leaves
  bands too narrow for a 3 µm square, and with only the two passes that
  routed array stops short of M2.4's 30 %. The pinned deck sets no
  dummy-metal width — `rule_decks/dummy_metal.rb` checks DM.n.2b, DM.n.3 and
  DM.n.8 only, and M2.1 runs on 36/0, not the 36/4 dummy — so the 2 µm
  square is the one the PDK's own `scripts/fill_metal.rb` draws under its
  `DM.1` comment.
- **Keep-outs**, every value a foundry rule from the PDK's own rule decks:
  comp dummy keeps 3.5 µm from COMP, 1.5 from Poly2, 1.3/4/1.3/1.3 from
  Nwell/DNWELL/LVPWELL/Dualgate, 3.5 from RES_MK (DCF.4/5/6abcd/8a, plus
  NDMY 3.5 and IND_MK 3); poly2 dummy keeps 3.2/5/1/2/1/1 from the same
  set, 19.7 from RES_MK, 8 from PMNDMY (DPF.4–6, 8, 11, 19); metal dummies
  keep 2.0 µm from their own layer's drawn shapes (DM.n.3). The one value
  that is not a rule is the fuse keep-out: 6 µm from PLFUSE, EFUSE_MK and
  every marker DM.8 names, on every filled layer — DM.8's own
  dummy-metal-to-fuse-marker space, applied to all fill although this PDK's
  eFuse marks itself with PLFUSE/EFUSE_MK, which DM.8 does not list. A
  post-fill check on both committed streams counts fill shapes within 6 µm
  of any fuse marker: **0 on every filled layer** (the bitcell-bbox variant
  of that check would over-report — the fuse keep-out is around the fuse
  markers, not the whole select-device cell).

**Controller floorplan.** The die-edge fill fits the original 10 µm core
margin. On the existing 165.355 µm square die, the native deck measures
25.26876 % COMP and 26.21314 % Poly2. The filled stream uses the original
routed controller and matches its as-built netlist.

Both native reports have zero markers. The array column uses `extent_um`,
`extent_area_um2` and each layer's `total_pct` from the fill generator's
[`fill-array.report.json`](fill-array.report.json). Ratios are rounded to
two decimal places. On this five-metal stack, M5.4 and MT.3 use the same
Metal5 ratio. The controller ratios come from the deck logger in a
standalone `klayout -b -r gf180mcu.drc` run.

| | Array | Controller |
|---|---|---|
| Stream / top | `layout/efuse_otp_array.gds` / `efuse_otp_array` | `layout/efuse_otp_ctrl.gds` / `efuse_otp_ctrl` |
| sha256 | `3daff4ff07b9d53c37cdff658369d07d7dd033dbc23575ffe9222bd6d2f583e5` | `b80bfb50d000e21b7816da70e221111c7a7d0ef67d21d3379e60022fd70cbf5f` |
| Extent (µm) | −20.86, −122.00 → 1079.20, 699.44 (903 633.3 µm²) | 0, 0 → 165.355, 165.355 (27 342 µm²) |
| PDK variant / deck options | `gf180mcuC`, `decks=all`, `threads=1` | `gf180mcuD`, `decks=all`, `threads=1` |
| DCF.1b COMP | 0 markers, ratio 45.57 % | 0 markers, ratio 25.27 % |
| PL.8 Poly2 | 0 markers, ratio 52.06 % | 0 markers, ratio 26.21 % |
| M1.4 | 0 markers, ratio 59.72 % | 0 markers, ratio 40.38 % |
| M2.4 | 0 markers, ratio 33.31 % | 0 markers, ratio 35.13 % |
| M3.4 | 0 markers, ratio 57.29 % | 0 markers, ratio 33.77 % |
| M4.4 | 0 markers, ratio 58.23 % | 0 markers, ratio 66.94 % |
| M5.4 | 0 markers, ratio 66.66 % | 0 markers, ratio 73.88 % |
| MT.3 | 0 markers, ratio 66.66 % | 0 markers, ratio 73.88 % |

**Third Metal2 pass (#365, before the array placement change in #376).**
Both streams were the generators' output with the third
Metal2 pass: `layout/regen-gds.sh` for the array and `layout/pnr.sh` for the
controller. On each, layer 36/4 is the only layer whose geometry moved — 1404
added squares on the array (fill 60.43 % → 61.09 %) and 72 on the controller
(25.61 % → 26.67 %) — every added polygon exactly 2 × 2 µm, none removed, and
no pair under DM.2b's 0.98 µm, DM.3's 2.0 µm or DM.8's 6 µm. P&R reproduced:
`pnr-report.json` keeps its status, stage, both violation counts, wirelength,
areas and slack, the as-built netlist is byte-identical, and the report
differs from its predecessor only in
per-run provenance (invocation ids, log paths, the generated scripts' hashes,
`provenance.klayout_version` 0.30.13 → 0.30.14, and no `~/.volare` ambiguity
entry on this worker). Every DRC, LVS and ERC report was regenerated next;
each changed only in the input stream's hash, with every verdict, count and
`rules_checked` (763) as before, and the standalone deck runs on the new
streams (`decks=all`, `threads=1`) both ended `DRC RESULT: SUCCESS (0
violations)`. At that revision the deck's Metal2 ratio matched the
generator's `total_pct` on both partitions (61.543321 % and 35.128053 %).

**Before and after fill.** (Historical: the measurement #326 made at
`5d23757`, on the pre-resize L = 0.50 µm array; on the current committed
stream the array has 0 markers: #308 and #309 cleared all of them.) Against the
0.001 µm unfilled reports at `5d23757`, the array went from 252 to 244 findings and the controller from
8 to 0. Comparing the full finding records, including rule, cell and
location, shows that each partition lost exactly one marker for each of the
eight density rules. All 244 remaining array records match the baseline; the #308 enclosure fix then removed the 200 V2.4b/V2.4c records, leaving 44 (every other record unchanged), which #309 then cleared, leaving 0.
Both partitions and all three routed cells remain
`clean` under the curated deck, all four LVS compares remain `match`
(controller power included), the via2-landing gate reports 0/0 in every
cell of both streams, and both item 2 envelopes were re-attested against
the filled streams.

### Curated results

`layout/drc.sh` runs `klt drc --deck gf180mcu --top <top>` (the pinned klt,
`signoff/klt-pin.txt`) on each GDS — both partitions, plus the seven routed
cells `efuse_ls`, `efuse_rowdrv`, `efuse_coldrv`, `efuse_comp`, `efuse_sense`,
`efuse_bitcell` and `efuse_row` as tops of the analog stream, in the order of
its `parts=` — and keeps the nine reports as found:
`layout/drc-array.report.json`, `layout/drc-ctrl.report.json`,
`layout/drc-ls.report.json`, `layout/drc-rowdrv.report.json`,
`layout/drc-coldrv.report.json`, `layout/drc-comp.report.json`,
`layout/drc-sense.report.json`, `layout/drc-bitcell.report.json`,
`layout/drc-row.report.json`. `--check` re-hashes
the input and the deck against them (`--rerun` re-runs). Deck content hash,
all runs: `sha256:7c0dac6079468624089ff27ed55de0b45b9718653d7798c26fff1833df1f848c`
(klt 0.10.10, klayout 0.30.14 — the pin; re-run under it 2026-12-25, all parts
clean). The 0.9.2 deck hash was
`sha256:c3f2cce49000857a3a71cb65203aabf0eb27cd0ee6b1c60e29792355c455c4b1`
and the 0.9.0 one
`sha256:cf44de63f0a5b01c1d09c4d58e0535e990aa4b070bcaae17fd3a94a67a1d97e1`
(klayout 0.30.13; #154 re-ran both partitions under it).
That hash is engine-dependent and `signoff/klt-pin.txt` does not constrain the
klayout engine, so a future install of the same pin can resolve a different
engine and make `layout/drc.sh --check` report `drifted` — and not only on
the hash: measured with the same pinned klt 0.9.2 resolving klayout 0.30.14
([#357](https://github.com/2AMLogic/gf180-efuse-otp/issues/357)), the curated
deck's rule and layer sets moved too — `coverage.deck_layers` gained `166/5`,
`coverage.rules_skipped` and `coverage.inapplicable` gained
`comp.width.moscap.1`, `coverage.approximated_rules` went from `None` to four
entries, and `provenance.deck.released` flipped from `True` to `False`,
alongside the `provenance.deck.content_hash` drift (klayout-tools#5601).
Step 2 of "To adopt an engine version" above states the rule: a moved rule or
layer set is "a finding to investigate before the baseline is accepted, not a
refresh." CI does not run `drc.sh --check`, so this is a local-reproducibility
caveat, not a CI gate.
Both partitions and all seven routed cells are clean under the curated deck.

The 2026-11-23 operator ruling in
[#277](https://github.com/2AMLogic/gf180-efuse-otp/issues/277) kept the
`ls`, `rowdrv` and `coldrv` reports. Under klt 0.9.2 those three were
byte-identical to `layout/drc-array.report.json`. The reports omitted
`top`, and their coverage included layers from elsewhere in the stream.
At `d0cab474`, just before the pin bump, `comp`, `sense`, `bitcell` and
`row` already differed from the array in `coverage.rules_checked`.

With both scoping gaps closed (klayout-tools#7000, #7509), the
[#342 revisit](https://github.com/2AMLogic/gf180-efuse-otp/issues/342)
found that each of the seven reports records its own `top` and scopes
`coverage.*` to that cell. On the committed stream, all eight analog
reports had `status: clean` and zero violations on 2026-12-26.

| Report | `top` | layers checked | rules checked | rules skipped | Dualgate `55/0` warning |
|---|---|---:|---:|---:|---|
| `drc-array.report.json` | `efuse_otp_array` | 21 | 88 | 40 | yes |
| `drc-ls.report.json` | `efuse_ls` | 12 | 58 | 70 | yes |
| `drc-rowdrv.report.json` | `efuse_rowdrv` | 12 | 58 | 70 | yes |
| `drc-coldrv.report.json` | `efuse_coldrv` | 12 | 58 | 70 | yes |
| `drc-comp.report.json` | `efuse_comp` | 11 | 51 | 77 | no |
| `drc-sense.report.json` | `efuse_sense` | 14 | 64 | 64 | yes |
| `drc-bitcell.report.json` | `efuse_bitcell` | 14 | 57 | 71 | yes |
| `drc-row.report.json` | `efuse_row` | 14 | 57 | 71 | yes |

What the per-cell coverage is:

- `coverage.layers_checked` is the set of layers with shapes under that
  `--top` (`klt layers --top`, which also lists the stream's other layers
  with zero shapes), less the `34/10` label layer, which each cell report
  lists under `layers_in_stream_without_rules`. A cell no longer inherits the
  layers its neighbours draw.
- `coverage.rules_checked` is a subset of the array's 88, and every rule the
  array checks and the cell does not is in that cell's `rules_skipped`, with
  reason `no_applicable_geometry` or `inapplicable_empty_checked_region`
  (the `comp.tap_distance.*.lv.1` / `.mv.1` rules whose voltage selection is
  empty): checked plus skipped is 128 in all eight. `unmodeled_rules` (210),
  `deck_layers` (40) and `deck_scope` are identical in all eight — the deck
  is the same; only what applies to the cell's own geometry changes.
- The cells differ from each other as their drawn layers do. `efuse_ls`,
  `efuse_rowdrv` and `efuse_coldrv` check the same twelve layers;
  `efuse_comp` the same without `55/0` (Dualgate) and is the one top without
  the Dualgate voltage-domain warning; `efuse_sense` adds `49/0` and `110/5`;
  `efuse_bitcell` and `efuse_row` drop `21/0` and add `80/5`, `100/8` and
  `125/5`. `drc-ls`, `drc-rowdrv` and `drc-coldrv` are identical except for
  `top` (the row driver is one `efuse_ls` instance and the column driver adds
  devices on the same layers), as are `drc-bitcell` and `drc-row`.

Result: all seven stay. Each is the curated evidence for its own cell as a
top of the committed stream, a verdict and coverage set the array report does
not state, and removing any would reverse #277.

| Partition | status | violations |
|---|---|---|
| analog `efuse_otp_array` | `clean` | 0 (was 2560 `*.ongrid.1` hits at `45987b9`; stays 0 on the bitcell/row-routed stream) |
| digital `efuse_otp_ctrl` | `clean` | 0 (was 2525 before the two request changes below) |
| routed `efuse_ls` cell | `clean` | 0 (first run with routing; this issue) |
| routed `efuse_rowdrv` / `efuse_coldrv` cells | `clean` | 0 / 0 (first run; the analog partition stays 0 on the regenerated stream) |
| routed `efuse_comp` / `efuse_sense` cells | `clean` | 0 / 0 |
| routed `efuse_bitcell` / `efuse_row` cells | `clean` | 0 / 0 (first run with the bitcell/row routing) |

Sources (from the reports' `source_cell`):

- **Analog:** the 2560 `*.ongrid.1` hits were all in the MOS cells and had two
  causes in `layout/gen_efuse_otp.py`: the placed bbox lower-left sat on the
  0.0005 µm database grid, finer than the 0.005 µm rule grid, so it is now
  snapped to the rule grid (rounded away from the neighbour, so the 2 µm gap is
  never reduced; array pitches rounded up). Snapping the translation instead
  would be wrong: the PDK fuse stream is itself 0.001 µm off the grid in y, so
  its bbox, not its origin, is what is landed on the grid. The two `ppolyf_u`
  strips had lengths (5.714, 1.143 µm) off the grid; they are now snapped to
  0.005 µm. (The strips' lengths today — 5.08 and 0.8 µm — are the
  netlist's own `ppolyf_u` geometry; see "Resistors" above.) The fuse cell's geometry is unchanged
  (`verify_fuse` against the PDK stream passes). Clean means clean under the
  curated deck's coverage below, which models no `EF.*` rule — though the pinned
  deck does check seven eFuse-layer rules of its own on this partition, five of
  them new at klt 0.9.0 (below).
- **Digital, classification of the 2525 hits before the fix** (sum 2525; counts
  from the previous `layout/drc-ctrl.report.json`, `source_cell` of the hit):

  | Rule | Total | PDN via cells (`VIA_*`) | Foundry cells (`gf180mcu_fd_sc_mcu7t5v0__*`) | Other |
  |---|---|---|---|---|
  | `metal2.ongrid.1` | 444 | 18 (`VIA_via4_5_8960_8960_*`) | 426 | 0 |
  | `metal3.ongrid.1` | 444 | 444 (`VIA_via2_3_8960_1200_*`) | 0 | 0 |
  | `metal4.ongrid.1` | 24 | 0 | 24 | 0 |
  | `via2.ongrid.1` | 444 | 444 (`VIA_via2_3_8960_1200_*`) | 0 | 0 |
  | `via3.ongrid.1` | 444 | 444 (`VIA_via2_3_8960_1200_*`) | 0 | 0 |
  | `via2.width.1` | 111 | 3 (`VIA_via4_5_*`) | 108 | 0 |
  | `via3.width.1` | 111 | 3 (`VIA_via4_5_*`) | 108 | 0 |
  | `comp.tap_distance.nwell.mv.1` | 253 | 0 | 253 | 0 |
  | `comp.tap_distance.psub.mv.1` | 250 | 0 | 250 | 0 |

  `source_cell` names the cell whose geometry the polygon sits in, not the cause.
  Two causes in our request account for all 2525:
  1. **PDN via stack.** Stated as history: the klt 0.8.0 `gf180mcu_7t_6M` preset
     connected Metal1 to Metal4 with `-split_cuts {Metal3 0.128}`. Replacing that
     preset with the same straps and connects minus `split_cuts` removed every
     `metal2/3/4.ongrid.1`, `via2/3.ongrid.1` and `via2/3.width.1` hit (2022 in
     total), including the 666 (24 + 426 + 108 + 108) attributed to foundry cells: those
     polygons were the foundry cells' shapes overlaid by the oversized cuts, not
     defects of the cells. Measured: the re-run, same seed, has 0 such hits. This is
     klayout-tools#4301 gap 1; no new tool issue is needed. That gap closed upstream on
     2026-10-27, so the pinned klt 0.9.0 preset carries `split_cuts: null` on the same
     Metal1→Metal4 connect and the hand-written block became redundant: #154 restored
     `power.preset: gf180mcu_7t_6M` in `layout/pnr-request.json`, and the stream it
     produces is byte-identical to the hand-written form's (same GDS sha256, same 20
     generated OpenROAD Tcl scripts). The 0 hits above are therefore unchanged by that
     restoration.
  2. **Tap cell pitch.** The tap-distance rules (15 µm, 5V/6V) are about the tap
     cells' placement. The default pitch is 100 µm, so 503 hits. With
     `power.tapcell.distance_um: 15` (171 tap cells instead of 19) both
     `comp.tap_distance.*.mv.1` rules report 0.

  Re-run result: `status: clean`, 0 violations; `pnr-report.json` still has 0
  route DRC and 0 antenna violations. Placement changed (more tap cells), so
  `efuse_otp_ctrl.asbuilt.v` differs from before in clock-tree buffer naming and
  the clock-load cells; `rtl/efuse_otp_ctrl.gl.v` is unchanged.

  No foundry-cell DRC status is cited and none is needed: no hit remains in a
  foundry cell. That the foundry cells' own geometry is DRC-clean under this deck
  rests on this run only (the deck's curated scope, `coverage` below); it is not
  taken from foundry documentation. The generated GDS was not hand-edited.

Coverage, quoted from the reports (`coverage.*`):

| | analog | digital |
|---|---|---|
| `rules_checked` | 87 rules (+16 M4/M5/Via3/Via4 rules after #307 top-level routing) | 72 rules |
| `layers_in_stream_without_rules` | `22/4`, `30/4`, `34/4`, `34/10`, `36/4`, `42/4`, `46/4`, `81/4` (the seven `/4` entries are the #310 density-fill dummy datatypes, absent before fill) | `0/0`, `21/10`, `22/4`, `30/4`, `34/4`, `34/10`, `36/4`, `36/10`, `42/4`, `46/4`, `63/63`, `81/4`, `81/10`, `204/10` (same seven `/4` fill datatypes plus the pre-fill text/label layers) |
| `rules_skipped` | 39 rules; the eFuse-layer rules `efuse_mk.enclosing.lvs_source.1`, `efuse_mk.ongrid.1`, `efuse_mk.space.1`, `plfuse.ongrid.1`, `plfuse.separation.comp.1`, `plfuse.separation.nplus.1`, `plfuse.separation.sab.1` are **checked**; `plfuse.separation.esd.1` and `plfuse.separation.resistor.1` are skipped | 54 rules, including all nine eFuse-layer rules (the digital partition draws no `PLFUSE`/`EFUSE_MK`) |
| `deck_scope` | both: 10.4.2 MIM Option B, 10.7 DRC_BJT Mark Layer, 7.12 Contact, 7.13 Metaln, 7.14 Vian, 7.15 MetalTop, 7.4 Nwell, 7.5 Comp, 7.7 Poly2, 7.8 Nplus, 7.9 Pplus, 9.1 Bond Pad, EF, ESD, GR, MDN, MDP, OFFGRID, SB | |

**No foundry `EF.*` rule is modelled by the curated deck, but the pinned deck
is no longer blind to the eFuse layers, and the native deck runs the full
foundry set.** Two facts, measured from the reports under the pin and worth
keeping apart:

- Neither curated report's `coverage.rules_checked` carries a rule named
  `EF.*`, and both reports list every one of `EF.01`, `EF.02`, `EF.03`,
  `EF.04a`–`EF.04d`, `EF.05`–`EF.13`, `EF.15`, `EF.16a`/`EF.16b`, `EF.18`,
  `EF.19`, `EF.21`, `EF.22a`/`EF.22b` (24 rules) under
  `coverage.unmodeled_rules`. The exact-value `EF.*` set is therefore not run
  by the curated deck — which is why the item 3 citation pairs every curated
  report with its PDK-native counterpart above, which checks all 27 foundry
  IDs (the gap was tracked as klayout-tools#4312; the parks were withdrawn
  once #313 showed the native route evaluates the full set at the repository
  pin).
- The pinned klt 0.9.0 deck did gain an `EF` entry in `coverage.deck_scope` and
  now checks five eFuse-layer rules on the analog partition that klt 0.8.0 did
  not: `efuse_mk.enclosing.lvs_source.1`, `efuse_mk.space.1`,
  `plfuse.separation.comp.1`, `plfuse.separation.nplus.1` and
  `plfuse.separation.sab.1` (on top of the two `*.ongrid.1` rules 0.8.0 already
  ran). `efuse_otp_array` is clean under all seven. Two more,
  `plfuse.separation.esd.1` and `plfuse.separation.resistor.1`, remain skipped.
  These are klt's own layer-named rules, not the foundry's `EF.*` IDs, and no
  mapping between the two is published — so they are additional coverage, not
  evidence for any `EF.*` row.

## LVS (T1 item 4, digital): the routed controller matches its as-built netlist

`layout/lvs.sh` runs `klt lvs` (the pinned klt, `signoff/klt-pin.txt`) on
`layout/efuse_otp_ctrl.gds` — extracted inline under the curated `gf180mcu`
deck — against `layout/efuse_otp_ctrl.asbuilt.v` (`reference.form:
"gate-level-verilog"`, `reference.library: gf180mcu_fd_sc_mcu7t5v0`) and keeps
the report as found: `layout/lvs-ctrl.report.json`. It needs the PDK.
The script header and `signoff/README.md` ("Re-run the
controller LVS") say why and how the root is pinned, and how
`--check --rerun` replays this part.

Pinned klt 0.10.10 and the KLayout 0.30.14 engine compared the filled
0.001 µm controller against its original as-built netlist (same
engine-dependence caveat as DRC above; the report was re-run at engine 0.30.13
and refreshed 2026-11-23 at 0.30.14, `match`/`match` both times, with only the
engine-version fields changed; that history is for the 0.9.2 route). The deck
content hash is
`sha256:7c0dac6079468624089ff27ed55de0b45b9718653d7798c26fff1833df1f848c`.
Both `status` and `power_connectivity.status` were **`match`**, with
`error_count: 0`. The signoff record cites this report for `4.digital`.

| LVS input | SHA-256 |
|---|---|
| Filled controller GDS (`provenance.input.content_hash`) | `b80bfb50d000e21b7816da70e221111c7a7d0ef67d21d3379e60022fd70cbf5f` |
| As-built netlist (`environment.reference_sha256`) | `921a3d477c8b10a67554b086d478bcd9a360b1a961fcd3c893bcde01c9da1628` |

How the compare is shaped (this is not the extraction's default):

- The request sets `layout.abstract_cells: gf180mcu_fd_sc_mcu7t5v0__*`, so
  every standard cell extracts as a pin-only black box instead of flattening
  to its transistors, matching the gate-level reference's granularity. Pins
  resolved from the cells' own label text (`resolution_source:
  in_cell_labels`, no LEF needed). Without it the extraction is
  transistor-level and the compare is a measured hierarchy mismatch (3106
  layout devices vs 0 reference, `status: mismatch`,
  `topology.hierarchy_mismatch`) — the un-abstracted request is the wrong
  shape for this reference, not a finding about the stream.
- The power/ground half runs (`power_connectivity` is on by default for this
  reference form; `unchecked` would mean it never asked): `expected_nets`
  maps the library's four PG pins (`VDD VNW VPW VSS`, the `.SUBCKT` pin order)
  onto the PDN's two rails (`power_net: VDD`, `ground_net: VSS` in
  `pnr-report.json`). Result: 1421 instances checked, 0 findings, derivation
  `declared-by-every-instantiated-master` corroborated across all 34
  instantiated masters — but only half the mapping produced evidence: the
  report's `power_pins` is `["VDD", "VSS"]` and its `unchecked_expected_pins`
  is `["VNW", "VPW"]`. The abstracted cells resolve 4 of the library's 6
  `.SUBCKT` pins from their in-cell labels (`VNW`/`VPW` carry none), and the
  circuits that would carry the well connections (`filltie`, `endcap`,
  `fill_*`) are power-only-pruned before the compare (warning below), so
  those two keys matched zero checkable rows and produced no findings and no
  evidence — a key that resolves no pin is indistinguishable, in
  `finding_count`, from one checked and found correct, which is exactly what
  `unchecked_expected_pins` exists to disambiguate. The tap mapping is
  therefore an asserted intent, not a checked result: it is declared so a
  well-tap disagreement *would* render as a finding, but no instance pin
  resolved on either `VNW` or `VPW`, so their correspondence
  (`VNW`→`VDD`, `VPW`→`VSS`) is not evidence this run provides.
  `body_verification: verified` with `device_count: 0`
  — every cell was abstracted, so there were no extracted devices to
  body-verify; the verdict covers the instances' pin correspondence, not the
  cells' transistor-level internals (which are the foundry library's, not
  this stream's).
- **What the check reaches** (T1 item 4's own caveat, restated so the
  `match` cannot be over-read): per-standard-cell-instance *pin-to-net*
  correctness on the extracted stream. It is **not** geometric rail or grid
  continuity — whether a rail is unbroken, or carries the current, is
  `klt ring-check`/`klt power` and the DRC deck's business, and nothing here
  claims it.

Warnings-only mismatches, listed with the claim as item 4 requires (all
`severity: warning`, none affects the verdict): 36 × `topology` "nets were
paired ambiguously; the comparer resolved it structurally"; 1 ×
`topology.power_only_pruned` (layout-side power-only circuits — the tap
cells, which the gate-level reference never instantiates — removed before
the compare; those are also the circuits that would have carried the well
connections, which is why `VNW`/`VPW` appear under `unchecked_expected_pins`
in the power bullet above); 1 × `topology.top_level_pins_anchored` (the 57 top-level pin
names declared on both sides anchored by name first).

## What is not claimed

- **Analog LVS matches by topology only.** Item 4's digital half is `lvs-ctrl`
  (`match`/`match`), the five fuse-free analog cells are `lvs-ls`, `lvs-rowdrv`,
  `lvs-coldrv`, `lvs-comp`, `lvs-sense` (all `match`), and the array top is the
  fuse-aware `lvs-array.report.json` (`match`, released 0.10.9): each of the 256
  eFuses is recognized as a two-terminal device and paired on both terminals, but
  its `R` is a placeholder, its A/L/P/W geometry is not compared, and the report's
  `power_connectivity.status` is `unchecked` (`subckt-call`; the supplies take
  part in the ordinary compare instead). The three fuse-bearing probes under the
  signoff pin (`lvs-bitcell`, `lvs-row`, `lvs-array-probe`) also read `match`,
  by topology only. PEX
  post-layout re-simulation is #61 and the
  program-path via-stack / parasitic resistance
  shortfall against the 20 Ω schematic assumption is tracked in #407. DRC
  status is not restated here: the `DRC (T1 item 3)` section above is the one
  place it is reported. Its claim is the compound curated-plus-native citation
  — clean under the curated deck's coverage, which models no `EF.*` rule
  (`spec/efuse-otp.md` §1.3), and clean under the PDK-native foundry deck,
  which checks all 27 `EF.*` IDs — cited for `3.analog`/`3.digital` in
  `signoff/block-manifest.json` (#60).
- Cell-to-cell clearance is a fixed 2 µm between bounding boxes, not a
  rule-derived spacing.
- **The item 2 envelopes claim the stream, not the circuit.** Both are written by
  `klt signoff --attest 2`, whose checks are the stream's readability, a
  non-empty top cell and an on-grid database unit, plus the attester's
  regeneration claim (generator and hash, never run by the grader). The
  producer's `summary` is fixed text and says nothing about the content: for
  `efuse_otp_array.gds` the claim is **placed hierarchy with `efuse_bitcell`,
  `efuse_ls`, `efuse_rowdrv`, `efuse_coldrv`, `efuse_comp`, `efuse_sense` and
  `efuse_row` routed — no DRC, LVS or connectivity statement beyond them**,
  and neither
  envelope makes one for either partition.
