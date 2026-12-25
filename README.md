# gf180-efuse-otp

An eFuse one-time-programmable (OTP) array on the
[gf180mcu](https://github.com/google/gf180mcu-pdk) open PDK, built on the
PDK's documented eFuse layers — fuse cells, row/column addressing, a program
path and a sense path — designed and verified by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools), xschem + ngspice
for the analog paths and Yosys/OpenROAD for the controller.

**Status: sense path simulated across PVT** (on assumed ranges — the current
position under [Target specification](#target-specification) carries the
caveats). Committed on `main`:

- the PDK smoke record and the program-select width sweep record;
- the controller RTL with its cocotb bench and negative control, and a mapped
  gate-level netlist;
- the analog schematics and netlist in [`design/`](design/), including the sense
  path ([`efuse_sense.sch`](design/efuse_sense.sch),
  [`efuse_comp.sch`](design/efuse_comp.sch)) and its margin campaign in
  [`sim/sense-margin/`](sim/sense-margin/) (#28);
- the [routed 32 × 8 analog array](layout/efuse_otp_array.gds) and routed controller layout
  ([`layout/efuse_otp_ctrl.gds`](layout/efuse_otp_ctrl.gds),
  [`layout/pnr-report.json`](layout/pnr-report.json));
- curated ([array](layout/drc-array.report.json),
  [controller](layout/drc-ctrl.report.json)) and PDK-native DRC reports for
  both partitions. The native deck checked 27 foundry `EF.*` rules on each
  stream and reported zero eFuse markers ([array
  report](layout/drc-array.native.report.json), [controller
  report](layout/drc-ctrl.native.report.json)); the controller draws no PLFUSE
  or EFUSE_MK, so its zero markers are vacuous and only the array stream gives
  the `EF.*` checks fuse geometry to act on;
- the signoff record.

The controller, level shifters, row and column drivers, comparator and sense
path have matching [LVS reports](layout/README.md). The routed array has a
matching [fuse-aware LVS report](layout/lvs-array.report.json) with 256
eFuses paired; fuse resistance and geometry are not compared. The [analog supply check](layout/erc-array.report.json)
finds one connected island each for `vdd33`, `vprog` and `vss`. It skips the
substrate tie check, and analog power-delivery signoff still requires LVS
supply pairing (#33). The [signoff record](signoff/block-manifest.signoff.json)
grades each partition.

## What the block is

- **Cell**: the gf180mcu eFuse — a poly fuse drawn on Poly2 with the
  `PLFUSE` layer inside an `EFUSE_MK` marker, with anode and cathode
  defined by `LVS_Source`. The PDK's `EF.*` rule set fixes most of the fuse
  geometry (fuse width and length, anode and cathode size, contact count),
  so the cell is largely constrained by the rules; what this repo designs is
  everything around it.
- **Array**: rows and columns of fuse cells, each behind a program-select
  device that must carry the program current.
- **Program path**: the select device, its drive and its supply, sized to
  deliver the programming current at the worst corner.
- **Sense path**: a read circuit that distinguishes intact from programmed
  fuses with margin at every corner.
- **Controller**: addressing, program sequencing and read, behind a simple
  synchronous interface.

The PDK already ships an eFuse primitive (`gf180mcu_fd_pr`) and a set of
precompiled eFuse macros (`gf180mcu_re_efuse`) produced by an open eFuse
compiler. Those are the reference and the comparison. This repo is not
wrapping them; where the honest answer is "the shipped macro already does
this correctly," record that — it is a real result.

## Why this block

Three surfaces this block exists to exercise:

- **A rule-defined device.** The eFuse rules are exact-value rules
  (min = max), and klt's handling of them on a full array is untested.
- **A destructive analog event.** Programming is a one-shot, current-driven
  change of the fuse; standard compact models do not simulate it. What the
  pre-silicon evidence can and cannot show is a spec question, not a detail.
- **Two resistance populations.** Sense margin depends on the intact and
  programmed resistance distributions, and where those numbers come from has
  to be documented, not assumed.

## Target specification

The ratified spec is [`spec/efuse-otp.md`](spec/efuse-otp.md): the PDK
documentation survey, the parameter table (target / fallback / stretch), the
PVT corner set, and the limits of pre-silicon evidence. Decision records are in
[`spec/decisions/`](spec/decisions/).

Maturity ladder: spec ratified → cell and program path simulated across PVT
→ sense path simulated across PVT → array DRC/LVS-clean → controller
verified → assembled and LVS-clean → shuttle seat → measured silicon.
**Current position: sense path simulated across PVT** — reading the ladder
sequentially, the last rung reached with no gap beneath it. Verdict of record:
[`signoff/block-manifest.signoff.json`](signoff/block-manifest.signoff.json);
the rung's evidence is the 45-corner sense-margin sweeps and the Monte Carlo
record under `sim/sense-margin/` and `sim/sense-mc/`. That claim rests on the
**assumed** intact/programmed ranges A4/A5 and an unsourced
reference-tolerance sigma — rows P10/C2 grade `partial` in
[`measurements/characterization/README.md`](measurements/characterization/README.md)
— not on a real fuse's margins. Both streams pass the curated DRC deck and
the PDK-native foundry deck: 0 violations each, all 27 `EF.*` rules checked
on both native reports, and T1 item 3 cited for both partitions (#60); the
counts are tabulated in
[`layout/README.md`](layout/README.md). Fuse-aware array LVS matches
([report](layout/lvs-array.report.json)); what it does and does not compare is
in [`layout/README.md`](layout/README.md), "Fuse-aware LVS".

## Layout

![Layout overview of the die — work in progress](https://github.com/2AMLogic/gf180-efuse-otp/releases/download/layout-latest/overview.png)

Rendered from [`layout/die_top.gds`](layout/die_top.gds) and republished on
every push to `main` that changes it (`.github/workflows/layout-preview.yml`).
**Work in progress**: the die is not yet clean end to end; the verdict of
record is the repo's own DRC and LVS records —
[`layout/README.md`](layout/README.md) for the partitions,
[`layout/die-top.md`](layout/die-top.md) § 5 for the die — not this page. The
[`layout-latest` release](https://github.com/2AMLogic/gf180-efuse-otp/releases/tag/layout-latest)
names the commit the image shows and the stream's SHA-256; its DRC line reads
`not run` because the action's DRC verb runs only the curated deck, which does
not finish on a stream this size.

## Reproduce

Every committed result and the command that regenerates it. Run from the repo
root. `sim/` records are append-only evidence: re-running creates a new record
and never replaces a committed one.

| Result | Command | Needs | Produces |
|---|---|---|---|
| PDK smoke | `sim/pdk-smoke/run.sh` | ngspice, jq, ciel 2.6.1 with the PDK pinned in `sim/pdk.json`; cold start in [`sim/README.md`](sim/README.md) | new `sim/pdk-smoke/records/<stamp>-<rev>/` |
| Program-select width sweep | `sim/program-select/run.sh` | the same PDK tree, plus the klt batch fleet (15 `klt sim` requests; a failed submit is reported, not re-run locally) | new `sim/program-select/records/<stamp>-<rev>/record.json`; result in [`design/README.md`](design/README.md) |
| Controller bench | `verification/run.sh` | python3, uv, network for the pinned klt and cocotb, Icarus Verilog 13.0 | `ALL CHECKS PASSED` |
| Controller negative control | `verification/run.sh --negative-control` | same | `NEGATIVE CONTROL OK` (exit 0 only if every seeded defect is caught) |
| Latch check | `rtl/synth.sh` | Yosys 0.67 | exit 0 and no output; Yosys asserts no latch cell survives synthesis and names any it finds. Log in `flow/build/synth.log` |
| Signoff record | `uvx --from "$(cat signoff/klt-pin.txt)" klt signoff --manifest signoff/block-manifest.json --format json > signoff/block-manifest.signoff.json` | uv; exit 3 (items unmet) is expected | byte-identical to the committed `signoff/block-manifest.signoff.json` |

`verification/run.sh` refuses any Icarus version other than the pinned one;
`ALLOW_TOOL_MISMATCH=1` overrides this and is not used in CI. `rtl/synth.sh`
checks no version itself; in CI the Yosys version is fixed by
`scripts/ci/install_eda.sh`. Details: [`verification/README.md`](verification/README.md),
[`rtl/README.md`](rtl/README.md), [`signoff/README.md`](signoff/README.md)
(regenerating the gate-level netlist and the item attestations).

CI (`.github/workflows/ci.yml`) re-runs the controller bench, its negative
control and the latch check; the `harness` job's signoff and attestation checks
are listed in [`signoff/README.md`](signoff/README.md), "What CI does and does
not check". It does not run the ngspice flow (it needs the PDK).

`npm run -s check:ci` is the local pre-flight: the subset of those checks that
needs nothing but python3, bash and jq. Its term list is single-sourced in
[`scripts/ci/check_ci.sh`](scripts/ci/check_ci.sh) — one command per line,
each announced with a `==> <name>` line so a failure names its check — and
both `package.json` and the `harness` job of `.github/workflows/ci.yml` call
that script, so the local gate and CI run the identical list by construction.
`check:ci` deliberately leaves out every check that needs an EDA tool, the PDK
or a diff base, so a green `check:ci` is not a prediction that CI will pass.

## Repo layout

```
spec/          ratified spec + decision records
design/        program and sense path schematics (xschem)
rtl/           controller sources
verification/  cocotb testbenches
sim/           testbenches + PVT corner results (ngspice)
layout/        GDS + DRC/LVS reports (klayout-tools driven)
measurements/  silicon characterization (empty until tape-out)
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
