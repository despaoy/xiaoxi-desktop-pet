"""Usage is live to readers, with bounded writes and at-most-once retry accounting."""
from datetime import datetime, timedelta
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from desktop_pet.core.storage import Store
from desktop_pet.core.plugin_api import PluginContext
from desktop_pet.services.daily_report import DailyReport
from plugins.usage import plugin


class UsageBatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.addCleanup(self.store.close)
        self.app = SimpleNamespace(store=self.store, notify_batch=Mock())
        self.day = '2026-01-02'

    def test_pending_read_merge_and_close(self):
        s, d = self.store, self.day
        s.add_usage(d, 'chrome', 30)
        s.add_usage(d, 'chrome.exe', 20)
        s.add_usage_intervals('chrome', [(d, 10, 3)], hourly=True, defer=True)
        s.add_usage_intervals('code', [(d, 10, 2)], hourly=True, defer=True)
        self.assertEqual(s.usage(d), [('chrome', 33), ('chrome.exe', 20), ('code', 2)])
        row = s.usage_records(d)[0]
        self.assertEqual((row.seconds, row.variants), (53, 2))
        self.assertEqual(s.usage_hours([d])[d][10], 5)
        self.assertEqual(s.usage_hours(['2026-01-03']), {})
        self.assertEqual(s.usage_total(d), 55)
        s.close()
        fresh = Store(s.directory)
        self.addCleanup(fresh.close)
        self.assertEqual(fresh.usage_total(d), 55)
        self.assertEqual(fresh.usage_hours([d])[d][10], 5)

    def test_rollback_retry_across_midnight(self):
        s = self.store
        s.db.execute("CREATE TRIGGER busy BEFORE INSERT ON usage_hours BEGIN SELECT RAISE(ABORT, 'busy'); END")
        s.add_usage_intervals('chrome', [('2026-01-01', 23, .5), (self.day, 0, 1)], hourly=True, defer=True)
        with self.assertRaises(sqlite3.IntegrityError):
            s.flush_usage()
        self.assertEqual(s.db.execute('SELECT count(*) FROM usage').fetchone()[0], 0)
        self.assertEqual(s.usage_total(self.day), 1)
        s.db.execute('DROP TRIGGER busy')
        s.flush_usage()
        s.flush_usage()
        self.assertEqual(s.usage_total('2026-01-01'), .5)
        self.assertEqual(s.usage_total(self.day), 1)
        self.assertEqual(s.usage_hours([self.day])[self.day][0], 1)

    def simulate(self, start):
        clock = self.enterContext(patch.object(plugin.time, 'monotonic', return_value=0))
        self.enterContext(patch.object(plugin.platform_win, 'unlocked', return_value=True))
        self.enterContext(patch.object(plugin.platform_win, 'idle_seconds', return_value=0))
        self.enterContext(patch.object(plugin.platform_win, 'foreground_app_info', return_value=None))
        self.foreground = self.enterContext(patch.object(plugin.platform_win, 'foreground_app', return_value='chrome.exe'))
        usage = plugin.Plugin(PluginContext(self.app, 'usage'))
        def tick(n):
            clock.return_value = n
            usage.tick(start + timedelta(seconds=n))
        tick(0)
        return tick

    def test_60_ticks_keep_limit_live_with_four_commits(self):
        s = self.store
        s.set('plugin.usage.limits', {'chrome.exe': 1})
        sql = []
        s.db.set_trace_callback(sql.append)
        tick = self.simulate(datetime(2026, 1, 2, 12))
        for i in range(1, 61):
            tick(i)
        self.assertEqual(sql.count('COMMIT'), 4)
        self.assertEqual(sum('FROM usage ' in q for q in sql), 1)
        self.assertEqual(s.usage_total(self.day), 60)
        self.app.notify_batch.assert_called_once()
        tick(61)
        self.app.notify_batch.assert_called_once()

    def test_midnight_switch_and_pause(self):
        tick = self.simulate(datetime(2026, 1, 1, 23, 59, 59, 500000))
        read = lambda: self.store.db.execute('SELECT SUM(seconds) FROM usage').fetchone()[0]
        tick(1)
        self.assertEqual(read(), 1)
        self.assertEqual(self.store.usage_total(self.day), .5)
        tick(2)
        self.assertEqual(read(), 1)
        self.foreground.return_value = 'code.exe'
        tick(3)
        self.assertEqual(read(), 3)
        tick(4)
        self.store.set('plugin.usage.enabled', False)
        tick(5)
        self.assertEqual(read(), 4)

    def test_week_range_single_indexed_query(self):
        s = self.store
        kind = 'focus_planned_minutes'
        for day in ('2025-12-26', '2025-12-27', '2026-01-02', '2026-01-03'):
            s.event(day + 'T23:59:59', kind, 10)
        report = DailyReport(self.app, lambda: datetime.fromisoformat(self.day).date())
        report.execute('report.select', {'period':'week'})
        queries = []
        s.db.set_trace_callback(queries.append)
        self.assertEqual(report.snapshot()['focus_minutes'], 20)
        sql, = [q for q in queries if 'FROM events' in q]
        plan = s.db.execute('EXPLAIN QUERY PLAN ' + sql).fetchall()
        self.assertIn('events_kind_at', str(plan))
