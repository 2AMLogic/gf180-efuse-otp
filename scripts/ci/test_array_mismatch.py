"""Regress the seeded routed-array measurements and the two disabled controls."""
import csv
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sim"))
from lib.sense_decision import decide


def rows(name):
    with (ROOT / "sim/array-pex" / name).open() as source:
        return list(csv.DictReader(source))


class RoutedMismatchEvidence(unittest.TestCase):
    def test_every_seed_has_the_measured_decision_and_replay_controls(self):
        measurements = rows("mismatch-sentinels.csv")
        expected = {
            (side, mos, ohms, kind, seed)
            for side in ("extracted", "schematic")
            for mos, ohms in (("ff", "260"), ("ss", "630"))
            for kind, seeds in (("on", range(36036, 36100)), ("off", (36036, 36037)), ("repeat", (36036,)))
            for seed in seeds
        }
        keys = {}
        for r in measurements:
            key = (r["side"], r["mos"], r["rfuse_ohm"], r["kind"], int(r["seed"]))
            self.assertEqual((r["temp_c"], r["vdd_v"]), ("125", "2.97"))
            vdd = float(r["vdd_v"])
            margin, differential, output = (float(r[k]) for k in ("preedge_margin_v", "cp_minus_cn_v", "output_v"))
            self.assertTrue(all(map(math.isfinite, (margin, differential, output))))
            resolved, _, correct = decide(differential, 0., output, vdd, int(r["rfuse_ohm"]) >= 630)
            for name, flag in (("margin", margin > 0), ("latched", resolved), ("correct", correct)):
                self.assertEqual(r[name], "pass" if flag else "fail", (key, name))
            keys[key] = margin, differential, output
        self.assertEqual(set(keys), expected)
        self.assertEqual(len(measurements), len(expected))

        controls_seen = set()
        for control in rows("mim-edge-reads.csv"):
            if (control["mim"], control["temp"], control["logic"]) != ("mimcap_ff", "125", "2.97"):
                continue
            side, mos, ohms = control["side"], control["process"], control["ohm"]
            if (mos, ohms) not in (("ff", "260"), ("ss", "630")):
                continue
            corner = side, mos, ohms
            controls_seen.add(corner)
            off = keys[corner + ("off", 36036)]
            self.assertEqual(off, keys[corner + ("off", 36037)])
            self.assertEqual(keys[corner + ("on", 36036)], keys[corner + ("repeat", 36036)])
            self.assertGreater(len({keys[corner + ("on", seed)][0] for seed in range(36036, 36100)}), 1)
            for actual, name in zip(off, ("margin_v", "cp_minus_cn_v", "out_v")):
                self.assertAlmostEqual(actual, float(control[name]), delta=1e-8)
        self.assertEqual(controls_seen, {key[:3] for key in expected})
