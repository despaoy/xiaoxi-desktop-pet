"""Windows identity, DPI and native window decoration shared by Tk and Qt."""
import ctypes
import os
from pathlib import Path
import sys

APP_ID = 'XiaoXi.DesktopCompanion'


def clamp_to_work_area(x, y, width, height, area):
    left, top, right, bottom = area
    return max(left, min(x, right - width)), max(top, min(y, bottom - height))


def bubble_position(pet, area, width, height, gap=3):
    left, top, right, bottom = pet
    cx = (left + right) // 2
    above = top - height - gap
    below = above < area[1] and area[3] - bottom > top - area[1]
    x, y = clamp_to_work_area(cx - width // 2, bottom + gap if below else above,
                              width, height, area)
    return x, y, below


def native_window_bounds(hwnd):
    """Physical window and monitor work rectangles, shared by Qt and Tk."""
    if os.name != 'nt' or not hwnd:
        return None
    from ctypes import wintypes
    class MonitorInfo(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT),
                    ('work', wintypes.RECT), ('flags', wintypes.DWORD)]
    user = ctypes.windll.user32
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user.MonitorFromWindow.restype = wintypes.HANDLE
    user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    rect = wintypes.RECT()
    if not user.GetWindowRect(int(hwnd), ctypes.byref(rect)):
        return None
    monitor = MonitorInfo()
    monitor.size = ctypes.sizeof(monitor)
    if not user.GetMonitorInfoW(user.MonitorFromWindow(int(hwnd), 2), ctypes.byref(monitor)):
        return None
    pack = lambda r: (r.left, r.top, r.right, r.bottom)
    return pack(rect), pack(monitor.work)


def initialize():
    """Run before creating a Tk root or QApplication."""
    if os.name != 'nt':
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass


def asset(name):
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
    return root / 'assets' / 'ui' / name


def decorate(window):
    """Use native antialiased corners and a real taskbar icon, without color keys."""
    try:
        window.iconbitmap(str(asset('app-icon.ico')))
    except Exception:
        pass
    if os.name != 'nt':
        return
    def apply():
        try:
            user32 = ctypes.windll.user32
            user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            user32.GetAncestor.restype = ctypes.c_void_p
            hwnd = user32.GetAncestor(window.winfo_id(), 2)
            dwm = ctypes.windll.dwmapi
            dwm.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                                  ctypes.c_void_p, ctypes.c_uint]
            # Windows 11 rounds the actual native surface, including during resize.
            preference = ctypes.c_int(2)
            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(preference), 4)
        except (AttributeError, OSError, RuntimeError):
            pass
    window.after_idle(apply)
