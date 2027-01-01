import unittest
import test_qt_hub
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QSpinBox, QDialogButtonBox, QLineEdit, QListWidget


class TimerCardTests(unittest.TestCase):
    def setUp(self):
        t = self.t = test_qt_hub.HubIntegrationTests()
        t.setUpClass()
        t.setUp()
        self.addCleanup(t.tearDown)
        self.w = t.window
        self.w.show()
        self.card = self.w.page_widgets['home'].countdown
        self.other = self.w.page_widgets['focus'].countdown
        t.qt.processEvents()

    def test_input_and_round_adjustment(self):
        c = self.card
        y = c.slider.mapTo(self.w, c.slider.rect().topLeft()).y()
        c.clock.click()
        self.t.qt.processEvents()
        self.assertTrue(c.minutes.isVisible())
        editor = c.minutes.lineEdit()
        self.assertGreaterEqual(editor.width(), editor.fontMetrics().horizontalAdvance(c.minutes.text()))
        self.assertEqual(c.slider.mapTo(self.w, c.slider.rect().topLeft()).y(), y)
        QTest.keyClicks(c.minutes, '33')
        QTest.keyClick(c.minutes, Qt.Key.Key_Return)
        self.t.flush()
        self.assertEqual(self.other.minutes.value(),33)
        c.start.click()
        self.t.flush()
        self.assertEqual(self.t.productivity.timer.current['minutes'],33)
        c.pause.click()
        self.t.flush()
        before = self.t.productivity.timer.current['remaining']
        c.plus.click()
        self.t.flush()
        self.assertEqual(self.t.productivity.timer.current['remaining'], before+300)
        self.assertEqual(self.t.productivity.timer.options['focus'],33)
        self.other.resume.click()
        self.t.flush()
        c.minus.click()
        self.t.flush()
        self.assertEqual(self.t.productivity.timer.current['minutes'],33)
        self.assertFalse(self.t.productivity.timer.current.get('paused'))

    def test_presets_and_independent_break(self):
        c = self.card
        c.tabs['break'].click()
        c.edit_presets.click()
        dialog = self.w.dialogs[-1]
        dialog.findChildren(QSpinBox)[0].setValue(7)
        dialog.findChild(QDialogButtonBox).buttons()[0].click()
        self.t.flush()
        c.presets[0].click()
        self.t.flush()
        self.assertEqual(c.minutes.value(),7)
        self.assertEqual(self.other.minutes.value(),25)
        c.start.click()
        self.t.flush()
        timer = self.t.productivity.timer.current
        self.assertEqual((timer['kind'],timer['minutes']),('休息',7))

    def test_slider_poll_and_shortcuts(self):
        c = self.card
        c.slider.setSliderDown(True)
        c.slider.setValue(117)
        self.w.apply_snapshot(self.t.backend.snapshot())
        self.assertEqual(c.clock.text(),'1:57:00')
        c.slider.setSliderDown(False)
        self.t.flush()
        self.assertEqual(self.other.minutes.value(),117)
        self.w.show_actions()
        d=self.w.dialogs[-1]
        search=d.findChild(QLineEdit)
        search.setText('专注与事项')
        self.assertEqual(d.findChild(QListWidget).count(),1)
        search.returnPressed.emit()
        self.assertTrue(self.w.nav_buttons['focus'].isChecked())
