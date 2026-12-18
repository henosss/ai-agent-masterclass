from datetime import date
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from official_events import INDEX, MAX_BYTES, Event, fetch_index, parse_index, report, save_index

HTML = """<title>Addis Ababa Grand Prix</title>
<div>Men's 800 Metres Final</div><div>Men's 800 Metres Final</div>
<p>Women's 800 Metres Semifinal - Heat 2</p>
<p>Men’s 1500 Metres Final (National)</p>
<p>Women's <b>1,500</b> Metres Final</p>
<p>Women's 10,000 Metres Final</p>
<script>Men's 800 Metres Heat 9</script>
<footer>April 18, 2026</footer>"""


def response(content):
    result = io.BytesIO(content)
    result.status = 200
    return result


class IndexTests(unittest.TestCase):
    def test_select_rounds_ignore_scripts_and_duplicates(self):
        day, events = parse_index(HTML)
        self.assertEqual(day, date(2026, 4, 18))
        self.assertEqual(events, [
            Event("men", 800, "final"), Event("men", 1500, "final (national)"),
            Event("women", 800, "semifinal 2"), Event("women", 1500, "final")])

    def test_no_invented_heat_from_next_start_time(self):
        _, events = parse_index(HTML.replace("Final</div>", "Final</div>12:45"))
        self.assertIn(Event("men", 800, "final"), events)

    def test_incomplete_or_wrong_page(self):
        for html in ("", HTML + " May 22, 2026", HTML.replace("Grand Prix", "Open"),
                     "Addis Ababa Grand Prix April 18, 2026 Fetching Data"):
            with self.assertRaises(ValueError):
                parse_index(html)

    def test_week_boundary(self):
        day, events = parse_index(HTML)
        for d, label in [(17, "upcoming"), (18, "last seven days"),
                         (24, "last seven days"), (25, "historical")]:
            self.assertIn(label, report(day, events, date(2026, 4, d)))

    def test_restart_and_separate_editions(self):
        day, events = parse_index(HTML)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "index.db"
            self.assertEqual(save_index(path, day, events), 4)
            self.assertEqual(save_index(path, day, events), 0)
            self.assertEqual(save_index(path, date(2027, 4, 18), events), 4)

    @patch("official_events.build_opener")
    def test_disallowed(self, build):
        get = build.return_value.open
        get.return_value = response(b"User-agent: *\nDisallow: /results")
        with self.assertRaises(ValueError):
            fetch_index()
        self.assertEqual(get.call_count, 1)

    @patch("official_events.build_opener")
    def test_fetch_only_index(self, build):
        get = build.return_value.open
        get.side_effect = [response(b"User-agent: *\nAllow: /"), response(HTML.encode())]
        self.assertEqual(fetch_index(), HTML)
        self.assertEqual(get.call_args.args[0].full_url, INDEX)
        self.assertEqual(get.call_count, 2)

    @patch("official_events.build_opener")
    def test_unavailable_or_large(self, build):
        get = build.return_value.open
        get.side_effect = HTTPError(INDEX, 403, "denied", {}, None)
        with self.assertRaises(HTTPError):
            fetch_index()
        get.side_effect = [response(b""), response(b"x" * (MAX_BYTES + 1))]
        with self.assertRaises(ValueError):
            fetch_index()
