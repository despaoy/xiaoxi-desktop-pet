"""Synthetic Windows monitor and timer cases. No real windows or user records."""
import unittest
from unittest.mock import Mock, patch

from desktop_pet import platform_win as win
from desktop_pet.app import App


class ForegroundTests(unittest.TestCase):
    def setUp(self):
        self.user = Mock()
        self.user.GetForegroundWindow.return_value = 99
        self.user.IsIconic.return_value = False
        self.user.MonitorFromWindow.return_value = 7
        self.user.GetWindowThreadProcessId.side_effect = lambda h, p: self.fill(p._obj, value=33)
        self.user.GetClassNameW.side_effect = lambda h, buf, n: self.fill(buf, value='Browser')
        self.user.GetMonitorInfoW.side_effect = lambda h, p: self.fill(
            p._obj.monitor, left=-1920, top=0, right=0, bottom=1080)
        self.user.ClientToScreen.side_effect = lambda h, p: self.fill(p._obj, x=-1920, y=0)
        self.user.GetClientRect.side_effect = lambda h, p: self.fill(p._obj, right=1920, bottom=1080)

    @staticmethod
    def fill(obj, **fields):
        for k, v in fields.items():
            setattr(obj, k, v)
        return 1

    def detect(self, own=(1, 2)):
        with patch.object(win, 'IS_WINDOWS', True), patch.object(win, 'user32', self.user, create=True):
            return win.fullscreen_window(42, own)

    def test_external_fullscreen_same_screen_only(self):
        self.assertEqual(self.detect(), 99)
        self.assertIsNone(self.detect((33,)))
        self.user.MonitorFromWindow.side_effect = [7, 8]
        self.assertIsNone(self.detect())
        self.user.GetWindowTextW.assert_not_called()

    def test_desktop_maximized_minimized(self):
        self.user.GetClassNameW.side_effect = lambda h, buf, n: self.fill(buf, value='WorkerW')
        self.assertIsNone(self.detect())
        self.user.GetClassNameW.side_effect = None
        self.user.ClientToScreen.side_effect = lambda h, p: self.fill(p._obj, x=-1920, y=30)
        self.assertIsNone(self.detect())
        self.user.IsIconic.return_value = True
        self.assertIsNone(self.detect())


class FullscreenPolicyTests(unittest.TestCase):
    def setUp(self):
        self.app = app = App.__new__(App)
        app.renderer = Mock(ready=True)
        app.renderer_window_id = 42
        app.qt_hub_host = None
        app.cancel_pet_click = Mock()
        app.close_context_popup = Mock()
        app.leave = Mock()
        app.show_hub = Mock()
        app.scheduler = Mock()
        app.pet_hidden = app.pet_occluded = False
        app._fullscreen_candidate = app._fullscreen_ignored = None
        app._fullscreen_since = 0
        app._sample_fullscreen(99, 1)
        app._sample_fullscreen(99, 1.2)
        app.renderer.state.assert_not_called()
        app._sample_fullscreen(99, 1.5)
        app.renderer.state.assert_called_once_with(occluded=True)

    def test_short_focus_change_and_manual_hide(self):
        app = self.app
        app._sample_fullscreen(None, 2)
        app._sample_fullscreen(99, 2.2)
        self.assertTrue(app.pet_occluded)
        app.set_pet_hidden(True)
        app._sample_fullscreen(None, 3)
        app._sample_fullscreen(None, 4)
        self.assertTrue(app.pet_hidden)
        app.renderer.state.assert_called_with(occluded=False)
        app.show_hub.assert_not_called()

    def test_manual_override_until_exit(self):
        app = self.app
        app.reveal_after_fullscreen()
        app._sample_fullscreen(99, 2)
        self.assertFalse(app.pet_occluded)
        app._sample_fullscreen(None, 3)
        app._sample_fullscreen(None, 4)
        app._sample_fullscreen(99, 5)
        app._sample_fullscreen(99, 6)
        self.assertTrue(app.pet_occluded)

    def test_preference_off_and_pending_reminders(self):
        app = self.app
        app.queue = ['pending']
        app.bubble = None
        app.notifications = Mock()
        app.next_bubble()
        app.notifications.next.assert_not_called()
        app.store = Mock()
        app.store.get.return_value = False
        with patch.object(win, 'fullscreen_window') as detect:
            app.poll_fullscreen()
            detect.assert_not_called()
        self.assertFalse(app.pet_occluded)
        app.scheduler.call_later.assert_called_once_with(0, app.next_bubble)
