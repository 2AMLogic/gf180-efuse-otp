#!/usr/bin/env python3
"""Unit tests for the replay normalization in layout/check_fuse_lvs.py.

KLayout allocates the layout's `$N` device handles per run, so the replay
names devices by wiring instead. These tests require that a renumbering
compares equal and a rewiring does not. Synthetic report fragments only.

    . signoff/klt.sh && klt_python -I -m unittest discover \
        -s layout -p 'test_check_fuse_lvs.py' -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_fuse_lvs import name_devices_by_wiring  # noqa: E402  (path insert above under -I)


def report(*structural_ids, device="$1"):
    return {"net_correspondence": [{"layout_structural_id": s, "layout_anchor": {"left": n}}
                                   for n, s in enumerate(structural_ids)],
            "mismatches": [{"device": {"layout": device}}]}


def named(value):
    name_devices_by_wiring(value)
    return value


class NameDevicesByWiring(unittest.TestCase):
    base = ("$1.b,$2.d", "$1.a", "$2.s")

    def test_renumbered_handles_compare_equal(self):
        # $900 sorts after $10 as text, so the attachment order changes too.
        self.assertEqual(named(report(*self.base)),
                         named(report("$10.d,$900.b", "$900.a", "$10.s", device="$900")))

    def test_rewired_terminal_differs(self):
        self.assertNotEqual(named(report(*self.base)), named(report("$1.b,$2.d", "$2.a", "$1.s")))

    def test_disclosure_on_another_device_differs(self):
        self.assertNotEqual(named(report(*self.base)), named(report(*self.base, device="$2")))


if __name__ == "__main__":
    unittest.main()
