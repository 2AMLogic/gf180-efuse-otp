# 0009 — Shuttle demonstrator variant: 2 × 2 array

Status: **variant record; the spec row is not changed**. Date: 2026-11-29,
reshaped 2026-11-30 by the operator ruling below (rjwalters, attended
`/fleet:decide` round 20261130-r22, q9, option 1, on PR #471, superseding the
Array-row text of issue #469). This record does not edit
`spec/efuse-otp.md`: the **256-bit Array row (32 rows × 8 columns, 0001) stays
the product target**, and nothing ratified is relaxed. The 2 × 2, four-bit
array is a **demonstrator variant sized for a shared shuttle slot (Run 3
attempt)**, not the product target. The ruling is on the shape of the record,
not an approval of this head; the PR stays held for the operator, both key
reviews (EE, market) run again at the new head, and the fleet does not merge
it. Sizing: [`spec/demo-variant.md`](../demo-variant.md).

## Decision

For the wafer.space Run 3 shuttle attempt only, the array that is laid out and
run is **4 bits, 2 rows × 2 columns**, controller parameters `ROWS` 2, `COLS`
2, `AW` 2, with the committed peripheral cells unchanged. It is a
demonstrator sized for a shared slot. It is not the product target and does
not replace it: the Array row of `spec/efuse-otp.md` section 2 keeps 256 bits
(32 × 8), fallback 8 bits (1 × 8), stretch 1 kbit, and 0001 is not edited. The
committed 32 × 8 layout and evidence remain the design of record.

Operator ruling, 2026-11-30 (round 20261130-r22, q9, option 1): the 256-bit
Array row stays the product target. The 2 × 2 array is recorded as the shuttle
demonstrator variant, not as a relaxation of that row. This answers the market
key's escalation of the earlier head. Earlier ruling, 2026-11-29 (round
20261126-r21, r21-ws5; comment on #447): a minimum demo size is the plan for
the wafer.space attempt, with scaling up later; this record is where that plan
is kept without touching the spec row.

### Variant rows

These rows describe the demonstrator only. They are not rows of
`spec/efuse-otp.md`; every row of that section not listed here applies to the
variant unchanged (A1–A6, the PVT set, interface, protection, clock).

| Variant row | Value | Relation to the spec |
|---|---|---|
| Array | 4 bits, 2 rows × 2 columns | Variant of the 256-bit Array row; that row is unchanged |
| Controller parameters | `ROWS` 2, `COLS` 2, `AW` 2 | Same RTL as 32 × 8 (`ROWS` 32, `COLS` 8, `AW` 8) |
| Peripheral cells | committed bitcell, `efuse_coldrv`, row driver, sense, unchanged | Same cells as the 32 × 8 design |
| Program current | A2 (≥ 10 mA) applies unchanged; **not shown** for the variant | See "Program-current shortfall" below |
| Functional evidence | 2 × 2 controller bench committed; extracted array simulation owed | See "Evidence for the variant" below |

## Evidence for the variant

What exists, and what is owed, for the 2 × 2 configuration. Nothing owed is
claimed.

- **Exists, controller (#467, closed; PR #473):** synthesis, the 12-check bench,
  place and route and STA at `ROWS` 2, `COLS` 2, `AW` 2. The bench passes
  12 of 12 at minimum, nominal and maximum pulse width, programming and
  reading all four addresses (`verification/variant-2x2/`, `rtl/variant-2x2/`,
  `layout/variant-2x2/`, `sta/variant-2x2/`). Address decode is deterministic:
  row is `addr / COLS` and column `addr % COLS`, so addresses 0–3 select four
  distinct row and column pairs.
- **Array (#466, closed by PR #490).** The 2 × 2 netlist and routed layout are
  committed. Both DRC decks pass. Candidate LVS matches the intact array and
  detects the boundary swap and fuse bridge. See [the array reports](../../layout/variant-2x2/).
  The program and sense paths still need simulation on the variant's own
  extracted routing, including the EE key's requested check of the one-hot row
  and column pair at each of the four addresses.
- **Die (#468).** The original assembly (#494, 2026-12-01) placed the array,
  controller and slot pad ring. Applying 5 V to its analog program pad
  forward-biased the ESD diode to the shared 3.3 V ring. On 2026-12-03,
  #527 placed a dedicated DVDD pad at North[5] on an isolated 5 V island,
  and #528 routed the signals, supplies and program trunk. The die extraction
  identifies 69 endpoints on 18 nets, with the program bond and the array's
  `vprog` pin on the same net. The Metal3 landing sets the calculated metal
  limit of 11.055 mA. Verifying A2 still requires measuring the selected-fuse
  current at the worst corner in the extracted 2 × 2 array simulation.
  See the [routed die report](../../layout/die-top.md).

## Conservatism: how the variant ties to the committed 32 × 8 evidence

The variant reuses the committed cells and the same RTL at smaller counts. The
tie to the 32 × 8 evidence is a bound on one term, not a transfer of results.

- **What the 32 × 8 evidence bounds.** Per-cell elements (select device, fuse,
  its contacts and vias, the column and row driver, the sense comparator) are
  the same cells in both. The row and column trunks are shorter in 2 × 2 (2 of 8 columns, 2 of 32 rows), so the metal series resistance of a
  trunk, R = R□ · L / W, is no larger than in 32 × 8. On that term the
  32 × 8 worst case is conservative for the variant.
- **What it does not bound.** Trunk metal resistance is one term of selected-cell
  current. Current through the drivers, fuse, contacts and vias, and the
  local driver-supply model, do not follow from trunk length alone. The
  committed 32 × 8 results are therefore evidence of the scale-up design and
  must be regenerated for the variant (`spec/demo-variant.md` section 6); nothing
  carries over by assertion.
- **The controller part is regenerated, not inherited:** see the 2 × 2 bench
  above.

## Program-current shortfall (A2, #407)

A2 (≥ 10 mA through the fuse at the worst corner) is an assumption with no PDK
source and applies to the variant unchanged. The 32 × 8 record is:
schematic sweep, 10.8722 mA minimum with an assumed 20 Ω route resistance; and
a reviewer-measured routed replay of **9.97635 mA**, **23.65 µA below** A2 at
the high-interconnect corner with local driver supplies, not yet reproduced by
this repo (`layout/efuse_otp_array.report.json`, `layout/program-current.json`,
issue #407, open).

- The shortfall is **retained against the 32 × 8 scale-up design**. This record
  does not close, relax or reinterpret it, and A2 is not lowered.
- For the variant it is **neither inherited nor dismissed**. Shorter trunks
  reduce one term (above) but are not a result. The variant carries its own
  obligation: the program path on the 2 × 2 array's extracted routing must be
  simulated at the worst corner against A2, and a shortfall there
  would be a finding for the variant, filed the same way as #407.
- Until that run exists the variant makes no program-current claim. The pre-silicon
  claim limit of `CLAUDE.md` applies: delivered current at the worst corner and
  sense margin over the stated ranges, nothing about the fuse changing state.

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
- **Run 32 × 8 on the shuttle slot**: 256 bits; 1.0432 mm² with the controller,
  60.2 % of the smallest slot's core before any assembly and fitting it only
  rotated, and the routed program-path resistance finding of #407 is still
  open. It stays the product target; it is not the demonstrator.

Either 2 × 4 or 4 × 4 could be taken for the demonstrator without new sizing:
the die, the pad ring and the work list below do not change. The operator
ruling took 2 × 2 as written; the size is not reopened here.

## Consequences

- `spec/efuse-otp.md` is not changed by this record, so no signoff binding is
  re-bound or re-attested here: the item 6 digital extract, its statement and
  the item 8 and 10 attestations stay as on `main`. (The earlier head changed
  the Array row and re-bound them; that is reverted.)
- 0001 is not edited and its 256-bit target stands. A1–A6, the PVT set and
  every other row are unchanged.
- The variant is built under separate issues, not in this record: #466 (array
  netlist, `route_array.py` `ROWS, COLS` at 2 × 2, array DRC and LVS probes),
  #467 (controller at the new parameters, closed by PR #473) and #468
  (die-level assembly with the slot's pad ring and the 5 V program-pad check,
  DV3 in the sizing report).
- The committed 32 × 8 array, controller, reports and sim records stay as the
  evidence of the product design. No signoff item changes.
