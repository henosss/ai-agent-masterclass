"""Append-only verified race results for fictional athletes."""

from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
import sqlite3

from tools import valid_pb


def _required(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty text")
    return value.strip()


def _event(value):
    return "".join(_required(value).casefold().split())


class AthleteStore:
    """Race IDs identify a single start (including round) within an athlete."""

    def __init__(self, path):
        if str(path) == ":memory:":
            raise ValueError("Use a file path for persistent results")
        self.path = Path(path).resolve()
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS race_revisions (
                    athlete_id TEXT NOT NULL,
                    race_id TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK (revision > 0),
                    event TEXT NOT NULL,
                    race_date TEXT NOT NULL,
                    seconds REAL NOT NULL CHECK (seconds > 0),
                    source TEXT NOT NULL,
                    reason TEXT,
                    recorded_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (athlete_id, race_id, revision)
                );
                CREATE VIEW IF NOT EXISTS current_results AS
                    SELECT r.* FROM race_revisions r
                    WHERE revision = (
                        SELECT MAX(v.revision) FROM race_revisions v
                        WHERE v.athlete_id = r.athlete_id AND v.race_id = r.race_id
                    );
            """)

    @contextmanager
    def _connection(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def record_result(self, athlete_id, race_id, event, race_date, seconds, *,
                      verified, source, correction_reason=None):
        """Return True on insertion, False for a replay of the current mark."""
        if verified is not True or not valid_pb(seconds):
            raise ValueError("A verified, positive finite time in seconds is required")
        key = (_required(athlete_id), _required(race_id))
        mark = (_event(event), date.fromisoformat(race_date).isoformat(), seconds)
        source = _required(source)
        if correction_reason is not None:
            correction_reason = _required(correction_reason)

        with self._connection() as db:
            # Serialize the read and append across independent writers.
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("""
                SELECT event, race_date, seconds, revision FROM current_results
                WHERE athlete_id = ? AND race_id = ?
            """, key).fetchone()
            if current and current[:3] == mark:
                return False
            if current and correction_reason is None:
                raise ValueError("Changing a race requires a correction reason")
            if not current and correction_reason is not None:
                raise ValueError("Cannot correct an unknown race")
            revision = current["revision"] + 1 if current else 1
            db.execute("""
                INSERT INTO race_revisions
                    (athlete_id, race_id, revision, event, race_date, seconds, source, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (*key, revision, *mark, source, correction_reason))
            return True

    def history(self, athlete_id, race_id):
        """Return the original result and all corrections, oldest first."""
        with self._connection() as db:
            return [dict(row) for row in db.execute("""
                SELECT * FROM race_revisions
                WHERE athlete_id = ? AND race_id = ? ORDER BY revision
            """, (_required(athlete_id), _required(race_id)))]

    def personal_bests(self, athlete_id):
        """Map each event to its fastest current time in seconds."""
        with self._connection() as db:
            return dict(db.execute("""
                SELECT event, MIN(seconds) FROM current_results
                WHERE athlete_id = ? GROUP BY event
            """, (_required(athlete_id),)))

    def progression(self, athlete_id, event):
        """Return current races with running PB and seconds gained since last race."""
        with self._connection() as db:
            rows = db.execute("""
                SELECT * FROM current_results
                WHERE athlete_id = ? AND event = ? ORDER BY race_date, race_id
            """, (_required(athlete_id), _event(event)))
            results = []
            previous = None
            best = float("inf")
            for row in rows:
                seconds = row["seconds"]
                best = min(best, seconds)
                gain = None if previous is None else previous - seconds
                results.append(dict(row, pb_seconds=best, gain_seconds=gain))
                previous = seconds
            return results
