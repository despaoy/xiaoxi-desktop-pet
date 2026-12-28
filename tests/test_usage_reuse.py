"""Qt snapshots must preserve row identity, edits and current action targets."""
import os
import unittest
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QPushButton
    from desktop_pet.qt_hub.pages import UsagePage
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith(('PySide6', 'shiboken6')):
        raise unittest.SkipTest('Qt not installed') from exc
    raise


class UsageReuseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.page = UsagePage(Mock())
        self.addCleanup(self.page.deleteLater)
        self.page.change_limit = Mock()
        self.data = dict(
            daily=[dict(day='2026-12-19', seconds=20), dict(day='2026-12-20', seconds=10)],
            records=[dict(id='a', seconds=20), dict(id='b', seconds=10)],
            categories=[dict(name='工作', seconds=20), dict(name='阅读', seconds=10)])
        self.page.update_snapshot({'usage': self.data})

    def test_tick_reuses_controls_and_preserves_edit(self):
        p = self.page
        before = {key: widgets.copy() for key, (_, _, widgets) in p.groups.items()}
        p.break_minutes.setValue(35)
        for rows in self.data.values():
            rows[0]['seconds'] = 40
        p.update_snapshot({'usage': self.data})
        for key, (_, _, widgets) in p.groups.items():
            self.assertEqual(before[key], widgets)
        self.assertEqual(before['day']['2026-12-20'].bar.value(), 250)
        self.assertEqual(before['name']['阅读'].bar.value(), 250)
        self.assertEqual(before['id']['a'].elapsed.text(), '00:40')
        self.assertEqual(p.break_minutes.value(), 35)

    def test_sort_remove_and_rebind(self):
        rows, _, widgets = self.page.groups['id']
        b = widgets['b']
        self.data['records'] = [dict(id='b', seconds=50, limit=55), dict(id='a', seconds=25)]
        self.page.update_snapshot({'usage': self.data})
        self.assertIs(rows.itemAt(0).widget(), b)
        self.assertIs(rows.itemAt(1).widget(), widgets['a'])
        self.data['records'].pop()
        self.page.update_snapshot({'usage': self.data})
        self.assertEqual(rows.count(), 1)
        self.assertNotIn('a', widgets)
        next(btn for btn in b.findChildren(QPushButton) if btn.text() == '限时').click()
        self.page.change_limit.assert_called_once_with(self.data['records'][0])

    def test_failure_clears_stale_controls_and_recovers(self):
        self.page.update_snapshot({'usage': {'error': 'disk'}})
        self.assertEqual(self.page.total.text(), '—')
        for rows, _, widgets in self.page.groups.values():
            self.assertFalse(widgets)
            self.assertEqual(rows.count(), 0)
        self.page.update_snapshot({'usage': self.data})
        self.assertEqual(self.page.groups['day'][0].count(), 2)
