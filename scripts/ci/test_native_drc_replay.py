"""Native DRC replay ignores only the two host-local report fields."""

import copy
import json
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
FILTER = ROOT / "layout/lib/native_drc_replay.jq"


def normalize(report):
    return subprocess.run(
        ["jq", "-e", "-S", "-f", str(FILTER)],
        input=json.dumps(report),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout


class NativeDrcReplayTest(unittest.TestCase):
    def setUp(self):
        self.report = json.loads((ROOT / "layout/drc-array.native.report.json").read_text())

    def test_replay_across_installations_and_runs(self):
        fresh = copy.deepcopy(self.report)
        fresh["provenance"]["pdk"]["install"]["synced"] = "2030-01-01T00:00:00Z"
        fresh["deck_output"]["stdout"] = "different elapsed time and memory use"
        self.assertEqual(normalize(fresh), normalize(self.report))

        # Every other value must survive normalization, including the rest
        # of install provenance and the deck log's line count/truncation.
        expected = copy.deepcopy(self.report)
        del expected["provenance"]["pdk"]["install"]["synced"]
        del expected["deck_output"]["stdout"]
        self.assertEqual(json.loads(normalize(self.report)), expected)

    def test_replay_detects_provenance_coverage_and_violation_drift(self):
        recorded = normalize(self.report)
        for path, value in (
            (("provenance", "pdk", "install", "sha256"), "changed digest"),
            (("provenance", "pdk", "install", "version"), "changed revision"),
            (("provenance", "pdk", "version"), "changed revision"),
            (("provenance", "deck", "content_hash"), "changed deck"),
            (("provenance", "deck", "tree", "content_hash"), "changed deck tree"),
            (("provenance", "klayout_version"), "changed engine"),
            (("coverage", "rules_checked"), []),
            (("violation_count",), 1),
        ):
            with self.subTest(path=path):
                fresh = copy.deepcopy(self.report)
                field = fresh
                for key in path[:-1]:
                    field = field[key]
                field[path[-1]] = value
                self.assertNotEqual(normalize(fresh), recorded)


if __name__ == "__main__":
    unittest.main()
