"""Desktop research plots preserve real coordinates and original record indices."""
import unittest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop_pet.training_chart import TrainingCard, job_color


def row(epoch, step, run=1, **values):
    return dict(epoch=epoch, step=step, run=run, values=values, events=[])


class TrainingChartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.card = TrainingCard()
        self.addCleanup(self.card.deleteLater)
        self.addCleanup(self.card.close)
        self.calls = []
        self.card.recordRequested.connect(self.calls.append)

    def test_sparse_data_has_exact_gaps_and_keeps_unplotted_rows(self):
        w = self.card
        records = [row(10, 100, loss=.8), row(11, 101),
                   row(12, 120, loss=.7), row(18, 300, loss=.4)]
        w.set_job(dict(id='log', records=records))
        a, b, c = w.points
        self.assertAlmostEqual((b.x()-a.x())/(c.x()-a.x()), .25)
        QTest.mouseClick(w, Qt.LeftButton, pos=b.toPoint())
        self.assertEqual(self.calls, [2])
        w.step.click()
        a, b, c = w.points
        self.assertAlmostEqual((b.x()-a.x())/(c.x()-a.x()), .1)
        QTest.mouseClick(w, Qt.LeftButton, pos=b.toPoint())
        self.assertEqual(self.calls, [2, 2])
        self.assertFalse(w.grab().isNull())

    def test_single_points_and_no_cross_run_line(self):
        w = self.card
        w.set_job(dict(id='log3', records=[row(66, 650, loss=6), row(2, None, 2, score=0)]))
        self.assertEqual(w.keys, ['score'])
        self.assertEqual(len(w.points), 1)
        self.assertFalse(w.step.isEnabled())
        self.assertFalse(w.grab().isNull())
        QTest.mouseClick(w, Qt.LeftButton, pos=w.points[0].toPoint())
        self.assertEqual(self.calls, [1])

    def test_repeated_epoch_prefers_step_but_both_samples_are_selectable(self):
        w = self.card
        w.set_job(dict(id='log2', records=[row(1, 1, loss=2), row(1, 2, loss=3)]))
        self.assertEqual(w.axis, 'step')
        w.epoch.click()
        for pt in w.points:
            QTest.mouseClick(w, Qt.LeftButton, pos=pt.toPoint())
        self.assertEqual(self.calls, [0, 1])

    def test_metric_switch_does_not_invent_validation_values(self):
        w = self.card
        records = [row(40, 200, loss=1.5, acc=.85), row(45, 300, loss=.55)]
        records[0]['events'] = [{'phase': 'val'}]
        w.set_job(dict(id='log', config={'scale': 100}, goal={'metric': 'acc', 'direction': 'max',
                       'value': 85, 'unit': '%', 'target': 90, 'epoch': 40, 'summary': '距目标 5 个百分点'},
                       keys=['acc', 'loss'], records=records))
        self.assertEqual(w.metric_key, 'loss')
        self.assertEqual(w.samples[-1][2], .55)
        w.next.click()
        self.assertEqual(w.metric_key, 'acc')
        self.assertEqual(w.samples, [(0, 40, 85, True)])
        self.assertEqual(w.unit, '%')
        w.latest.click()
        self.assertEqual(self.calls, [1])
        self.assertFalse(w.grab().isNull())

    def test_missing_coordinates_and_nonfinite_readings(self):
        w = self.card
        w.set_job(dict(id='log', log={'error': 'offline'},
                       goal={'metric': 'm', 'direction': 'auto'},
                       records=[row(None, None, m=float('nan')), row(None, None, m=.91)]))
        self.assertIsNone(w.axis)
        self.assertEqual(w.samples, [(1, 2, .91, False)])
        self.assertFalse(w.grab().isNull())
        w.set_job(dict(id='log4', log={'stale': True}, records=[]))
        self.assertFalse(w.latest.isEnabled())
        self.assertFalse(w.points)
        self.assertTrue(w.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertTrue(w.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertEqual(len(set(job_color({'id': i}) for i in ['log', 'log2', 'log3', 'log4'])), 4)
        self.assertFalse(w.grab().isNull())

    def test_native_buttons_request_pin_close_and_edit(self):
        from PySide6.QtWidgets import QPushButton
        w = self.card
        w.pinRequested.connect(lambda: self.calls.append('pin'))
        w.closeRequested.connect(lambda: self.calls.append('close'))
        w.editRequested.connect(lambda: self.calls.append('edit'))
        buttons = {b.text(): b for b in w.findChildren(QPushButton)}
        for name in ('固定', '×', '编辑目标'):
            buttons[name].click()
        self.assertEqual(self.calls, ['pin', 'close', 'edit'])

    def test_live_hover_survives_age_ticks_and_window_shift(self):
        w = self.card
        records = [row(i, 100*i, loss=.01*i) for i in [1, 4, 10, 13]]
        job = dict(id='log', records=records, log={'age': 1})
        w.set_job(job)
        old_points = w.points
        pos = old_points[1].toPoint()
        QApplication.sendEvent(w, QMouseEvent(QEvent.MouseMove, QPointF(pos), QPointF(pos),
                                             Qt.NoButton, Qt.NoButton, Qt.NoModifier))
        self.assertEqual(w.hover, 1)
        w.set_job(dict(job, log={'age': 2}))
        self.assertIs(w.points, old_points)
        self.assertEqual(w.hover, 1)
        w.set_job(dict(job, records=records[1:] + [row(90, 9000, loss=.09)]))
        self.assertEqual(w.hover, 0)
        QTest.mouseClick(w, Qt.LeftButton, pos=pos)
        self.assertEqual(self.calls, [0])

    def test_batch_reset_uses_epoch_and_breaks_step_path(self):
        w = self.card
        points = [(1, 10), (1, 20), (1, 30), (2, 10), (2, 20)]
        w.set_job(dict(id='log', records=[row(e, s, loss=i) for i, (e,s) in enumerate(points)]))
        self.assertEqual(w.axis, 'epoch')
        w.step.click()
        self.assertEqual([len(line) for line in w.segments], [3, 2])
        self.assertFalse(w.grab().isNull())
        QTest.mouseClick(w, Qt.LeftButton, pos=w.points[3].toPoint())
        self.assertEqual(self.calls, [3])
