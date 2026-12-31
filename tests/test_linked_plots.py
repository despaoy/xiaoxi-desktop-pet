import unittest
from unittest.mock import patch
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop_pet.training_compare import CompareDialog, _ema, _stats
from test_training_compare import jobs


class LinkedPlots(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dialog = CompareDialog(jobs())
        # grab() tests run without exec(), so Qt cannot drain WA_DeleteOnClose on its own.
        self.addCleanup(self.qt.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(self.dialog.close)
        self.dialog.secondary.setCurrentIndex(2)
        self.dialog.grab()
        for plot in self.dialog.plots:
            self.assertFalse(plot.grab().isNull())

    def test_ema_resets_and_raw_statistics(self):
        line = [(0, 1, 7), (1, 4, 3), (2, 0, 2)]
        self.assertEqual(_ema(line, .5), [(0, 1, 7), (1, 4, 5), (2, 0, 2)])
        self.assertIn('均值 5', _stats(line, 1, 4))
        self.assertEqual('无采样', _stats(line, 2, 3))
        w = self.dialog
        w.smooth.setValue(50)
        self.assertEqual(w.other.series['log'][-1][-1], 80)
        self.assertEqual(w.other.lines['log'][-1][-1], 75.5)
        self.assertEqual(w.other.marks['log'][-1][0], '最佳')
        self.assertFalse(w.warning.isHidden())

    def test_linked_wheel_drag_and_selection(self):
        w = self.dialog
        plot = w.plot
        point = plot.points['log', 2]
        ev = QWheelEvent(point, point, QPoint(), QPoint(0, 120), Qt.NoButton,
                         Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(plot, ev)
        self.assertEqual(plot.extent, (1, 4))
        self.assertEqual(plot.extent, w.other.extent)
        start = plot.area.center().toPoint()
        end = start - QPoint(int(plot.area.width()/3), 0)
        QTest.mousePress(plot, Qt.LeftButton, pos=start)
        QTest.mouseMove(plot, end)
        QTest.mouseRelease(plot, Qt.LeftButton, pos=end)
        self.assertEqual(w.other.extent, (2, 5))
        captured = []
        plot.interval.disconnect()
        plot.interval.connect(captured.append)
        QTest.mousePress(plot, Qt.LeftButton, Qt.ShiftModifier, start)
        QTest.mouseMove(plot, end)
        QTest.mouseRelease(plot, Qt.LeftButton, Qt.ShiftModifier, end)
        self.assertEqual(len(captured), 1)
        self.assertIsNone(w.detail)
        w.reset.click()
        self.assertEqual(plot.extent, (1, 5))
        w._cursor(2)
        self.assertEqual(w.other.cursor_x, 2)
        self.assertIn('72%', w.note.toolTip())
        self.assertNotIn('Baseline', w.note.toolTip())

    @patch('desktop_pet.training_export.export_dialog')
    def test_two_metrics_preserve_units_and_export_view(self, export):
        w = self.dialog
        w._viewport((1, 3))
        w.export.click()
        a, b = export.call_args.args[1]
        self.assertEqual([a['title'], b['title']], ['loss', 'acc'])
        self.assertEqual(b['unit'], '%')
        self.assertEqual(b['extent'], (1, 3))
        self.assertEqual(len(b['series']), 2)
        w.set_jobs([])
        self.assertFalse(w.export.isEnabled())

    @patch('desktop_pet.training_export.export_dialog')
    def test_secondary_split_and_alias_in_export(self, export):
        w = self.dialog
        data = jobs()[:1]
        data[0]['config']['split'] = 'val'
        for row in data[0]['records']:
            v = row['values']
            v['train/loss'] = v['loss']
        w.set_jobs(data)
        keys = [w.metric_combo.itemData(i)[0] for i in range(w.metric_combo.count())]
        self.assertNotIn('loss', keys)
        w.metric_combo.setCurrentIndex(keys.index('acc'))
        w.secondary.setCurrentIndex(keys.index('train/loss') + 1)
        self.assertFalse(w.warning.isHidden())
        w.export.click()
        a, b = export.call_args.args[1]
        self.assertIn('验证集', a['series'][0][0])
        self.assertIn('训练集', b['series'][0][0])

    def test_ambiguous_series_excluded(self):
        w = self.dialog
        data = jobs()[:1]
        for row in data[0]['records']:
            row['values'].update({'train/acc': .91, 'val/acc': .7})
        data[0]['goal']['metric'] = 'val/acc'
        w.set_jobs(data)
        keys = {w.metric_combo.itemData(i)[0] for i in range(w.metric_combo.count())}
        self.assertNotIn('acc', keys)
        self.assertIn('val/acc', keys)
        self.assertIn('train/acc', keys)
