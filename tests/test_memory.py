from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from memory import Checkpoint, CheckpointStore


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "checkpoints.sqlite3"
        self.store = CheckpointStore(self.path)

    def test_persistence_and_utc_timestamp(self):
        saved = self.store.save(Checkpoint("one", "Screen fictional runner", "deferred",
                                           {"athlete": {"age": 19}}, 2, "Ask for PB"))
        self.assertEqual(CheckpointStore(self.path).load("one"), saved)
        self.assertEqual(datetime.fromisoformat(saved.timestamp).utcoffset(), timedelta(0))
        self.assertIsNone(self.store.load("unknown"))

    def test_upsert_and_partial_update_preserve_single_row(self):
        self.store.save(Checkpoint("one", "Original"))
        self.store.save(Checkpoint("one", "Revised", budget_spent=2))
        updated = self.store.update("one", status="completed", next_action=None)
        self.assertEqual((updated.objective, updated.status, updated.budget_spent),
                         ("Revised", "completed", 2))
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0], 1)

    def test_rejects_bad_updates_and_preserves_checkpoint(self):
        saved = self.store.save(Checkpoint("one", "Screen fictional runner"))
        for changes in ({"budget_spent": -1}, {"budget_spent": True}, {"timestamp": "fake"},
                        {"collected_information": {"bad": float("nan")}},
                        {"collected_information": []}, {"objective": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.store.update("one", **changes)
        with self.assertRaises(KeyError):
            self.store.update("unknown", status="pending")
        with self.assertRaises(ValueError):
            self.store.save(Checkpoint("", "Invalid task"))
        self.assertEqual(self.store.load("one"), saved)

    def test_rejects_stale_checkpoints(self):
        first = self.store.save_if_current(Checkpoint("one", "Original"))
        self.store.update("one", objective="New")
        with self.assertRaises(RuntimeError):
            self.store.save_if_current(first)
        self.assertEqual(self.store.load("one").objective, "New")
