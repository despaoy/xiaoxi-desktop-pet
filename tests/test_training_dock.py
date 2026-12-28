from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop_pet.training_dock import TrainingDock, _beside


def sample(key='log', name='Point-VRWKV'):
    records = [
        dict(run=1, epoch=n, step=n * 100, fields={'loss': 2/n}, values={'loss': 2/n},
             events=[dict(phase='train', fields={'loss': 2/n}, raw=f'epoch={n} loss={2/n}')])
        for n in (100, 110, 120, 123)]
    return dict(id=key, filename='train.log', remote='gpu-01', config={'name': name},
                log=dict(percent=61, eta=5120, metrics={'epoch': '123/200'}),
                goal=dict(metric='Accuracy', direction='max', unit='%', value=85.1,
                          epoch=120, target=86, summary='距目标 0.9 个百分点'),
                records=records, keys=['loss'])


class DockTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.settings = {'research.dock_position': [20, 20]}
        store = SimpleNamespace(get=self.settings.get, set=self.settings.__setitem__)
        self.research = Mock()
        self.app = SimpleNamespace(store=store, show_hub=Mock(),
                                   workbench=SimpleNamespace(parts={'research': self.research}))
        self.jobs = [sample(), sample('log2', '第二个实验')]
        self.dock = TrainingDock(self.app)
        self.dock.sync(self.jobs, True)

    def tearDown(self):
        self.dock.close()
        self.dock.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_hover_crossing_pinning_and_hide(self):
        d = self.dock
        self.assertTrue(d.testAttribute(Qt.WA_ShowWithoutActivating))
        self.assertTrue(d.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertIsNone(d.card)
        row = d.rows['log']
        row.enterEvent(None)
        d.hover.timeout.emit()
        self.assertTrue(d.card.isVisible())
        row.leaveEvent(None)
        self.assertTrue(d.leave.isActive())
        d.eventFilter(d.card, QEvent(QEvent.Enter))
        self.assertFalse(d.leave.isActive())
        d.card.pin.click()
        d.rows['log2'].enterEvent(None)
        self.assertTrue(d.pinned)
        self.assertEqual(d.selected, 'log')
        d.card.latest.click()
        self.assertEqual(d.dialog.index, 3)
        d.sync(self.jobs, False)
        self.assertFalse(d.isVisible())
        self.assertFalse(d.card.isVisible())
        self.assertIsNone(d.dialog)
        d.sync(self.jobs, True)
        self.assertTrue(d.isVisible())
        self.assertFalse(d.pinned)
        self.assertFalse(d.card.isVisible())

    def test_click_toggle_reorder_remove_and_edit(self):
        d = self.dock
        d.rows['log2'].click()
        self.assertTrue(d.pinned)
        d.sync(list(reversed(self.jobs)), True)
        self.assertEqual(d.selected, 'log2')
        d.card.editRequested.emit()
        self.app.show_hub.assert_called_once_with('workbench', editor='research:log2')
        self.assertFalse(d.card.isVisible())
        d.rows['log2'].click()
        d.rows['log2'].click()
        self.assertFalse(d.card.isVisible())
        d.rows['log2'].click()
        d.sync(self.jobs[:1], True)
        self.assertFalse(d.card.isVisible())
        d.sync([], True)
        self.assertFalse(d.isVisible())

    def test_theme_and_reorder_reuse_widgets_and_selection(self):
        from desktop_pet.theme import DARK, LIGHT
        d = self.dock
        d.choose('log')
        row, card = d.rows['log'], d.card
        card.set_job = Mock(wraps=card.set_job)
        for colors in (LIGHT, DARK):
            with patch('desktop_pet.training_dock.menu_palette', return_value=colors):
                d.sync(self.jobs[::-1], True)
                self.assertIs(d.rows['log'], row)
                self.assertIs(d.card, card)
                self.assertEqual(card.colors, colors)
                self.assertEqual(d.selected, 'log')
                self.qt.processEvents()
                self.assertFalse(d.grab().isNull())
                self.assertFalse(card.grab().isNull())
        card.set_job.assert_not_called()

    def test_drag_collapse_and_restore(self):
        d = self.dock
        QTest.mousePress(d, Qt.LeftButton, pos=QPoint(22, 18))
        QTest.mouseMove(d, QPoint(70, 40))
        QTest.mouseRelease(d, Qt.LeftButton, pos=QPoint(22, 18))
        self.assertEqual(self.settings['research.dock_position'], [d.x(), d.y()])
        self.assertNotEqual(d.pos(), QPoint(20, 20))
        old = d.height()
        d.resize_button.click()
        self.assertLess(d.height(), old)
        d.rows['log'].click()
        d.fold_button.click()
        self.assertFalse(d.card.isVisible())
        self.assertFalse(d.rows['log'].isVisible())
        d.fold_button.click()
        other = TrainingDock(self.app)
        try:
            other.sync(self.jobs, True)
            self.assertTrue(other.compact)
            self.assertEqual(other.pos(), d.pos())
        finally:
            other.close()
            other.deleteLater()
        d.exit_button.click()
        self.research.execute.assert_called_once_with('research.desktop', {'enabled': False})

    def test_error_and_unknown_progress_do_not_fabricate_percent(self):
        self.jobs[0].update(log={'error': '连接已中断'})
        self.jobs[1].update(log={}, goal=dict(metric='RMSE', direction='min', unit='m', target=.32))
        d = self.dock
        d.sync(self.jobs, True)
        self.assertIn('异常', d.caption)
        self.assertIn('上次', d.rows['log'].accessibleName())
        self.assertIn('≤', d.rows['log2'].accessibleName())
        self.assertNotIn('%', d.rows['log2'].accessibleName())

    def test_sync_age_only_and_unknown_direction(self):
        d = self.dock
        self.jobs[0]['goal'] = dict(metric='Custom', direction='auto', value=2)
        d.sync(self.jobs, True)
        self.assertNotIn('↓', d.rows['log'].accessibleName())
        d.choose('log')
        d.card.set_job = Mock(wraps=d.card.set_job)
        update = dict(self.jobs[0], log=dict(self.jobs[0]['log'], age=4))
        d.sync([update], True)
        d.card.set_job.assert_not_called()
        update = dict(update, records=update['records'][:-1])
        d.sync([update], True)
        d.card.set_job.assert_called_once_with(update)
        d.sync([], False)
        self.assertFalse(d.card.job)

    def test_card_avoids_dock_even_on_negative_coordinates(self):
        size = QSize(364, 440)
        for area, dock in [(QRect(-1200, -40, 1200, 720), QRect(-300, 110, 286, 300)),
                           (QRect(0, 0, 640, 900), QRect(130, 550, 245, 300))]:
            card = QRect(_beside(dock, size, area), size)
            self.assertTrue(area.contains(card))
            self.assertFalse(card.intersects(dock))

    def test_anomaly_refreshes_without_replacing_records_or_masking_failure(self):
        d = self.dock
        d.choose('log')
        warning = dict(self.jobs[0], analysis={'anomaly':'loss 出现非有限值'})
        d.sync([warning], True)
        self.assertIn('预警', d.rows['log'].accessibleName())
        self.assertIn('关注', d.caption)
        self.assertEqual(d.card.job['analysis'], warning['analysis'])
        self.assertFalse(d.card.grab().isNull())
        d.sync([dict(warning, log=dict(status='failed'))], True)
        self.assertIn('训练失败', d.rows['log'].accessibleName())
        d.sync(self.jobs, True)
        self.assertNotIn('预警', d.rows['log'].accessibleName())
        self.assertNotIn('analysis', d.card.job)
