import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from competition import ingest, parse_table
from discovery import _url

URL = "https://worldathletics.org/competition/calendar-results/results/7234052"
HEAD = "Place | Name | Birth Date | | Mark"
TABLE = f"""{URL}?eventId=10229501&gender=M&token=secret#section
# Fictional meet
## Sample venue (ETH)
### 24–29 MAR 2026
## Men's 800 Metres
Semifinal - Heat 1
{HEAD}
--- | --- | --- | --- | ---
1. | Sample Runner | 26 MAR 2008 | ETH | 1:55.05
Final
{HEAD}
 | Sample Runner | 26 MAR 2008 | ETH | DNF
"""


class CompetitionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "results.db"

    def query(self, fields):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT " + fields + " FROM competition_review ORDER BY round_heat").fetchall()

    def test_rounds_restart_and_review(self):
        self.assertEqual(ingest(self.path, [TABLE]), (2, 0))
        self.assertEqual(ingest(self.path, [TABLE]), (0, 2))
        self.assertEqual(self.query("status, time_ms, review_status, verification"), [
            ("DNF", None, 1, "UNVERIFIED"), ("FINISHED", 115050, 0, "UNVERIFIED")])
        self.assertEqual(self.query("age_min, age_max, age_group")[0], (17, 18, "under_20"))

    def test_all_groups_and_two_meets(self):
        body = TABLE.split("\n", 1)[1]
        tables = [URL.replace("7234052", meet) + "\n" +
                  body.replace("Men", category).replace("800", distance)
                  for category in ("Men", "Women") for distance in ("800", "1500")
                  for meet in ("7234052", "7239468")]
        self.assertEqual(ingest(self.path, tables), (16, 0))

    def test_age_uncertainty(self):
        for birth, expected in [("", (None, None)), ("2006", (19, 20))]:
            rows = list(parse_table(TABLE.replace("26 MAR 2008", birth)))
            self.assertEqual(rows[0][14:16], expected)

    def test_statuses_and_tabs(self):
        for status in ("DNS", "DQ", "DSQ", "NM"):
            data = TABLE.replace("DNF", status).replace("|", "\t")
            self.assertEqual(list(parse_table(data))[1][11:13], (status, None))

    def test_bad_batch_rolls_back(self):
        for replacement in ("1:56.05", "1:65.00", "bad"):
            with self.assertRaises(ValueError):
                ingest(self.path, [TABLE, TABLE.replace("1:55.05", replacement)])
            self.assertEqual(self.query("status"), [])

    def test_url_filter(self):
        self.assertEqual(next(parse_table(TABLE))[-1], URL + "?eventId=10229501&gender=M")
        with self.assertRaises(ValueError):
            _url(URL.replace("worldathletics.org", "example.org"))
        with self.assertRaises(ValueError):
            _url(URL + "?gender=M&gender=W")
        with self.assertRaises(ValueError):
            list(parse_table(TABLE.replace("Sample Runner", "fake@example.org")))
