# Full-array read under local device mismatch

With local GF180 device mismatch enabled, two of 64 extracted programmed reads and seven of 64 schematic intact reads returned the wrong bit at the two smallest deterministic pre-edge margins. All enabled trials had the intended signed input before the edge and a resolved latch after it. The wrong final bit makes each affected read a failure.

| 125 °C, 2.97 V, fast MIM | Netlist | Correct final bits | Smallest signed margin at 14.9 ns |
|---|---|---:|---:|
| FF, 260 Ω intact | Extracted | 64/64 | 0.331 mV |
| FF, 260 Ω intact | Schematic | 57/64 | 4.156 mV |
| SS, 630 Ω programmed | Extracted | 62/64 | 26.688 mV |
| SS, 630 Ω programmed | Schematic | 64/64 | 24.911 mV |

The two wrong extracted programmed decisions occurred at seeds 36042 and 36076, with 29.499 and 28.219 mV of signed pre-edge margin. Output and latch decisions use the same 38 ns thresholds as the deterministic full-array bench. The deterministic 270-read result remains a corner result with mismatch disabled. These 64 seeds per condition sample the local PDK device model with global statistical variation disabled. The test uses a fixed endpoint resistance for the selected fuse and excludes independent variation in the programmed fuse and reference. Each netlist draws random parameters in its own device order. Equal seed numbers across representations do not identify the same physical device variations.

Run from the repository root after generating the two baseline netlists with the pinned fuse-aware extractor. The runner checks both netlist digests against the archived full-array comparison before using them. Two disabled seeds per condition reproduce the deterministic result. Replaying the first enabled seed reproduces all three measurements exactly. These controls and the 256 enabled trials give 268 rows. [Measurements](mismatch-sentinels.csv) · [Full-array comparison](../../layout/pex-array-fuse-candidate.report.json)

```sh
python3 sim/post-layout-array.py
python3 sim/array-mismatch.py --jobs 6 --output /tmp/mismatch-sentinels.csv
cmp /tmp/mismatch-sentinels.csv sim/array-pex/mismatch-sentinels.csv
```
