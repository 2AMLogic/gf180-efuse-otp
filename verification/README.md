# verification

cocotb + Icarus bench for `rtl/efuse_otp_ctrl.v`.

```sh
verification/run.sh                    # all parameter sets, exit 0 iff every check passes
verification/run.sh --negative-control # exit 0 only if every deliberately broken variant is caught
verification/run.sh --only 2x2_nom --reports DIR   # just the named CONFIGS rows, reports in DIR
verification/run.sh --post-route-sdf --reports DIR   # the routed netlist under the post-route SDF (see below)
```

`run.sh` checks the tool version (Icarus Verilog 13.0;
`ALLOW_TOOL_MISMATCH=1` overrides), then runs `runner.py`, which drives every
parameter set through `klt functional-verification` from the pinned klt
(`signoff/klt-pin.txt`). The pinned `cocotb==2.1.0` from `requirements.txt` is
supplied to klt's throwaway environment (first run needs network; nothing is
installed into the host). `runner.py` itself needs only the standard library.

There is one execution path: the reports CI gates on and the reports committed
under `sim/controller-fv/` are produced by the same code, so neither can drift
past the other. A run that cannot produce a klt report fails loudly rather than
reporting a pass.

## Parameter sets

32 x 8, 1 x 8 and 2 x 2 arrays, each at minimum (1 us), nominal (10 us) and
maximum (100 us) pulse width at 10 MHz (10, 100, 1000 cycles), plus the 0 us
and 500 us clamp cases, odd settle counts, and 100 us at 100 MHz (10000 cycles,
which needs the 64-bit width computation). The 2 x 2 rows (`AW` 2) are the
demo variant of [`spec/demo-variant.md`](../spec/demo-variant.md); its flow
command is `rtl/variant-2x2/run.sh`, which emits their reports.

## Checks (`test_efuse_otp_ctrl.py`, 12 per parameter set)

- no program output at power-up with X inputs, or during reset, before any clock edge;
- no program before arming: request at the first and second edge after release
  is ignored, the third is accepted; enable stuck high never programs;
- reset mid-pulse drops every program output immediately and re-disarms;
- program pulse exactly `PULSE_N` cycles, selects match the latched address,
  `busy` spans select set-up plus pulse, for first/last/middle addresses, and
  for every address when the array has at most four bits (so at 2 x 2 all four
  bits are programmed: addr 0/1 → row 0 col 0/1, addr 2/3 → row 1 col 0/1);
- address change while busy ignored; request while busy dropped; back-to-back
  requests give two full pulses;
- read: `sense_en` exactly `SETTLE_CYCLES`, `dout` taken at the closing edge,
  row and column selects match the address; every address read at 2 x 2;
  read works before arming; read wins over a simultaneous program request.

## Post-route runs (T1 item 7, digital)

`--post-route-sdf` runs the bench once on the routed as-built netlist
`layout/efuse_otp_ctrl.asbuilt.v` with `layout/efuse_otp_ctrl.sdf`
back-annotated (`options.sdf`: corner `typ`, `entries: "all"` by default;
`--sdf-corner` and `--sdf-entries` override). `--post-route-gl` is the
zero-delay control on the same netlist. Both take the `32x8_nom` row's
expected counts and no parameter overrides (the as-built netlist is that
fixed elaboration; klt rejects `parameters` together with `options.sdf`), and
resolve the matching 7-track cell models and `primitives.v` from `PDK_ROOT`
(default `~/.ciel`) through the request's `pdk` block. SDF runs leave
`FUNCTIONAL` and `USE_POWER_PINS` undefined. For the zero-delay control,
klt derives `FUNCTIONAL`. `--module` with `--search-path` selects another
testbench module for these runs only. Requests name `$REPO_ROOT/...`, which
`run_cfg` exports and klt expands, so they are the same bytes in any checkout.
`--reports DIR` must be an absolute path (`run.sh` changes directory).

**Gate-level `dout` exception (#593).** The power-up check does not read `dout`
on the first reset edge when the DUT is the as-built netlist: the foundry
functional models leave it X there. `runner.py` sets `EFUSE_GATE_LEVEL=1` for
those runs and `0` for every other, so RTL runs check every edge. From the
second reset edge on, and after release, `dout` must be 0 in both. The choice
was auto-selected under `--yolo` (confidence 65%) and is not an operator ruling
([comment](https://github.com/2AMLogic/gf180-efuse-otp/issues/593#issuecomment-8173018584)).

The committed result, cited for `7.digital`:
[`../sim/controller-post-route-fv/`](../sim/controller-post-route-fv/README.md).
A post-route run exits 0 only if every `@cocotb.test()` of the committed bench
is reported as passed (a filtered run is not a verdict) and, with the SDF,
`environment.sdf.annotated` is `true`. `--post-route-sdf` and
`--post-route-gl` cannot be combined. The five records made before #593 exit 1; the current record's two runs exit 0.

The runner publishes the request, report and artifacts for a complete suite,
including failed tests. It rejects `COCOTB_TEST_FILTER` and `COCOTB_TESTCASE`
and discards incomplete results before replacing any evidence. Changing the
module or search path puts reports and artifacts in `DIR/diagnostics/` and
requests in `build/requests/diagnostics/`, even for a copy of the bench
with the same module name.

## Negative control

`--negative-control` copies the RTL into `build/mutants/`, applies one-line
defects (arming bypassed, pulse off by one, program strobe not reset-gated) and
runs the nominal 32 x 8 bench on each, through the same klt path as every other
run. It reads each defect's verdict from the klt report's per-test
`tests[].status`, and exits 0 only if the named check fails for every defect,
and non-zero (including when a pattern no longer matches the RTL) otherwise.

Expected: `ALL CHECKS PASSED` for `run.sh`, `NEGATIVE CONTROL OK` for the mode above.
CI runs both modes in the `controller` job of `.github/workflows/ci.yml`.

## Reports

Each RTL run writes one klt report per parameter set. By default they go to
`verification/build/` (gitignored) along with the generated requests
(`build/requests/`) and klt's run artifacts; `run.sh --reports DIR` puts the
reports in `DIR` instead.

`verification/klt-fv.sh <outdir>` is a thin wrapper over that option and is how
the committed reports in `sim/controller-fv/` were produced (9 sets, 12/12
checks each). The outdir is required — there is no default, and an omitted or
empty argument prints usage and exits nonzero before the bench runs. Those are
append-only evidence: regenerate to a temporary directory to compare, never
over the committed files.

`CONFIGS` in `runner.py` is the single table of parameter sets, and each
set's expected pulse/settle counts reach the bench through the environment.

The three 2 x 2 reports (`2x2_min`, `2x2_nom`, `2x2_max`) are committed apart
from them, in `verification/variant-2x2/`, written by
`rtl/variant-2x2/run.sh` through `run.sh --only` under the current pin (klt
0.9.2, `schema_version: 2`): 12/12 each, and the test list shows every
check that programs and reads all four addresses. Like the nine, they carry
per-run `real_time_s` and log pointers, so a fresh run is compared by
result, not by bytes. They are not cited under `signoff/`: decision 0009 records
the 2 x 2 as a shuttle demonstrator variant and does not change the spec row.

The 8 x 8 reports (`verification/variant-8x8/`: `8x8_min`, `8x8_nom`,
`8x8_max` and `mutation.report.json`) are written by
`rtl/variant-8x8/run.sh` through `verification/variant-8x8/verify_8x8.py`,
which calls `runner.run_cfg` with its own testbench module (13 checks) and
keeps its three `8x8_*` rows out of `CONFIGS`, so a plain `run.sh` does not
run them. Its five mutants are the three in `runner.MUTANTS` plus two decode
mutants of its own.
