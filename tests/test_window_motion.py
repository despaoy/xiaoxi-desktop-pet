import os
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtWidgets import QApplication, QWidget
except ModuleNotFoundError:
    raise unittest.SkipTest("Qt desktop runtime required")
from desktop_pet.window_motion import WindowMotion, snap_target


class DesktopMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget()
        self.window.resize(180, 240)
        self.window.move(4, 80)
        self.window.show()
        self.events = []
        self.screen = Mock()
        self.screen.availableGeometry.return_value = QRect(0, 0, 1100, 800)
        self.motion = WindowMotion(self.window, True, self.events.append, Mock())

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.qt.processEvents()

    def test_snap_on_negative_origin_and_taskbar(self):
        area = (-1600, -200, 0, 660)
        self.assertEqual(snap_target(-1594, 427, 180, 240, area), (-1614, 442))
        self.assertEqual(snap_target(-195, -199, 180, 240, area), (-177, -216))
        self.assertEqual(snap_target(-1579, 399, 180, 240, area), (-1579, 399))
        self.assertEqual(snap_target(0, 0, 180, 240, (1, 2, 70, 90)), (-13, -14))

    def test_visible_bounds_include_letterboxing_and_tail(self):
        from desktop_pet.windowing import pet_margins, pet_work_area
        self.assertEqual(pet_margins(416, 556), (33, 39, 7, 52))
        self.assertEqual(pet_margins(182, 249), (14, 22, 3, 22))
        area = (0, 0, 1920, 1040)
        self.assertEqual(pet_work_area(182, 249, area), (-14, -22, 1923, 1062))
        self.assertEqual(snap_target(1738, 791, 182, 249, area), (1741, 791))
        self.assertEqual(snap_target(1741, 813, 182, 249, area), (1741, 813))

    def test_release_reports_only_final_point_and_off_switch(self):
        m = self.motion
        m.release(self.screen)
        m.report_position.assert_not_called()
        m.slide.setCurrentTime(m.slide.duration())
        self.assertEqual(self.window.pos(), QPoint(-14, 80))
        m.report_position.assert_called_once()
        m.update({'snap': False})
        self.window.move(10, 80)
        m.release(self.screen)
        self.assertEqual(self.window.x(), 10)
        self.window.move(2, 80)
        m.update({'snap': True, 'smooth': False})
        m.release(self.screen)
        self.assertEqual(self.window.x(), -14)

    def test_interrupted_fade_cannot_hide_again(self):
        m = self.motion
        m.update({'visible': False})
        m.fade.setCurrentTime(65)
        alpha = self.window.windowOpacity()
        self.assertTrue(0 < alpha < 1)
        m.update({'visible': True})
        self.assertAlmostEqual(self.window.windowOpacity(), alpha, places=2)
        m.fade.setCurrentTime(m.fade.duration())
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.window.windowOpacity(), 1)
        self.assertNotIn(False, self.events)

    def test_manual_hide_survives_fullscreen_and_preference_changes(self):
        m = self.motion
        m.update({'occluded': True})
        m.update({'smooth': False})
        self.assertFalse(self.window.isVisible())
        m.update({'visible': False})
        m.update({'occluded': False})
        self.assertFalse(self.window.isVisible())
        self.assertEqual(self.events, [False])
        m.update({'visible': True})
        self.assertEqual(self.events, [False, True])
        self.assertTrue(self.window.isVisible())
