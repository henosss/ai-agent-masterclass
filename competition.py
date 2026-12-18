"""Batch import authorized UTF-8 results tables into an unverified SQLite inbox."""
import argparse
import calendar
from contextlib import closing
from datetime import date
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from discovery import CONTACT, _url

MONTHS = {m.upper(): i for i, m in enumerate(calendar.month_abbr) if i}
EVENT = re.compile(r"(Men|Women)['’]s (800|1500) (?:Metres|Meters)", re.I)
ROUND = re.compile(
    r"(?:final|semi[ -]?final|quarter[ -]?final|qualification|preliminary(?: round)?|"
    r"round [0-9]+|heats?|repechage|[0-9]+(?:st|nd|rd|th) round)"
    r"(?:\s*[-–]\s*heat)?(?: [0-9A-Z]+)?", re.I)


def dates(text):
    """Parse English dates or a same-month date range."""
    match = re.fullmatch(r"(\d{1,2})(?:[-–](\d{1,2}))? ([A-Z]{3}) (\d{4})", text.upper())
    if not match or match[3] not in MONTHS:
        raise ValueError("Expected DD MON YYYY or DD–DD MON YYYY")
    start, end = [date(int(match[4]), MONTHS[match[3]], int(d))
                  for d in (match[1], match[2] or match[1])]
    if start > end:
        raise ValueError("Reversed dates")
    return start, end


def age_info(birth, start, end):
    """Keep year and possible ages, never persist the full date of birth."""
    if not birth:
        return None, None, None
    if re.fullmatch("[0-9]{4}", birth):
        year = int(birth)
        low, high = start.year - year - 1, end.year - year
    else:
        born, last = dates(birth)
        if born != last:
            raise ValueError("Ambiguous birth date")
        year = born.year
        low, high = [d.year - year - ((d.month, d.day) < (born.month, born.day))
                     for d in (start, end)]
    if low < 0 or high > 125:
        raise ValueError("Invalid age")
    return year, low, high


def performance(mark):
    if mark in {"DNF", "DNS", "DQ", "DSQ", "NM"}:
        return mark, None
    m = re.fullmatch(r"(\d{1,2}):([0-5]\d)(?:\.(\d{1,3}))?", mark)
    if not m:
        raise ValueError("Unsupported mark")
    ms = (int(m[1]) * 60 + int(m[2])) * 1000 + int((m[3] or '').ljust(3, '0'))
    if not ms:
        raise ValueError("Zero time")
    return "FINISHED", ms


def parse_table(text):
    """One source URL, meet title, date and one or more category/round tables."""
    lines = iter(text.strip().splitlines())
    url = _url(next(lines, "").strip())
    parsed = urlsplit(url or "")
    if parsed.hostname not in {"worldathletics.org", "www.worldathletics.org"} or not re.fullmatch(
            r"/competition/calendar-results/results/[0-9]{7}/?", parsed.path):
        raise ValueError("Expected a World Athletics results URL")
    meet = parsed.path.rstrip("/").split("/")[-1]
    title = next(lines, "").lstrip("# ").strip()
    if not title or CONTACT.search(title):
        raise ValueError("Missing meet title")
    start = event = stage = None
    header = False
    count = 0
    for number, raw in enumerate(lines, 3):
        line = raw.lstrip("# ").strip()
        if not line or re.fullmatch(r"[- |:\t]+", line):
            continue
        if not start:
            if (raw.startswith("## ") or line.endswith(" (ETH)")) and not EVENT.fullmatch(line):
                continue  # optional venue heading
            start, end = dates(line)
            continue
        if match := EVENT.fullmatch(line):
            category, event = match[1].lower(), int(match[2])
            stage = None
            header = False
            continue
        if ROUND.fullmatch(line):
            stage = re.sub(r"\s*[-–]\s*", "-", line.casefold())
            header = False
            continue
        sep = "|" if "|" in raw else "\t"
        cells = [c.strip() for c in raw.split(sep)]
        if len(cells) == 7 and not cells[0] and not cells[-1]:
            cells = cells[1:-1]
        if len(cells) != 5 or not event or not stage:
            raise ValueError(f"Missing context or unsupported row at line {number}")
        place, name, born, country, mark = cells
        if place == "Place" and name == "Name" and born == "Birth Date" and mark == "Mark":
            header = True
            continue
        if not header or not name or CONTACT.search(name) or not re.fullmatch("[A-Z]{3}", country):
            raise ValueError(f"Invalid table at line {number}")
        rank = int(place.rstrip(".")) if place else None
        status, ms = performance(mark)
        year, low, high = age_info(born, start, end)
        count += 1
        yield (meet, category, event, stage, " ".join(name.casefold().split()), country,
               title, start.isoformat(), end.isoformat(), name, rank, status, ms,
               year, low, high, url)
    if not count:
        raise ValueError("No results found")


SCHEMA = """
CREATE TABLE IF NOT EXISTS competition_results (
 meet_id TEXT, category TEXT, distance_m INTEGER, round_heat TEXT,
 name_key TEXT, country TEXT, meet_name TEXT, start_date TEXT, end_date TEXT,
 athlete_name TEXT, place INTEGER, status TEXT, time_ms INTEGER,
 birth_year INTEGER, age_min INTEGER, age_max INTEGER, source_url TEXT,
 verification TEXT DEFAULT 'UNVERIFIED' CHECK(verification='UNVERIFIED'),
 PRIMARY KEY(meet_id, category, distance_m, round_heat, name_key, country)
)
"""


def ingest(db_path, texts):
    """One atomic batch. Ambiguous changes require review before importing."""
    added = duplicates = 0
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute(SCHEMA)
        db.execute("""CREATE VIEW IF NOT EXISTS competition_review AS
            SELECT *, status != 'FINISHED' AS review_status,
                   CASE WHEN age_max < 20 THEN 'under_20'
                        WHEN age_min >= 20 THEN '20_plus'
                        ELSE 'uncertain' END AS age_group
            FROM competition_results""")
        db.execute("BEGIN IMMEDIATE")
        for text in texts:
            for row in parse_table(text):
                old = db.execute("""SELECT * FROM competition_results WHERE
                    meet_id=? AND category=? AND distance_m=? AND round_heat=?
                    AND name_key=? AND country=?""", row[:6]).fetchone()
                if old:
                    if old[6:16] != row[6:16]:
                        raise ValueError(f"Review conflicting result in meet {row[0]}, {row[3]}")
                    duplicates += 1
                    continue
                db.execute("INSERT INTO competition_results VALUES (" +
                           ",".join(["?"] * 17) + ", 'UNVERIFIED')", row)
                added += 1
    return added, duplicates


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("database")
    cli.add_argument("tables", type=Path, nargs="+")
    args = cli.parse_args()
    files = []
    for path in args.tables:
        if path.is_dir():
            files.extend(sorted(path.glob("*.results.txt")))
        else:
            files.append(path)
    if not files:
        cli.error("No *.results.txt files found")
    texts = (f.read_text(encoding="utf-8-sig") for f in files)
    added, duplicates = ingest(args.database, texts)
    print(f"Added {added} unverified results, skipped {duplicates} duplicates.")
