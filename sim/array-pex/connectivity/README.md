# Cross-platform connectivity of the coupled eFuse extraction

The archived Mac extraction and a fresh Ubuntu extraction of the same 256-fuse GDS have different raw SPICE digests. A graph comparison finds a bijection preserving all 47 boundary pins in order, every named circuit net other than generated interconnect taps, all devices’ positions and terminal order, all parameters and all parasitic resistor and capacitor values. The extracted decks represent the same electrical network. [Comparison and exact digests](comparison.json)

Both extractions used GDS `e467e5b242766e7bffcb394a0ce60128803f33e4eb3922202b879afd9d016687`, the repo’s pinned GF180D PDK, KLayout 0.30.14 and fuse-aware KLT commit `25da22a118053b44429be544e0ff0573250f8170`. The archived deck is bound to the full-array evidence by SHA-256. The new Ubuntu extraction reproduced the digest raised in the independent review of #432 and passed the coupled smoke regression. The archives here contain the unmodified outputs. [Full-array extraction record](../../../layout/pex-array-fuse-candidate.report.json) · [Independent review](https://github.com/2AMLogic/gf180-efuse-otp/pull/432#issuecomment-7209652733)

The comparison represents devices, ordered terminals and nets as separate vertices. The device attributes include every reported parameter and the physical placement comment. It requires a one-to-one vertex map, compares its attributes, then verifies every mapped edge with multiplicity. It allows changes in device numbering and generated tap names. The positive case has 2,139 subcircuit devices, 9,319 resistors, 1,129 capacitors and 9,549 electrical nets. Six negative controls exercise exchanged drain and gate terminals, a changed substrate resistance, swapped external pins, a drain–gate short using SPICE case aliases, a duplicate capacitor name differing only in case, and an array subcircuit closed before its device cards. All six must fail. The parser supports the flat format emitted by this pinned extractor.

```sh
d=sim/array-pex/connectivity
uv run --script "$d/compare.py" "$d/archive.spice.gz" "$d/ubuntu.spice.gz"
uv run --script "$d/test_compare.py"
```

To compare another extraction, run `python3 sim/post-layout-array.py` from the repo root with the PDK and ngspice versions in `sim/pdk.json`. Supply the resulting `layout/.klt/array-pex/baseline/array.spice` in place of either archive. Seeded mismatch assigns random parameters in elaboration order and requires a separate reproducibility check when device order changes.
