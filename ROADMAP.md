# Roadmap

An eFuse one-time-programmable array on the gf180mcu open PDK (32 x 8 fuse
array, program path, sense path, synchronous controller), built as a canary
that exercises klayout-tools (`klt`) on a rule-defined device.

The verdict of record is
[`signoff/block-manifest.signoff.json`](signoff/block-manifest.signoff.json)
(pinned `klayout-tools==0.9.2`, re-graded in CI); this file says what comes
next. Label state is in [`WORK_PLAN.md`](WORK_PLAN.md); the tracker is #3.
This file carries direction only: done work is in [`WORK_LOG.md`](WORK_LOG.md),
and no line of it restates a label, a verdict or an issue state.

## Later

- **7.analog, `klt pex` re-run of the analog benches** (#61). Question first:
  what does extraction report for the fuse element? 11.analog (#33) follows 4.analog.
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

- **Fuse-recognizing analog LVS** (4.analog, #32). It waits on a published
  klayout-tools release that contains the two-terminal eFuse extractor;
  klayout-tools#6897 tracks that release.
- **What needs the LVS-matched array follows 4.analog**: the analog
  power-delivery citation, 11.analog (#33), graded together with the analog LVS
  pairing; `klt pex` over the analog benches, 7.analog (#61); and the extracted
  program-current measurement (#407).

## Not planned

- Any statement about applications of the block. `CLAUDE.md` scope firewall.
- A visibility change, or any public mirror of this content. Operator-only.
- Relaxing a ratified spec row, or skipping the `EF.*` rules, to make a result
  pass. A tool gap is filed upstream, generically, and the item stays unmet.
- Reimplementing the PDK's eFuse primitive or its compiled macros.
