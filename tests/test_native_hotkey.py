import ctypes
from ctypes import wintypes
from unittest import TestCase, skipUnless
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from desktop_pet import platform_win as win


class NativeHotkeyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.events = []
        mock = patch.object(win, 'user32', create=True)
        self.user = mock.start()
        self.addCleanup(mock.stop)
        self.user.RegisterHotKey.side_effect = [True, True, False, True, True]
        with patch.object(win, 'IS_WINDOWS', True):
            self.key = win.Hotkey(True)
        self.addCleanup(self.key.close)
        self.key.start(self.events.append)

    def send(self, offset, message=0x0312):
        msg = wintypes.MSG(message=message, wParam=self.key.ID + offset)
        return self.key.nativeEventFilter(b'windows_dispatcher_MSG', ctypes.addressof(msg))

    def test_dispatch_only_registered_keys_after_native_event(self):
        self.assertFalse(self.send(0, 0x0100))
        self.assertFalse(self.send(2))
        self.assertFalse(self.send(5))
        self.assertTrue(self.send(0))
        self.assertTrue(self.send(3))
        self.assertEqual(self.events, [])
        self.qt.processEvents()
        self.assertEqual(self.events, [None, 2])

    def test_close_cancels_pending_callbacks_and_unregisters_once(self):
        self.send(1)
        self.key.close()
        self.key.close()
        self.qt.processEvents()
        self.assertEqual(self.events, [])
        self.assertEqual(self.user.UnregisterHotKey.call_count, 4)

    @skipUnless(win.IS_WINDOWS, 'Windows thread messages only')
    def test_native_thread_delivery(self):
        post = ctypes.windll.user32.PostThreadMessageW
        tid = win.kernel32.GetCurrentThreadId()
        self.assertTrue(post(tid, 0x0312, self.key.ID + 4, 0))
        for _ in range(3):
            self.qt.processEvents()
        self.assertEqual(self.events, [3])
