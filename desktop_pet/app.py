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
from tkinter import ttk, messagebox

from desktop_pet.storage import Store
from desktop_pet.plugin_api import PluginManager
from desktop_pet import platform_win
from desktop_pet.ui import style, safe
from desktop_pet.companion import Dialogue
from desktop_pet.webp_host import WebPHost
from desktop_pet.actions import ActionRegistry
from desktop_pet.navigation import Navigation
from desktop_pet.services import AppState, NotificationService
from desktop_pet import windowing
from desktop_pet.paths import user_data_home, migrate_legacy_data, repository_updater

NOTIFICATION_EVENTS = {
    '休息一下吧': 'break', '应用使用提醒': 'limit', '到时间了': 'reminder',
    '专注开始': 'focus_start', '专注计时结束': 'focus_end', '休息结束': 'break_end',
}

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

    def __init__(self, data_dir=None, smoke=False,
                 renderer_no_sandbox=False, background=False):
        self.renderer = None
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
        self.actions = []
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
        self.bubble = None
        self.notifications = NotificationService(self.store, self.state)
        self.queue = self.notifications.queue
        self.history = self.notifications.history
        self.hotkey = platform_win.Hotkey(self.store.get('navigation.favorite_hotkeys', False)) if not smoke else None
        self.plugins = PluginManager(self, BASE / 'plugins')
        self.plugins.load()
        self.renderer_mode = not smoke
        self.renderer_no_sandbox = bool(renderer_no_sandbox)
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
        self.pet_width, self.pet_height = self.renderer_size()
        self.pet = tk.Toplevel(self.root)
        self.pet.withdraw()
        self.pet.title('小汐 · 桌面伙伴')
        self.pet.overrideredirect(True)
        self.pet.attributes('-topmost', True)
        x, y = self.store.get('pet_position', [self.root.winfo_screenwidth()-240, self.root.winfo_screenheight()-300])
        if self.renderer_mode and not self.store.get('live2d.tight_window', False):
            # Old renderer window was 330x345 with transparent margins. Keep the
            # visible character's bottom centre when switching to a tight window.
            old_scale = min((330 - 18) / 1086.0, (345 - 20) / 1448.0) * self.renderer_scale
            old_center = 330 / 2 + (557 - 543) * old_scale
            old_bottom = 341 - 38 * old_scale
            x += round(old_center - self.pet_width / 2)
            y += round(old_bottom - self.pet_height)
            self.store.set('live2d.tight_window', True)
        self.move_pet(x,y)
        self.tooltip = None
        self.hover_job = None
        if self.renderer_mode and not self.pet_hidden:
            self.start_renderer()
        elif self.background:
            logging.info('Background startup: WebP deferred until first show')
        if not smoke:
            self.root.after(1000, self.tick)
            self.root.after(100, self.poll_hotkey)
            self.root.after(1500,lambda:self.react('greeting'))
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
        if not smoke and not self.store.get('welcomed', False):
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
                self.root.after(300, lambda: (self.set_pet_hidden(False), self.show_hub()))

    def verify_tray(self):
        visible = bool(self.tray and self.tray.icon.visible)
        logging.info('System tray visible=%s', visible)
        if not visible and self.background:
            self.set_pet_hidden(False)
            self.show_hub()

    def renderer_size(self):
        scale = (325.0 / 1448.0) * self.renderer_scale
        return max(80, round(1014 * scale)), max(80, round(1387 * scale))

    def move_pet(self, x,y):
        # Keep Qt coordinates, including negative origins. Qt knows the current screens.
        x, y = int(x), int(y)
        self.pet_x, self.pet_y = x, y
        self.pet.geometry(f'{self.pet_width}x{self.pet_height}+{x}+{y}')

    def visual_top(self):
        return self.pet_y

    def start_renderer(self):
        """Start the renderer; never substitute the old Tk sprite on failure."""
        self.close_renderer_failure()
        self.renderer_stage = '启动渲染进程'
        try:
            self.renderer = WebPHost((self.pet_x, self.pet_y),
                                     disable_sandbox=self.renderer_no_sandbox,
                                     size=(self.pet_width, self.pet_height),
                                     visible=not self.pet_hidden)
        except Exception as exc:
            self.renderer = None
            self.renderer_failed(self.renderer_stage, f'{type(exc).__name__}: {exc}',
                               traceback.format_exc())
            return
        if self.renderer_no_sandbox:
            logging.warning('WebP compatibility mode: Chromium sandbox disabled '
                            '(local pages only)')
        logging.info('WebP renderer starting: pid=%s position=%s,%s',
                     self.renderer.process.pid, self.pet_x, self.pet_y)
        self.root.after(100, self.poll_renderer)

    def poll_renderer(self):
        from types import SimpleNamespace
        host = self.renderer
        if host is None:
            return
        for event in host.events():
            name = event.get('event')
            if 'hwnd' in event:
                self.renderer_window_id = int(event['hwnd'])
            if 'x' in event and 'y' in event:
                # Hidden Tk pet remains the anchor for existing plugin bubbles.
                self.pet_x, self.pet_y = int(event['x']), int(event['y'])
                self.pet.geometry(f'+{self.pet_x}+{self.pet_y}')
            if name == 'loading':
                self.renderer_stage = event.get('stage', '加载中')
                logging.info('WebP stage: %s', self.renderer_stage)
            elif name == 'loaded':
                if not event.get('ok'):
                    self.renderer_failed('页面加载',
                        'QWebEngine 页面加载失败（loadFinished=false）。渲染端无法启动，'
                        '请确认 assets/character 资源完整，并查看日志。')
                    return
                logging.info('WebP page loaded')
            elif name == 'console':
                text = f"{event.get('message', '')} ({event.get('source', '')}:{event.get('line', '?')})"
                if event.get('level') == 2:
                    logging.error('WebP console error: %s', text)
                elif event.get('level') == 1:
                    logging.warning('WebP console warning: %s', text)
            elif name == 'ready':
                host.ready = True
                host.state(dragMode=self.store.get('pet.drag_mode', 'free'), visible=not self.pet_hidden)
                if getattr(host, 'pending_clip', None):
                    host.state(clip=host.pending_clip)
                    host.pending_clip = None
                self.renderer_stage = '运行中'
                self.pet.withdraw()
                self.close_renderer_failure()
                logging.info('WebP ready: renderer PID %s, scale %.2f', host.process.pid, self.renderer_scale)
            elif name == 'drag_start':
                self.cancel_pet_click()
                self.close_context_popup()
                self.leave()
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
                logging.error('WebP renderer error:\n%s', detail)
                self.renderer_failed(event.get('stage') or self.renderer_stage,
                                   event.get('message') or '渲染端报告错误', detail)
                return
        if not host.ready and time.monotonic() - host.started > 45:
            self.renderer_failed(self.renderer_stage,
                f'渲染进程 45 秒内未就绪（最后阶段：{self.renderer_stage}）。'
                '常见原因是 Qt WebEngine 初始化失败、动画文件缺失或 WebChannel 连接失败。')
            return
        if not host.process.is_alive():
            code = host.process.exitcode
            self.renderer_failed('渲染进程退出',
                f'渲染进程已退出（exit code {code if code is not None else "未知"}），形象无法显示。')
            return
        self.root.after(250 if self.pet_hidden and host.ready else 100, self.poll_renderer)

    def renderer_context(self):
        # Only whether our own input has focus is shared, never typed content.
        try:
            widget = self.root.focus_get()
            editing = bool(widget and widget.winfo_class() in
                           ('Entry', 'TEntry', 'Text', 'TCombobox', 'Spinbox', 'TSpinbox'))
        except (tk.TclError, KeyError):
            editing = False
        return dict(focused=self.focused, preferences=self.store.get('pet.behavior', {}),
                    scale=self.renderer_scale, visible=not self.pet_hidden,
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
            current = platform_win.startup_enabled()
            if current is None:
                messagebox.showerror('开机自启', '无法读取开机启动状态，未进行更改。', parent=self.root)
                return
            self.set_startup_enabled(not current)
        elif action == 'exit':
            self.close()

    def set_startup_enabled(self, enabled):
        try:
            platform_win.set_startup(bool(enabled), background=self.renderer_mode)
        except Exception as exc:
            logging.exception('Startup registration failed')
            messagebox.showerror('开机自启', f'{type(exc).__name__}: {exc}', parent=self.root)
            return False
        logging.info('Startup registration set to %s', bool(enabled))
        return True

    def renderer_failed(self, stage, message, detail=''):
        """Close the renderer and show the real error; never restore the Tk pet."""
        host, self.renderer = self.renderer, None
        if host is not None:
            try:
                host.close()
            except Exception:
                logging.exception('WebP host cleanup failed')
        self.renderer_stage = '失败'
        logging.error('WebP failed [%s] %s\n%s', stage, message, detail)
        self.pet.withdraw()
        self.show_renderer_failure(stage, message, detail)

    def show_renderer_failure(self, stage, message, detail):
        stage_label = {
            'imports': '加载依赖', 'application': '初始化 Qt', 'server': '启动本地服务',
            'webview': '创建渲染视图', 'page': '加载页面', 'waiting-ready': '等待动画就绪',
            'chromium': 'Chromium 渲染进程', '页面脚本': '页面脚本',
            '启动渲染进程': '启动渲染进程'}.get(stage, stage)
        if self.renderer_failure is not None and self.renderer_failure.winfo_exists():
            self.failure_stage.config(text='失败阶段：' + stage_label)
            self.failure_message.config(text=message)
            self.failure_detail.configure(state='normal')
            self.failure_detail.delete('1.0', 'end')
            self.failure_detail.insert('1.0', detail or '')
            self.failure_detail.configure(state='disabled')
            self.renderer_failure.deiconify()
            self.renderer_failure.lift()
            return
        win = self.renderer_failure = tk.Toplevel(self.root)
        win.title('WebP 形象加载失败')
        win.configure(bg='#F4F6FB')
        win.geometry('640x430')
        win.minsize(520, 360)
        win.attributes('-topmost', True)
        win.protocol('WM_DELETE_WINDOW', self.close)
        body = ttk.Frame(win, padding=20)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text='WebP 形象加载失败',
                  font=('Microsoft YaHei UI', 16, 'bold')).pack(anchor='w')
        ttk.Label(body,
                  text='请检查动画文件和下方错误信息，修复后点击“重试加载”。',
                  style='Muted.TLabel', wraplength=590).pack(anchor='w', pady=(6, 12))
        self.failure_stage = ttk.Label(body, text='失败阶段：' + stage_label,
                                       font=('Microsoft YaHei UI', 10, 'bold'))
        self.failure_stage.pack(anchor='w')
        self.failure_message = ttk.Label(body, text=message, foreground='#B23A48',
                                         wraplength=590)
        self.failure_message.pack(anchor='w', pady=(4, 8))
        if stage == 'chromium':
            hint = ('已关闭 Chromium 沙箱仍失败，请查看下方详情和日志。'
                    if self.renderer_no_sandbox else
                    '受限或远程会话中 Chromium 沙箱可能无法初始化。'
                    '请检查系统环境和错误日志。')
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
                   command=self.retry_renderer).pack(side='left')
        ttk.Button(row, text='打开日志',
                   command=lambda: platform_win.open_target(self.store.directory/'app.log')).pack(side='left', padx=8)
        ttk.Button(row, text='退出程序', command=self.close).pack(side='right')
        win.update_idletasks()
        x = max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)
        y = max(0, (win.winfo_screenheight() - win.winfo_reqheight()) // 2)
        win.geometry(f'+{x}+{y}')
        win.focus_force()

    def retry_renderer(self):
        # Let the button callback return before its window is destroyed.
        self.root.after_idle(self.start_renderer)

    def close_renderer_failure(self):
        win, self.renderer_failure = self.renderer_failure, None
        if win is not None and win.winfo_exists():
            win.destroy()

    def character_response(self, event):
        respond = getattr(self.plugins.plugins.get('companion'), 'respond', None)
        if respond:
            try:
                respond(event)
            except Exception:
                logging.exception('Companion response failed: %s', event)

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

    def hover(self, event):
        self.leave()
        if not self.pet_hidden and getattr(self, 'context_popup', None) is None:
            self.hover_job = self.root.after(650, self.show_tooltip)

    def leave(self, event=None):
        if self.hover_job:
            self.root.after_cancel(self.hover_job)
            self.hover_job = None
        if getattr(self,'tooltip',None):
            self.tooltip.destroy()
            self.tooltip = None

    def show_tooltip(self):
        self.hover_job = None
        try:
            minutes = int(self.store.usage_total(datetime.now().date().isoformat()) // 60)
        except Exception:
            logging.exception('Usage tooltip unavailable')
            minutes = None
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
        label = '统计读取失败' if minutes is None else f'已用 {minutes} 分钟'
        pad = max(10, font.metrics('linespace') // 2)
        width = font.measure(label) + 4 * pad
        height = font.metrics('linespace') + 2 * pad
        tail = pad
        from desktop_pet.menu import popup_anchor
        pet, area = popup_anchor(self)
        cx = (pet[0] + pet[2]) // 2
        x, y, below = windowing.bubble_position(pet, area, width, height + tail)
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

    def toggle_dnd(self):
        value = not self.state.dnd
        self.notifications.set_dnd(value)
        if value and self.bubble:
            self.bubble.destroy()
            self.bubble = None
            if self.renderer and self.renderer.ready:
                self.renderer.state(notificationBusy=False, speechMs=0)
        messagebox.showinfo('免打扰','已开启：提醒仅进入通知记录。' if value else '已关闭：到期提醒将显示气泡。',parent=self.pet)

    def show_history(self):
        text = '\n\n'.join(f"{x['at']} · {x['title']}\n{x['body']}" for x in self.history[-20:]) or '暂无通知'
        window = tk.Toplevel(self.root)
        window.title('最近通知')
        box = tk.Text(window,width=66,height=24,font=('Microsoft YaHei UI',10),wrap='word')
        box.pack(fill='both',expand=True,padx=12,pady=12)
        box.insert('1.0',text)
        box.configure(state='disabled')

    def notify(self, title, body, actions=None, character_event=True):
        self.notify_batch([(title, body, actions)], character_event=character_event)

    def notify_batch(self, messages, settings=None, character_event=True):
        decorated = []
        speak = (character_event and 'companion' in self.plugins.plugins
                 and self.store.get('companion.speech', True))
        for title, body, actions in messages:
            event = NOTIFICATION_EVENTS.get(title)
            if speak and event:
                line = self.dialogue.choose(event, force=True)
                if line:
                    body = line + '\n' + body
            decorated.append((title, body, actions))
        if self.notifications.publish_batch(decorated, settings):
            self.next_bubble()

    def next_bubble(self):
        if self.bubble or not self.queue:
            return
        notification = self.notifications.next()
        if notification is None:
            return
        title,body,actions = notification
        event = NOTIFICATION_EVENTS.get(title)
        if event:
            self.character_response(event)
        if self.renderer and self.renderer.ready:
            self.renderer.state(notificationBusy=True, speechMs=min(6500, max(1600, len(body) * 110)))
        bubble = tk.Toplevel(self.root)
        self.bubble = bubble
        bubble.overrideredirect(True)
        bubble.attributes('-topmost',True)
        def close(callback=None):
            if self.bubble is bubble:
                self.bubble = None
                bubble.destroy()
                if self.renderer and self.renderer.ready:
                    self.renderer.state(notificationBusy=bool(self.queue), speechMs=0)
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
        from desktop_pet.menu import popup_anchor
        bubble.update_idletasks()
        pet, area = popup_anchor(self)
        width = min(area[2] - area[0], max(320, bubble.winfo_reqwidth()))
        height = min(area[3] - area[1], max(165, bubble.winfo_reqheight()))
        x, y, _ = windowing.bubble_position(pet, area, width, height)
        bubble.geometry(f'{width}x{height}+{x}+{y}')
        self.root.after(6500 if title=='小汐' else 20000,close)

    def tick(self):
        self.plugins.call('tick',datetime.now())
        self.refresh_navigation()
        self.root.after(1000,self.tick)

    def poll_hotkey(self):
        try:
            if self.hotkey is None:
                return
            if self.hotkey.poll():
                self.show_hub()
            slot = self.hotkey.poll_favorite()
            if slot is not None:
                ids = self.favorite_ids()
                if 0 <= slot < len(ids):
                    self.invoke_action(ids[slot])
        finally:
            self.root.after(100, self.poll_hotkey)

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
        if self.renderer:
            self.renderer.close()
            self.renderer = None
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


def prepare_runtime_directory(data_dir):
    # Windows login can start the executable in System32. Qt WebEngine
    # inherits this directory and can abort before a page is created.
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
    parser.add_argument('--live2d', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--webp-no-sandbox', '--live2d-no-sandbox', dest='renderer_no_sandbox', action='store_true', default=frozen,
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
    directory = prepare_runtime_directory(args.data_dir)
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
        app = App(directory, args.smoke,
                  renderer_no_sandbox=args.renderer_no_sandbox,
                  background=args.background)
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
