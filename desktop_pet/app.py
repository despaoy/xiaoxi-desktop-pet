import argparse
from datetime import datetime
import logging
import os
from pathlib import Path
import queue
import sqlite3
import sys
import threading
import time
import traceback
from types import SimpleNamespace

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget, QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox

from desktop_pet.core.scheduler import Scheduler
from desktop_pet.popups import PopupMixin, NOTIFICATION_EVENTS
from desktop_pet.core.storage import Store
from desktop_pet.usage_views import own_process_ids
from desktop_pet.services.workbench import Workbench
from desktop_pet.core.plugin_api import PluginManager
from desktop_pet import platform_win
from desktop_pet.companion import Dialogue
from desktop_pet.webp_host import WebPHost
from desktop_pet.core.actions import ActionRegistry
from desktop_pet.navigation import Navigation
from desktop_pet.services import AppState, NotificationService
from desktop_pet import windowing
from desktop_pet.paths import user_data_home, migrate_legacy_data, repository_updater

BASE = Path(__file__).resolve().parent.parent
if getattr(sys, 'frozen', False):
    BASE = Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent))
    APP_HOME = Path(sys.executable).resolve().parent
else:
    APP_HOME = BASE
DATA_HOME = user_data_home() if getattr(sys, 'frozen', False) else APP_HOME / 'data'


class App(Navigation, PopupMixin):
    @property
    def focused(self):
        return self.state.focused

    @focused.setter
    def focused(self, value):
        self.state.set_focused(value)

    def __init__(self, data_dir=None, smoke=False, background=False):
        self.renderer = None
        self.pet_occluded = False
        self._fullscreen_candidate = self._fullscreen_ignored = None
        self._fullscreen_since = 0.0
        self.store = Store(data_dir or DATA_HOME)
        self.smoke = smoke
        self.closing = False
        self.qt = QApplication.instance() or QApplication([])
        self.qt.setQuitOnLastWindowClosed(False)
        self.qt.setWindowIcon(QIcon(str(BASE / 'assets/ui/app-icon.ico')))
        self.root = QWidget()
        self.root.setWindowTitle('小汐桌宠')
        self.scheduler = Scheduler(self.root)
        self.state = AppState(self.store)
        self.registry = ActionRegistry(lambda owner: owner in self.plugins.plugins)
        self.events = self.registry.events
        self.events.subscribe('character', self.react)
        self.init_navigation()
        self.background = bool(background and not smoke)
        if self.background:
            self.pet_hidden = True
        self.tray = None
        self.instance_listeners = []
        self.show_stop = threading.Event()
        self.show_requests = queue.Queue()
        self.bubble = None
        self.notifications = NotificationService(self.store, self.state)
        self.queue = self.notifications.queue
        self.history = self.notifications.history
        self.hotkey = platform_win.Hotkey(self.store.get('navigation.favorite_hotkeys', False)) if not smoke else None
        self.plugins = PluginManager(self, BASE / 'plugins')
        self.plugins.load()
        self.renderer_mode = not smoke
        try:
            self.renderer_scale = min(1.25, max(0.5, float(self.store.get('live2d.scale', 0.8))))
        except (TypeError, ValueError):
            self.renderer_scale = 0.8
        self.renderer_failure = None
        self.renderer_stage = '未启动'
        language = self.store.directory/'language-zh-CN.json'
        if not language.exists():
            language = BASE/'assets/language/zh-CN.json'
        try:
            self.dialogue = Dialogue(language)
        except Exception:
            logging.exception('Invalid custom language; using defaults')
            self.dialogue = Dialogue(BASE/'assets/language/zh-CN.json')
        self.pet_width, self.pet_height = self.renderer_size(self.renderer_scale)
        self.workbench = Workbench(self)
        area = self.qt.primaryScreen().availableGeometry()
        x, y = self.store.get('pet_position', [area.right()-239, area.bottom()-299])
        if self.renderer_mode and not self.store.get('live2d.tight_window', False):
            # Old renderer window was 330x345 with transparent margins. Keep the
            # visible character's bottom centre when switching to a tight window.
            old_scale = min((330 - 18) / 1086.0, (345 - 20) / 1448.0) * self.renderer_scale
            old_center = 330 / 2 + (557 - 543) * old_scale
            old_bottom = 341 - 38 * old_scale
            x += round(old_center - self.pet_width / 2)
            y += round(old_bottom - self.pet_height)
            self.store.set('live2d.tight_window', True)
        self.pet_x, self.pet_y = int(x), int(y)
        self.tooltip = None
        self.hover_job = None
        if self.renderer_mode and not self.pet_hidden:
            self.start_renderer()
        elif self.background:
            logging.info('Background startup: WebP deferred until first show')
        if not smoke:
            self.qt.aboutToQuit.connect(lambda: self.close(quitting=True))
            self.scheduler.every(1000, self.tick)
            self.scheduler.every(400, self.poll_fullscreen)
            self.hotkey.start(self.on_hotkey)
            self.scheduler.call_later(1500, self.react, 'greeting')
        if getattr(sys, 'frozen', False) and not smoke:
            try:
                updater = repository_updater(APP_HOME)
                if updater:
                    import subprocess
                    subprocess.Popen(['powershell.exe', '-NoProfile', '-NonInteractive',
                                      '-ExecutionPolicy', 'Bypass', '-File', str(updater), '-Auto'],
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError:
                logging.exception('Could not start the update check')
        self.start_show_listener()
        self.start_tray()

    def resource(self, relative):
        return BASE / relative

    def start_show_listener(self):
        if self.smoke:
            return
        for command, name in [('show', platform_win.SHOW_EVENT_NAME),
                              ('home', platform_win.HOME_EVENT_NAME),
                              ('exit', platform_win.EXIT_EVENT_NAME)]:
            handle = platform_win.create_show_event(name)
            if not handle:
                logging.warning('Instance event unavailable: %s', command)
                continue
            worker = threading.Thread(target=platform_win.wait_show_event,
                args=(handle, self.show_stop, lambda cmd=command: self.show_requests.put(cmd)),
                daemon=True)
            worker.start()
            self.instance_listeners.append((worker, handle))
        self.scheduler.every(250, self.poll_show_requests)

    def poll_show_requests(self):
        requested = open_home = False
        while True:
            try:
                command = self.show_requests.get_nowait()
                if command == 'exit':
                    self.close()
                    return
                requested = True
                open_home |= command == "home"
            except queue.Empty:
                break
        if requested and not getattr(self, 'closing', False):
            logging.info('Show requested by a second launch')
            self.set_pet_hidden(False)
            if open_home:
                self.show_hub()

    def start_tray(self):
        if self.smoke:
            return
        try:
            from desktop_pet.tray import Tray
            self.tray = Tray(self)
            self.scheduler.call_later(1500, self.verify_tray)
        except Exception:
            logging.exception('Tray unavailable')
            self.tray = None
            if self.background:
                self.scheduler.call_later(300, lambda: self.set_pet_hidden(False))

    def verify_tray(self):
        visible = bool(self.tray and self.tray.visible)
        logging.info('System tray visible=%s', visible)
        if not visible and self.background:
            self.set_pet_hidden(False)

    @staticmethod
    def renderer_size(scale):
        # Visible WebP bounds in logical desktop pixels.
        unit = (325.0 / 1448.0) * scale
        return max(80, round(1014 * unit)), max(80, round(1387 * unit))

    def start_renderer(self):
        self.close_renderer_failure()
        self.renderer_stage = '加载 WebP 动画'
        try:
            self.renderer = WebPHost((self.pet_x, self.pet_y),
                                     on_event=self.on_renderer_event,
                                     size=(self.pet_width, self.pet_height),
                                     visible=not self.pet_hidden)
        except Exception as exc:
            self.renderer = None
            self.renderer_failed(self.renderer_stage, f'{type(exc).__name__}: {exc}',
                               traceback.format_exc())
            return

    def on_renderer_event(self, event):
        host = self.renderer
        if host is None or getattr(self, 'closing', False):
            return
        name = event.get('event')
        if 'hwnd' in event:
            self.renderer_window_id = int(event['hwnd'])
        if 'x' in event and 'y' in event:
            self.pet_x, self.pet_y = int(event['x']), int(event['y'])
        if name in ('press', 'click', 'menu', 'hover', 'drag_start', 'pet_drop', 'pet_flick', 'nod', 'workbench', 'grow', 'shrink') and (
                self.pet_hidden or getattr(self, 'pet_occluded', False)):
            return
        if name == 'ready':
            host.ready = True
            host.state(dragMode=self.store.get('pet.drag_mode', 'free'),
                       visible=not self.pet_hidden,
                       occluded=getattr(self, 'pet_occluded', False),
                       snap=self.store.get('pet.snap', True),
                       smooth=self.store.get('pet.smooth', True),
                       passthrough=self.store.get('pet.passthrough', True))
            if getattr(self, 'custom', None):
                self.custom.sync_renderer()
            if getattr(host, 'pending_clip', None):
                host.state(clip=host.pending_clip)
                host.pending_clip = None
            self.renderer_stage = '运行中'
            self.close_renderer_failure()
            logging.info('WebP ready: renderer PID %s, scale %.2f', os.getpid(), self.renderer_scale)
        elif name in ('pet_drop', 'pet_flick'):
            self.gesture_response(name)
        elif name == 'drag_start':
            self.cancel_pet_click()
            self.close_context_popup()
            self.leave()
        elif name == 'press':
            self.pet_press()
        elif name in ('workbench', 'nod', 'grow', 'shrink', 'dismiss'):
            self.pet_shortcut(name)
        elif name == 'click':
            self.pet_click()
        elif name == 'action_started':
            plugin = self.plugins.plugins.get('companion')
            if plugin and hasattr(plugin, 'playback_started'):
                plugin.playback_started(event['action'])
        elif name == 'menu':
            self.menu(SimpleNamespace(x_root=event['x_root'], y_root=event['y_root']))
        elif name == 'hover':
            self.hover(None)
        elif name == 'leave':
            self.pointer_left_pet()
        elif name == 'moved':
            self.cancel_pet_click()
            self.store.set('pet_position', [self.pet_x, self.pet_y])
        elif name == 'error':
            detail = event.get('traceback') or event.get('message') or '未知错误'
            logging.error('WebP renderer error:\n%s', detail)
            self.renderer_failed(event.get('stage') or self.renderer_stage,
                               event.get('message') or '渲染端报告错误', detail)
            return

    def reveal_after_fullscreen(self):
        # Explicit user actions override this particular full-screen session.
        self._fullscreen_ignored = getattr(self, '_fullscreen_candidate', None)
        self._set_occluded(False)

    def _set_occluded(self, value):
        if getattr(self, 'pet_occluded', False) == value:
            return
        self.pet_occluded = value
        if getattr(self, 'tray', None):
            self.tray.refresh()
        if value:
            self.cancel_pet_click()
            self.close_context_popup()
            self.leave()
        if getattr(self, 'renderer', None):
            self.renderer.state(occluded=value)
        if not value and getattr(self, 'queue', None):
            self.scheduler.call_later(0, self.next_bubble)

    def _sample_fullscreen(self, hwnd, now):
        if hwnd != self._fullscreen_candidate:
            self._fullscreen_candidate = hwnd
            self._fullscreen_since = now
            return
        # Brief focus changes (e.g. a volume overlay) should not flash the pet.
        if now - self._fullscreen_since < (0.35 if hwnd else 0.7):
            return
        if hwnd != self._fullscreen_ignored:
            self._fullscreen_ignored = None
        self._set_occluded(bool(hwnd and hwnd != self._fullscreen_ignored))

    def poll_fullscreen(self):
        try:
            window_id = getattr(self, 'renderer_window_id', None)
            if not (self.renderer and self.renderer.ready and window_id):
                return
            if self.pet_hidden and not self.pet_occluded:
                return
            if not self.store.get('pet.fullscreen', True):
                self._fullscreen_candidate = self._fullscreen_ignored = None
                self._set_occluded(False)
                return
            hwnd = platform_win.fullscreen_window(window_id, own_process_ids(self))
            self._sample_fullscreen(hwnd, time.monotonic())
        except OSError:
            logging.exception('Unable to query foreground window')
            self._set_occluded(False)

    def renderer_context(self):
        editing = isinstance(QApplication.focusWidget(), (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))
        return dict(focused=self.focused, preferences=self.store.get('pet.behavior', {}),
                    scale=self.renderer_scale, visible=not (self.pet_hidden or getattr(self, 'pet_occluded', False)),
                    dnd=self.store.get('dnd', False),
                    speechEnabled=self.store.get('companion.speech', True),
                    notificationBusy=bool(self.bubble or self.queue),
                    editing=editing or bool(getattr(self, 'qt_hub_editing', False)),
                    actionLines=self.dialogue.data.get('actions', {}))

    def handle_tray(self, action):
        if action == 'toggle':
            self.toggle_pet_visibility()
        elif action == 'recall':
            self.recall_pet()
        elif action == 'hub':
            self.show_hub()
        elif action == 'startup':
            current = platform_win.startup_enabled()
            if current is None:
                QMessageBox.critical(self.root, '开机自启', '无法读取开机启动状态，未进行更改。')
                return
            self.set_startup_enabled(not current)
        elif action == 'exit':
            self.close()

    def set_startup_enabled(self, enabled):
        try:
            platform_win.set_startup(bool(enabled))
        except Exception as exc:
            logging.exception('Startup registration failed')
            QMessageBox.critical(self.root, '开机自启', f'{type(exc).__name__}: {exc}')
            return False
        if self.tray:
            self.tray.refresh()
        logging.info('Startup registration set to %s', bool(enabled))
        return True

    def renderer_failed(self, stage, message, detail=''):
        host, self.renderer = self.renderer, None
        if host is not None:
            try:
                host.close()
            except Exception:
                logging.exception('WebP host cleanup failed')
        self.renderer_stage = '失败'
        logging.error('WebP failed [%s] %s\n%s', stage, message, detail)
        self.show_renderer_failure(stage, message, detail)

    def character_response(self, event):
        respond = getattr(self.plugins.plugins.get('companion'), 'respond', None)
        if respond:
            try:
                respond(event)
            except Exception:
                logging.exception('Companion response failed: %s', event)

    motion_event = character_response

    def play_custom(self, key):
        return self.workbench.rules.play(key)

    def react(self,event,force=False):
        if 'companion' not in self.plugins.plugins:
            return
        if self.renderer_mode and not (self.renderer and self.renderer.ready):
            return
        if event == 'success' and not force:
            self.character_response(event)
        entry = self.dialogue.data['events'].get(event)
        if not entry:
            return
        if not force and (self.focused or self.bubble or self.queue or getattr(self, 'qt_hub_editing', False) or
                          self.store.get('dnd',False) or not self.store.get('companion.speech',True)):
            return
        line = self.dialogue.choose(event,force)
        if line:
            self.notify('小汐',line,character_event=False)

    def menu(self, event):
        self.cancel_pet_click()
        self.leave()
        self.toggle_context_popup(event.x_root, event.y_root)

    def tick(self):
        now = datetime.now()
        self.workbench.tick(now)
        self.plugins.call('tick', now)
        self.refresh_navigation()

    def on_hotkey(self, slot):
        if slot is None:
            self.show_hub()
            return
        ids = self.favorite_ids()
        if 0 <= slot < len(ids):
            self.invoke_action(ids[slot])

    def close(self, *, quitting=False):
        if self.closing:
            return
        self.closing = True
        # Keep the tray and event loop available until pending writes succeed.
        try:
            self.store.flush_usage()
            self.store.set('pet_position', [self.pet_x, self.pet_y])
        except (sqlite3.Error, OSError):
            logging.exception('Could not save state before exit')
            if not quitting:
                try:
                    QMessageBox.warning(self.root, '暂时无法退出', '保存失败，应用仍在运行。请检查磁盘空间或数据库占用后再试。')
                finally:
                    self.closing = False
                return
        self.close_context_popup()
        self.leave()
        self.dismiss_bubble()
        self.close_renderer_failure()
        self.scheduler.close()
        host = getattr(self, 'qt_hub_host', None)
        if host is not None:
            host.close()
            self.qt_hub_host = None
        self.show_stop.set()
        for worker, handle in self.instance_listeners:
            worker.join(timeout=0.5)
            platform_win.close_show_event(handle)
        self.instance_listeners.clear()
        if self.tray:
            self.tray.close()
            self.tray = None
        if self.renderer:
            self.renderer.close()
            self.renderer = None
        if getattr(self, 'workbench', None):
            self.workbench.close()
        self.plugins.call('shutdown')
        if self.hotkey:
            self.hotkey.close()
        try:
            self.store.close()
        except (sqlite3.Error, OSError):
            logging.exception('Database unavailable during shutdown')
        self.root.deleteLater()
        if not self.smoke and not quitting:
            self.qt.quit()


def prepare_runtime_directory(data_dir):
    # Windows login can start the executable in System32.
    directory = Path(data_dir).resolve() if data_dir else DATA_HOME
    if getattr(sys, 'frozen', False):
        os.chdir(APP_HOME)
    return directory


def main():
    windowing.initialize()
    parser = argparse.ArgumentParser()
    parser.add_argument('--smoke',action='store_true')
    parser.add_argument('--data-dir')
    parser.add_argument('--quit', action='store_true', help='保存并关闭运行中的小汐，供更新程序使用')
    parser.add_argument('--check-runtime', help=argparse.SUPPRESS)
    frozen = bool(getattr(sys, 'frozen', False))
    # Older source installs may still pass this flag at login.
    parser.add_argument('--webp-no-sandbox', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--home', action='store_true', help='启动时显示功能小屋')
    parser.add_argument('--background', action='store_true',
                        help='后台启动：只显示托盘，不显示角色')
    args = parser.parse_args()
    if args.check_runtime:
        from desktop_pet.diagnostics import check_runtime
        raise SystemExit(0 if check_runtime(args.check_runtime) else 1)
    if args.quit:
        platform_win.request_exit()
        return
    directory = prepare_runtime_directory(args.data_dir)
    directory.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(filename=directory/'app.log',level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',encoding='utf-8')
    mutex = None
    try:
        if not args.smoke:
            mutex = platform_win.acquire_instance()
            if platform_win.IS_WINDOWS and mutex is None:
                if args.background and not args.home:
                    return
                event = platform_win.HOME_EVENT_NAME if args.home else platform_win.SHOW_EVENT_NAME
                if platform_win.request_show(name=event):
                    logging.info('Existing instance asked to show; exiting second launch')
                    return
                raise RuntimeError('桌宠已经在运行，请双击桌面快捷方式或按 Ctrl+Alt+P 打开面板。')
        if frozen and not args.data_dir:
            migrated = migrate_legacy_data(directory, [APP_HOME / 'data', APP_HOME.parent.parent / 'data'])
            if migrated:
                logging.info('Migrated legacy user data from %s', migrated)
        app = App(directory, args.smoke, background=args.background)
        if args.smoke:
            from desktop_pet.hub_backend import HubBackend
            assert all(r['status'] == '运行中' for r in app.plugins.records), app.plugins.records
            snapshot = HubBackend(app).snapshot()
            assert snapshot['usage']['error'] is None
            app.close()
            print('SMOKE OK: plugins, hub snapshot')
        else:
            if args.home:
                app.show_hub()
            app.qt.exec()
    except Exception as exc:
        logging.exception('Application error')
        if args.smoke:
            raise
        qt = QApplication.instance() or QApplication([])
        QMessageBox.critical(None, '小汐桌宠 启动失败',
            f'{type(exc).__name__}: {exc}\n\n详细日志：{directory / "app.log"}')
    finally:
        if mutex:
            platform_win.kernel32.CloseHandle(mutex)


if __name__ == '__main__':
    main()
