import unittest

from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop_pet.training_compare import CompareDialog


def row(epoch, value, run=1):
    return dict(epoch=epoch, step=None, run=run, values={'acc': value, 'loss': 1-value}, fields={'acc': value})


def jobs():
    return [
        dict(id='log', config={'name':'PointVRWKV', 'scale':100}, goal={'metric':'acc', 'unit':'%'},
             records=[row(19, .99, 0), row(1, .7), row(2, .72), row(5, .8)]),
        dict(id='log2', config={'name':'Baseline'}, goal={'metric':'acc', 'unit':'%'},
             records=[row(1, 68), row(3, 71), row(5, 77)]),
        dict(id='log3', config={'name':'Ablation'}, goal={'metric':'acc'},
             records=[row(2, .65), row(5, .78)])]


class TrainingCompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dialog = CompareDialog(jobs())
        # grab() tests run without exec(), so Qt cannot drain WA_DeleteOnClose on its own.
        self.addCleanup(self.qt.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(self.dialog.close)
        self.dialog.grab()

    def test_sparse_and_units(self):
        w = self.dialog
        self.assertEqual(w.metric_combo.currentData()[0], 'loss')
        w.metric_combo.setCurrentIndex(1)
        self.assertEqual(w.metric_combo.currentData(), ('acc', '%', 1))
        self.assertEqual(set(w.plot.series), {'log', 'log2'})
        self.assertEqual(w.plot.range, (68, 80))
        a, b, c = [w.plot.points['log', i] for i in (1, 2, 3)]
        self.assertAlmostEqual((b.x()-a.x())/(c.x()-a.x()), .25)
        QTest.mouseClick(w.plot, Qt.LeftButton, pos=b.toPoint())
        self.assertEqual(w.detail.index, 2)
        self.assertEqual(w.detail.records[2]['fields']['acc'], .72)
        w.buttons['log'].click()
        self.assertEqual(set(w.plot.series), {'log2'})

    def test_live_refresh_keeps_selected_metric_and_axis(self):
        w = self.dialog
        w.metric_combo.setCurrentIndex(1)
        w.axis.setCurrentIndex(1)
        data = jobs()
        data[1]['records'].append(dict(epoch=7, step=300, values={'acc': 79}))
        w.set_jobs(data)
        self.assertEqual(w.metric_combo.currentData(), ('acc', '%', 1))
        self.assertEqual(w.axis.currentText(), 'Step')
        self.assertEqual(w.plot.series, {'log2': [(3, 300, 79)]})
        self.assertFalse(w.grab().isNull())

    def test_empty_and_missing(self):
        w = self.dialog
        w.set_jobs([])
        self.assertEqual(w.plot.points, {})
        w.set_jobs([dict(id='log', records=[dict(run=1, values={'loss': 0})])])
        self.assertFalse(w.grab().isNull())
        self.assertEqual(w.plot.points, {})
