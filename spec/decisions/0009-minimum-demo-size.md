# 0009 — Minimum demo-size array for the shuttle attempt

Status: **ratified**. Date: 2026-11-29; ratified by the operator ruling of
2026-11-30 (rjwalters, attended `/fleet:decide` round 20261130-r22, q3, on
issue #469), which chose 2 × 2 as written. Spec row: "Array" in
`spec/efuse-otp.md` section 2, linked to issue #469. The spec change lands
through #469's PR, which is held for the operator: both key reviews (EE,
market) run first and the operator merges it; the fleet does not. The
committed 32 × 8 artifacts and their signoff citations stay as they are.
Sizing: [`spec/demo-variant.md`](../demo-variant.md).

## Decision

The array target for the wafer.space attempt is **4 bits, 2 rows × 2 columns**,
controller parameters `ROWS` 2, `COLS` 2, `AW` 2, with the committed peripheral
cells unchanged. It replaces 256 bits (32 × 8) as the target. 32 × 8 becomes the
first scale-up step and keeps its committed layout and evidence; the 1 kbit
stretch is unchanged.

On ratification (2026-11-30) this replaced the "Array" row of
`spec/efuse-otp.md` section 2 with:

```text
| Array | 4 bits, 2 rows × 2 columns | — | 256 bits (32 × 8, laid out), then 1 kbit | Smallest array with both row and column select non-degenerate; its outline is set by the periphery, not the bits. (0009) |
```

Operator ruling, 2026-11-29 (rjwalters, attended `/fleet:decide` round
20261126-r21, r21-ws5; comment on #447): the minimum demo size is the plan for
this repo, not a fallback; it replaces the current size target for the
wafer.space attempt, and scaling up comes later. The spec revision goes through
the key reviews and operator ratification as usual. Confirmed and ratified
2026-11-30 at 2 × 2 (round 20261130-r22, q3, issue #469).

## Reasoning

Figures from `layout/demo_variant_size.py` at `8285ac3` (2026-11-29), derived
from the committed reports; the shuttle floor from the public template at the
revision `spec/demo-variant.md` cites.

- A column costs 135.71 µm of array width and a row 21.92 µm of height. The
  column driver `efuse_coldrv` is 133.71 µm wide against a 23.845 µm bitcell,
  so the array's width follows its column count, not its bit count.
- 2 × 2: array 290.31 × 163.84 µm = 0.0476 mm², 5.2 % of the committed
  0.9073 mm²; controller no larger than the committed 0.0273 mm²; together
  0.0753 mm², 4.3 % of the smallest slot's 1.7326 mm² core; 11 pads.
- The 0001 fallback, 1 × 8, is 0.1568 mm² (17.3 %) and has one row, so no row
  select; 0001 lists "a single row only" among its rejected alternatives.
- The slot fixes the die at 1.936 × 2.531 mm whatever the bit count, so area
  does not choose between the small candidates: 2 × 4 (8 bits) is 6.9 % of the
  core and 4 × 4 (16 bits) 8.7 %.

## Alternatives considered

- **1 × 8 (the 0001 fallback)**: 8 bits, 0.1568 mm²; controller bench sets
  already exist for it (`sim/controller-fv`). No row select, and 3.3 × the area
  of 2 × 2.
- **2 × 4**: 8 bits, 0.0920 mm²; a 2-to-4 column decoder, one-bit row select.
- **4 × 4**: 16 bits, 0.1167 mm²; 2-to-4 decoders on both axes.
- **Keep 32 × 8**: 256 bits; 1.0432 mm² with the controller, 60.2 % of the
  smallest slot's core before any assembly and fitting it only rotated, and
  the routed program-path resistance finding of #407 is still open.

Either 2 × 4 or 4 × 4 could have been taken at ratification without new
sizing: the die, the pad ring and the work list below do not change. The
ruling took 2 × 2 as written; the size is not reopened here.

## Consequences

- The Array row changed through the steps 0006's ratification took: re-bind
  the item 6 digital extract, re-attest item 10, regenerate the signoff
  record (#469).
- 0001's target statement is superseded for the shuttle attempt; 0001 itself
  is not edited. A1–A6, the PVT set and every other row are unchanged.
- The variant is built under separate issues, not in this record: #466 (the
  array netlist and `route_array.py` `ROWS, COLS` at 2 × 2, with array DRC
  (curated and native) and LVS probes), #467 (controller synthesis, bench,
  place and route and STA at the new parameters) and #468 (die-level assembly
  with the slot's pad ring, including a 5 V program-supply pad, DV3 in the
  sizing report).
- The committed 32 × 8 array, controller, reports and sim records stay as
  evidence of the scale-up design. No signoff item changes.
