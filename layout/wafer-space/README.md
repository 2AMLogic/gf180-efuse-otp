# Vendored wafer.space assets

Byte-for-byte copies of the public wafer.space files `layout/gen_die_top.py`
needs to close the die perimeter (#523), kept here so the build, the unit
tests and `layout/die-top.sh --check` reproduce without network access.
Provenance lives in `layout/die_top_pinmap.json`: `template` (the project
template revision), `wafer_space.precheck` (the precheck revision) and, per
file below, `wafer_space.golden_mask` and `wafer_space.id_cells` with the
pinned SHA-256. The generator refuses a file whose digest differs.

| File | Source at the pinned revision | Used for |
|---|---|---|
| `mask_0p5x0p5.gds` | `wafer-space/gf180mcu-precheck` `assets/golden_masks/mask_0p5x0p5.gds` | The golden 37/0 mask: 56 bond openings and the perimeter glass opening |
| `gf180mcu_ws_ip__qrcode_id.gds` | `wafer-space/gf180mcu-project-template` `ip/gf180mcu_ws_ip__qrcode_id/gds/` | CoB ID cell (placeholder content) |
| `gf180mcu_ws_ip__shuttle_id.gds` | ... `ip/gf180mcu_ws_ip__shuttle_id/gds/` | CoB ID cell (placeholder content) |
| `gf180mcu_ws_ip__project_id.gds` | ... `ip/gf180mcu_ws_ip__project_id/gds/` | CoB ID cell (placeholder content) |
| `gf180mcu_ws_ip__marker.gds` | ... `ip/gf180mcu_ws_ip__marker/gds/` | CoB corner marker |

Both sources are Apache-2.0. To refresh a copy, take the file from the
pinned revision (never from a branch), re-record its SHA-256 in the pin map
and rerun `layout/die-top.sh --verify`.

The ID cells hold the template's placeholder content on purpose: the pinned
precheck's ID step (`scripts/klayout/generate_id.py --cob`) checks each cell
is instantiated once at its template location and then replaces its content
from `--id`, so no assigned manufacturing ID is baked into this stream.
