"""Run with the dependencies of extract.py against the committed array."""
import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "layout"))
from check_fuse_lvs import short_one_fuse


class Extraction(unittest.TestCase):
    def test_open_midpoint(self):
        # Two 1 ohm resistors in series. The midpoint has zero injected current.
        island = np.array([[1., -1., 0.], [-1., 2., -1.], [0., -1., 1.]])
        np.testing.assert_allclose(extract.reduce_address(island, [0, 2]),
                                   [[0.5, -0.5], [-0.5, 0.5]])

    def test_reduction_preserves_port_order_and_open_taps(self):
        island = np.array([[3., -1., 0., -2.], [-1., 4., -3., 0.],
                           [0., -3., 3., 0.], [-2., 0., 0., 2.]])
        reduced = extract.reduce_address(island, [3, 1, 0])
        np.testing.assert_allclose(reduced, [[2., 0., -2.], [0., 1., -1.], [-2., -1., 3.]])
        np.testing.assert_allclose(extract.reduce_address(reduced, [0, 1]),
                                   extract.reduce_address(island, [3, 1]))

    def test_m1_bridge_across_one_fuse_is_rejected_before_reduction(self):
        with TemporaryDirectory() as directory:
            bridged = Path(directory) / "bridged.gds"
            short_one_fuse(bridged, "layout/efuse_otp_array.gds")
            with self.assertRaisesRegex(ValueError, "metal short between bitline.* and fuse_out"):
                extract.build(extract.Stream(bridged), "all", 31, 7)

    def test_each_driver_contact_is_stamped_once(self):
        stream = extract.Stream("layout/efuse_otp_array.gds")
        extract.build(stream, "all", 31, 7)
        contacts = Counter(name for _, name, kind in stream.contacts if kind == 6)
        self.assertEqual(len(contacts), 8 * 3 * 2)
        for col in range(8):
            for device in range(3):
                self.assertEqual(contacts[f"mds{device}.c{col}"], 90)
                self.assertEqual(contacts[f"mdd{device}.c{col}"], 75)
        self.assertEqual(len(stream.contacts), len(set(stream.contacts)))


if __name__ == "__main__":
    unittest.main()
