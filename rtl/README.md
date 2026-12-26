# rtl

`efuse_otp_ctrl.v` is the synchronous controller (spec section 2 "Controller
interface" and "Controller behavior", decision 0004). Verilog-2001, one clock,
one synchronous reset, no latches, no gated clocks. It does not model the
analog program or sense paths.

## Interface

| Port | Dir | Meaning |
|---|---|---|
| `clk`, `rst` | in | Clock; active-high synchronous reset |
| `addr[AW-1:0]` | in | Bit address, `row*COLS + col`; an address `>= ROWS*COLS` is rejected |
| `prog_en` | in | A **rising edge** requests a program pulse |
| `rd_en` | in | A **rising edge** requests a read |
| `sense_in` | in | Clocked comparator output, 1 = programmed (assumed polarity for the sense partition) |
| `prog_strobe` | out | Program drive: exactly `PULSE_N` cycles per request |
| `row_sel`, `col_sel` | out | One-hot selects for the latched address |
| `sense_en` | out | High for exactly `SETTLE_CYCLES` cycles during a read |
| `dout` | out | `sense_in` as seen at the last settle edge; held until the next read |
| `busy` | out | High from the cycle after acceptance until the operation ends |

Parameters: `ROWS` (32), `COLS` (8), `AW` (`clog2(ROWS*COLS)`, 8; set it
explicitly, 3 for 1 x 8), `CLK_HZ`, `PULSE_US`, `SETTLE_CYCLES`. The pulse is
`round(PULSE_US * CLK_HZ / 1e6)` cycles with `PULSE_US` clamped to 1-100 us (A3:
no PDK source, spec section 1.2). Minimum, nominal (10 us) and maximum are three
elaborations, not a runtime port (decision 0004 defines no such port).

## Behavior

- **Arming.** Decision 0004 has no arm port, so arming is a registered state
  entered from reset: `released` is set on the first clock edge with `rst` low
  and `armed` on the second. A program request is accepted only when `armed` is
  already set, so the first acceptable request is the one presented at the third
  edge after release. Reads do not need arming. Nothing here changes the
  ratified interface.
- **Reset.** `prog_strobe`, `row_sel`, `col_sel`, `sense_en` and `busy` are
  registers ANDed with `~rst`, so they are inactive as soon as `rst` is asserted
  and from power-up, before any clock edge.
- **Request edge.** `prog_en`/`rd_en` act on a rising edge, and the edge detector
  resets to "was high". An enable stuck high through reset or power-up therefore
  never programs; it must be seen low first. A held-high `prog_en` gives one pulse.
- **Program.** Accepting edge latches the address and raises the selects; the
  strobe starts one cycle later (select set-up), stays high `PULSE_N` cycles and
  drops with the selects. `busy` spans set-up plus pulse.
- **Read.** Accepting edge latches the address and raises `sense_en` for
  `SETTLE_CYCLES` cycles; `dout` captures `sense_in` at the closing edge.
- **Address changes** while busy are ignored (the accepting-edge address is latched).
- **Requests while busy** are dropped, not queued.
- **`prog_en` and `rd_en` rising together:** the read runs, the program is dropped
  (a read is harmless; a program is irreversible).

## Synthesis check

```sh
rtl/synth.sh                     # gate: synth + check -assert + no-latch assertion; log in flow/build/synth.log
rtl/synth.sh --negative-control  # control: proves the gate can fail; log in flow/build/synth-negctl.log
```

Last result (Yosys 0.67): completes and exits 0, printing nothing. The gate is
an assertion, not a count: `rtl/synth.ys` ends by `script`-including
`rtl/latch-assert.ys`, so the run fails if any latch cell survives generic
synthesis, and Yosys names the offending cells on the way out. (`check -assert`
alone does not assert on latches.)

`rtl/latch-assert.ys` is the single source of the asserted pattern set: the
real gate and the negative control (`rtl/synth-negctl.ys`) both `script`-include
it, so a typo in the patterns blinds both gates together. The control
synthesizes the committed fixture `rtl/latch-negative-control.v` — one
deliberately observable level-sensitive assignment; it is a negative control,
never design RTL — through that same text, and `rtl/synth.sh
--negative-control` exits 0 only if the assertion fires, naming the fixture's
inferred latch cell. A gate that has gone blind (a typo'd pattern, a Yosys
renaming the latch cells) leaves the fixture synthesizing clean and fails the
control, the same way "Controller negative control" keeps the bench from
passing vacuously. Last control result (Yosys 0.67): exits 0 with the
fixture's `$_DLATCH_P_` cell named in `flow/build/synth-negctl.log`.

Mapped gate-level netlist (committed as `efuse_otp_ctrl.gl.v`), for
`gf180mcu_fd_sc_mcu7t5v0` at 32 x 8 (`synth-request.json` states `ROWS`, `COLS`,
`AW` explicitly):

```sh
rtl/regen-gl.sh           # rewrite rtl/efuse_otp_ctrl.gl.v with the pinned klt
rtl/regen-gl.sh --check   # regenerate to a temp file; non-zero if it differs
```

The script runs `klt synthesize` from the release in `signoff/klt-pin.txt`
(`uvx --from`, never a host-installed klt), needs `yosys` on `PATH` and the
`gf180mcuD` PDK under `PDK_ROOT` (default `~/.ciel`), and exits non-zero unless
klt's structural counts are zero (`latches`, `unexpected_latches`, `comb_loops`,
`multi_driven`) and the mapped netlist contains no latch cell. With klt 0.8.0 and
Yosys 0.67+post, two consecutive runs produce byte-identical netlists. The
netlist depends on the klt release and Yosys version, so a pin bump means
regenerating it and the item-1 attestation (`signoff/README.md`). klt writes
scratch under `rtl/.klt/` (gitignored).

What `--check` compares (`rtl/cmp_netlist.py`, shared with
`rtl/variant-2x2/run.sh --check`): the regenerated netlist against the
committed file, byte for byte, with one exception. Yosys opens its output with
a banner naming its own build, `/* Generated by Yosys 0.67+post (git sha1
b8e7da6f..., Release, Clang /usr/bin/c++ 18.1.3) */`, and the last field is
the compiler that built Yosys, not anything about the design: the same Yosys
commit built by GNU and by Clang gives netlists that differ only there (#475),
so a whole-file `cmp` failed on every host whose Yosys build string was not the
one that produced the committed file. When line 1 of both files is that
banner, the comparison ignores its compiler field and compares everything else:
the Yosys version, git sha1 and build mode on line 1, and every byte after it,
final newline included. The compiler field must have an ID, a full path, and a
version. Yosys leaves paths and build modes unquoted, so a comma can occur in
either. If the compiler boundary is ambiguous, or either banner is missing or
malformed, the check compares the whole files. Exit 0 prints
`<file> is current`, preceded by a line naming the two compilers when the
exception carried it; a non-zero exit names the first difference and is a real
one. Write mode publishes Yosys's output unchanged, so a netlist regenerated on
one host is current on the other. Self-test: `rtl/test_cmp_netlist.py`
(`check:ci`).

## 2 × 2 demo variant

The same RTL at `ROWS` 2, `COLS` 2, `AW` 2 (`spec/demo-variant.md`; decision
0009 records it as a variant and does not change the spec row, so nothing here is
cited under `signoff/`):

```sh
rtl/variant-2x2/run.sh           # synth, place and route, STA and bench; publishes into the
                                 # rtl/, layout/, sta/ and verification/ variant-2x2 directories,
                                 # the as-built netlist with a .sha256 sidecar
rtl/variant-2x2/run.sh --check   # netlist compared as rtl/regen-gl.sh --check does, klt --check
                                 # on the P&R report, GDS sha256 and dbu, the published DEF,
                                 # as-built netlist and GDS hashed against their recorded digests
                                 # (scripts/ci/check_variant_outputs.py, the check:ci term), STA
                                 # and bench reports re-gated (not replayed)
```

Synthesis, place and route and STA are one sequence, `variant_stages` in
`rtl/lib/variant_stages.sh`, which this driver and `rtl/variant-8x8/run.sh`
(the 8 × 8 variant's controller flow) each run on their own variant
directories; the bench stage stays in each driver.

`rtl/variant-2x2/synth-request.json` is `synth-request.json` with those
parameters and `../efuse_otp_ctrl.v` as its source, through the same gate as
`regen-gl.sh`. The mapped netlist `rtl/variant-2x2/efuse_otp_ctrl.gl.v` (649
lines; Yosys 0.67+post, klt 0.10.10) has 98 instances, 20 of them `dffq_1`, and
no tie cells; zero latches. With `AW` 2 the four addresses fill the address
space, so the out-of-range rejection has nothing to reject at these parameters
and `addr_ok` is constant-folded away.

klt 0.10.10 removes the constant nets that 0.9.2 kept behind tie cells
(`addr_ok` and the `k[31:0]` loop index, 33 tie cells in each of the three
netlists). Flip-flop counts are unchanged (56 at 32 x 8, 32 at 8 x 8, 20 at
2 x 2). A throwaway co-simulation on the PDK cell models (#577; not a
committed testbench) ran the RTL, the 0.9.2 netlist and the 0.10.10 netlist
side by side for 400,000 random cycles at each of the three sizes, with no
output difference.

## Sibling reuse decision

Searched the public gf180 canaries `gf180-trng`, `gf180-sram`, `gf180-riscv-soc`
and `gf180-fpga` (file trees, 2026-10-23) for an arm-then-strobe or pulse
sequencer and for cocotb/Yosys conventions. **Not adopted**: none holds such a
sequencer (`gf180-trng` has plain-Verilog testbenches and health-test logic
only; the others expose no comparable controller RTL), and none uses cocotb.
Conventions followed instead: flat `rtl/`, Icarus, Yosys `synth`.
The PDK's precompiled `gf180mcu_re_efuse` macros are not installed
(spec section 1.2) and are not reimplemented here.
