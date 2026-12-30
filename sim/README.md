# sim

Analog simulation (xschem + ngspice) under a pinned gf180mcu PDK.

## Pin

`sim/pdk.json` is the single record of the toolchain: open_pdks revision
`f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`, ciel 2.6.1, variant `gf180mcuC`
(its `sm141064.ngspice` carries the 3.3 V and 6 V MOS families), ngspice and
xschem versions. `sim/lib/pdk_env.sh` resolves the variant directory under
`${CIEL_ROOT:-$HOME/.ciel}` and exits non-zero unless the tree's `SOURCES`
file reads exactly `open_pdks <pin>`. A tree at another revision (for example a
leftover `~/.volare`) is never used. Every simulation record names the PDK
revision it ran under.

`sim/lib/` also holds the boilerplate the benches share rather than copy:
`pdk_env.sh` for the `bench_*` shell helpers each `run.sh` sources, and
`bench_record.py` for the record-provenance fields each `summarize.py` writes
(the pinned/simulated variant statement, the timestamp and tool versions, the
backend and remote job ids, and the `record.json` writer). The variant
statement is built from the file list `pdk_fleet_check` actually compares, so
it cannot go stale against the check it describes. The simulator version
(`engine_versions`) is collected from the `environment.engine_version` of the
reports in the record, not probed on the submitting host: these campaigns are
batch only, so the host's own `ngspice` runs no corner. It is a sorted list, so
a set whose corners ran on more than one engine version stays visible.
`summarize.py` runs under `python3 -I`, so it imports the module through an
explicit `sys.path` insert.

## Cold start

```bash
# 1. Install ciel 2.6.1 and the pinned PDK (once per machine)
pip install "ciel==2.6.1"          # or: uvx --from "ciel==2.6.1" ciel ...
ciel enable --pdk-family gf180mcu -l gf180mcu_fd_pr f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7
# 2. ngspice (any 4x release for the smoke run) and jq must be on PATH
# 3. Resolver self-test (match / wrong revision / no tree)
sim/lib/test_pdk_env.sh
# 4. Smoke simulation: writes a new record under sim/pdk-smoke/records/
sim/pdk-smoke/run.sh
```

`run.sh` runs one single-corner (typical, 27 °C) DC operating point and Id-Vgs
sweep for one NMOS and one PMOS of each of the 3.3 V and 6 V families. It only
shows that the models load and converge; it selects and sizes nothing.

## Records

Each run creates `sim/pdk-smoke/records/<UTC stamp>-<rev>/` holding
`netlist.cir` (the deck as run), `smoke.log`, and `record.json` (PDK revision,
variant, corner, temperature, ngspice version, and a per-device `converged`
flag derived from the log). Records are append-only: `run.sh` refuses to reuse
an existing directory, and committed records are never edited.

## Program-select width sweep

`sim/program-select/run.sh` sweeps the `nfet_06v0` select width over the full
decision-0005 PVT set with the fuse at 140/200/260 Ω. It writes
`sim/program-select/records/<stamp>-<rev>/record.json` (every PVT point, fuse
current, Vgs, Vds, pass/fail against 10 mA, binding corner per width). The grid
is 15 `klt sim` requests submitted with `--batch-set`, so it needs the batch
fleet; a failed submit is reported and never re-run locally.
The swept deck is [`program-select/cell.cir.in`](program-select/cell.cir.in); the
cell as designed (the implemented 60 µm bitcell) is
[`../design/efuse_bitcell.sch`](../design/efuse_bitcell.sch). Result and
derivation: `design/README.md`.

## Program-current corner verification

`sim/corner-verification/run.sh` drives the committed program path (`efuse_coldrv`,
`efuse_rowdrv`, each with its `efuse_ls` level shifter, and `efuse_bitcell`, extracted from
`design/efuse_otp_array.spice`) into one selected cell, replacing the ideal gate drive of the
width sweep. Fuse 140/200/260 ohm, decision-0005 grid (5 process x -40/25/125 C x supplies
that step together: vdd33 2.97/3.30/3.63 V with vprog 4.5/5.0/5.5 V), plus a negative control
(select narrowed to 4 um). Four `klt sim` requests, `--batch-set` (batch only; a failed submit
is reported and never re-run locally); `--dry-run` validates the set and leaves no record.
It writes `sim/corner-verification/records/<stamp>-<rev>/record.json` (per-point current,
per-fuse pass/fail against 10 mA, binding corner, negative-control validity). The sense row
is not re-run: `record.json` quotes the committed `sim/sense-margin` record by reference.

Result (record `20261108T235928Z-f6eeac7`, after the column driver `Mdrv` went from W = 100 um
to 3 x 100 um, option (a) of the 2026-11-08 operator ruling): all 45 corners pass at each fuse
value (135 points over the three fuse values); binding corner ss / 125 C / vdd33 2.97 V / vprog
4.5 V / 260 ohm at 10.97 mA (>= 10 mA, A2); negative control reads fail. The earlier record
`20261030T230649Z-f6eeac7` (8.835 mA at the same corner, 100 um driver) and the failed first
attempt `20261108T235750Z-f6eeac7` (single 300 um device, outside the `pfet_06v0` model bin of
W <= 100 um, so all 45 corners errored in ngspice) are kept as append-only evidence. The fuse
range and the 20 ohm route are assumptions (A4, no documented source).

The [November 23 PMOS resize comparison](corner-verification/records/20261123T205019Z-f6eeac7/comparison.json)
(#309) matched all 135 points to the November 8 baseline with zero exceptions.
To reproduce it from the repository root, run the historical comparator on temporary
copies. Keep the directory names because the comparator writes the baseline name
into the output. The final `cmp` checks the result byte for byte.

```bash
(
  set -e
  scratch=$(mktemp -d)
  trap 'rm -rf "$scratch"' EXIT
  records=sim/corner-verification/records
  resized=20261123T205019Z-f6eeac7
  baseline=20261108T235928Z-f6eeac7
  cp -R "$records/$resized" "$records/$baseline" "$scratch/"
  rm "$scratch/$resized/comparison.json"
  git show 7d77acbde804dbdac060db59310c6a87b5c4b87a:sim/corner-verification/compare.py > "$scratch/compare.py"
  python3 -I "$scratch/compare.py" "$scratch/$resized" "$scratch/$baseline"
  cmp "$scratch/$resized/comparison.json" "$records/$resized/comparison.json"
)
```

## Sense-margin bench

`sim/sense-margin/run.sh` runs the committed sense path (`efuse_sense`, `efuse_comp`)
against intact 140/200/260 ohm (A4) and programmed 630/900 ohm/open (A5) fuse values and
the 400 ohm reference (A6) over the decision-0005 grid, plus a negative control with the
reference moved inside the intact range. It submits 14 requests with `klt sim --batch-set`
(batch only; six against the ideal 400 ohm stand-in, six against the committed physical
`XRref`) and writes `sim/sense-margin/records/<stamp>-<rev>/record.json`. Assumptions
and the record layout: `sim/sense-margin/README.md`.

## Controller post-route SDF status

T1 item 7 (digital) wants the controller functional suite re-run on the routed
gate-level netlist with back-annotated SDF timing, cited from a
`klt functional-verification` report whose `environment.sdf.annotated` is
`true`. **`7.digital` is cited and `met`: record `20261229T035713Z-f6eeac7` passes 12 / 12 with
the SDF annotated (`partial: true`, liberty corner `tt_025C_1v80`, 100 ns
clock), and so does its zero-delay control (#593).** The bench leaves `dout`
unchecked on the first reset edge of the power-up check, in gate-level runs
only; that choice was auto-selected under `--yolo` (confidence 65%) and is not
an operator ruling. Details and replay commands are in
[`controller-post-route-fv/`](controller-post-route-fv/README.md). The findings
that led there, from the two earlier records (#305, verified 2026-12-26, bench
as it then was):

1. **Generation works at the pin.** `layout/pnr-request.json` now sets
   `post_route_spef` and `post_route_sdf`; `layout/pnr.sh` re-ran the seed-1
   route and published `layout/efuse_otp_ctrl.spef` and
   `layout/efuse_otp_ctrl.sdf` (sha256 sidecars beside them) from one
   post-route OpenSTA session. The GDS, DEF, as-built netlist and fill report
   came out byte-identical to the committed files, so no other digital
   evidence needed refreshing. `spef_sta`: 287 / 287 design nets annotated,
   `annotation_complete: true`, constrained, 84.4299 ns worst setup slack at
   the 100 ns constraint. The SDF is at the flow's own liberty corner
   (`gf180mcu_fd_sc_mcu7t5v0__tt_025C_1v80`, typ), and all 700 of its
   `INTERCONNECT` delays are 0.000: the gf180mcu extraction models each net
   as one series R into a lumped C with the loads at 0 ohm, so the parasitics
   reach the timing through the 963 `IOPATH` cell delays only.
2. **The suite on the as-built netlist (`verification/run.sh --post-route-sdf`).**
   The bench as committed then, 10 ns clock, full SDF: 2 / 12; the critical path at that
   corner is near 15.7 ns and the ratified period is 100 ns (decision 0006).
   Changing only the clock to 100 ns gives 10 / 12: the power-up and
   mid-pulse reset checks still sample 1 ns after `rst`, too soon for the
   `rst`→`prog_strobe` path. Also lengthening those two probes to 10 ns gives
   **11 / 12**. Zero-delay control (no SDF): 11 / 12.
3. **The remaining failure was not a timing finding.**
   `test_no_program_output_at_power_up` reads `dout` as X after the first
   reset edge at gate level: the foundry functional models do not let `rst`
   force the synthesized `dout` next-state cone to 0 while `sense_in` and the
   state registers are X. It failed with and without the SDF, and is the
   gate-level exception above.
4. **The earlier plan's `entries: "interconnect"` mode is not the evidence.**
   With every interconnect delay at 0.000 it annotates nothing, and removing
   the `IOPATH` entries leaves the gf180mcu timing models' own specify
   placeholders (1.0 per arc) in force, so that run (10 / 12) simulated a
   placeholder 1 ns per cell arc rather than net delays only. Both tool
   gaps are filed as
   [klayout-tools#11383](https://github.com/2AMLogic/klayout-tools/issues/11383).

The three gaps recorded here on 2026-11-15 at klt 0.9.2 (#174) are closed:
the 7-track extraction bridge landed (klayout-tools#5825, in the pin since
0.10.0), and the P&R pass names the SPEF's nets from the routed DEF, so the
standalone-extraction net-name mismatch (klayout-tools#5826) no longer sits
in the path. The path is the one the curation planned, with one change: the
evidence mode is `entries: "all"`, for the reason in point 4.

## Testbench inventory

The item-9 inventory is `signoff/attest/item9.json`. Cold start for all of it, from a
fresh clone with the pinned tools installed (above, plus Icarus Verilog 13.0, `uv`
on PATH, and network for the first fetch of the pinned klt and cocotb):

```bash
sim/cold-start.sh
```

It runs the controller bench, then `--dry-run` of each analog request set. `--dry-run`
validates the request set only; it runs no corner and says nothing about margin or
current. The campaigns are the batch commands in the table.

| Spec row | Bench | Cold-start (validate) | Campaign (batch, writes a record) |
|---|---|---|---|
| Program current (A2, decision 0002) | `sim/program-select/run.sh`, `cell.cir.in`, `summarize.py` | `sim/program-select/run.sh --dry-run` | `sim/program-select/run.sh` |
| Sense margin (A4/A5/A6, decision 0003) | `sim/sense-margin/run.sh`, `sense.cir.in`, `summarize.py` | `sim/sense-margin/run.sh --dry-run` | `sim/sense-margin/run.sh` |
| Controller behaviour (decision 0004) | `verification/run.sh`, `runner.py`, `test_efuse_otp_ctrl.py` | `verification/run.sh` (runs the bench itself) | `verification/run.sh --negative-control` |
| Controller post-route (T1 item 7, digital) | `verification/run.sh --post-route-sdf`, `runner.py`, `test_efuse_otp_ctrl.py`, on `layout/efuse_otp_ctrl.asbuilt.v` under `layout/efuse_otp_ctrl.sdf` | n/a (local: needs the PDK for the cell models, nothing batch) | `verification/run.sh --post-route-sdf --reports DIR` (12 / 12) |

This table does not restate the versions: the tool pins are the `pins` block of
`signoff/attest/item9.json` (checked in CI) and `sim/pdk.json` (PDK revision and variant),
and each `record.json` names the klt and ngspice that actually produced it — the analog
benches call the `klt` on `PATH` rather than gating on the pinned release.

The batch campaigns need access to the batch fleet; the cold start does not run a corner.
