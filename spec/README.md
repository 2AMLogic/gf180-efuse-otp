# spec

- [`efuse-otp.md`](efuse-otp.md) — ratified target spec: PDK documentation
  survey (documented vs. not documented), parameter table, and what
  pre-silicon evidence can and cannot show.
- [`demo-variant.md`](demo-variant.md) — sizing of the minimum demo-size array
  variant for the shuttle attempt (#447): outlines, areas and pads derived
  from the committed reports by `layout/demo_variant_size.py`, the shuttle
  floor from public sources, and what the variant demonstrates and cuts.
  Sizing only; it changes no spec row.
- [`decisions/`](decisions/) — decision records 0001–0006 (ratified; 0006 is the
  controller clock rate), 0007 (DRC tool survey reconciliation, accepted),
  0008 (vendored tiers doc removal, accepted) and 0009 (minimum demo-size
  array for the shuttle attempt: a 2 × 2 demonstrator variant, not the product
  target; the 256-bit Array row of `efuse-otp.md` is unchanged, held for the
  operator). Spec
  changes go through a new record; do not edit a ratified value to make a
  result pass.
