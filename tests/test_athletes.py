from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from athletes import AthleteStore
from tools import evaluate_athlete


class AthleteTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "fiction.sqlite3"
        self.store = AthleteStore(self.path)

    def record(self, race="heat", seconds=109.5, **changes):
        data = dict(athlete_id="fiction-1", race_id=race, event="800 m",
                    race_date="2025-03-01", seconds=seconds, verified=True,
                    source="fictional meet sheet")
        return self.store.record_result(**(data | changes))

    def test_duplicates_and_distinct_starts(self):
        self.assertTrue(self.record())
        self.assertFalse(self.record(event="800M", source="second sheet"))
        with self.assertRaises(ValueError):
            self.record(seconds=110)
        self.assertTrue(self.record("final"))
        self.assertEqual(len(self.store.history("fiction-1", "heat")), 1)
        self.assertEqual(len(self.store.progression("fiction-1", "800m")), 2)

    def test_events_and_athletes_are_independent(self):
        self.record()
        self.record("sprint", 52, event="400m")
        self.record(seconds=108, athlete_id="fiction-2")
        best = self.store.personal_bests("fiction-1")
        self.assertEqual(best, {"800m": 109.5, "400m": 52})
        self.assertEqual(self.store.personal_bests("fiction-2"), {"800m": 108})
        self.assertEqual(evaluate_athlete(19, best["800m"])["status"],
                         "meets_illustrative_thresholds")

    def test_correction_recomputes_pb_and_progression(self):
        self.record("last", 111, race_date="2025-05-01")
        self.record()
        self.record("middle", 110, race_date="2025-04-01")
        correction = dict(seconds=112, correction_reason="timing review", source="amended")
        self.assertTrue(self.record(**correction))
        self.assertFalse(self.record(**correction))
        with self.assertRaises(ValueError):
            self.record()  # stale import
        history = self.store.history("fiction-1", "heat")
        self.assertEqual([r["seconds"] for r in history], [109.5, 112])
        self.assertEqual(history[1]["reason"], "timing review")
        self.assertEqual(history[1]["source"], "amended")
        self.assertEqual(self.store.personal_bests("fiction-1"), {"800m": 110})
        races = self.store.progression("fiction-1", "800m")
        self.assertEqual([r["pb_seconds"] for r in races], [112, 110, 110])
        self.assertEqual([r["gain_seconds"] for r in races], [None, 2, -1])

    def test_restart(self):
        self.record()
        self.record(seconds=111, correction_reason="photo finish")
        output = subprocess.check_output([sys.executable, "-c", """
import sys
from athletes import AthleteStore
store = AthleteStore(sys.argv[1])
print(store.personal_bests('fiction-1')['800m'], len(store.history('fiction-1', 'heat')))
""", str(self.path)], cwd=Path(__file__).resolve().parents[1], text=True)
        self.assertEqual(output.strip(), "111.0 2")

    def test_reject_invalid_or_unverified_results(self):
        for changes in (dict(verified=False), dict(source=" "), dict(seconds=True),
                        dict(seconds=float("inf")), dict(seconds=0), dict(event=""),
                        dict(race_date="2025-02-29"), dict(correction_reason="missing")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.record(**changes)
        self.assertEqual(self.store.personal_bests("fiction-1"), {})
