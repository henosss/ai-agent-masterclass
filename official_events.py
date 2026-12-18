"""Read public meeting metadata only. Never promote entries to race results."""
import argparse
import calendar
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

SITE = "https://eafresult.com.et"
INDEX = SITE + "/results"
BOT = "MasterclassEventIndex"
MAX_BYTES = 2_000_000
MONTHS = {name: n for n, name in enumerate(calendar.month_name) if n}
DATE = re.compile(r"\b(" + "|".join(MONTHS) + r") (\d{1,2}), (20\d\d)\b")
RACE = re.compile(
    r"\b(Women|Men)['’]s\s+(800|1,?500)\s+Met(?:res|ers)\s+"
    r"(Semi[- ]?final|Quarter[- ]?final|Final|Heat|Qualification|Preliminary|Round|Repechage)"
    r"(?:\s*[-–]?\s*(?:Heat\s*)?([0-9]{1,2})(?![:\d]))?\b"
    r"(?:\s*(\(National\)))?", re.I)


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "noscript"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template", "noscript"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


@dataclass(frozen=True, order=True)
class Event:
    category: str
    distance: int
    stage: str


def parse_index(html):
    parser = VisibleText()
    parser.feed(html)
    parser.close()
    text = " ".join(" ".join(parser.parts).split())
    if not re.search(r"\bAddis Ababa Grand Prix\b", text, re.I):
        raise ValueError("Unexpected meeting or JavaScript-only page")
    dates = {date(int(y), MONTHS[m], int(d)) for m, d, y in DATE.findall(text)}
    if len(dates) != 1:
        raise ValueError("Missing or ambiguous meet date")
    events = set()
    for sex, distance, stage, number, national in RACE.findall(text):
        label = re.sub("[- ]", "", stage.lower())
        if number:
            label += " " + number
        if national:
            label += " (national)"
        events.add(Event(sex.lower(), int(distance.replace(",", "")), label))
    if not events:
        raise ValueError("No target events visible. Review source layout or dynamic rendering.")
    return dates.pop(), sorted(events)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_index():
    opener = build_opener(NoRedirect())

    def read(url):
        request = Request(url, headers={"User-Agent": BOT + "/1.0"})
        with opener.open(request, timeout=15) as response:
            if response.status != 200:
                raise ValueError("Unexpected HTTP status")
            data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Response exceeds size limit")
        return data.decode("utf-8-sig")

    rules = RobotFileParser()
    try:
        robots = read(SITE + "/robots.txt")
    except HTTPError as exc:
        if exc.code != 404:
            raise
    else:
        if "<html" in robots.lower():
            raise ValueError("Unrecognized robots response")
        rules.parse(robots.splitlines())
        if not rules.can_fetch(BOT, INDEX):
            raise ValueError("Event index disallowed by robots.txt")
    return read(INDEX)


def save_index(path, day, events):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS official_event_leads (
            source TEXT, meet_date TEXT, category TEXT, distance_m INTEGER,
            round_heat TEXT, state TEXT DEFAULT 'RESULTS_UNCONFIRMED',
            PRIMARY KEY(source, meet_date, category, distance_m, round_heat))""")
        db.executemany("""INSERT INTO official_event_leads
            (source, meet_date, category, distance_m, round_heat)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            [(INDEX, day.isoformat(), e.category, e.distance, e.stage) for e in events])
        return db.total_changes


def report(day, events, today):
    period = ("upcoming" if day > today else
              "last seven days" if day > today - timedelta(days=7) else "historical")
    lines = ["## Addis Ababa Grand Prix", f"{day} ({period})", "",
             f"[Organizer index]({INDEX}) · Results unconfirmed", "",
             "| Category | Distance | Round |", "|---|---:|---|"]
    lines.extend(f"| {e.category} | {e.distance} m | {e.stage} |" for e in events)
    return "\n".join(lines) + "\n"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", type=Path)
    source.add_argument("--live", action="store_true")
    cli.add_argument("--database", type=Path)
    args = cli.parse_args()
    try:
        html = fetch_index() if args.live else args.snapshot.read_text(encoding="utf-8-sig")
        day, events = parse_index(html)
    except HTTPError as exc:
        cli.error(f"HTTP {exc.code}. No results imported.")
    except (ValueError, URLError, OSError) as exc:
        cli.error(f"Index unavailable or unreadable ({type(exc).__name__}). Check organizer page.")
    if args.database:
        print("New event leads:", save_index(args.database, day, events))
    summary = report(day, events, datetime.now(timezone.utc).date())
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(summary)


if __name__ == "__main__":
    main()
