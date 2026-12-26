# Routed program-current replay (#407)

Reproduces, from the committed `layout/efuse_otp_array.gds`, the selected
program-current result with the gate drivers' supplies taken at their routed
local taps, and writes the append-only record that
`layout/program-current.json` summarizes.

    bash sim/program-current-routed/run.sh [--dry-run]

| Step | File | What it does |
| --- | --- | --- |
| 1 | `extract.py` | Linear 2-D sheet conductance on the connected M1-M5 metal, a finite resistor per physical via cut and per device contact, reduced (Schur complement) to one multiport network per selected address plus the row and column driver's VPROG/VSS taps. Grid-clipped sheets, GEOS constrained Delaunay triangles (no non-free mesher). Coefficients from the PDK Magic tech file's layer-resistance table. |
| 2 | `bench.py` | Inserts the networks into the archived selected-state bench (`sim/corner-verification/records/20261123T205019Z-f6eeac7/prog_rf260.cir`): `Xrd`/`Xcd` on the solved local taps (`local`) or on the external pins (`ideal`, a control), each program PMOS and the select NMOS body on its own source (`source`) or on the rail (`rail`). |
| 3 | `klt sim --batch-set` | Runs the deck lists on the batch fleet only. |
| 4 | `summarize.py` | Reads every current from the fleet's deck logs into `records/<stamp>-<pdk>/record.json` and `layout/program-current.json`; refuses a partial set. |

Deck groups per record: `all/` (256 addresses x 2 interconnect corners x 2
body connections, local supplies, binding stimulus), `pvt/` (the worst address
over the 135-point PVT/fuse grid, per corner and body connection),
`controls/` (at the worst address and binding stimulus: local vs external-pin
driver supplies for every corner and body connection, the 4 um select negative
control, and the archived lumped 20 ohm schematic circuit).

## Record 20261225T222900Z-f6eeac7

Stream `40f7f4cd0fd6f97c9a767584c14fed588ea781d6087a6a27e367e9dddcbf9841`.
The `controls` member ran on the fleet; the `all` and `pvt` deck lists were
submitted twice and the fleet launched none of them within the 600 s capacity
wait (`batch_no_capacity`), so the record carries their extractions and decks
but no sweep currents. The first submission also predates a deck fix (the
address instances named a subcircuit that was not defined); the committed decks
are the fixed ones, validated one deck at a time locally as a syntax probe.
Rerun `run.sh` to complete the sweeps.
