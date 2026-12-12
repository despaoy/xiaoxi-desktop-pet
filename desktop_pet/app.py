import argparse
from datetime import datetime
import logging
import os
from pathlib import Path
import queue
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from desktop_pet.storage import Store
from desktop_pet.plugin_api import PluginManager
from desktop_pet import platform_win
from desktop_pet.ui import style, heading, table, buttons, PetArt, safe, BG
from desktop_pet.companion import Dialogue, FrameClock
from desktop_pet.live2d_host import Live2DHost
from desktop_pet.actions import ActionRegistry, CATEGORIES
from desktop_pet.navigation import Navigation
from desktop_pet.services import AppState, NotificationService
from desktop_pet import windowing
from desktop_pet.paths import user_data_home, migrate_legacy_data

BASE = Path(__file__).resolve().parent.parent
if getattr(sys, 'frozen', False):
    BASE = Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent))
    APP_HOME = Path(sys.executable).resolve().parent
else:
    APP_HOME = BASE
DATA_HOME = user_data_home() if getattr(sys, 'frozen', False) else APP_HOME / 'data'


class App(Navigation):
    @property
    def focused(self):
        return self.state.focused if hasattr(self, 'state') else getattr(self, '_focused', False)

    @focused.setter
    def focused(self, value):
        if hasattr(self, 'state'):
            self.state.set_focused(value)
        else:
            self._focused = bool(value)

    def __init__(self, data_dir=None, smoke=False, live2d=False,
                 live2d_no_sandbox=False, background=False):
        self.live2d = None
        self.store = Store(data_dir or DATA_HOME)
        self.smoke = smoke
        self.root = tk.Tk()
        self.root.title('小汐桌宠')
        try:
            icon = BASE / 'assets/ui/app-icon.ico'
            if icon.exists():
                self.root.iconbitmap(default=str(icon))
        except tk.TclError:
            pass
        self.root.withdraw()
        style(self.root)
        self.state = AppState(self.store)
        self.actions, self.tabs = [], {}
        self.registry = ActionRegistry(lambda owner: owner in self.plugins.plugins)
        self.init_navigation()
        self.background = bool(background and not smoke)
        if self.background:
            self.pet_hidden = True
        self.tray = None
        self.show_event = None
        self.show_thread = None
        self.exit_event = None
        self.exit_thread = None
        self.show_stop = threading.Event()
        self.show_requests = queue.Queue()
        self.panel = None
        self.bubble = None
        self.notifications = NotificationService(self.store, self.state)
        self.queue = self.notifications.queue
        self.history = self.notifications.history
        self.hotkey = platform_win.Hotkey(self.store.get('navigation.favorite_hotkeys', False)) if not smoke else None
        self.plugins = PluginManager(self, BASE / 'plugins')
        self.plugins.load()
        self.sprite = None
        self.live2d_mode = bool(live2d and not smoke)
        self.live2d_no_sandbox = bool(live2d_no_sandbox)
        try:
            self.live2d_scale = min(1.25, max(0.5, float(self.store.get('live2d.scale', 0.8))))
        except (TypeError, ValueError):
            self.live2d_scale = 0.8
        self.live2d_failure = None
        self.live2d_stage = '未启动'
        language = self.store.directory/'language-zh-CN.json'
        if not language.exists():
            language = BASE/'assets/language/zh-CN.json'
        try:
            self.dialogue = Dialogue(language)
        except Exception:
            logging.exception('Invalid custom language; using defaults')
            self.dialogue = Dialogue(BASE/'assets/language/zh-CN.json')
        if not self.live2d_mode and not smoke and 'companion' in self.plugins.plugins:
            try:
                from desktop_pet.smooth_motion import SmoothPlayer
            except ImportError as exc:
                raise RuntimeError('图片形象依赖缺失：请确认 .runtime 与 requirements-motion.txt；'
                                   '如需 Live2D，请使用“启动Live2D桌宠.cmd”。') from exc
            self.sprite = SmoothPlayer(self.root,BASE/'assets/characters/silver-dragon/character.json')
        if self.live2d_mode:
            self.pet_width, self.pet_height = self.live2d_size()
        elif self.sprite:
            self.pet_width, self.pet_height = 330, 345
        else:
            self.pet_width, self.pet_height = 180, 202
        self.tick_count = 0
        self.dragging = False
        self.pet = tk.Toplevel(self.root)
        self.pet.title('小汐 · 桌面伙伴')
        self.pet.overrideredirect(True)
        self.pet.attributes('-topmost', True)
        self.transparent = '#F4F6FB'
        self.pet.configure(bg=self.transparent)
        if platform_win.IS_WINDOWS:
            self.pet.attributes('-transparentcolor', self.transparent)
        self.canvas = tk.Canvas(self.pet, width=self.pet_width, height=self.pet_height, bg=self.transparent, highlightthickness=0)
        self.canvas.pack()
        self.art = PetArt(self.canvas)
        self.custom_image = None
        self.load_skin()
        x, y = self.store.get('pet_position', [self.root.winfo_screenwidth()-240, self.root.winfo_screenheight()-300])
        if self.live2d_mode and not self.store.get('live2d.tight_window', False):
            # Old renderer window was 330x345 with transparent margins. Keep the
            # visible character's bottom centre when switching to a tight window.
            old_scale = min((330 - 18) / 1086.0, (345 - 20) / 1448.0) * self.live2d_scale
            old_center = 330 / 2 + (557 - 543) * old_scale
            old_bottom = 341 - 38 * old_scale
            x += round(old_center - self.pet_width / 2)
            y += round(old_bottom - self.pet_height)
            self.store.set('live2d.tight_window', True)
        self.move_pet(x,y)
        if self.live2d_mode:
            # Live2D is the only appearance; keep the Tk pet hidden instead of
            # letting the old image canvas act as a visible fallback.
            self.pet.withdraw()
            self.start_live2d()
        elif self.background:
            self.pet.withdraw()
        self.canvas.bind('<ButtonPress-1>', self.press)
        self.canvas.bind('<B1-Motion>', self.drag)
        self.canvas.bind('<ButtonRelease-1>', self.release)
        self.canvas.bind('<Button-3>', self.menu)
        self.canvas.bind('<Enter>', self.hover)
        self.canvas.bind('<Leave>', self.leave)
        self.tooltip = None
        self.hover_job = None
        if not self.live2d_mode:
            self.animate()
        if not smoke:
            self.root.after(1000, self.tick)
            self.root.after(100, self.poll_hotkey)
            self.root.after(1500,lambda:self.react('greeting'))
        if getattr(sys, 'frozen', False) and not smoke:
            updater = APP_HOME.parent.parent / 'update-desktop.ps1'
            if updater.is_file():
                import subprocess
                subprocess.Popen(['powershell.exe', '-NoProfile', '-NonInteractive',
                                  '-ExecutionPolicy', 'Bypass', '-File', str(updater), '-Auto'],
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        self.start_show_listener()
        self.start_tray()
        if not self.store.get('welcomed', False):
            if not self.background:
                self.show_hub()
            self.store.set('welcomed', True)

    def resource(self, relative):
        return BASE / relative

    def start_show_listener(self):
        if self.smoke:
            return
        self.show_event = platform_win.create_show_event()
        if not self.show_event:
            logging.warning('Show event unavailable; second launch cannot reveal the app')
            return
        self.show_thread = threading.Thread(
            target=platform_win.wait_show_event,
            args=(self.show_event, self.show_stop,
                  lambda: self.show_requests.put(True)),
            daemon=True)
        self.show_thread.start()
        self.exit_event = platform_win.create_show_event(platform_win.EXIT_EVENT_NAME)
        if self.exit_event:
            self.exit_thread = threading.Thread(
                target=platform_win.wait_show_event,
                args=(self.exit_event, self.show_stop, lambda: self.show_requests.put('exit')),
                daemon=True)
            self.exit_thread.start()
        self.root.after(250, self.poll_show_requests)

    def poll_show_requests(self):
        requested = False
        while True:
            try:
                command = self.show_requests.get_nowait()
                if command == 'exit':
                    self.close()
                    return
                requested = True
            except queue.Empty:
                break
        if requested and self.root.winfo_exists():
            logging.info('Show requested by a second launch')
            self.set_pet_hidden(False)
            self.show_hub()
        try:
            self.root.after(250, self.poll_show_requests)
        except Exception:
            pass

    def start_tray(self):
        if self.smoke:
            return
        try:
            from desktop_pet.tray import Tray
            self.tray = Tray(self)
            self.root.after(250, self.tray.poll)
            self.root.after(1500, self.verify_tray)
            if self.background:
                self.root.after(1800, lambda: self.tray and self.tray.notify(
                    '小汐在后台运行；双击桌面快捷方式即可显示角色和小屋。'))
        except Exception:
            logging.exception('Tray unavailable')
            self.tray = None
            if self.background:
                self.background = False
                self.root.after(300, lambda: (self.set_pet_hidden(False), self.show_hub()))

    def verify_tray(self):
        visible = bool(self.tray and self.tray.icon.visible)
        logging.info('System tray visible=%s', visible)
        if not visible and self.background:
            self.background = False
            self.set_pet_hidden(False)
            self.show_hub()

    def load_skin(self):
        path = self.store.get('skin_path')
        if path:
            try:
                image = tk.PhotoImage(file=path)
                factor = max(1, (max(image.width(),image.height()) + 179)//180)
                self.custom_image = image.subsample(factor)
            except Exception:
                logging.exception('Skin load failed; using original')
                self.custom_image = None

    def live2d_size(self):
        scale = (325.0 / 1448.0) * self.live2d_scale
        return max(80, round(1014 * scale)), max(80, round(1387 * scale))

    def move_pet(self, x,y):
        x = max(0, min(int(x), self.root.winfo_screenwidth()-self.pet_width))
        y = max(0, min(int(y), self.root.winfo_screenheight()-self.pet_height))
        self.pet_x, self.pet_y = x, y
        self.pet.geometry(f'{self.pet_width}x{self.pet_height}+{x}+{y}')

    def visual_top(self):
        return self.pet_y

    def press(self, event):
        self.origin = (event.x_root,event.y_root,self.pet_x,self.pet_y)
        self.dragging = False
        self.leave()

    def drag(self, event):
        ox,oy,x,y = self.origin
        if abs(event.x_root-ox)+abs(event.y_root-oy)>5:
            self.dragging = True
            self.cancel_pet_click()
            self.move_pet(x+event.x_root-ox,y+event.y_root-oy)

    def release(self, event):
        if self.dragging:
            self.store.set('pet_position', [self.pet_x,self.pet_y])
            self.react('drag')
        else:
            self.pet_click()

    def animate(self):
        if not hasattr(self,'animation_clock'):
            self.animation_clock=FrameClock()
        self.tick_count += 1
        if self.custom_image:
            self.canvas.delete('all')
            self.canvas.create_image(90,90,image=self.custom_image)
            self.canvas.create_text(90,190,text='小汐 · 点击打开',fill='#60708E',font=('Microsoft YaHei UI',9))
        elif self.sprite:
            self.canvas.delete('all')
            self.canvas.create_image(self.pet_width//2,160,image=self.sprite.image(self.focused))
            self.canvas.create_text(self.pet_width//2,self.pet_height-13,text='小汐 · 专注陪伴' if self.focused else '小汐 · 点击打开',fill='#60708E',font=('Microsoft YaHei UI',9))
        else:
            self.art.draw(8 if self.focused else self.tick_count, self.focused, self.store.get('accent','#778EE3'))
        self.root.after(self.animation_clock.delay(), self.animate)

    def start_live2d(self):
        """Start the renderer; never substitute the old Tk sprite on failure."""
        self.close_live2d_failure()
        self.live2d_stage = '启动渲染进程'
        try:
            self.live2d = Live2DHost((self.pet_x, self.pet_y),
                                     disable_sandbox=self.live2d_no_sandbox,
                                     size=(self.pet_width, self.pet_height),
                                     visible=not self.pet_hidden)
        except Exception as exc:
            self.live2d = None
            self.live2d_failed(self.live2d_stage, f'{type(exc).__name__}: {exc}',
                               traceback.format_exc())
            return
        if self.live2d_no_sandbox:
            logging.warning('Live2D compatibility mode: Chromium sandbox disabled '
                            '(local pages only)')
        logging.info('Live2D renderer starting: pid=%s position=%s,%s',
                     self.live2d.process.pid, self.pet_x, self.pet_y)
        self.root.after(100, self.poll_live2d)

    def poll_live2d(self):
        from types import SimpleNamespace
        host = self.live2d
        if host is None:
            return
        for event in host.events():
            name = event.get('event')
            if 'hwnd' in event:
                self.live2d_window_id = int(event['hwnd'])
            if 'x' in event and 'y' in event:
                # Hidden Tk pet remains the anchor for existing plugin bubbles.
                self.pet_x, self.pet_y = int(event['x']), int(event['y'])
                self.pet.geometry(f'+{self.pet_x}+{self.pet_y}')
            if name == 'loading':
                self.live2d_stage = event.get('stage', '加载中')
                logging.info('Live2D stage: %s', self.live2d_stage)
            elif name == 'loaded':
                if not event.get('ok'):
                    self.live2d_failed('页面加载',
                        'QWebEngine 页面加载失败（loadFinished=false）。渲染端无法启动，'
                        '请确认 review/live2d 资源完整，并查看日志。')
                    return
                logging.info('Live2D page loaded')
            elif name == 'console':
                text = f"{event.get('message', '')} ({event.get('source', '')}:{event.get('line', '?')})"
                if event.get('level') == 2:
                    logging.error('Live2D console error: %s', text)
                elif event.get('level') == 1:
                    logging.warning('Live2D console warning: %s', text)
            elif name == 'ready':
                host.ready = True
                self.live2d_stage = '运行中'
                self.pet.withdraw()
                self.close_live2d_failure()
                logging.info('Live2D ready: model V%s, renderer PID %s, scale %.2f',
                             event.get('modelVersion', '?'), host.process.pid, self.live2d_scale)
            elif name == 'click':
                self.pet_click()
            elif name == 'action_started':
                plugin = self.plugins.plugins.get('companion')
                if plugin and hasattr(plugin, 'playback_started'):
                    plugin.playback_started(event['action'])
            elif name == 'menu':
                self.menu(SimpleNamespace(x_root=self.root.winfo_pointerx(),
                                          y_root=self.root.winfo_pointery()))
            elif name == 'hover':
                self.hover(None)
            elif name == 'leave':
                self.leave()
            elif name == 'moved':
                self.cancel_pet_click()
                self.store.set('pet_position', [self.pet_x, self.pet_y])
            elif name == 'error':
                detail = event.get('traceback') or event.get('message') or '未知错误'
                logging.error('Live2D renderer error:\n%s', detail)
                self.live2d_failed(event.get('stage') or self.live2d_stage,
                                   event.get('message') or '渲染端报告错误', detail)
                return
        if not host.ready and time.monotonic() - host.started > 45:
            self.live2d_failed(self.live2d_stage,
                f'渲染进程 45 秒内未就绪（最后阶段：{self.live2d_stage}）。'
                '常见原因是 Qt WebEngine 初始化失败、模型文件缺失或 WebChannel 连接失败。')
            return
        if not host.process.is_alive():
            code = host.process.exitcode
            self.live2d_failed('渲染进程退出',
                f'渲染进程已退出（exit code {code if code is not None else "未知"}），形象无法显示。')
            return
        host.state(**self.live2d_context())
        self.root.after(100, self.poll_live2d)

    def live2d_context(self):
        # Only whether our own input has focus is shared, never typed content.
        try:
            widget = self.root.focus_get()
            editing = bool(widget and widget.winfo_class() in
                           ('Entry', 'TEntry', 'Text', 'TCombobox', 'Spinbox', 'TSpinbox'))
        except (tk.TclError, KeyError):
            editing = False
        return dict(focused=self.focused, preferences=self.store.get('pet.behavior', {}),
                    scale=self.live2d_scale, visible=not self.pet_hidden,
                    dnd=self.store.get('dnd', False),
                    speechEnabled=self.store.get('companion.speech', True),
                    notificationBusy=bool(self.bubble or self.queue),
                    editing=editing or bool(getattr(self, 'qt_hub_editing', False)),
                    actionLines=self.dialogue.data.get('actions', {}))

    def handle_tray(self, action):
        if action == 'toggle':
            self.set_pet_hidden(not self.pet_hidden)
        elif action == 'hub':
            self.show_hub()
        elif action == 'startup':
            self.set_startup_enabled(not platform_win.startup_enabled())
        elif action == 'exit':
            self.close()

    def set_startup_enabled(self, enabled):
        try:
            platform_win.set_startup(bool(enabled), background=self.live2d_mode)
        except Exception as exc:
            logging.exception('Startup registration failed')
            messagebox.showerror('开机自启', f'{type(exc).__name__}: {exc}', parent=self.root)
            return False
        if hasattr(self, 'startup_var'):
            self.startup_var.set(bool(enabled))
        logging.info('Startup registration set to %s', bool(enabled))
        return True

    def live2d_failed(self, stage, message, detail=''):
        """Close the renderer and show the real error; never restore the Tk pet."""
        host, self.live2d = self.live2d, None
        if host is not None:
            try:
                host.close()
            except Exception:
                logging.exception('Live2D host cleanup failed')
        self.live2d_stage = '失败'
        logging.error('Live2D failed [%s] %s\n%s', stage, message, detail)
        self.pet.withdraw()
        self.show_live2d_failure(stage, message, detail)

    def show_live2d_failure(self, stage, message, detail):
        stage_label = {
            'imports': '加载依赖', 'application': '初始化 Qt', 'server': '启动本地服务',
            'webview': '创建渲染视图', 'page': '加载页面', 'waiting-ready': '等待模型就绪',
            'chromium': 'Chromium 渲染进程', '页面脚本': '页面脚本',
            '启动渲染进程': '启动渲染进程'}.get(stage, stage)
        if self.live2d_failure is not None and self.live2d_failure.winfo_exists():
            self.failure_stage.config(text='失败阶段：' + stage_label)
            self.failure_message.config(text=message)
            self.failure_detail.configure(state='normal')
            self.failure_detail.delete('1.0', 'end')
            self.failure_detail.insert('1.0', detail or '')
            self.failure_detail.configure(state='disabled')
            self.live2d_failure.deiconify()
            self.live2d_failure.lift()
            return
        win = self.live2d_failure = tk.Toplevel(self.root)
        win.title('Live2D 形象加载失败')
        win.configure(bg='#F4F6FB')
        win.geometry('640x430')
        win.minsize(520, 360)
        win.attributes('-topmost', True)
        win.protocol('WM_DELETE_WINDOW', self.close)
        body = ttk.Frame(win, padding=20)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text='Live2D 形象加载失败',
                  font=('Microsoft YaHei UI', 16, 'bold')).pack(anchor='w')
        ttk.Label(body,
                  text='程序不会再回退到旧形象。请按失败阶段排查，或点击“重试加载”。',
                  style='Muted.TLabel', wraplength=590).pack(anchor='w', pady=(6, 12))
        self.failure_stage = ttk.Label(body, text='失败阶段：' + stage_label,
                                       font=('Microsoft YaHei UI', 10, 'bold'))
        self.failure_stage.pack(anchor='w')
        self.failure_message = ttk.Label(body, text=message, foreground='#B23A48',
                                         wraplength=590)
        self.failure_message.pack(anchor='w', pady=(4, 8))
        if stage == 'chromium':
            hint = ('已关闭 Chromium 沙箱仍失败，请查看下方详情和日志。'
                    if self.live2d_no_sandbox else
                    '受限或远程会话中 Chromium 沙箱可能无法初始化。'
                    '可用“兼容模式重试”关闭沙箱；页面仍只来自本机，但这是明确的安全取舍。')
            ttk.Label(body, text=hint, style='Muted.TLabel',
                      wraplength=590).pack(anchor='w', pady=(0, 8))
        box = ttk.Frame(body)
        box.pack(fill='both', expand=True)
        self.failure_detail = tk.Text(box, height=8, wrap='word',
                                      font=('Consolas', 9), bg='white',
                                      relief='solid', borderwidth=1)
        scroll = ttk.Scrollbar(box, orient='vertical', command=self.failure_detail.yview)
        self.failure_detail.configure(yscrollcommand=scroll.set)
        self.failure_detail.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.failure_detail.insert('1.0', detail or '')
        self.failure_detail.configure(state='disabled')
        ttk.Label(body, text='完整日志：' + str(self.store.directory/'app.log'),
                  style='Muted.TLabel', wraplength=590).pack(anchor='w', pady=(8, 0))
        row = ttk.Frame(body)
        row.pack(fill='x', pady=10)
        ttk.Button(row, text='重试加载', style='Accent.TButton',
                   command=self.retry_live2d).pack(side='left')
        if stage == 'chromium' and not self.live2d_no_sandbox:
            ttk.Button(row, text='兼容模式重试',
                       command=self.retry_live2d_no_sandbox).pack(side='left', padx=8)
        ttk.Button(row, text='打开日志',
                   command=lambda: platform_win.open_target(self.store.directory/'app.log')).pack(side='left', padx=8)
        ttk.Button(row, text='退出程序', command=self.close).pack(side='right')
        win.update_idletasks()
        x = max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)
        y = max(0, (win.winfo_screenheight() - win.winfo_reqheight()) // 2)
        win.geometry(f'+{x}+{y}')
        win.focus_force()

    def retry_live2d(self):
        # Let the button callback return before its window is destroyed.
        self.root.after_idle(self.start_live2d)

    def retry_live2d_no_sandbox(self):
        self.live2d_no_sandbox = True
        logging.warning('User selected Live2D compatibility mode: Chromium sandbox disabled')
        self.root.after_idle(self.start_live2d)

    def close_live2d_failure(self):
        win, self.live2d_failure = self.live2d_failure, None
        if win is not None and win.winfo_exists():
            win.destroy()

    def react(self,event,force=False):
        if 'companion' not in self.plugins.plugins:
            return
        if self.live2d_mode and not (self.live2d and self.live2d.ready):
            return
        entry = self.dialogue.data['events'].get(event)
        if not entry:
            return
        if self.sprite and (force or not self.focused or event not in ('click','drag','greeting')):
            self.sprite.play(entry['action'])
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

    def hover(self, event):
        self.hover_job = self.root.after(650,self.show_tooltip)

    def leave(self, event=None):
        if self.hover_job:
            self.root.after_cancel(self.hover_job)
            self.hover_job = None
        if getattr(self,'tooltip',None):
            self.tooltip.destroy()
            self.tooltip = None

    def show_tooltip(self):
        self.hover_job = None
        minutes = int(self.store.usage_total(datetime.now().date().isoformat()) // 60)
        self.tooltip = tk.Toplevel(self.root)
        self.draw_usage_bubble(self.tooltip, minutes)
        self.tooltip.bind('<Button-1>', lambda e: self.show_panel('usage'))

    def draw_usage_bubble(self, window, minutes):
        import tkinter.font as tkfont
        window.withdraw()
        window.overrideredirect(True)
        window.attributes('-topmost', True)
        key = '#01fe02' if platform_win.IS_WINDOWS else '#fffaf5'
        if platform_win.IS_WINDOWS:
            window.attributes('-transparentcolor', key)
        font = tkfont.Font(root=window, family='Microsoft YaHei UI', size=11)
        label = f'已用 {minutes} 分钟'
        pad = max(10, font.metrics('linespace') // 2)
        width = font.measure(label) + 4 * pad
        height = font.metrics('linespace') + 2 * pad
        tail = pad
        cx = self.pet_x + self.pet_width // 2
        top = self.visual_top()
        below = top < height + tail + 3
        x = max(0, min(cx - width // 2, self.root.winfo_screenwidth() - width))
        y = top + self.pet_height if below else top - height - tail
        y = max(0, min(y, self.root.winfo_screenheight() - height - tail))
        tip = max(2 * pad, min(width - 2 * pad, cx - x))
        c = tk.Canvas(window, width=width, height=height+tail, bg=key, highlightthickness=0)
        c.pack()
        # Draw at high resolution so small corners and the pointer remain smooth.
        from PIL import Image, ImageDraw, ImageTk
        factor = 4
        im = Image.new('RGBA', (width*factor, (height+tail)*factor))
        dr = ImageDraw.Draw(im)
        for offset, color in [(2, '#d8cce2'), (0, '#aa94b6'), (-1, '#fffaf5')]:
            inset = 3 if offset == -1 else 2
            a = tail if below else 0
            dy = max(0, offset)
            box = (inset*factor,(a+inset+dy)*factor,(width-inset)*factor,(a+height-inset+dy)*factor)
            dr.rounded_rectangle(box, radius=pad*factor, fill=color)
            edge = a+inset+3 if below else a+height-inset-3
            point = 2 if below else height+tail-3
            dr.polygon([(int(xx*factor),int(yy*factor)) for xx,yy in
                        [(tip-pad+inset,edge+dy),(tip,point+dy+(1 if below else -1)*(inset-2)),(tip+pad-inset,edge+dy)]],fill=color)
        im = im.resize((width,height+tail),Image.Resampling.LANCZOS)
        if platform_win.IS_WINDOWS:
            # Tk color-key transparency cannot display partial alpha on Windows.
            im.putalpha(im.getchannel('A').point(lambda value: 255 if value >= 128 else 0))
        c.art = ImageTk.PhotoImage(im,master=c)
        c.create_image(0,0,anchor='nw',image=c.art)
        c.create_text(width/2,(tail if below else 0)+height/2,text=label,font=font,fill='#523f5e')
        c.label_font = font
        window.geometry(f'+{x}+{y}')
        window.deiconify()

    def show_panel(self, tab=None):
        """Keep existing plugin/menu callers on the single home window."""
        return self.show_hub(tab)

    def command(self):
        text = self.command_entry.get().strip()
        if not text:
            return
        result = self.plugins.command(text)
        self.command_status.config(text=result)
        if not result.startswith(('未完成','暂时')):
            self.command_entry.delete(0,'end')

    def set_live2d_scale(self, value):
        value = min(1.25, max(0.5, float(value)))
        old_w, old_h = self.pet_width, self.pet_height
        self.live2d_scale = value
        self.store.set('live2d.scale', value)
        new_w, new_h = self.live2d_size()
        new_x = max(0, min(self.pet_x + (old_w - new_w) // 2, self.root.winfo_screenwidth() - new_w))
        new_y = max(0, min(self.pet_y + old_h - new_h, self.root.winfo_screenheight() - new_h))
        self.pet_width, self.pet_height = new_w, new_h
        self.pet_x, self.pet_y = new_x, new_y
        self.pet.geometry(f'{new_w}x{new_h}+{new_x}+{new_y}')
        if self.live2d:
            self.live2d.resize((new_w, new_h), (new_x, new_y))
        self.store.set('pet_position', [new_x, new_y])
        logging.info('Live2D scale set to %.2f, window %sx%s', value, new_w, new_h)

    def toggle_dnd(self):
        value = not self.state.dnd
        self.notifications.set_dnd(value)
        if value and self.bubble:
            self.bubble.destroy()
            self.bubble = None
            if self.live2d and self.live2d.ready:
                self.live2d.state(notificationBusy=False, speechMs=0)
        messagebox.showinfo('免打扰','已开启：提醒仅进入通知记录。' if value else '已关闭：到期提醒将显示气泡。',parent=self.panel or self.pet)

    def show_history(self):
        text = '\n\n'.join(f"{x['at']} · {x['title']}\n{x['body']}" for x in self.history[-20:]) or '暂无通知'
        window = tk.Toplevel(self.root)
        window.title('最近通知')
        box = tk.Text(window,width=66,height=24,font=('Microsoft YaHei UI',10),wrap='word')
        box.pack(fill='both',expand=True,padx=12,pady=12)
        box.insert('1.0',text)
        box.configure(state='disabled')

    def notify(self,title,body,actions=None,character_event=True):
        if character_event and 'companion' in self.plugins.plugins:
            event = {'休息一下吧':'break','应用使用提醒':'limit','到时间了':'reminder',
                     '专注开始':'focus_start','专注计时结束':'focus_end','休息结束':'break_end'}.get(title)
            if event:
                entry = self.dialogue.data['events'].get(event)
                if self.sprite and entry and not self.store.get('dnd',False):
                    self.sprite.play(entry['action'])
                if self.store.get('companion.speech',True):
                    line = self.dialogue.choose(event,force=True)
                    if line:
                        body = line+'\n'+body
        if self.notifications.publish(title, body, actions):
            self.next_bubble()

    def next_bubble(self):
        if self.bubble or not self.queue:
            return
        notification = self.notifications.next()
        if notification is None:
            return
        title,body,actions = notification
        if self.live2d and self.live2d.ready:
            self.live2d.state(notificationBusy=True, speechMs=min(6500, max(1600, len(body) * 110)))
        bubble = tk.Toplevel(self.root)
        self.bubble = bubble
        bubble.overrideredirect(True)
        bubble.attributes('-topmost',True)
        def close(callback=None):
            if self.bubble is bubble:
                self.bubble = None
                bubble.destroy()
                if self.live2d and self.live2d.ready:
                    self.live2d.state(notificationBusy=bool(self.queue), speechMs=0)
                if callback:
                    safe(self.pet,callback)
                self.root.after(200,self.next_bubble)
        if title == '应用使用提醒' and not actions:
            import re
            match = re.search(r'今日已使用 (\d+) 分钟。$', body)
            if match:
                self.draw_usage_bubble(bubble, int(match.group(1)))
                bubble.bind('<Button-1>', lambda e: close())
                bubble.after(6500, close)
                return
        body_frame = ttk.Frame(bubble,padding=15)
        body_frame.pack(fill='both',expand=True)
        ttk.Label(body_frame,text=title,font=('Microsoft YaHei UI',12,'bold')).pack(anchor='w')
        ttk.Label(body_frame,text=body,wraplength=280).pack(anchor='w',pady=8)
        row = ttk.Frame(body_frame)
        row.pack(fill='x')
        for label,callback in actions or []:
            ttk.Button(row,text=label,command=lambda cb=callback:close(cb)).pack(side='left',padx=2)
        ttk.Button(row,text='关闭',command=close).pack(side='right')
        x = max(0,min(self.pet_x-140,self.root.winfo_screenwidth()-330))
        y = max(0,self.visual_top()-170)
        bubble.geometry(f'320x165+{x}+{y}')
        self.root.after(6500 if title=='小汐' else 20000,close)

    def tick(self):
        self.plugins.call('tick',datetime.now())
        self.refresh_navigation()
        self.root.after(1000,self.tick)

    def poll_hotkey(self):
        if self.hotkey and self.hotkey.poll():
            self.show_hub()
        if self.hotkey:
            slot = self.hotkey.poll_favorite()
            ids = self.favorite_ids()
            if slot is not None and slot < len(ids):
                self.invoke_action(ids[slot])
        self.root.after(100,self.poll_hotkey)

    def close(self):
        host = getattr(self, 'qt_hub_host', None)
        if host is not None:
            host.close()
            self.qt_hub_host = None
        self.show_stop.set()
        if self.exit_thread:
            self.exit_thread.join(timeout=0.5)
            self.exit_thread = None
        if self.exit_event:
            platform_win.close_show_event(self.exit_event)
            self.exit_event = None
        if self.show_thread:
            self.show_thread.join(timeout=0.5)
            self.show_thread = None
        if self.show_event:
            platform_win.close_show_event(self.show_event)
            self.show_event = None
        if self.tray:
            self.tray.stop()
            self.tray = None
        if self.live2d:
            self.live2d.close()
            self.live2d = None
        self.plugins.call('shutdown')
        self.store.set('pet_position',[self.pet_x,self.pet_y])
        if self.hotkey:
            self.hotkey.close()
        for job in self.root.tk.call('after', 'info'):
            # Leave callback commands owned by child widgets for their normal
            # destroy cleanup; cancelling them through root deletes them twice.
            self.root.tk.call('after', 'cancel', job)
        self.root.update_idletasks()
        self.store.close()
        self.root.destroy()


def main():
    windowing.initialize()
    parser = argparse.ArgumentParser()
    parser.add_argument('--smoke',action='store_true')
    parser.add_argument('--data-dir')
    parser.add_argument('--quit', action='store_true', help='保存并关闭运行中的小汐，供更新程序使用')
    parser.add_argument('--check-runtime', help=argparse.SUPPRESS)
    frozen = bool(getattr(sys, 'frozen', False))
    parser.add_argument('--live2d', action='store_true', default=frozen,
                        help='使用真实 Live2D 透明窗口（试用）')
    parser.add_argument('--live2d-no-sandbox', action='store_true', default=frozen,
                        help='兼容模式：关闭 Chromium 沙箱（仅加载本机页面）')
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
    if args.background and not args.live2d:
        parser.error('--background 需要 --live2d（托盘由渲染进程提供）')
    directory = Path(args.data_dir) if args.data_dir else DATA_HOME
    directory.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(filename=directory/'app.log',level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',encoding='utf-8')
    mutex = None
    try:
        if not args.smoke:
            mutex = platform_win.acquire_instance()
            if platform_win.IS_WINDOWS and mutex is None:
                if platform_win.request_show():
                    logging.info('Existing instance asked to show; exiting second launch')
                    return
                raise RuntimeError('桌宠已经在运行，请双击桌面快捷方式或按 Ctrl+Alt+P 打开面板。')
        if frozen and not args.data_dir:
            migrated = migrate_legacy_data(directory, [APP_HOME / 'data', APP_HOME.parent.parent / 'data'])
            if migrated:
                logging.info('Migrated legacy user data from %s', migrated)
        app = App(directory,args.smoke,live2d=args.live2d,
                  live2d_no_sandbox=args.live2d_no_sandbox,
                  background=args.background)
        if args.home:
            app.show_hub()
        if args.smoke:
            for category in CATEGORIES:
                app.show_panel(category)
                app.root.update()
            app.root.update()
            expected = {'usage','shortcuts','productivity','settings'}
            assert expected.issubset(app.tabs), app.tabs
            if 'companion' in app.plugins.plugins:
                assert 'companion' in app.tabs
                if app.sprite:
                    assert len(app.sprite.frames)>=16
                app.react('success',force=True)
            assert all(r['status']=='运行中' for r in app.plugins.records), app.plugins.records
            app.show_usage_dashboard()
            for view in ('screen', 'all'):
                app.usage_dashboard.scope.set(view)
                app.usage_dashboard.refresh()
                app.root.update()
            app.hub.hide()
            app.plugins.call('tick',datetime.now())
            app.notify('测试提醒','通知组件能够正常创建。')
            app.root.update()
            print('SMOKE OK: tabs, plugins, native Tk windows, notification')
            app.close()
        else:
            app.root.mainloop()
    except Exception as exc:
        logging.exception('Application error')
        if args.smoke:
            raise
        messagebox.showerror('小汐桌宠 启动失败',
            f'{type(exc).__name__}: {exc}\n\n详细日志：{directory / "app.log"}')
    finally:
        if mutex:
            platform_win.kernel32.CloseHandle(mutex)


if __name__ == '__main__':
    main()
