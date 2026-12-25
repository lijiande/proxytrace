import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from proxytrace import retention
from proxytrace.storage import Storage


class RetentionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cfg = Path(temp.name, "config.json")
        cfg.write_text('{"other":42}', encoding="utf-8")
        mock = patch.object(retention, "config_path", return_value=cfg)
        mock.start()
        self.addCleanup(mock.stop)
        self.path = str(Path(temp.name, "sample.db"))
        self.store = Storage(self.path)
        self.addCleanup(self.store.close)
        self.today = datetime.date.today()
        for n in (0, 1, 2):
            day = (self.today - datetime.timedelta(days=n)).isoformat()
            row = ("example", str(n), "DIRECT", "", 0, 2, 1, 1)
            self.store.upsert_batch([(day, *row)], [(str(n), "path")],
                                    hourly_rows=[(day, 12, *row)], observed_hours=[(day, 12)])

    def test_retention(self):
        before = (self.today - datetime.timedelta(days=1)).isoformat()
        retention.update(self.path, 2, before)
        self.assertEqual(retention.usage(self.path)["days"], 2)
        self.assertEqual(retention._read()["other"], 42)
        for table in ("traffic", "traffic_hourly", "traffic_hours", "process_paths"):
            self.assertEqual(self.store.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 2)
        retention.update(self.path, 0, None)
        retention.prune_expired(self.store)
        self.assertEqual(len(self.store.available_dates()), 2)
        self.assertGreater(sum(retention.usage(self.path)["sizes"].values()), 0)

    def test_invalid_or_stale_confirmation(self):
        for value in (True, -1, 1.5, 36501, "7", 1):
            with self.assertRaises(ValueError):
                retention.update(self.path, value, None)
        self.assertEqual(len(self.store.available_dates()), 3)
        self.assertEqual(retention.usage(self.path)["days"], 0)
