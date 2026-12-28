"""Exercise the native notification lifecycle without showing windows on the desktop."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QPushButton, QWidget

from desktop_pet.popups import PopupMixin


class Popups(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.app = app = PopupMixin()
        app.root = QWidget()
        app.scheduler = Mock()
        app.store = Mock(directory=Path('.'))
        app.store.usage_total.return_value = 754
        app.pet_hidden = app.pet_occluded = False
        app.tooltip = app.hover_job = app.bubble = app.renderer_failure = None
        app.show_usage_dashboard = Mock()
        app.character_response = Mock()
        app.notifications = Mock()
        app.queue = []
        app.notifications.next.side_effect = lambda: app.queue.pop(0)
        self.anchor = ((-80, 8, -20, 140), (-800, 0, 0, 600))
        self.enterContext(patch('desktop_pet.popups.popup_anchor', return_value=self.anchor))

    def tearDown(self):
        self.app.root.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_hover_can_cross_gap_and_click(self):
        app = self.app
        app.hover()
        app.scheduler.call_later.assert_called_once_with(650, app.show_tooltip)
        app.show_tooltip()
        win = app.tooltip
        self.assertEqual(win.accessibleName(), '已用 12 分钟')
        self.assertGreaterEqual(win.y(), 140)
        self.assertLess(win.geometry().right(), 0)
        self.assertTrue(win.testAttribute(Qt.WA_ShowWithoutActivating))
        app.pointer_left_pet()
        self.assertIs(app.tooltip, win)
        QTest.mouseClick(win, Qt.LeftButton, pos=win.rect().center())
        self.assertIsNone(app.tooltip)
        app.show_usage_dashboard.assert_called_once()

    def test_notification_replaces_tooltip_once(self):
        app = self.app
        app.show_tooltip()
        callback = Mock()
        app.queue.extend([('到时间了', '提醒', [('完成', callback)]), ('小汐', '你好', None)])
        app.next_bubble()
        self.assertIsNone(app.tooltip)
        self.assertEqual(app.bubble.findChild(QTimer).interval(), 20000)
        app.character_response.assert_called_once_with('reminder')
        app.next_bubble()
        self.assertEqual(len(app.queue), 1)
        button = app.bubble.findChildren(QPushButton)[0]
        button.click()
        button.click()
        callback.assert_called_once()
        self.assertIsNone(app.bubble)
        app.scheduler.call_later.assert_called_once_with(200, app.next_bubble)
        app.next_bubble()
        self.assertEqual(app.bubble.findChild(QTimer).interval(), 6500)
        app.dismiss_bubble()
        self.assertIsNone(app.bubble)
        self.assertEqual(app.scheduler.call_later.call_count, 1)

    def test_compact_usage_timeout(self):
        app = self.app
        app.queue.append(('应用使用提醒', '休息吧\n今日已使用 67 分钟。', None))
        app.pet_occluded = True
        app.next_bubble()
        self.assertIsNone(app.bubble)
        app.pet_occluded = False
        app.next_bubble()
        self.assertEqual(app.bubble.accessibleName(), '已用 67 分钟')
        timer = app.bubble.findChild(QTimer)
        self.assertEqual(timer.interval(), 6500)
        timer.timeout.emit()
        self.assertIsNone(app.bubble)
        app.scheduler.call_later.assert_called_once_with(200, app.next_bubble)

    def test_short_notice_is_compact_and_reduced_motion_is_respected(self):
        app = self.app
        app.store.get.return_value = False
        app.queue.append(('小汐', '你好', None))
        app.next_bubble()
        win = app.bubble
        self.assertLess(win.height(), 100)
        self.assertLess(win.width(), 240)
        self.assertLess(win.geometry().right(), 0)
        self.assertEqual(win.windowOpacity(), 1)
        self.assertEqual(win.fade.state(), win.fade.State.Stopped)
        close = win.findChild(QPushButton)
        self.assertEqual(close.accessibleName(), '关闭')
        close.click()
        self.assertIsNone(app.bubble)

    def test_unbroken_log_field_stays_readable_on_monitor(self):
        app = self.app
        text = 'x' * 150
        app.queue.append(('训练监视', text, None))
        app.next_bubble()
        win = app.bubble
        self.assertLessEqual(win.width(), 300)
        self.assertEqual(win.findChild(QPlainTextEdit).toPlainText(), text)
        app.dismiss_bubble()

    def test_failure_retry_then_close(self):
        app = self.app
        app.close = Mock()
        app.start_renderer = Mock()
        app.show_renderer_failure('加载', '文件不存在', 'error')
        win = app.renderer_failure
        app.show_renderer_failure('解析', '不能读取', 'detail')
        self.assertIs(app.renderer_failure, win)
        self.assertEqual(win.detail.toPlainText(), 'detail')
        win.findChildren(QPushButton)[0].click()
        app.scheduler.call_later.assert_called_once_with(0, app.start_renderer)
        app.close_renderer_failure()
        app.close.assert_not_called()
        app.show_renderer_failure('加载', '文件不存在', None)
        app.renderer_failure.close()
        app.close.assert_called_once()

    def test_history_plain_text(self):
        app = self.app
        app.history = [dict(at='10:00', title='记录', body=f'<b>{i}</b>') for i in range(21)]
        app.show_history()
        box = app.root.findChild(QDialog).findChild(QPlainTextEdit)
        self.assertTrue(box.isReadOnly())
        self.assertIn('<b>20</b>', box.toPlainText())
        self.assertNotIn('<b>0</b>', box.toPlainText())
