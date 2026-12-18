"""Offline, rule-based discovery from manually supplied public text."""

from contextlib import closing
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from decimal import Decimal
import calendar
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit


@dataclass(frozen=True)
class Lead:
    event: str | None
    seconds: float | None = None
    athlete_name: str | None = None
    reported_age: int | None = None
    location: str | None = None
    competition_date: str | None = None
    source_url: str | None = None
    source_type: str | None = None
    review_reasons: tuple[str, ...] = ()
    verification_status: str = field(default="UNVERIFIED", init=False)


PLACES = {
    "Arsi": r"arsi|arusi|አርሲ|ኣርሲ",
    "Bale": r"bale|ባሌ",
    "Bekoji": r"bekoji|bekojji|bekodji|በቆጂ|በኮጂ",
    "Addis Ababa": r"addis[ -]*(?:ababa|abeba)|አዲስ\s*አበባ|ኣዲስ\s*ኣበባ",
}
# Match grammatical prefixes only at the start of a complete numeric token.
DISTANCE = r"\s*(?:met(?:er|re)s?|m|ሜትር|ሜትሩ|ሜ)(?!\w)"
EVENT = re.compile(r"(?<!\w)[በየ]?(800|1,?500)" + DISTANCE, re.I)
OTHER_DISTANCE = re.compile(r"(?<!\w)[በየ]?\d+" + DISTANCE, re.I)
DATE = re.compile(
    r"(?<!\w)[በየ]?(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})\b"
)
MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
MONTH = "|".join(MONTHS)
WRITTEN_DATE = re.compile(
    rf"\b(?:(\d{{1,2}})\s+({MONTH})|({MONTH})\s+(\d{{1,2}})),?\s+(\d{{4}})\b", re.I)


def _numeric_date(match):
    day, month, month_first, day_second, year = match.groups()
    number = MONTHS[(month or month_first).lower()]
    return f"{year}-{number:02}-{int(day or day_second):02}"


AGE = re.compile(
    r"(?:\baged?|ዕድሜ|እድሜ)\s*[:=፡]?\s*(\d+)"
    r"|(?<![\w:/.-])የ?(\d{1,3})\s*-?\s*(?:years?[- ]old|[ዓአ]መ[ትቱቷ])(?!\w)",
    re.I,
)
TIME = re.compile(
    r"(?<![\w.])(?:(\d+):([\d.]*\d)|(\d+(?:\.\d+)?)\s*(?:seconds?|secs?|s|ሰከንድ)\b"
    r"|([0-9]+\.[0-9]+)(?!\w))", re.I)
CONTACT = re.compile(r"\S*@\S+|https?://\S+|(?<!\w)\+?\d(?:[ ()-]*\d){6,}(?!\w)", re.I)
WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
NAME = re.compile(rf"(?:{WORD}\s+){{0,4}}{WORD}")
LABEL = re.compile(r"(?:\bathlete(?: name)?|\bname|አትሌት|ስም)\s*[:=፡]?\s*", re.I)


def _one(values, field_name, reasons):
    unique = set(values)
    if len(unique) > 1:
        reasons.add("conflicting_" + field_name)
    elif unique:
        return unique.pop()


def _seconds(match):
    minutes, part, explicit, decimal = match.groups()
    if minutes is not None:
        if len(minutes) > 2:
            return None
        if not re.fullmatch(r"\d{2}(?:\.\d+)?", part) or float(part) >= 60:
            return None
        return float(int(minutes) * 60 + Decimal(part))
    return float(explicit or decimal)


def _name(line):
    # Only use a label or a short name field directly adjoining a result.
    labels = list(LABEL.finditer(line))
    if len(labels) > 1:
        return None, True
    if labels:
        line = line[labels[0].end():]
    elif not TIME.search(line):
        return None, False
    # A bare አትሌት before the mark does not label the prose after it.
    if mark := TIME.search(line):
        line = line[:mark.start()]
    line = AGE.sub("|", line)
    line = re.sub(r"^\s*\d+[.)]?\s+", "", line)
    line = re.sub(r"\b(?:time|age|aged|result|in|ran|finished|clocked|location|date)\b|ዕድሜ|እድሜ|ሰዓት", "|", line, flags=re.I)
    for candidate in re.split(r"[,;|():፡፣።=]|\s+[-–—]\s+", line):
        candidate = candidate.strip(" .-")
        if not candidate:
            continue
        if NAME.fullmatch(candidate) and (labels or len(candidate.split()) >= 2):
            if not re.search(r"\b(?:race|results?|final|meet|competition|starts?|contact|phone|email|will|championships?)\b|ውድድር|ውጤት", candidate, re.I):
                return candidate, not labels
        return None, bool(labels)
    return None, bool(labels)


def _url(value):
    if not value:
        return None
    parsed = urlsplit(value.strip())
    # A meet ID is not a phone number. Preserve only public event selectors.
    if (parsed.scheme == "https"
            and parsed.netloc in ("worldathletics.org", "www.worldathletics.org")
            and re.fullmatch(r"/competition/calendar-results/results/[0-9]{7}/?", parsed.path)):
        params = {}
        for key, item in parse_qsl(parsed.query):
            if ((key == "eventId" and re.fullmatch(r"[0-9]{8}", item))
                    or (key == "gender" and item in ("M", "W", "F"))):
                if key in params and params[key] != item:
                    raise ValueError("Conflicting event selectors")
                params[key] = item
        return parsed._replace(query=urlencode(sorted(params.items())), fragment="").geturl()
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or "@" in parsed.netloc or CONTACT.search(unquote(parsed.path))):
        raise ValueError("Supply a public HTTP(S) URL without contact details")
    return parsed._replace(query="", fragment="").geturl()


def _metadata(line, context):
    """Update heading fields and remove them before reading names or marks."""
    reasons = set()
    line = WRITTEN_DATE.sub(_numeric_date, line)
    dates = DATE.findall(line)
    line = DATE.sub(" ", line)
    if dates:
        parsed = []
        for token in dates:
            try:
                if "ዓ.ም" in line or "አ.ም" in line:
                    raise ValueError
                parsed.append(date.fromisoformat(token.replace("/", "-")).isoformat())
            except ValueError:
                reasons.add("uncertain_date")
                parsed.append(None)
        context["date"] = (_one(parsed, "date", reasons), reasons)
    line = CONTACT.sub(" ", line)
    places = []
    for place, aliases in PLACES.items():
        line, count = re.subn(rf"(?<!\w)በ?(?:{aliases})(?!\w)", " ", line, flags=re.I)
        if count:
            places.append(place)
    if places:
        issues = set()
        context["location"] = (_one(places, "location", issues), issues)
    return line


def _performance(line, reasons):
    ages = [int(a or b) if len(a or b) <= 3 else 0 for a, b in AGE.findall(line)]
    age = _one(ages, "age", reasons)
    if age is not None and not 0 < age <= 120:
        reasons.add("invalid_age")
        age = None
    line = re.sub(
        r"(\d+)\s*(?:minutes?|mins?|ደቂቃ)\s*(\d{1,2})(\.\d+)?\s*(?:seconds?|secs?|ሰከንድ)",
        lambda m: f"{m[1]}:{m[2].zfill(2)}{m[3] or ''}", line, flags=re.I)
    clock = re.compile(r"(?:\b(?:at|starts?|from)\s+\d{1,2}:\d{2}\b|\d{1,2}:\d{2}\s*[ap]\.?m\.?)", re.I)
    if clock.search(line):
        reasons.add("clock_time")
        line = clock.sub(" ", line)
    matches = list(TIME.finditer(line))
    if re.search(r"\d+:[a-zA-Z]", line):
        reasons.add("invalid_time")
    name, uncertain = _name(line)
    if uncertain:
        reasons.add("check_unlabelled_name" if name else "uncertain_name")
    times = []
    for match in matches:
        value = _seconds(match)
        if (not value or value >= 3600 or line[:match.start()].endswith("-")
                or re.match(r":|[.][0-9]|[A-Za-z]", line[match.end():])):
            reasons.add("invalid_time")
            value = None
        times.append(value)
    seconds = _one(times, "time", reasons)
    if "invalid_time" in reasons:
        seconds = None
    if seconds is not None and (seconds < 60 or seconds > 600):
        reasons.add("unusual_time")
    if matches and not name:
        reasons.add("missing_name")
    return name, age, seconds, bool(matches) or "invalid_time" in reasons


def extract_leads(text, *, source_url=None, source_type=None, extractor=None):
    """Parse one competition per call. Standalone headings scope following rows."""
    source_url = _url(source_url)
    if source_type is not None:
        source_type = source_type.strip().lower() or None
        if source_type and not re.fullmatch(r"[a-z_ -]{1,40}", source_type):
            raise ValueError("Use a short source category such as results or ocr")
    leads = []
    context = {}
    pending = None
    unsupported = False
    text = unicodedata.normalize("NFKC", text).replace("፡", ":")
    for raw in re.split(r"[\r\n]+|;(?=[^;\n]*\d+:\d)", text):
        line = " ".join(raw.split())
        if not line:
            continue
        reasons = set()
        line = re.split(r"\b(?:phone|contact|email|tel|mobile|whatsapp|telegram)\b|ስልክ|ኢሜይል", line, flags=re.I)[0]
        line = _metadata(line, context)
        events = [v.replace(",", "") + "m" for v in EVENT.findall(line)]
        line = EVENT.sub(" ", line)
        if events:
            unsupported = False
            context["events"] = list(dict.fromkeys(events))
        elif OTHER_DISTANCE.search(line):
            unsupported = True
        if unsupported:
            continue
        active = context.get("events", [None])
        location, place_issues = context.get("location", (None, set()))
        day, day_issues = context.get("date", (None, set()))
        reasons.update(place_issues | day_issues)
        if source_type == "ocr":
            reasons.add("ocr")
        if len(active) > 1:
            reasons.add("conflicting_event")
        if active == [None]:
            reasons.add("missing_event")
        name, age, seconds, has_mark = _performance(line, reasons)
        if not events and not has_mark and not name:
            if pending:
                pending = [
                    replace(row, location=location, competition_date=day,
                            review_reasons=tuple(sorted(reasons.union(row.review_reasons))))
                    for row in pending
                ]
            continue
        if len(active) > 1:
            seconds = None
        if "conflicting_time" in reasons:
            name = None
        if source_type == "announcement" and has_mark and not name and age is None:
            seconds = None
            reasons.add("possible_clock_time")
        rows = [Lead(event, seconds, name, age, location, day, source_url, source_type,
                     tuple(sorted(reasons))) for event in active]
        if events and not (has_mark or name or age is not None):
            if pending:
                leads.extend(pending)
            pending = rows
        else:
            pending = None
            leads.extend(rows)
    rows = list(dict.fromkeys(leads + (pending or [])))
    if extractor is not None:
        return extractor.enrich(text.strip(), rows)
    return rows


class DiscoveryStore:
    """Store only structured leads, never source text or verified results."""

    def __init__(self, path):
        if str(path) == ":memory:":
            raise ValueError("Supply a persistent database path")
        self.path = Path(path).resolve()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS discovery_leads (
                    fingerprint TEXT PRIMARY KEY NOT NULL,
                    event TEXT,
                    seconds REAL,
                    athlete_name TEXT,
                    reported_age INTEGER,
                    location TEXT,
                    competition_date TEXT,
                    source_url TEXT,
                    source_type TEXT,
                    review_reasons TEXT NOT NULL,
                    verification_status TEXT NOT NULL CHECK (verification_status = 'UNVERIFIED')
                )
            """)

    def import_text(self, text, **metadata):
        """Return the number of new leads. Reimports are idempotent."""
        leads = extract_leads(text, **metadata)
        with closing(sqlite3.connect(self.path)) as db, db:
            for lead in leads:
                row = asdict(lead)
                row["review_reasons"] = json.dumps(lead.review_reasons)
                key = dict(row, athlete_name=(lead.athlete_name or "").casefold())
                row["fingerprint"] = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
                db.execute("""
                    INSERT INTO discovery_leads
                    (fingerprint, event, seconds, athlete_name, reported_age, location,
                     competition_date, source_url, source_type, review_reasons, verification_status)
                    VALUES (:fingerprint, :event, :seconds, :athlete_name, :reported_age,
                            :location, :competition_date, :source_url, :source_type,
                            :review_reasons, :verification_status)
                    ON CONFLICT(fingerprint) DO NOTHING
                """, row)
            return db.total_changes

    def leads(self):
        """Flag possible conflicting reports without choosing a winner."""
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT * FROM discovery_leads ORDER BY rowid").fetchall()
        groups = {}
        for row in rows:
            if row["athlete_name"] and (row["competition_date"] or row["source_url"]):
                key = (row["athlete_name"].casefold(), row["event"],
                       row["competition_date"] or row["source_url"])
                groups.setdefault(key, []).append(row)
        conflicts = set()
        for group in groups.values():
            for column in ("seconds", "reported_age", "location"):
                if len({r[column] for r in group if r[column] is not None}) > 1:
                    conflicts.update(r["fingerprint"] for r in group)
        results = []
        for row in rows:
            data = dict(row)
            reasons = json.loads(data["review_reasons"])
            if data.pop("fingerprint") in conflicts:
                reasons.append("conflicting_reports")
            data["review_reasons"] = tuple(reasons)
            results.append(Lead(**{k: v for k, v in data.items() if k != "verification_status"}))
        return results
