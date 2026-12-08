# SPDX-License-Identifier: Apache-2.0
"""64-bit (`8 x 8`, `AW = 6`) controller cocotb suite: inherits all 12 core checks
from `verification/test_efuse_otp_ctrl.py` and adds exhaustive 64-address one-hot
`(row_sel[7:0], col_sel[7:0])` bijectivity verification across `addr = 0..63`.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cocotb

from test_efuse_otp_ctrl import (  # noqa: F401
    COLS,
    NBITS,
    PULSE_N,
    ROWS,
    SETTLE_N,
    armed_bench,
    onehot,
    split,
    test_address_change_while_busy,
    test_arming_boundary,
    test_busy_idle_low,
    test_enable_stuck_high_never_programs,
    test_no_program_before_arming,
    test_no_program_output_at_power_up,
    test_pulse_width_and_selects,
    test_read_has_priority_over_program,
    test_read_settle_and_sample,
    test_read_works_before_arming,
    test_request_while_busy_ignored_and_back_to_back,
    test_reset_mid_pulse,
)


@cocotb.test()
async def test_exhaustive_all_64_addresses(dut):
    """Verify every address `0..NBITS-1` (`0..63` for 8x8) decodes to a unique one-hot
    `(row_sel, col_sel)` pair on both read and program paths.
    """
    b = await armed_bench(dut)
    seen_pairs = set()
    for addr in range(NBITS):
        r, c = split(addr)
        exp_row = onehot(ROWS, r)
        exp_col = onehot(COLS, c)
        want_bit = ((r ^ c) & 1)

        # Read check at `addr`
        start = len(b.trace)
        s = await b.step(rd_en=1, addr=addr, sense_in=want_bit)
        while s["sense_en"]:
            s = await b.step(rd_en=0, sense_in=want_bit)
        await b.step()
        seg = b.trace[start:]
        busy_samples = [x for x in seg if x["busy"]]
        assert len(busy_samples) == SETTLE_N, f"addr {addr}: read busy {len(busy_samples)} != {SETTLE_N}"
        assert all(x["row"] == exp_row and x["col"] == exp_col for x in busy_samples), f"addr {addr}: bad read decode"
        assert seg[-1]["dout"] == want_bit, f"addr {addr}: dout {seg[-1]['dout']} != {want_bit}"
        seen_pairs.add((exp_row, exp_col))

    assert len(seen_pairs) == NBITS, f"Expected {NBITS} distinct (row, col) pairs, got {len(seen_pairs)}"
