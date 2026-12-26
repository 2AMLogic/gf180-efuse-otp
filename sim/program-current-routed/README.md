# Routed program-current replay (#407)

Run from the repository root with the PDK pinned in `sim/pdk.json`, uv,
Python 3, jq and a fleet-capable klt. The batch dry run was validated with
`klayout-tools==0.10.10`. The local probes use ngspice 47.

| Command | Scope |
| --- | --- |
| `bash sim/program-current-routed/run.sh` | Fleet controls, all-address survey and PVT grid selected from the survey |
| `bash sim/program-current-routed/run.sh --controls-only` | Fleet controls only, independent of the grid jobs |
| `bash sim/program-current-routed/run.sh --probe-controls` | Standalone ngspice control probes and preparation of the survey decks |
| `bash sim/program-current-routed/run.sh --controls-only --probe-controls` | Standalone ngspice controls with just the single-address extraction |
| `bash sim/program-current-routed/run.sh --dry-run` | Validate the initial requests without submitting them |

Fixed controls support a published result only at the reference address,
`REFERENCE_ADDRESS` in `current_spec.py` (row 31, physical column 7). The reader
keeps controls from another address as diagnostics and reports the campaign as
incomplete.

The survey and PVT grids run only on the batch fleet. The standalone probes
are an explicit diagnostic. Each measurement run saves its results under
`records/<stamp>-<pdk>/`. A successful fleet submission can still have
missing measurements. The runner exits 4 for incomplete requested measurements
and preserves the fleet exit code when submission fails. If a stage fails
before producing a complete batch-set envelope, the runner saves its raw
stdout, stderr and exit code. The reader uses `sets/<stage>/set-manifest.json`
to locate collected member reports. It lists unreadable reports and individual
units with missing, malformed or mismatched output in `missing_units`.
Verified observations from their siblings and earlier stages
still contribute to coverage and the measured minimum. If refining a
winner or generating its PVT decks fails, the runner saves the preparation
logs and exit code, publishes the measured survey, and returns that code.
A controls-only run
succeeds when its controls are complete. A completed run can measure an A2
shortfall. Dry runs use temporary files.

The primary campaign in `layout/program-current.json` requires complete
controls. For the same stream, the runner keeps the existing primary campaign if the new
record would lose cases or raise a measured minimum for any interconnect/body
pair in the controls, survey or grid. If the other run measured a lower A2
shortfall, including in a partial campaign, `retained_shortfall` identifies
its record and minimum. That measurement binds the published verdict, case,
tap voltages and margin. The primary campaign still supplies its coverage,
per-group counts and minima. Both run records remain available and subsequent
reruns preserve that lower failure. Pass `--replace-diagnostic` to explicitly
supersede the same-stream primary diagnostic and its retained measurement.

## Selection and coverage

1. `extract.py` checks the GDS through the run script's SHA-256 gate. It
   checks the metal and via components against the expected rails, column bit
   lines and fuse outputs. A metal bridge across a fuse stops extraction.
   It meshes M1–M5 with grid-clipped GEOS triangles, stamps every via and
   device contact once, and eliminates unused ports at zero current.
   `networks/worst.json` holds the fixed comparison address (31, 7) at
   0.5 µm pitch. `networks/all.json` holds the 256-address survey at 1 µm.
   The reader checks these pitches and the 0.5 µm refinement before counting
   a measurement toward A2. Each extraction must also match both resistance
   tables in `current_spec.py`, including sheet, via and contact values.
   The record retains raw logs from other pitches for mesh studies and
   excludes their currents from A2.
2. `bench.py` uses the selected-state bench from
   `sim/corner-verification/records/20261123T205019Z-f6eeac7/prog_rf260.cir`.
   It drives both selects from VDD33 and terminates the sense node with
   1 GΩ. The controls compare local and external driver supplies, a 4 µm
   select and the schematic 20 Ω route. The survey uses local supplies
   for both interconnect corners and body connections.
3. `summarize.py --select` checks all 256 distinct addresses for each
   corner and body connection. It writes `networks/selection.json` from
   the measured minima. The runner refines each distinct winner at 0.5 µm
   and generates the 135-point PVT/fuse grid for each pair. Each deck ID
   includes its physical address. The per-body results record the pitch of
   the refined network in `refined_mesh_cell_um`.
4. For every fleet unit the reader resolves its ID and deck filename in the
   submitted request. It regenerates the complete portable deck from the
   fixed-address, all-address or selected refined extraction, compares the
   submitted bytes, and checks the worker's `deck_sha256`. The circuit title
   contains the unit ID and a hash of the deck body, which includes the
   stimulus, GDS hash and extraction hash. Before counting measurements, the
   reader checks the title and temperature printed by ngspice in that unit's
   stdout. The timing footer marks the end of the measurement table. The
   reader also verifies the stdout digest when the worker supplies one.
   Each request declares a unit-local ngspice startup file containing a single
   `echo`. The reader verifies the request, the executing worker or shard's
   reported startup source, lines and digest, and the echoed line in each log.
   klt may prepend `set num_threads=1` when a worker runs concurrent units.
   Requests enable klt's `options.require_pdk_match` and pin the normalized SOURCES
   stamp through `models.pdk_expect`. The reader also requires the executing
   worker's matching GF180 D stamp, checking each shard separately in a split
   report. Mismatched or unverified workers supply no binding measurements.
   Standalone probes record the stream and extracted network hashes, the
   portable and expanded input deck hashes, stdout/stderr hashes, exit codes,
   PDK revision, ngspice version and command at execution in `probes/provenance.json`.
   They use `ngspice -n -b` to skip local and user startup files.
   The summary fixes that manifest's hash in the record and verifies the
   inputs and outputs when reading it.
   Each case requires a finite current and every voltage the bench requested.
   The reader compares the signed current with `(Vfi − Vfo) / Rf` using the
   case's fuse resistance. For each of the three readings it finds the range
   of values that round to the six significant digits printed by ngspice.
   The voltage-drop range must overlap the current range multiplied by `Rf`.
   A disagreement excludes only that case from the minima and coverage.
   The selected column must reach the case's VDD33 within 0.1 mV. Routed
   cases also require all four local driver tap voltages. The record names
   missing or invalid observations and keeps the other measured cases.
5. A2 requires at least 10 mA with local driver supplies. A pass requires
   256 survey addresses and 135 grid points at the verified survey minimum
   for **each** interconnect/body pair. An absent sweep has a null minimum.
   Each 4 µm select must draw less than 10 mA. The 20 Ω schematic replay
   must match the archived 10.8722 mA within 0.010 mA (10 µA), allowing
   for simulator variation including the 0.0015 mA historical offset.
   The reader retains failed calibration measurements and marks the run incomplete.
   The limiting case, tap voltages and margin come from the same measurement.
   The CI checker independently compares fixed controls and per-body minima
   with their summaries and checks coverage and passing counts. It replays
   each cited campaign from its archived execution evidence, including a
   separately retained shortfall, and compares the results with the publication.

To recompute a saved summary without writing files or needing the PDK, run

    python3 -I sim/program-current-routed/summarize.py sim/program-current-routed/records/20261226T091555Z-f6eeac7 --read

CI uses `--verify` for both the primary campaign and a retained shortfall.
Historical records that predate pinned startup settings are available through
`--read` at their archived identities.

## Delivered stream

[20261226T124116Z-f6eeac7](records/20261226T124116Z-f6eeac7/record.json)
is the standalone controls diagnostic on the #407 repair stream
`3daff4ff07b9d53c37cdff658369d07d7dd033dbc23575ffe9222bd6d2f583e5`
(`bash sim/program-current-routed/run.sh --controls-only --probe-controls`),
holding the prepared 1 µm all-address extraction beside the 0.5 µm reference
network; its survey decks were not run on the fleet.
The [execution manifest](records/20261226T124116Z-f6eeac7/probes/provenance.json)
binds the ngspice 47 controls, which measured **10.084 mA** with local supplies,
high interconnect and rail-tied bodies at row 31, physical column 7, SS, 125 °C,
VDD33 2.97 V, VPROG 4.5 V and 260 Ω: 84.0 µA above A2. The other local-supply
controls measured 10.6786 / 10.6389 mA (nominal, source / rail) and
10.1452 mA (high, source); the external-pin control at the binding corner
measured 10.1334 mA and the 4 µm select drew 1.04232 mA. All selected columns
measured 2.97 V and the 20 Ω circuit reproduced 10.8722 mA. The high-corner
effective branch resistances fell from 17.06 / 8.42 / 13.02 / 11.86 Ω to
15.66 / 8.42 / 11.66 / 10.68 Ω (bit line, fuse out to select drain, VPROG to
driver sources, select source to VSS): 3.9 Ω of the 50.4 Ω path.

The same controls on the stream before the repair,
[20261226T091555Z-f6eeac7](records/20261226T091555Z-f6eeac7/record.json)
(`1115cba4f106757efb6c2046c5d51591ddffefbafacc65687425f51bff052c53`),
measured **9.98459 mA** at the binding case, 15.41 µA below A2. Its 0.5 µm
extraction matched the previous network byte for byte, the external supply
control measured 10.0378 mA and the 4 µm select drew 1.04143 mA. The
[previous probe](records/20261226T064100Z-f6eeac7/record.json) recorded the
same current before startup isolation. The earlier
[20261226T044339Z-f6eeac7 archive](records/20261226T044339Z-f6eeac7/record.json)
contains the prepared survey decks and the first standalone measurement.
It predates the execution manifest and can be replayed read-only against
the fixed archive identities.

[20261226T122448Z-f6eeac7](records/20261226T122448Z-f6eeac7/record.json) is the
batch campaign attempt on the repair stream: its 0.5 µm reference extraction,
1 µm all-address extraction and 32 survey decks with the controls are
complete, and the fleet refused nearly every survey launch (`batch_no_capacity`:
192 vCPU of the 224 vCPU shared budget held by stale launch reservations) for
45 minutes of `--wait-for-capacity 600` retries. Two survey members
(`nom_source` and `nom_rail`, columns 0–3 and 4–7) were collected before the
runner was stopped (exit 143; `klt-survey.err`, `klt-survey.stdout` and
`klt-survey.exit-code` hold the refusal); without the batch-set envelope their
worker startup is unverified, so the reader counts none of their 256
observations (128 `nom_source`, 128 `nom_rail`) and the record is incomplete. Their raw minima, 10.78370 mA at
row 31 / column 3 and 10.64820 mA at row 31 / column 7, are diagnostics only.
The survey and the two grids remain open (see below); the
same all-address extraction is archived with the controls record above.
A second attempt 55 minutes later collected eight of the nine survey
members in 40 minutes (its fleet controls read the same 10.08400 mA as the
standalone probe; `nom_rail`, `high_source` and `high_rail` surveyed 256
addresses each with minima 10.64820, 10.15500 and 10.09420 mA at row 31 /
column 7 at the 1 µm mesh) but was stopped before the last member launched,
so it has no batch-set envelope and is not archived.

**Do not relaunch the campaign against a klt 0.10.0 runner.** Both collected
member reports name runner klt 0.10.0 and carry
`environment.remote.worker_environment.ngspice_init: null`, so the reader
rejects all eight of their decks (`worker ngspice startup does not match the
pinned settings`), with or without a batch-set envelope. The unit directories
hold the requested `.spiceinit` and the logs echo its marker, but klt 0.10.0
does not write `environment.ngspice_init` for a deck-list request: a local
one-deck run under 0.10.0 applies the init file and omits the block, while
0.10.13.dev160 records its source, lines and digest. The batch runner image
needs a klt that records it
(2AMLogic/klayout-tools#11353). Before the full run, collect one fleet member and
confirm the reader accepts its startup record.

At row 31, column 7, high interconnect and 1 µm pitch, the all-address
VSS-to-select section measured 11.757072 Ω on the previous stream. The
standalone extraction at the same pitch measured 11.757073 Ω.

## Historical stream

[20261225T222900Z-f6eeac7](records/20261225T222900Z-f6eeac7/record.json)
preserves the original fleet run on
`40f7f4cd0fd6f97c9a767584c14fed588ea781d6087a6a27e367e9dddcbf9841`.
Its control logs show a singular matrix at `col_sel`. The fleet never
launched the grids. The archived 9.98153 mA reading and the survey decks
from that run are superseded.

With the column driven, the standalone replay on the same stream gave
10.0494 mA with source-tied bodies and 9.98294 mA with rail-tied bodies
at high interconnect. The [#422 reference](../../layout/program-current.40f7f4cd.json)
gave 10.0433 and 9.97635 mA respectively. The corrected rail-tied replay
is 6.59 µA higher. The grid-clipped mesh gives 8.42227 Ω for fuse-out to
select drain and 11.885013 Ω for VSS to select source, compared with
8.47127 Ω and 12.04665 Ω on the reference mesh. Refining from 1 µm to
0.5 µm brings both sections closer to the reference. At 1 µm, the corrected
all-address and standalone return sections were 11.771350 and 11.771351 Ω.

## Regression checks

    python3 -I sim/program-current-routed/test_summarize.py
    uv run --no-project --with klayout==0.30.14 --with shapely==2.2.0 --with scipy==1.18.1 python -I sim/program-current-routed/test_extract.py
