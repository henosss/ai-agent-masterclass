"""Synthetic public bulletins only."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from athletes import AthleteStore
from discovery import DiscoveryStore, extract_leads


BULLETIN = """Bekoji 2025-03-19
800m
1. Example Runner, age 18, 1:58.35
2. Fiction Sprinter, 122.50 seconds
1500 metres
Example Runner 4:03.70
"""


class ExtractionTests(unittest.TestCase):
    def test_multiple_results_and_headers(self):
        rows = extract_leads(BULLETIN, source_url="https://example.org/results",
                             source_type="results")
        self.assertEqual([(r.event, r.seconds) for r in rows],
                         [("800m", 118.35), ("800m", 122.5), ("1500m", 243.7)])
        self.assertEqual(rows[0].athlete_name, "Example Runner")
        self.assertEqual(rows[0].reported_age, 18)
        self.assertIsNone(rows[1].reported_age)
        for row in rows:
            self.assertEqual(row.verification_status, "UNVERIFIED")
            self.assertEqual(row.location, "Bekoji")
            self.assertEqual(row.competition_date, "2025-03-19")
            self.assertEqual(row.source_url, "https://example.org/results")
            self.assertEqual(row.source_type, "results")

    def test_amharic_arsi_report(self):
        row, = extract_leads(
            "በአርሲ ዞን በተካሄደው የታዳጊዎች አትሌቲክስ ውድድር የ16 ዓመቱ አትሌት "
            "በ800 ሜትር 1:49.30 በመሮጥ አሸናፊ ሆኗል።"
        )
        self.assertEqual((row.location, row.event, row.reported_age, row.seconds,
                          row.athlete_name, row.verification_status),
                         ("Arsi", "800m", 16, 109.30, None, "UNVERIFIED"))

    def test_amharic_attached_forms(self):
        for text, event, age in [
            ("የ17 ዓመቷ በ1500 ሜትር 4:10", "1500m", 17),
            ("የ18 አመት በ800ሜ 1:55", "800m", 18),
            ("የ16አመቷ በ800ሜትሩ 1:58", "800m", 16),
        ]:
            with self.subTest(text=text):
                row, = extract_leads(text)
                self.assertEqual((row.event, row.reported_age), (event, age))

    def test_amharic_date_and_distance_boundaries(self):
        row, = extract_leads("በ2025-03-16 በ800ሜ 1:49.30")
        self.assertEqual(row.competition_date, "2025-03-16")
        self.assertIsNone(row.reported_age)
        row, = extract_leads("የ2025 ዓመት በ1500 ሜትር 4:16")
        self.assertIsNone(row.reported_age)
        self.assertNotIn("invalid_age", row.review_reasons)
        rows = extract_leads("በ800ሜ 1:50\nበ1800ሜ 5:12")
        self.assertEqual([r.seconds for r in rows], [110])

    def test_amharic_ocr(self):
        row, = extract_leads("አዲስ አበባ 1500 ሜትር ስም፡ ምሳሌ ሙከራ ዕድሜ 19 4:12.50", source_type="ocr")
        self.assertEqual(row.athlete_name, "ምሳሌ ሙከራ")
        self.assertEqual(row.reported_age, 19)
        self.assertEqual(row.seconds, 252.5)
        self.assertEqual(row.location, "Addis Ababa")
        self.assertIn("ocr", row.review_reasons)

    def test_locations_and_missing_fields(self):
        for spelling, expected in [("አርሲ", "Arsi"), ("Arsi", "Arsi"), ("Bale", "Bale"),
                                   ("ባሌ", "Bale"), ("በቆጂ", "Bekoji"), ("Addis Abeba", "Addis Ababa")]:
            row, = extract_leads(f"{spelling} 800 ሜትር")
            self.assertEqual(row.location, expected)
            self.assertEqual((row.athlete_name, row.reported_age, row.seconds,
                              row.competition_date, row.source_url, row.source_type), (None,) * 6)
        row, = extract_leads("Example Runner 1:55")
        self.assertIsNone(row.event)
        self.assertIn("missing_event", row.review_reasons)

    def test_announcement(self):
        row, = extract_leads("800m starts at 09:00 AM\nArsi 2025-02-01", source_type="announcement")
        self.assertIsNone(row.seconds)
        self.assertEqual(row.location, "Arsi")
        self.assertEqual(row.competition_date, "2025-02-01")
        self.assertEqual(extract_leads("5000m 15:10"), [])

    def test_written_units_and_dates(self):
        row, = extract_leads("800m 19 March 2025 1 ደቂቃ 58.2 ሰከንድ")
        self.assertEqual(row.seconds, 118.2)
        self.assertEqual(row.competition_date, "2025-03-19")
        row, = extract_leads("1500m March 19, 2025 4 minutes 5 seconds")
        self.assertEqual(row.seconds, 245)
        self.assertEqual(row.competition_date, "2025-03-19")

    def test_invalid_times(self):
        for mark in ("1:60", "2:99.1", "0:00", "-1:45", "1:5O", "1:xx", "1:59O"):
            with self.subTest(mark=mark):
                row, = extract_leads("800m " + mark)
                self.assertIsNone(row.seconds)
                self.assertIn("invalid_time", row.review_reasons)

    def test_ambiguity(self):
        row, = extract_leads("800m Arsi Bale age 17 age 18 1:55 1:57 03/04/2025")
        self.assertEqual((row.seconds, row.location, row.reported_age, row.competition_date),
                         (None, None, None, None))
        self.assertTrue({"conflicting_time", "conflicting_age", "conflicting_location",
                         "uncertain_date"}.issubset(row.review_reasons))
        self.assertTrue(all(r.seconds is None and "conflicting_event" in r.review_reasons
                            for r in extract_leads("800m or 1500m 2:30")))

    def test_ocr_and_row_boundaries(self):
        rows = extract_leads("በበቆጂ የ800 ሜትር Example Runner 1:59.23; Fiction Runner 2:01")
        self.assertEqual([r.seconds for r in rows], [119.23, 121])
        self.assertEqual(rows[0].location, "Bekoji")
        row, = extract_leads("800m age 18 119.25 seconds")
        self.assertEqual((row.reported_age, row.seconds), (18, 119.25))
        self.assertEqual(extract_leads("5000m\nExample Runner 15:00"), [])

    def test_privacy(self):
        row, = extract_leads("800m Example Runner 1:55 phone +0000000000 private@example.invalid",
                             source_url="https://example.org/meet?email=private@example.invalid")
        self.assertEqual(row.source_url, "https://example.org/meet")
        self.assertNotIn("private", repr(row))
        self.assertNotIn("0000000", repr(row))
        with self.assertRaises(ValueError):
            extract_leads("800m", source_url="https://user:pass@example.org/")


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "fiction.sqlite3"
        self.store = DiscoveryStore(self.path)

    def test_duplicates_and_restart(self):
        self.assertEqual(self.store.import_text(BULLETIN), 3)
        output = subprocess.check_output([sys.executable, "-c", """
from discovery import DiscoveryStore
import sys
store = DiscoveryStore(sys.argv[1])
print(store.import_text(sys.argv[2]), len(store.leads()))
""", str(self.path), BULLETIN], cwd=Path(__file__).resolve().parents[1], text=True)
        self.assertEqual(output.strip(), "0 3")

    def test_conflicts_do_not_change_verified_races(self):
        verified = AthleteStore(self.path)
        verified.record_result("fiction-1", "heat", "800m", "2025-03-19", 117,
                               verified=True, source="synthetic timing sheet")
        before = verified.history("fiction-1", "heat")
        for mark in ("1:55", "1:56"):
            self.store.import_text(f"Example Runner 800m 2025-03-19 {mark}")
        rows = self.store.leads()
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertIn("conflicting_reports", row.review_reasons)
            self.assertEqual(row.verification_status, "UNVERIFIED")
        self.assertEqual(verified.history("fiction-1", "heat"), before)
