import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop_pet.webp_host import WebPHost
from desktop_pet.windowing import pet_work_area


class NativeInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.events = []
        self.host = WebPHost((100, 100), on_event=self.events.append)
        self.addCleanup(self.host.close)
        self.window = self.host.widget
        self.host.state(smooth=False, snap=False)
        self.events.clear()

    def names(self):
        return [item['event'] for item in self.events]

    def test_clicks(self):
        w = self.window
        QTest.mouseClick(w, Qt.LeftButton)
        QTest.mouseDClick(w, Qt.LeftButton)
        QTest.mouseRelease(w, Qt.LeftButton)
        QTest.mouseClick(w, Qt.MiddleButton)
        QTest.mouseClick(w, Qt.LeftButton, Qt.ControlModifier)
        self.assertEqual([n for n in self.names() if n not in ('press', 'leave', 'hover', 'ready')],
                         ['click', 'click', 'nod', 'workbench'])

    def test_menu_dismiss_latched_on_press(self):
        point = QPoint(40, 50)
        w = self.window
        QTest.mouseClick(w, Qt.RightButton, pos=point)
        root = w.mapToGlobal(point)
        self.assertIn(dict(event='menu', x_root=root.x(), y_root=root.y()), self.events)
        self.host.state(menuOpen=True)
        QTest.mousePress(w, Qt.RightButton)
        self.host.state(menuOpen=False)
        QTest.mouseRelease(w, Qt.RightButton)
        self.assertEqual(self.names().count('menu'), 1)
        self.assertIn('dismiss', self.names())

    def test_drag_filter_cancel_and_drop(self):
        w = self.window
        self.host.state(dragMode='shift')
        point = QPoint(15, 20)
        shift = QPoint(23, 12)
        QTest.mousePress(w, Qt.LeftButton, pos=point)
        QTest.mouseRelease(w, Qt.LeftButton, pos=point + shift)
        self.assertNotIn('click', self.names())
        self.assertNotIn('drag_start', self.names())
        old = w.pos()
        QTest.mousePress(w, Qt.LeftButton, Qt.ShiftModifier, point)
        local = point + shift
        move = QMouseEvent(QEvent.MouseMove, local, w.mapToGlobal(local), Qt.NoButton,
                           Qt.LeftButton, Qt.ShiftModifier)
        self.app.sendEvent(w, move)
        self.assertEqual(w.pos(), old + shift)
        self.app.sendEvent(w, QEvent(QEvent.UngrabMouse))
        QTest.mouseRelease(w, Qt.LeftButton, pos=point)
        self.assertNotIn('pet_drop', self.names())
        self.assertIn('moved', self.names())
        self.host.state(dragMode='free')
        QTest.mousePress(w, Qt.LeftButton, pos=point)
        QTest.mouseRelease(w, Qt.LeftButton, pos=local)
        self.assertEqual(w.pos(), old + shift * 2)
        self.assertEqual(self.names().count('drag_start'), 2)
        self.assertEqual(self.names().count('pet_drop'), 1)

    def test_ctrl_wheel_accumulates_one_direction(self):
        def wheel(delta, at, ctrl=True):
            event = QWheelEvent(QPoint(), QPoint(), QPoint(), QPoint(0, delta), Qt.NoButton,
                                Qt.ControlModifier if ctrl else Qt.NoModifier, Qt.NoScrollPhase, False)
            event.setTimestamp(at)
            self.app.sendEvent(self.window, event)

        wheel(120, 1, False)
        wheel(-40, 2)
        wheel(-40, 400)
        wheel(40, 420)
        wheel(40, 440)
        wheel(-120, 500)
        self.host.state(menuOpen=True)
        wheel(-120, 550)
        self.assertEqual(self.names(), ['grow', 'shrink'])

    def test_resize_stays_attached_to_screen(self):
        w = self.window
        bounds = w.screen().availableGeometry()
        area = (bounds.left(), bounds.top(), bounds.right()+1, bounds.bottom()+1)
        left, top, _, _ = pet_work_area(w.width(), w.height(), area)
        w.move(left, top)
        self.host.resize((250, 260), (50, 80))
        self.assertEqual(w.pos(), QPoint(*pet_work_area(250, 260, area)[:2]))
        self.assertIn('moved', self.names())

    def test_recall_hidden_pet_without_activation(self):
        self.host.close()
        self.events.clear()
        self.host = WebPHost((-50000, -50000), visible=False, on_event=self.events.append)
        w = self.host.widget
        self.assertFalse(w.isVisible())
        self.host.state(visible=True, recall=True, smooth=False)
        self.assertTrue(w.isVisible())
        self.assertTrue(w.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertTrue(w.screen().availableGeometry().contains(w.geometry().center()))
        self.assertIn(dict(event='moved', x=w.x(), y=w.y()), self.events)

    def test_occlusion_and_shutdown(self):
        self.host.state(occluded=True)
        self.host.state(visible=True, clip='invalid')
        self.assertFalse(self.window.isVisible())
        self.assertNotIn('error', self.names())
        self.host.state(occluded=False)
        self.assertTrue(self.window.isVisible())
        self.host.close()
        self.events.clear()
        self.host.state(visible=True, clip='invalid')
        QTest.qWait(30)
        self.assertEqual(self.events, [])
