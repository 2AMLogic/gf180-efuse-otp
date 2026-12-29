# controller-post-route-fv

Post-route functional verification of the controller (T1 item 7, digital): the
committed cocotb bench run on the routed as-built netlist
`layout/efuse_otp_ctrl.asbuilt.v` with the post-route SDF
`layout/efuse_otp_ctrl.sdf` back-annotated by the pinned
`klt functional-verification` (klayout-tools 0.10.10, the pin in
`signoff/klt-pin.txt`).

**Status: cited. Record `20261229T035713Z-f6eeac7` passes all 12 checks with the SDF annotated,
and `7.digital` is `met` in `signoff/block-manifest.signoff.json` (#593).** The
two records of 2026-12-26 (#305) failed and are kept unchanged; their account
is the "earlier records" sections below. The two tool gaps found on the way are
filed generically as
[klayout-tools#11383](https://github.com/2AMLogic/klayout-tools/issues/11383).

## The cited record: `20261229T035713Z-f6eeac7`

| Report | Run | Result |
|---|---|---|
| `32x8_nom_postroute.report.json` (cited) | committed bench, full SDF (`typ`, `entries: all`) | **12 / 12**, `annotated: true`, `partial: true` |
| `32x8_nom_postroute_zerodelay.report.json` | committed bench, no SDF (control) | 12 / 12 |

- **Clock 100 ns** (decision 0006); the two probes taken after `rst` wait 10 ns.
- **SDF liberty corner `gf180mcu_fd_sc_mcu7t5v0__tt_025C_1v80`**, the same file
  as the earlier records. No 3.3 V SDF was produced.
- **`partial` / `dropped`:** the same classes and counts as the earlier
  `entries: all` runs (listed under "The five runs" below, and in
  `record.json`). `ifnone`-edge and conditional arcs ran without their
  characterised delays.
- **The `dout` exception.** In gate-level runs only, the power-up check does not
  read `dout` on the first reset edge, where it is X on the as-built netlist
  (cause under "Why each run reads the way it does", item 3). It requires
  `dout` resolved and 0 on reset edges 2 to 4 and for three cycles after `rst`
  is released. RTL runs check it on every sampled edge. Provenance: issue #593,
  [decision comment](https://github.com/2AMLogic/gf180-efuse-otp/issues/593#issuecomment-8173018584)
  of 2026-12-29, **auto-selected under `--yolo` (confidence 65%), not an
  operator ruling**; restoring `loom:operator` on the issue undoes it.
- No timing-margin claim follows from passing at 100 ns beyond the STA record,
  and nothing here re-verifies the analog partition (#61).

Replay from the repository root, then compare `status`, the per-test verdicts
and `environment.sdf` with the committed reports. Both runs exit 0:

```sh
out="$(mktemp -d)"
verification/run.sh --post-route-sdf --reports "$out"
verification/run.sh --post-route-gl --reports "$out"
```

The record is append-only like every `sim/` record. Regenerate into a
temporary directory to compare; never overwrite it.

## Earlier records (2026-12-26, uncited): what was produced

| Artifact | Role |
|---|---|
| `records/20261226T165500Z-f6eeac7/record.json` | Machine-readable summary: PDK revision, tool versions, the corner and annotation mode, the sha256 of every input, the SDF and SPEF counts, and one entry per run. |
| `records/20261226T165500Z-f6eeac7/*.report.json` | Four verbatim `klt functional-verification` reports (one per run, below). |
| `records/20261226T165500Z-f6eeac7/requests/fv-*.json` | The exact request document of each run, as `runner.py` wrote it. klt expands `$REPO_ROOT` in every path field, so each request is byte-identical in any checkout; `provenance.request_sha256` in the matching report is the sha256 of the request's canonical JSON (`sort_keys`, compact separators) and matches these files. |
| `records/20261226T165500Z-f6eeac7/<run>/results_icarus.xml`, `test_icarus.log`, `sim_build_icarus/cmds.f` | The raw evidence each report was derived from: the cocotb results, the simulator transcript with every SDF diagnostic, and the `+timescale+1ns/1ps` build default. `environment.results_xml` / `test_log` in each report carry `{path: null, scope: external, sha256}`; those sha256 values match the committed files beside the report. `environment.build_log.sha256` pins the build transcript, which is not committed: it is 2046 identical `sorry: ifnone with an edge-sensitive path is not supported` notices from Icarus on the gf180mcu models' specify blocks (one per arc), with the host's PDK path on every line, and carries nothing about the run. |
| `records/20261226T165500Z-f6eeac7/diag/test_efuse_otp_ctrl_100ns.py` | Diagnostic bench copy for the ratified-period run (below). Not part of the RTL flow. |
| `records/20261226T171911Z-f6eeac7/` | A fifth run, separating the clock period from the reset probes (row 3 below): its `record.json`, report, request, results, transcript and diagnostic bench, on the same netlist and SDF. It also corrects the `result` text of the first record's `record.json`, which is left as written. |

## The chain, and what is tied to the same routing run

`layout/pnr.sh` re-ran the seed-1 route from `layout/pnr-request.json` with
the two flags the issue asked for, `post_route_spef: true` and
`post_route_sdf: true`, under the pinned klt (0.10.10, the first release with
the 7-track extraction bridge, klayout-tools#5825) and OpenROAD
`26Q3-1510-g6cb3f2b704` (the committed report's engine). The flow reached
`route` with the same result as the committed run, then extracted parasitics
from the merged routed GDS and wrote the SPEF and the SDF in one OpenSTA
session seeded from the route-stage checkpoint.

- **The published route did not change.** `layout/efuse_otp_ctrl.gds`,
  `layout/efuse_otp_ctrl.def`, `layout/efuse_otp_ctrl.asbuilt.v`,
  `layout/fill-ctrl.report.json` and the GDS sidecar came out byte-identical
  to the committed files (`git status` shows none of them modified). The GDS
  sha256 is still `40bbb932…` (`layout/efuse_otp_ctrl.gds.sha256`), verified
  against the committed sidecar before and after. Every verdict-bearing field
  of `layout/pnr-report.json` outside `engine_logs` is unchanged too; the
  report differs only by the populated `spef_sta` block, the one extra engine
  log for the SPEF pass, run-scoped invocation ids, and
  `provenance.pdk.install.synced` (host install metadata). So DRC, LVS, ERC,
  item 2 and STA stand against the same inputs, and the item 11 citation of
  `layout/pnr-report.json` (pinned by the netlist input hash `2397c488…`,
  unchanged) needs no edit.
- **New, from the same run:** `layout/efuse_otp_ctrl.spef` (287 `*D_NET`
  records) and `layout/efuse_otp_ctrl.sdf`, each with a sha256 sidecar that
  `layout/pnr.sh --check` verifies. `layout/pnr.sh` now publishes both and
  refuses to publish anything unless `spef_sta.annotation_complete` is `true`
  and `spef_sta.timing_status` is `constrained`.
- `spef_sta`: `design_nets_annotated` / `design_nets_total` **287 / 287**
  (`annotation_complete: true`, `annotation_warning: null`), `nets_annotated`
  / `nets_total` 287 / 290, `timing_status: constrained`, worst setup slack
  **84.4299 ns** at the 100 ns constraint, 0 setup and 0 hold violations.
  The top-level route-stage estimate read 84.464 ns on the same checkpoint, so
  the SPEF moved the timing by 34 ps rather than leaving it untouched.

Timing corner, cell library and parasitics source, as the issue asks:

| | |
|---|---|
| Cell library | `gf180mcu_fd_sc_mcu7t5v0` (GF180 7-track, 5 V) |
| Liberty corner of the SDF | `gf180mcu_fd_sc_mcu7t5v0__tt_025C_1v80` — the flow's own timing deck (`provenance.deck.name`), the one corner `write_sdf` writes |
| SDF triplet | every `min:typ:max` triple is identical (one session); annotated member `typ` |
| SDF units and names | `(TIMESCALE 1ns)`, `(DIVIDER .)`, `DESIGN "efuse_otp_ctrl"`, root `(INSTANCE)` — the instance paths match the as-built netlist's own (`_301_`, `clkbuf_0_clk`, …) |
| Parasitics | `klt extract` 0.10.10, deck `gf180mcu`, on the merged routed GDS with the standard cells abstracted and net names taken from the routed DEF; `interconnect_corner: nom` |
| Net model | per net one series resistance into one lumped capacitance node, with every load pin attached at 0 Ω |
| SDF content | 700 `INTERCONNECT` entries, **all with delay `0.000:0.000:0.000`**; 963 `IOPATH` entries; 56 `TIMINGCHECK` sections (55 counted dropped) |

The all-zero interconnect population is a property of the net model above, not
of this design: no load sits behind a resistance, so no net has an Elmore
delay at the SDF's resolution. The parasitics reach the timing through the
`IOPATH` cell delays (the extracted wire capacitance is each driver's load).
That matters for the entry mode, below.

## The five runs

Every run is the complete committed suite (12 checks), the fixed `32x8_nom`
elaboration (`EFUSE_ROWS=32`, `EFUSE_COLS=8`, `EFUSE_PULSE_N=100`,
`EFUSE_SETTLE_N=4`), no parameter overrides, the matching 7-track cell models
and `primitives.v` resolved by klt from `PDK_ROOT` at run time, `FUNCTIONAL`
and `USE_POWER_PINS` undefined on the four SDF runs.

| Report | Clock | `options.sdf` | Result | `annotated` / `partial` |
|---|---|---|---|---|
| `32x8_nom_postroute.report.json` | 10 ns (committed bench) | `typ`, `entries: all` | **2 / 12** | `true` / `true` |
| `32x8_nom_postroute_100ns_clkonly.report.json` (second record) | **100 ns**, 1 ns reset probes (diagnostic copy) | `typ`, `entries: all` | 10 / 12 | `true` / `true` |
| `32x8_nom_postroute_100ns.report.json` | **100 ns**, 10 ns reset probes (diagnostic copy) | `typ`, `entries: all` | **11 / 12** | `true` / `true` |
| `32x8_nom_postroute_typ_interconnect.report.json` | 10 ns (committed bench) | `typ`, `entries: interconnect` | 10 / 12 | `true` / `true` |
| `32x8_nom_postroute_zerodelay.report.json` | 10 ns (committed bench) | none (control) | 11 / 12 | — |

`partial` and `dropped`, as disclosed by each report:

- `entries: all` (all three runs): `timingcheck` 55 (Icarus implements SDF
  delays, not timing checks), `zero_delay_bus_port_source_interconnect` 26 and
  `zero_delay_internal_bus_net_interconnect` 84 (zero-delay entries Icarus
  cannot insert; timing-neutral), and three module-path classes:
  `iopath_cond_expression` 196 (26 arcs), `iopath_cond_unsupported` 132 (4
  arcs) and `iopath_ifnone_edge_modpath` 70 (4 arcs: the `mux2_*` select and
  `xor2_1` arcs). Each listed arc keeps its unconditional `IOPATH` delay
  except the `ifnone` edge arcs, which ran with no module-path delay.
- `entries: interconnect`: `iopath_interconnect_only` 963 (the requested drop)
  plus `timingcheck` 55 and the two zero-delay interconnect classes.

### Why each run reads the way it does

1. **The 10 ns full-SDF run is dominated by the clock period.** The
   committed bench clocks the DUT at 10 ns; the SDF is characterised at
   `tt_025C_1v80`, where the route-stage corner sweep puts the worst setup
   slack at 84.26 ns against the 100 ns constraint — a critical path near
   15.7 ns, longer than the bench's whole period. The failures are the
   shape a setup-violating design gives (strobe runs of 112, 120 and 104
   cycles instead of 100, `busy` that never falls, settle counts of 1 and 7
   instead of 4). Changing only the two clock periods to 100 ns (row 2)
   clears eight of the ten. The other two,
   `test_no_program_output_at_power_up` and `test_reset_mid_pulse`, are also
   sensitive to when the bench samples after `rst`: it probes 1 ns later,
   which is too soon for the two cell arcs on `rst`→`prog_strobe`, so the
   first reads `prog_strobe` X and the second reads it still high. The
   ratified period is 100 ns (decision 0006), recorded separately here from
   the P&R constraint (also 100 ns) and from the fixed counter configuration.
   The 1.8 V liberty corner is also slower than the operating supply; an SDF
   at a 3.3 V corner from the same DEF and SPEF (`klt sta` with `sdf: true`)
   was not produced here.
2. **The 100 ns full-SDF run with longer reset probes is 11 of 12 (row
   3).** It changes two independent conditions from the committed
   `verification/test_efuse_otp_ctrl.py`: `Clock(d.clk, 10, …)` → `100` in
   both places (the ratified period), and the two "at once" probes
   `Timer(1, "ns")` → `Timer(10, "ns")` (reset sampling; rst→`prog_strobe` is
   about 1 ns at this corner). With the longer probes `test_reset_mid_pulse`
   passes and the power-up check gets as far as its `dout` assertion (item
   3). Nothing else differs; `diff` the two files to see the four lines. The
   committed bench itself is untouched.
3. **The one check that fails in every run has a cause that is not timing.**
   `test_no_program_output_at_power_up` drives X on `prog_en`, `rd_en`,
   `sense_in` and `addr`, holds `rst`, and requires every sampled output to be
   resolved; `sample()` reads `dout`. At gate level `dout` is X after the
   first reset edge and 0 after the second (probed on the as-built netlist);
   in the RTL it is 0 after the first. Its next state is synthesized as the
   cone `aoi21(¬dout, hold, oai21(sense_in, hold, ¬rst))`, whose two-valued
   function is the RTL's `rst ? 0 : hold ? dout : sense_in`; but the foundry
   functional models decompose each complex gate into primitives on inverted
   inputs and build the flop from a UDP, and under 4-valued logic `rst` = 1
   does not force that cone to 0 while `sense_in` and the state registers
   are X. The zero-delay control (no SDF, `FUNCTIONAL` models) fails exactly
   this check and no other, which is what separates it from the SDF runs.
   The program-side outputs the check asserts on (`prog_strobe`, `row_sel`,
   `col_sel`) are 0 before the first edge wherever the probe is longer than
   the two cell arcs on the `rst`→`prog_strobe` path: the zero-delay control
   and the 100 ns run with 10 ns probes.
4. **`entries: "interconnect"` is not a net-delay-only run here, and the
   earlier plan's mode cannot be the evidence.** With every `INTERCONNECT`
   delay at 0.000 it annotates no delay at all; and because the `IOPATH`
   entries are removed, the gf180mcu timing models' own specify placeholders
   (`(A => Z) = (1.0, 1.0)` per arc) stay unoverridden, so the run sees a
   placeholder 1 ns per cell arc. Its two extra failures against the control
   are exactly that: `test_reset_mid_pulse` probes `prog_strobe` 1 ns after
   `rst` rises, which is shorter than the two placeholder arcs on that path,
   and the power-up check reads `prog_strobe` X at the same 1 ns. Removing
   the eight `rst` `INTERCONNECT` entries from a scratch copy of the SDF
   changed nothing, which rules out Icarus's interconnect insertion as the
   cause.

### What is and is not claimed

- Claimed: a post-route SPEF-backed SDF exists for the committed route, tied
  to the byte-identical GDS, DEF and as-built netlist; the complete suite runs
  on the as-built netlist with it annotated (`environment.sdf.annotated` is
  the literal `true` in all four SDF reports); at the ratified period, with
  10 ns reset probes, the full-SDF verdict matches the zero-delay verdict on 11 of 12 checks, and the
  twelfth is independent of the SDF.
- Not claimed: that the controller meets any clock. Passing at 100 ns and
  failing at 10 ns under this SDF is consistent with the STA record and adds
  no timing margin statement. The `ifnone`-edge and conditional arcs listed
  above ran without their characterised delays.
- Not claimed: that the analog partition was re-verified with the digital
  partition switching (#61 owns that half; item 7 analog stays uncited).

## Checkout independence

Every evidence path in the five reports is checkout-independent:
`environment.sdf.file` is `layout/efuse_otp_ctrl.sdf` (`scope: repo`) with its
sha256, the as-built source is `layout/efuse_otp_ctrl.asbuilt.v` (`scope:
repo`), and the log, results and the two PDK model sources are `{path: null,
scope: external}` with their sha256. The requests name `$REPO_ROOT/...`. Two
host-specific strings remain and are left as produced: the two 10 ns SDF reports
(`32x8_nom_postroute`, `32x8_nom_postroute_typ_interconnect`) carry the
producing worktree's path inside cocotb's failure message (its `LogicObject`
repr names the elaborated file), the fifth report carries the replay's
temporary reports directory the same way, and the committed transcripts print host
paths in their banners. Neither is an evidence path; a replay reproduces every
verdict field with its own paths.

## Replaying the earlier records

The bench has changed since (#593), so the first three `run.sh` commands
reproduce these results only in a checkout of `bef9cfa`; the `diag/` copies are
self-contained. Needs the tools of `sim/README.md` (pinned klt through `uvx`, Icarus 13.0,
cocotb 2.1.0, the gf180mcuD PDK under `PDK_ROOT`, default `~/.ciel`) plus
OpenROAD only for the first command. Run from the repository root; the reports
directory must be given as an absolute path because `run.sh` changes into
`verification/`. The diagnostic `--search-path` values are single-quoted on
purpose: klt expands the literal `$REPO_ROOT`, so the request (and its hash)
matches the archived one in any checkout.

```sh
layout/pnr.sh --check                                   # netlist + deck hashes, GDS, SDF and SPEF sidecars, dbu
layout/pnr.sh && layout/attest.sh                       # regenerate the route, the SPEF and the SDF (about 4 minutes)
out="$(mktemp -d)"
verification/run.sh --post-route-sdf --reports "$out"                        # full SDF, typ, the committed bench (10 ns)
verification/run.sh --post-route-sdf --sdf-entries interconnect --reports "$out"
verification/run.sh --post-route-gl --reports "$out"                          # zero-delay control
verification/run.sh --post-route-sdf --module test_efuse_otp_ctrl_100ns \
  --search-path '$REPO_ROOT/sim/controller-post-route-fv/records/20261226T165500Z-f6eeac7/diag' \
  --reports "$out"                                                           # 100 ns clock, 10 ns reset probes
verification/run.sh --post-route-sdf --module test_efuse_otp_ctrl_100ns_clkonly \
  --search-path '$REPO_ROOT/sim/controller-post-route-fv/records/20261226T171911Z-f6eeac7/diag' \
  --reports "$out"                                                           # 100 ns clock only
```

The committed bench writes `DIR/<tag>.report.json` and artifacts under
`DIR/<tag>/`. For the two diagnostic copies, look under `DIR/diagnostics/`.
The corresponding requests are in `verification/build/requests/` and its
`diagnostics/` subdirectory. Compare the `status`, `passed_count`, every
`tests[].name`/`status`/`sim_time_ns`
and the `environment.sdf` block against the committed reports, ignoring
`tests[].real_time_s`. The runner exited 1 for every one of these runs.

The diagnostic bench is regenerated from the bench at `bef9cfa` by:

```sh
sed -e 's/Clock(d\.clk, 10, unit="ns")/Clock(d.clk, 100, unit="ns")/g' \
    -e 's/await Timer(1, "ns")/await Timer(10, "ns")/g' verification/test_efuse_otp_ctrl.py
```

plus the docstring that marks it a diagnostic copy (the clock-only copy is the
first `-e` expression alone, with no docstring change). The runner exits 0
only if all 12 checks of the committed suite are reported as passed and, on an
SDF run, `environment.sdf.annotated` is `true`. To re-grade the signoff
record:

```sh
uvx --from "$(cat signoff/klt-pin.txt)" klt signoff \
  --manifest signoff/block-manifest.json --format json | cmp - signoff/block-manifest.signoff.json
```

## Files klt generated and this record does not keep

Under `DIR/<tag>/` klt also writes the annotation copies it hands
`$sdf_annotate` (`klt_sdf_header_normalized.sdf`, `klt_sdf_safe.sdf`,
`klt_sdf_deferred_bus_ports.sdf`, `klt_sdf_interconnect_only.sdf`, and the
`*_dropped.sdf` files named after the dropped classes), the two generated
modules `klt_sdf_annotate.v` (the exact `$sdf_annotate` calls) and
`klt_sdf_dut_wrapper.v`, and the compiled `sim.vvp`. They are derived from the
committed SDF by the pinned klt and carry absolute paths, so only `cmds.f`
(the `+timescale+1ns/1ps` build default) is kept from `sim_build_icarus/`.
