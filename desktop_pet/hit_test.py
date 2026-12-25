"""Windows click-through for transparent pixels of the current WebP frame."""
import ctypes
import logging
import sys

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
WS_EX_LAYERED = 0x80000


def _set_transparent(api, hwnd, enabled):
    # Styles are 32-bit even on x64. Never overwrite Qt's other extended flags.
    style = api.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if not (style & WS_EX_LAYERED):
        if enabled:
            raise OSError('The character window does not support layered hit testing')
        return
    desired = style | WS_EX_TRANSPARENT if enabled else style & ~WS_EX_TRANSPARENT
    if desired != style and not api.SetWindowLongW(hwnd, GWL_EXSTYLE, desired):
        # Zero cannot be the previous style since WS_EX_LAYERED was set.
        raise ctypes.WinError(ctypes.get_last_error())


def _alpha_at(window, point):
    from PySide6.QtCore import QRect
    # QWidget.grab takes logical coordinates. Inspect only our own view, never
    # the screen behind it. A logical pixel can cover several physical pixels.
    image = window.grab(QRect(point.x(), point.y(), 1, 1)).toImage()
    if image.isNull() or not image.hasAlphaChannel():
        return 255
    return max(image.pixelColor(x, y).alpha()
               for x in range(image.width()) for y in range(image.height()))


class CursorHitTest:
    """Poll independently of widget events, which stop during click-through."""

    def __init__(self, window):
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QGuiApplication
        self.window = window
        self.transparent = False
        self.timer = QTimer(window)
        self.timer.timeout.connect(self._poll)
        self.api = None
        if sys.platform == 'win32' and QGuiApplication.platformName() == 'windows':
            from ctypes import wintypes
            self.api = ctypes.WinDLL('user32', use_last_error=True)
            self.api.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            self.api.GetWindowLongW.restype = wintypes.LONG
            self.api.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
            self.api.SetWindowLongW.restype = wintypes.LONG
            self.set_enabled(True)

    def set_enabled(self, enabled):
        if self.api is None:
            return
        if enabled:
            if not self.timer.isActive():
                self.timer.start(16)
        else:
            self.timer.stop()
            self._apply(False)

    def _apply(self, transparent):
        if transparent != self.transparent:
            _set_transparent(self.api, int(self.window.winId()), transparent)
            self.transparent = transparent

    def _poll(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QCursor, QGuiApplication
        try:
            interval = 200
            transparent = False
            if self.window.isVisible():
                point = self.window.mapFromGlobal(QCursor.pos())
                box = self.window.rect()
                interval = 16 if box.adjusted(-64, -64, 64, 64).contains(point) else 60
                # Do not relinquish the mouse between press and release, even
                # when an animation moves a transparent pixel under the cursor.
                if box.contains(point) and QGuiApplication.mouseButtons() == Qt.MouseButton.NoButton:
                    transparent = _alpha_at(self.window, point) < 12
            self._apply(transparent)
            if self.timer.interval() != interval:
                self.timer.setInterval(interval)
        except Exception:
            self.timer.stop()
            logging.exception('Click-through failed, restoring character input')
            self._apply(False)
