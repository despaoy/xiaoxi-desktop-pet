from copy import deepcopy
from unittest import TestCase

from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop_pet.training_detail import RecordDialog, _delta


def event(phase, raw, **fields):
    return dict(phase=phase, raw=raw, fields=fields)


JOB = dict(filename='train.jsonl', config={'name': 'Point-VRWKV'}, remote='GPU 01', records=[
    dict(epoch=120, step=12000, run=1, events=[
        event('train', 'loss=0.18524', train_loss=0.18524, lr=0.0004, grad_norm=1.14, batch_size=32),
        event('system', 'vram:9.5', gpu_memory_GiB=9.5, samples_per_sec=429),
        event('val', 'acc:85.1%', val_loss=0.22624, Accuracy=85.1, unit='%'),
        event('save', 'saved', file='weights/epoch_120.pt')]),
    dict(epoch=123, step=12300, run=1, events=[event('train', 'loss=0.18537', train_loss=0.18537),
                                              event('train', 'loss=0.19', train_loss=0.19)]),
    dict(epoch=0, step=0, run=2, dropped=7, events=[event('train', 'restart', train_loss=1.01)])])


class TrainingDetailTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.job = deepcopy(JOB)
        self.win = RecordDialog(self.job, 0)
        self.win.setAttribute(Qt.WA_DontShowOnScreen)
        self.win.show()
        self.qt.processEvents()

    def tearDown(self):
        self.win.close()
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_navigation_snapshot_and_no_imputation(self):
        w = self.win
        self.assertFalse(w.isModal())
        self.assertFalse(w.prev.isEnabled())
        self.assertEqual(w.table.topLevelItemCount(), 4)
        self.assertEqual(w.table.topLevelItem(2).child(1).text(1), '85.1')
        self.job['records'][1]['events'][0]['fields']['train_loss'] = 0
        self.job['records'].clear()
        w.next.click()
        self.assertIn('12300', w.heading.text())
        self.assertEqual(w.table.topLevelItemCount(), 1)
        train = w.table.topLevelItem(0)
        self.assertEqual(train.childCount(), 2)
        self.assertEqual(train.child(0).text(1), '0.18537')
        self.assertEqual(train.child(1).text(1), '0.19')
        w.toggle.click()
        self.assertTrue(w.raw.isVisible())
        self.assertEqual(w.raw.toPlainText(), 'loss=0.18537\nloss=0.19')
        QTest.keyClick(w, Qt.Key_Right)
        self.assertIn('Step 0', w.heading.text())
        self.assertFalse(w.next.isEnabled())
        self.assertIn('截断最早 7 行', w.info.text())
        QTest.keyClick(w, Qt.Key_Left)
        self.assertEqual(w.index, 1)

    def test_compare_same_key_occurrences_and_segments(self):
        w = self.win
        w.next.click()
        w.compare.setCurrentIndex(1)
        train = w.table.topLevelItem(0)
        self.assertEqual(train.child(0).text(3), '+0.00013')
        self.assertEqual(train.child(1).text(3), '—')
        self.assertEqual(w.table.topLevelItem(2).child(1).text(1), '—')
        self.assertIn('acc:85.1%', w.raw.toPlainText())
        w.next.click()
        self.assertIn('跨训练段', w.info.text())
        w.compare.setCurrentIndex(0)
        self.assertTrue(w.table.isColumnHidden(3))
        self.assertNotIn('acc:85.1%', w.raw.toPlainText())

    def test_non_numeric_delta(self):
        for field in ('N/A', 'NaN', None, True, '1e999999999'):
            self.assertEqual(_delta(field, 2), '—')
        self.assertEqual(_delta('2e-4', '0.0004'), '-0.0002')

