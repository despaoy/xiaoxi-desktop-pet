"""Two independent layouts, one host state."""
import os
from unittest import SkipTest, TestCase

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import Qt, QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from desktop_pet.qt_hub.window import HubWindow
    from desktop_pet.qt_hub.__main__ import demo_snapshot
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith(('PySide6', 'shiboken6')):
        raise SkipTest('PySide6 unavailable') from exc
    raise


class DualHubTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.messages = []
        self.w = HubWindow(self.messages.append, preview=True)
        self.s = dict(demo_snapshot(), research={'jobs': []}, timer_revision=4)
        self.w.apply_snapshot(self.s)

    def tearDown(self):
        self.w.hide()
        self.w.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_lazy_shared_snapshot_and_draft(self):
        w = self.w
        self.assertNotIn('lab', w.page_widgets)
        w.select_page('focus')
        draft = w.page_widgets['focus'].quick_todo
        draft.setText('待整理')
        w.modes.button(1).click()
        lab = w.page_widgets['lab']
        self.assertEqual(lab.countdown.revision, 4)
        w.apply_snapshot(dict(self.s, todos=[], timer_revision=5))
        w.switch_mode('daily')
        self.assertEqual(draft.text(), '待整理')
        self.assertIs(w.stack.currentWidget(), w.scrolls['focus'])
        w.select_page('home')
        home = w.page_widgets['home']
        self.assertEqual(home.countdown.revision, 5)
        self.assertEqual(home.today.task_signature, lab.today.task_signature)
        self.assertFalse(self.messages)

    def test_keyboard_and_workspace_memory(self):
        w = self.w
        w.show()
        w.activateWindow()
        self.qt.processEvents()
        w.select_page('workbench')
        bench = w.page_widgets['workbench']
        bench.open_metric('report')
        QTest.keyClick(w, Qt.Key_Tab, Qt.ControlModifier)
        self.assertEqual(w.mode, 'research')
        lab = w.page_widgets['lab']
        lab.add.click()
        self.assertEqual(bench.key, 'research')
        self.assertTrue(bench.panels['research'].add.isChecked())
        for mode, key in [('daily', 'report'), ('research', 'research')]*3:
            w.switch_mode(mode)
            self.assertEqual(bench.key, key)
        w.select_page('interaction')
        self.assertEqual(w.mode, 'daily')
        self.assertTrue(w.nav_buttons['interaction'].isChecked())

    def test_lab_jobs_and_error(self):
        w = self.w
        w.switch_mode('research')
        lab = w.page_widgets['lab']
        self.assertFalse(lab.compare.isEnabled())
        self.s['research']['jobs'] = [dict(id='1', filename='a.log', log=dict(percent=45))]
        w.apply_snapshot(self.s)
        self.assertEqual(lab.cards[0].progress.value(), 45)
        self.assertTrue(lab.compare.isEnabled())
        w.apply_snapshot(dict(self.s, workbench_errors={'research':'日志不可用'}))
        self.assertTrue(lab.cards[0].isHidden())
        self.assertFalse(lab.add.isEnabled())
        self.assertEqual(lab.message.text(), '日志不可用')
