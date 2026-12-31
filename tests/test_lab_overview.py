"""Lab controls keep measurements separate from display-only state."""
import os
from unittest import SkipTest, TestCase

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from desktop_pet.qt_hub.window import HubWindow
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith(('PySide6', 'shiboken6')):
        raise SkipTest('PySide6 unavailable') from exc
    raise


class LabTests(TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        self.sent = []
        self.w = HubWindow(self.sent.append, preview=True)
        self.w.apply_snapshot({'research': {'jobs': []}})
        self.w.switch_mode('research')
        self.lab = self.w.page_widgets['lab']

    def tearDown(self):
        self.w.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_remote_and_ingress_only_open_settings(self):
        self.lab.connect_source('remote')
        panel = self.w.page_widgets['workbench'].panels['research']
        self.assertTrue(panel.remote.isChecked())
        panel.alias.setText('existing')
        self.w.select_page('home')
        self.lab.connect_source('push')
        self.assertTrue(panel.more.isChecked())
        self.assertEqual(panel.alias.text(), 'existing')
        self.assertFalse(self.sent)

    def test_series_and_status_follow_job(self):
        job = dict(id='a', filename='run.log', log={'percent':0}, trend=[0, None, 1])
        self.w.apply_snapshot({'research': {'jobs': [job]}})
        card = self.lab.cards[0]
        self.assertFalse(card.chart.isHidden())
        self.assertEqual(card.chart.values, [0, None, 1])
        self.assertFalse(card.chart.grab().isNull())
        self.w.apply_snapshot({'research': {'jobs': [dict(job, paused=True, trend=[])]}})
        self.assertTrue(card.chart.isHidden())
        self.assertIn('已暂停', card.percent.text())
        self.w.apply_snapshot({'research': {'jobs': [job]}})
        self.assertEqual(card.percent.text(), '0%')


    def test_layout_across_themes_and_widths(self):
        self.w.show()
        for width, height in ((1100,790), (680,460), (830,600), (960,740)):
            self.w.resize(width, height)
            self.w.toggle_theme()
            for mode in ('research', 'daily'):
                self.w.switch_mode(mode)
                self.qt.processEvents()
                area = self.w.stack.currentWidget()
                self.assertEqual(area.horizontalScrollBar().maximum(), 0, (width, mode))
                self.assertFalse(area.grab().isNull())
        self.w.hide()

    def test_direct_tool_navigation_renders_only_the_requested_panel(self):
        from unittest.mock import patch
        bench = self.w.page_widgets['workbench']
        self.w.select_page('workbench', tool='report')
        self.assertIsNone(bench.panels['research'])
        self.assertEqual(bench.tabs.checkedButton().text(), '每日报告')
        with patch.object(bench, 'update_snapshot', wraps=bench.update_snapshot) as refresh:
            self.w.select_page('home')
            self.lab.monitor()
            self.assertEqual(refresh.call_count, 1)
        self.assertEqual(bench.key, 'research')
        self.assertTrue(self.lab.countdown.clock.research)
        self.assertFalse(self.w.page_widgets['home'].countdown.clock.research)
