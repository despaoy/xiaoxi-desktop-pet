"""Native Windows tray icon, independent from the WebP renderer."""
import queue
import time
import logging

import pystray
from PIL import Image

from desktop_pet import platform_win


class Tray:
    def __init__(self, app):
        self.app = app
        self.actions = queue.Queue()
        self.last_toggle = float('-inf')
        self.menu_state = None
        self.refresh_at = 0
        image = Image.open(app.resource('assets/ui/app-icon.png')).convert('RGBA')
        image.thumbnail((64, 64), Image.Resampling.LANCZOS)
        self.icon = pystray.Icon(
            'XiaoXi', image, '小汐桌宠 · 点击隐藏角色',
            pystray.Menu(
                pystray.MenuItem(
                    lambda item: '显示角色' if app.pet_hidden or app.pet_occluded else '隐藏角色（后台运行）',
                    self.toggle, default=True),
                pystray.MenuItem('召回到当前屏幕', lambda icon, item: self.actions.put('recall')),
                pystray.MenuItem(
                    '打开功能小屋',
                    lambda icon, item: self.actions.put('hub')),
                pystray.MenuItem(
                    lambda item: '开机自启' if platform_win.startup_enabled() is not None else '开机自启（读取失败）',
                    lambda icon, item: self.actions.put('startup'),
                    enabled=lambda item: platform_win.startup_enabled() is not None,
                    checked=lambda item: platform_win.startup_enabled() is True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    '退出小汐',
                    lambda icon, item: self.actions.put('exit')),
            ),
        )
        self.icon.run_detached()

    def toggle(self, icon, item):
        now = time.monotonic()
        if now - self.last_toggle >= .45:
            self.last_toggle = now
            self.actions.put('toggle')

    def poll(self):
        if not self.app.root.winfo_exists():
            return
        try:
            while True:
                self.app.handle_tray(self.actions.get_nowait())
        except queue.Empty:
            pass
        except Exception:
            logging.exception('Tray operation failed')
        if self.app.tray is not self:
            return
        try:
            now = time.monotonic()
            hidden = self.app.pet_hidden or self.app.pet_occluded
            if now >= self.refresh_at or self.menu_state != hidden:
                self.refresh_at = now + 15
                self.icon.title = '小汐桌宠 · 点击显示角色' if hidden else '小汐桌宠 · 点击隐藏角色'
                self.icon.update_menu()
                self.menu_state = hidden
        except Exception:
            logging.exception('Tray refresh failed')
        try:
            self.app.root.after(250, self.poll)
        except Exception:
            pass

    def stop(self):
        try:
            self.icon.stop()
        except Exception:
            pass
