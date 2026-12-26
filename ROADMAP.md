# Roadmap

An eFuse one-time-programmable array on the gf180mcu open PDK (32 x 8 fuse
array, program path, sense path, synchronous controller), built as a canary
that exercises klayout-tools (`klt`) on a rule-defined device.

The verdict of record is
[`signoff/block-manifest.signoff.json`](signoff/block-manifest.signoff.json)
(pinned `klayout-tools==0.10.10`, re-graded in CI); this file says what comes
next. Label state is in [`WORK_PLAN.md`](WORK_PLAN.md); the tracker is #3.
This file carries direction only: done work is in [`WORK_LOG.md`](WORK_LOG.md),
and no line of it restates a label, a verdict or an issue state.

## Later

- **7.analog, `klt pex` re-run of the analog benches** (#61). Question first:
  what does extraction report for the fuse element?
- **Comparison against the PDK's `gf180mcu_re_efuse` macros.** The spec records
  them as not installed in the pinned PDK tree. Question first: can they be
  obtained in a pinned, reproducible way?
- **Shuttle seat and measured silicon**, the last rungs of the README ladder.
  Under decision [0009](spec/decisions/0009-minimum-demo-size.md) the array
  sized for the Run 3 shuttle attempt is the 2 × 2 demonstrator variant, not
  the 32 × 8 product target; the sizing is in
  [`spec/demo-variant.md`](spec/demo-variant.md). No compact model simulates
  programming, so only silicon closes the rows the spec marks "not documented".
  Question first: an operator decision to seek a seat.

## Blocked and waiting

Causes, each with the issue that owns it. Issue and label state is in
`WORK_PLAN.md`.

- **What follows the LVS-matched array**: `klt pex` over the analog benches,
  7.analog (#61), and the extracted program-current measurement (#407). The
  array was re-routed at the signoff pin (#581; column pitch 135.14 µm) and
  its top-level jumpers and via banks widened for the program current (#407):
  the routed controls on that stream pass A2 at the worst corner (10.084 mA,
  `layout/program-current.json`), the previous stream's shortfall is kept as
  historical (`layout/program-current.40f7f4cd.json`), and the 256-address
  survey and 135-point grids remain open (#407): they need batch fleet capacity
  and a runner that records each deck run's ngspice startup.

## Not planned

- Any statement about applications of the block. `CLAUDE.md` scope firewall.
- A visibility change, or any public mirror of this content. Operator-only.
- Relaxing a ratified spec row, or skipping the `EF.*` rules, to make a result
  pass. A tool gap is filed upstream, generically, and the item stays unmet.
- Reimplementing the PDK's eFuse primitive or its compiled macros.
