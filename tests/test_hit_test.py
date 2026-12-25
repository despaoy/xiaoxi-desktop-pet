import unittest
from unittest.mock import Mock, patch

from desktop_pet.hit_test import CursorHitTest, _set_transparent, WS_EX_LAYERED, WS_EX_TRANSPARENT


class HitTests(unittest.TestCase):
    def test_style_preserves_other_flags_and_avoids_repeated_writes(self):
        api = Mock()
        initial = WS_EX_LAYERED | 0x88
        api.GetWindowLongW.return_value = initial
        _set_transparent(api, 1, True)
        api.SetWindowLongW.assert_called_once_with(1, -20, initial | WS_EX_TRANSPARENT)
        api.GetWindowLongW.return_value = initial | WS_EX_TRANSPARENT
        _set_transparent(api, 1, True)
        _set_transparent(api, 1, False)
        self.assertEqual(api.SetWindowLongW.call_count, 2)
        api.SetWindowLongW.assert_called_with(1, -20, initial)

    def test_unsupported_window_not_modified(self):
        api = Mock()
        api.GetWindowLongW.return_value = 0x80
        with self.assertRaises(OSError):
            _set_transparent(api, 1, True)
        api.SetWindowLongW.assert_not_called()

    def test_dynamic_alpha_drag_and_recovery_without_mouse_events(self):
        try:
            from PySide6.QtCore import QPoint, QRect, Qt
        except ImportError:
            self.skipTest('Qt not installed')
        probe = CursorHitTest.__new__(CursorHitTest)
        probe.transparent = False
        probe.timer, probe.api, probe.window = Mock(), Mock(), Mock()
        probe.window.isVisible.return_value = True
        probe.window.rect.return_value = QRect(0, 0, 200, 250)
        probe.window.mapFromGlobal.return_value = QPoint(100, 100)
        probe.window.winId.return_value = 10
        with (patch('PySide6.QtGui.QCursor.pos'),
              patch('PySide6.QtGui.QGuiApplication.mouseButtons', return_value=Qt.MouseButton.NoButton) as buttons,
              patch('desktop_pet.hit_test._set_transparent') as setter,
              patch('desktop_pet.hit_test._alpha_at', return_value=0) as alpha):
            probe._poll()
            self.assertTrue(probe.transparent)
            alpha.return_value = 255
            probe._poll()
            self.assertFalse(probe.transparent)
            buttons.return_value = Qt.MouseButton.LeftButton
            alpha.return_value = 0
            probe._poll()
            self.assertFalse(probe.transparent)
            buttons.return_value = Qt.MouseButton.NoButton
            probe._poll()
            self.assertTrue(probe.transparent)
            probe.window.mapFromGlobal.return_value = QPoint(301, 301)
            probe._poll()
            self.assertFalse(probe.transparent)
            self.assertEqual(alpha.call_count, 3)
            probe.window.mapFromGlobal.return_value = QPoint(100, 100)
            probe._poll()
            probe.set_enabled(False)
            setter.assert_called_with(probe.api, 10, False)
            self.assertFalse(probe.transparent)
