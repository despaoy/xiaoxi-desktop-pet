import json
import os
from datetime import date
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from desktop_pet.services.daily_report import DailyReport
from desktop_pet.storage import Store


class ReportTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(tmp.name)
        self.addCleanup(self.db.close)
        self.now = date(2026, 1, 1)
        self.clock = 0
        self.report = DailyReport(SimpleNamespace(store=self.db), lambda: self.now, lambda: self.clock)
        self.db.add_usage('2026-01-01', 'chrome.exe', 90)
        self.db.add_usage('2026-01-01', 'chrome_proxy.exe', 11)
        self.db.add_usage('2026-01-01', 'PickerHost.exe', 40)
        self.db.add_usage('2025-12-31', 'chrome.exe', 55)
        self.db.add_usage('2025-12-26', 'code.exe', 10)
        self.db.add_usage('2025-12-25', 'code.exe', 20)
        self.db.event('2025-12-31T12:01:01', 'focus_planned_minutes', 25)
        self.db.event('2026-01-01T13:02:02', 'other', 999)
        self.db.set('plugin.productivity.todos', [
            {'title': 'secret', 'done': True, 'completed': '2026-01-01T12:00:00'},
            {'title': 'secret', 'done': False, 'completed': None}])

    def test_scope_and_privacy(self):
        data = self.report.snapshot()
        self.assertEqual(data['seconds'], 101)
        self.assertEqual(data['completed'], 1)
        self.assertEqual(data['focus_minutes'], 0)
        self.assertNotIn('secret', json.dumps(data))
        self.report.execute('report.select', {'period': '1'})
        data = self.report.snapshot()
        self.assertEqual(data['seconds'], 55)
        self.assertEqual(data['completed'], 0)
        self.assertEqual(data['focus_minutes'], 25)
        self.report.execute('report.select', {'period': 'week'})
        data = self.report.snapshot()
        self.assertEqual(data['seconds'], 166)
        self.assertEqual(sum(c['seconds'] for c in data['categories']), 166)
        self.assertEqual([t['seconds'] for t in data['top']], [156, 10])
        self.assertEqual(data['range'], '2025-12-26 至 2026-01-01')

    def test_daily_trend_and_partial_hours(self):
        data = self.report.snapshot()
        self.assertEqual(data['trend'], [10, 0, 0, 0, 0, 55, 101])
        self.assertFalse(data['hours'])
        self.assertIsNone(data['compare'])
        hours = {'2026-01-01': [60, 41] + [0]*22, '2025-12-31': [55] + [0]*23}
        with mock.patch.object(self.db, 'usage_hours', return_value=hours), \
                mock.patch('time.localtime', return_value=SimpleNamespace(tm_hour=1)):
            self.clock = 5
            self.assertEqual(self.report.snapshot()['compare'], {'hour': 1, 'delta': 5})
            self.report.execute('report.select', {'period': 'week'})
            data = self.report.snapshot()
            self.assertIsNone(data['compare'])
            self.assertEqual(data['hours'], [115, 41] + [0]*22)
            hours['2026-01-01'][0] = 30
            self.report.execute('report.select', {'period': '0'})
            self.assertIsNone(self.report.snapshot()['compare'])

    def test_measured_hours_exclude_hidden_usage_and_legacy_totals(self):
        self.db.add_usage_intervals('code.exe', [('2026-01-01', 12, 45)], hourly=True)
        self.db.add_usage_intervals('PickerHost.exe', [('2026-01-01', 12, 8)], hourly=True)
        data = self.report.snapshot()
        self.assertEqual(data['seconds'], 146)
        self.assertEqual(data['hours'][12], 45)
        self.assertEqual(sum(data['hours']), 45)
        self.assertIsNone(data['compare'])

    def test_cache_and_midnight(self):
        self.assertEqual(self.report.snapshot()['seconds'], 101)
        self.db.add_usage('2026-01-01', 'chrome.exe', 90)
        self.assertEqual(self.report.snapshot()['seconds'], 101)
        self.clock = 5
        self.assertEqual(self.report.snapshot()['seconds'], 191)
        self.now = date(2026, 1, 2)
        self.assertEqual(self.report.snapshot()['seconds'], 0)

    def test_failure_and_recovery(self):
        for period in ['7', -1, {}, None]:
            with self.assertRaises(ValueError):
                self.report.execute('report.select', {'period': period})
        with mock.patch.object(self.db, 'usage_days', side_effect=OSError('private path')):
            data = self.report.snapshot()
            self.assertIn('error', data)
            self.assertNotIn('private', data['error'])
            self.assertNotIn('seconds', data)
        self.clock = 5
        self.assertEqual(self.report.snapshot()['seconds'], 101)

    def test_panel(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest('Qt unavailable')
        from desktop_pet.qt_hub.report_panel import ReportPanel
        app = QApplication.instance() or QApplication([])
        owner = mock.Mock()
        panel = ReportPanel(owner)
        panel.update_snapshot({'report': self.report.snapshot()})
        self.assertTrue(panel.copy.isEnabled())
        self.assertIn('2026-01-01', panel.summary)
        self.assertEqual(panel.period.count(), 8)
        panel.update_snapshot({'report': dict(self.report.snapshot(), activity='Codex 1', hours=[50] + [0]*23)})
        self.assertEqual(panel.activity.text(), 'Codex 1')
        self.assertNotIn('Codex', panel.summary)
        self.assertIn('峰值 00 时', panel.summary)
        panel.resize(760, 580)
        panel.show()
        app.processEvents()
        self.assertFalse(panel.grab().isNull())
        owner.dispatch.assert_not_called()
        panel.select_period(7)
        owner.dispatch.assert_called_once_with('report.select', {'period': 'week'}, panel.period)
        panel.update_snapshot({'report': {'error': 'oops'}})
        self.assertFalse(panel.copy.isEnabled())
        self.assertEqual(panel.summary, '')
        panel.close()
        app.processEvents()
