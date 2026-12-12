"""Temporary, passive Windows click observer for an open popup only."""
import ctypes
from ctypes import wintypes
import os
import logging
import queue
import threading


class PopupClicks:
    def __init__(self):
        self.events = queue.Queue(maxsize=32)
        self.stopped = threading.Event()
        self.error = None
        self.ready = threading.Event()
        self.thread = None
        if os.name == 'nt':
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def close(self):
        self.stopped.set()

    def drain(self):
        while True:
            try:
                yield self.events.get_nowait()
            except queue.Empty:
                return

    def _run(self):
        user = ctypes.WinDLL('user32', use_last_error=True)
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int,
                                          wintypes.WPARAM, wintypes.LPARAM)

        class MouseData(ctypes.Structure):
            _fields_ = [('point', wintypes.POINT), ('data', wintypes.DWORD),
                        ('flags', wintypes.DWORD), ('time', wintypes.DWORD),
                        ('extra', ctypes.c_size_t)]

        user.SetWindowsHookExW.argtypes = [ctypes.c_int, callback_type, wintypes.HINSTANCE, wintypes.DWORD]
        user.SetWindowsHookExW.restype = wintypes.HANDLE
        user.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user.CallNextHookEx.restype = ctypes.c_ssize_t
        user.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]

        @callback_type
        def callback(code, message, data):
            if code >= 0 and message == 0x0201 and not self.stopped.is_set():
                point = ctypes.cast(data, ctypes.POINTER(MouseData)).contents.point
                try:
                    self.events.put_nowait((point.x, point.y))
                except queue.Full:
                    pass
            return user.CallNextHookEx(None, code, message, data)

        hook = user.SetWindowsHookExW(14, callback, None, 0)
        if not hook:
            self.error = ctypes.get_last_error()
            logging.getLogger(__name__).warning('Popup click observer failed: Windows error %s', self.error)
            self.ready.set()
            return
        self.ready.set()
        try:
            message = wintypes.MSG()
            while not self.stopped.is_set():
                while user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    user.TranslateMessage(ctypes.byref(message))
                    user.DispatchMessageW(ctypes.byref(message))
                self.stopped.wait(0.01)
        finally:
            user.UnhookWindowsHookEx(hook)
