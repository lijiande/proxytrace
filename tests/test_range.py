import datetime
import unittest

from proxytrace.storage import Storage


class RangeTest(unittest.TestCase):
    def setUp(self):
        self.store = Storage(":memory:")
        self.addCleanup(self.store.close)
        self.start = datetime.datetime(2026, 12, 20, 23)
        self.end = datetime.datetime(2026, 12, 21, 1)
        a = ("a.test", "one.exe", "A", "group", 1, 5, 15, 1)
        b = ("b.test", "two.exe", "DIRECT", "direct", 0, 2, 8, 1)
        self.store.upsert_batch(
            [("2026-12-20", *a), ("2026-12-21", *b)],
            hourly_rows=[("2026-12-20", 23, *a), ("2026-12-21", 1, *b)],
            observed_hours=[("2026-12-20", 23), ("2026-12-21", 1)],
        )

    def test_cross_midnight(self):
        for hourly in (True, False):
            result = self.store.query_range(self.start, self.end, hourly, "host", None, None, 1)
            self.assertEqual(len(result["rows"]), 1)
            self.assertEqual(result["summary"]["download"], 23)
            self.assertEqual(sum(sum(p["total"]) for p in result["points"]), 30)
            if hourly:
                self.assertEqual([p["recorded"] for p in result["points"]], [True, False, True])

    def test_filter_and_single_hour(self):
        for hourly in (True, False):
            result = self.store.query_range(self.end, self.end, hourly, "process", "two.exe", False, 30)
            self.assertEqual(result["points"][0]["total"], (0, 10))
            self.assertEqual(result["summary"]["direct_bytes"], 10)
            self.assertEqual(result["rows"][0]["total"], 10)
            excluded = self.store.query_range(self.start, self.end, hourly, "process", "two.exe", True, 30)
            self.assertEqual(excluded["summary"]["download"], 0)

    def test_daily_history_and_partial_hours(self):
        earlier = self.start - datetime.timedelta(days=1)
        self.store.upsert_batch([(earlier.date().isoformat(), "old", "one", "DIRECT", "", 0, 1, 4, 1)])
        day = self.store.query_range(earlier.replace(hour=0), self.end, False, "host", None, None, 30)
        self.assertEqual([p["total"] for p in day["points"]], [(0, 5), (20, 0), (0, 10)])
        hourly = self.store.query_range(earlier.replace(hour=0), self.end, True, "host", None, None, 30)
        self.assertEqual(hourly["summary"], day["summary"])
        self.assertEqual(hourly["unplotted"], 5)
        partial = self.store.query_range(earlier, self.end, False, "host", None, None, 30)
        self.assertFalse(partial["points"][0]["recorded"])
        self.assertEqual(partial["summary"]["download"], 23)

    def test_invalid_bounds(self):
        for end in [self.start - datetime.timedelta(hours=1), self.start + datetime.timedelta(days=90)]:
            with self.assertRaises(ValueError):
                self.store.query_range(self.start, end, True, "host", None, None, 30)
