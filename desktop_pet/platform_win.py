"""Narrow Windows integration. Never records window titles or keystrokes."""
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QTimer

IS_WINDOWS = os.name == 'nt'
STARTUP_NAME = 'XiaoXi'
STARTUP_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
if IS_WINDOWS:
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.SwitchDesktop.argtypes = [wintypes.HANDLE]
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    kernel32.GetTickCount.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT),
                ('work', wintypes.RECT), ('flags', wintypes.DWORD)]


def fullscreen_window(pet_hwnd, own_pids):
    """Return the foreground HWND only when its client covers the pet's monitor.

    Client bounds exclude maximized frames and title bars. Both rectangles
    are obtained under the same DPI context; no window titles are read.
    """
    if not IS_WINDOWS or not pet_hwnd:
        return None
    hwnd = user32.GetForegroundWindow()
    if not hwnd or hwnd == pet_hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None
    pid = wintypes.DWORD()
    if not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) or pid.value in own_pids:
        return None
    kind = ctypes.create_unicode_buffer(128)
    if not user32.GetClassNameW(hwnd, kind, len(kind)):
        return None
    if kind.value in {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'}:
        return None
    monitor = user32.MonitorFromWindow(pet_hwnd, 0)
    if not monitor or monitor != user32.MonitorFromWindow(hwnd, 0):
        return None
    info = _MonitorInfo()
    info.size = ctypes.sizeof(info)
    client = wintypes.RECT()
    origin = wintypes.POINT()
    if not (user32.GetMonitorInfoW(monitor, ctypes.byref(info))
            and user32.GetClientRect(hwnd, ctypes.byref(client))
            and user32.ClientToScreen(hwnd, ctypes.byref(origin))):
        return None
    screen = info.monitor
    if (origin.x <= screen.left + 1 and origin.y <= screen.top + 1 and
            origin.x + client.right >= screen.right - 1 and
            origin.y + client.bottom >= screen.bottom - 1):
        return hwnd
    return None


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    path: str
    name: str
    title: str


def foreground_app_info():
    """Return the foreground process, without persisting the window title."""
    if not IS_WINDOWS:
        return None
    return _window_app_info(user32.GetForegroundWindow())


def _window_app_info(hwnd):
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        path = buffer.value
        name = Path(path).name
        if name.lower() in {'lockapp.exe', 'logonui.exe'}:
            return None
        length = min(1024, max(0, user32.GetWindowTextLengthW(hwnd)))
        title_buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buffer, length + 1)
        return ProcessInfo(pid.value, path, name, title_buffer.value)
    finally:
        kernel32.CloseHandle(handle)


def visible_app_infos():
    """Main application windows on the current desktop, never a process list.

    Titles are transient identity hints only. Minimized, cloaked, owned utility
    windows and background processes are excluded before reading app identity.
    """
    if not IS_WINDOWS:
        return []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    try:
        dwm = ctypes.WinDLL('dwmapi')
        dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                             ctypes.c_void_p, wintypes.DWORD]
    except OSError:
        dwm = None
    found = []
    def visit(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            owner = user32.GetWindow(hwnd, 4)
            if (owner and user32.IsWindowVisible(owner)) or user32.GetWindowLongW(hwnd, -20) & 0x80:
                return True
            class_name = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, class_name, len(class_name))
            if class_name.value in {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'}:
                return True
            rect = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            if rect.right - rect.left < 80 or rect.bottom - rect.top < 60:
                return True
            cloaked = wintypes.DWORD()
            if dwm and dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4) == 0 and cloaked.value:
                return True
            info = _window_app_info(hwnd)
            if info and info.title:
                found.append(info)
        except (OSError, ValueError):
            pass
        return True
    callback = callback_type(visit)
    user32.EnumWindows(callback, 0)
    return found


def foreground_app():
    info = foreground_app_info()
    return info.name if info else None


def startup_command(background=False):
    """Command stored in HKCU Run. Packaged builds need no Python."""
    if getattr(sys, 'frozen', False):
        parts = [str(Path(sys.executable).resolve())]
    else:
        python = Path(sys.executable).resolve()
        if python.name.lower() == 'python.exe':
            windowed = python.with_name('pythonw.exe')
            if windowed.exists():
                python = windowed
        parts = [str(python), str(Path(__file__).resolve().parent.parent / 'run.py')]
    if background:
        parts.append('--background')
    return subprocess.list2cmdline(parts)


def startup_enabled():
    if not IS_WINDOWS:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY) as key:
            winreg.QueryValueEx(key, STARTUP_NAME)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return None  # Cannot read the registry. Never treat this as disabled.


def set_startup(enabled, background=False):
    if not IS_WINDOWS:
        return False
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, STARTUP_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, STARTUP_NAME, 0, winreg.REG_SZ,
                              startup_command(background))
        else:
            try:
                winreg.DeleteValue(key, STARTUP_NAME)
            except FileNotFoundError:
                pass
    return bool(enabled)


def idle_seconds():
    if not IS_WINDOWS:
        return 0
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 999999
    return ((kernel32.GetTickCount() - info.dwTime) & 0xffffffff) / 1000


def unlocked():
    if not IS_WINDOWS:
        return True
    handle = user32.OpenInputDesktop(0, False, 0x0100)
    if not handle:
        return False
    try:
        return bool(user32.SwitchDesktop(handle))
    finally:
        user32.CloseDesktop(handle)


def system_action(action):
    if not IS_WINDOWS:
        raise RuntimeError('此操作需要 Windows')
    if action == 'lock':
        if not user32.LockWorkStation():
            raise OSError('锁屏失败')
        return
    key = {'volume_up': 0xAF, 'volume_down': 0xAE, 'mute': 0xAD}[action]
    user32.keybd_event(key, 0, 0, 0)
    user32.keybd_event(key, 0, 2, 0)


def open_target(target):
    target = str(target).strip()
    if target.lower().startswith(('https://', 'http://')):
        if not webbrowser.open(target):
            raise RuntimeError('无法打开浏览器')
        return
    path = Path(os.path.expandvars(os.path.expanduser(target)))
    if not path.exists():
        raise FileNotFoundError('路径不存在：' + str(path))
    if IS_WINDOWS:
        os.startfile(str(path))
    else:
        subprocess.Popen(['xdg-open', str(path)])


class Hotkey(QAbstractNativeEventFilter):
    """Registered hotkey only; no keyboard hook or input capture."""
    ID = 0xB041
    # MOD_NOREPEAT | MOD_CONTROL | MOD_ALT (0x0004 would register Shift).
    MODIFIERS = 0x4000 | 0x0002 | 0x0001

    def __init__(self, favorite_hotkeys=False):
        super().__init__()
        self.favorite_hotkeys = favorite_hotkeys
        self.favorite_registered = []
        self.registered = False
        self._callback = None
        if not IS_WINDOWS:
            return
        self.registered = bool(user32.RegisterHotKey(None, self.ID, self.MODIFIERS, 0x50))
        if favorite_hotkeys:
            for slot in range(4):
                if user32.RegisterHotKey(None, self.ID + slot + 1, self.MODIFIERS, 0x31 + slot):
                    self.favorite_registered.append(slot)

    def start(self, callback):
        """Attach on the registering GUI thread. None opens home, 0–3 select favorites."""
        if not (self.registered or self.favorite_registered):
            return
        if self._callback is None:
            QCoreApplication.instance().installNativeEventFilter(self)
        self._callback = callback

    def nativeEventFilter(self, event_type, message):
        # RegisterHotKey(NULL, ...) posts a thread message, not a widget event.
        if event_type not in (b'windows_generic_MSG', b'windows_dispatcher_MSG') or self._callback is None:
            return False
        msg = wintypes.MSG.from_address(int(message))
        if msg.hWnd or msg.message != 0x0312:  # WM_HOTKEY
            return False
        slot = msg.wParam - self.ID - 1
        if slot == -1 and self.registered:
            slot = None
        elif slot not in self.favorite_registered:
            return False
        # Defer UI operations until Qt has finished dispatching this message.
        QTimer.singleShot(0, lambda: self._callback and self._callback(slot))
        return True

    def close(self):
        if self._callback is not None:
            self._callback = None
            QCoreApplication.instance().removeNativeEventFilter(self)
        if self.registered:
            user32.UnregisterHotKey(None, self.ID)
            self.registered = False
        for slot in self.favorite_registered:
            user32.UnregisterHotKey(None, self.ID + slot + 1)
        self.favorite_registered.clear()


def acquire_instance():
    if not IS_WINDOWS:
        return None
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    handle = kernel32.CreateMutexW(None, False, 'Local\\MioDesktopCompanion-v1')
    if ctypes.get_last_error() == 183:
        kernel32.CloseHandle(handle)
        return None
    return handle


HOME_EVENT_NAME = r'Local\XiaoXi.Home-v1'
SHOW_EVENT_NAME = r'Local\MioDesktopCompanion.Show-v1'
EXIT_EVENT_NAME = r'Local\MioDesktopCompanion.Exit-v1'
EVENT_MODIFY_STATE = 0x0002
WAIT_OBJECT_0 = 0


def create_show_event(name=SHOW_EVENT_NAME):
    """Create the auto-reset event used to wake an already running instance."""
    if not IS_WINDOWS:
        return None
    kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL,
                                      wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    handle = kernel32.CreateEventW(None, False, False, name)
    return handle or None


def request_show(timeout=3.0, name=SHOW_EVENT_NAME):
    """Signal the running instance to perform the requested operation."""
    if not IS_WINDOWS:
        return False
    kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenEventW.restype = wintypes.HANDLE
    deadline = time.monotonic() + max(0.2, float(timeout))
    while time.monotonic() < deadline:
        handle = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, name)
        if handle:
            try:
                kernel32.SetEvent(handle)
                return True
            finally:
                kernel32.CloseHandle(handle)
        time.sleep(0.05)
    return False


def request_exit():
    return request_show(timeout=0.3, name=EXIT_EVENT_NAME)


def wait_show_event(handle, stop_event, callback):
    if not handle or not IS_WINDOWS:
        return
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    while not stop_event.is_set():
        result = kernel32.WaitForSingleObject(handle, 250)
        if result == WAIT_OBJECT_0 and not stop_event.is_set():
            callback()


def close_show_event(handle):
    if handle and IS_WINDOWS:
        kernel32.CloseHandle(handle)
