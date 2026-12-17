"""Persist one current checkpoint per task in SQLite."""

from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3


@dataclass
class Checkpoint:
    task_id: str
    objective: str
    status: str = "pending"
    collected_information: dict = field(default_factory=dict)
    budget_spent: int = 0
    next_action: str | None = None
    timestamp: str | None = None


class CheckpointStore:
    def __init__(self, path):
        # Resolve the location once so changing working directories is safe.
        if str(path) == ":memory:":
            raise ValueError("Use a file path for persistent checkpoints.")
        self.path = Path(path).resolve()
        with self._connection() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS checkpoints (
                    task_id TEXT PRIMARY KEY NOT NULL,
                    objective TEXT NOT NULL,
                    status TEXT NOT NULL,
                    collected_information TEXT NOT NULL,
                    budget_spent INTEGER NOT NULL CHECK (budget_spent >= 0),
                    next_action TEXT,
                    timestamp TEXT NOT NULL
                )
            """)

    @contextmanager
    def _connection(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    @staticmethod
    def _task_id(task_id):
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("Task ID must be a nonempty string.")
        return task_id

    @staticmethod
    def _load(db, task_id):
        row = db.execute(
            "SELECT * FROM checkpoints WHERE task_id = ?", (task_id,)
        ).fetchone()
        if row is None:
            return None
        values = dict(row)
        values["collected_information"] = json.loads(values["collected_information"])
        return Checkpoint(**values)

    @classmethod
    def _save(cls, db, checkpoint):
        cls._task_id(checkpoint.task_id)
        if type(checkpoint.budget_spent) is not int or checkpoint.budget_spent < 0:
            raise ValueError("Budget spent must be a nonnegative integer.")
        if not isinstance(checkpoint.collected_information, dict):
            raise ValueError("Collected information must be a dictionary.")
        for name in ("objective", "status"):
            value = getattr(checkpoint, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name.capitalize()} must be a nonempty string.")
        if checkpoint.next_action is not None and not isinstance(checkpoint.next_action, str):
            raise ValueError("Next action must be a string or None.")
        timestamp = datetime.now(timezone.utc).isoformat()
        db.execute("""
            INSERT INTO checkpoints VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                objective = excluded.objective,
                status = excluded.status,
                collected_information = excluded.collected_information,
                budget_spent = excluded.budget_spent,
                next_action = excluded.next_action,
                timestamp = excluded.timestamp
        """, (
            checkpoint.task_id, checkpoint.objective, checkpoint.status,
            json.dumps(checkpoint.collected_information, allow_nan=False),
            checkpoint.budget_spent, checkpoint.next_action, timestamp,
        ))
        return cls._load(db, checkpoint.task_id)

    def save(self, checkpoint):
        with self._connection() as db:
            return self._save(db, checkpoint)

    def load(self, task_id):
        with self._connection() as db:
            return self._load(db, self._task_id(task_id))

    def update(self, task_id, **changes):
        allowed = {"objective", "status", "collected_information", "budget_spent",
                   "next_action"}
        if changes.keys() - allowed:
            raise ValueError("Unsupported checkpoint field.")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            checkpoint = self._load(db, self._task_id(task_id))
            if checkpoint is None:
                raise KeyError(task_id)
            for name, value in changes.items():
                setattr(checkpoint, name, value)
            return self._save(db, checkpoint)

    def save_if_current(self, checkpoint):
        """Save a new or edited snapshot only if another writer has left it current."""
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._load(db, self._task_id(checkpoint.task_id))
            timestamp = current.timestamp if current is not None else None
            if checkpoint.timestamp != timestamp:
                raise RuntimeError(f"Checkpoint changed for task {checkpoint.task_id!r}.")
            return self._save(db, checkpoint)
