"""Five categories, a compact home, and alternate entrances to shared actions."""
import logging
from tkinter import messagebox
from desktop_pet.actions import Action
from desktop_pet.action_usage import record_usage
from desktop_pet.ui import safe
from desktop_pet.menu import ContextMenu

class Navigation:
    def init_navigation(self):
        self.registry.on_invoked = lambda key: record_usage(self.store, key)
        self.qt_hub_host = None
        self.qt_hub_editing = False
        self.click_job = None
        self.pet_hidden = False
        self.registry.add(Action('settings.dnd', 'settings',
            lambda: '关闭免打扰' if self.store.get('dnd', False) else '开启免打扰', self.toggle_dnd))
        self.registry.add(Action('settings.history', 'settings', '通知记录', self.show_history))

    def invoke_action(self, action_id):
        self.close_context_popup()
        safe(self.root, lambda: self.registry.invoke(action_id))
        self.refresh_navigation()

    def close_context_popup(self, event=None):
        popup = getattr(self, 'context_popup', None)
        self.context_popup = None
        if popup is not None and popup.winfo_exists():
            popup.destroy()
        return 'break'

    def toggle_context_popup(self, x, y):
        popup = getattr(self, 'context_popup', None)
        if popup is not None and popup.winfo_exists():
            self.close_context_popup()
            return
        self.context_popup = ContextMenu(self, x, y)

    def favorite_ids(self):
        keys = self.store.get('navigation.favorites',
            ['companion.idle', 'productivity.focus', 'shortcuts.mute', 'usage.today'])
        return [k for k in keys if k in self.registry.items][:4]

    def pet_click(self):
        if getattr(self, 'context_popup', None) is not None:
            self.close_context_popup()
            return
        if self.click_job:
            self.root.after_cancel(self.click_job)
            self.click_job = None
            key = self.store.get('navigation.double_click', 'companion.idle')
            if key in self.registry.items:
                self.invoke_action(key)
            else:
                self.show_hub()
        else:
            self.click_job = self.root.after(320, self.single_pet_click)

    def single_pet_click(self):
        self.click_job = None
        self.show_hub()

    def cancel_pet_click(self):
        if self.click_job:
            self.root.after_cancel(self.click_job)
            self.click_job = None

    def show_hub(self, category=None, *, editor=None):
        self.leave()
        host = self.qt_hub_host
        try:
            if host is None or host.closed:
                from desktop_pet.qt_hub_host import QtHubHost
                host = QtHubHost(self, self.qt_hub_failure)
                if not host.start():
                    raise RuntimeError('无法启动小屋进程，请检查 PySide6 和安装文件。')
                self.qt_hub_host = host
            host.show(category or 'home', editor=editor)
            return True
        except Exception as exc:
            logging.exception('Hub startup failed')
            if host is not None:
                host.close()
            self.qt_hub_failure(str(exc), True)
            return False

    def open_productivity_editor(self, kind):
        return self.show_hub('focus', editor=kind)

    def qt_hub_failure(self, reason, was_visible):
        self.qt_hub_host = None
        self.qt_hub_editing = False
        logging.error('Hub unavailable (visible=%s): %s', was_visible, reason)
        messagebox.showerror('小汐 · 功能小屋不可用',
                             f'{reason or "小屋连接中断"}\n\n请重新打开小屋重试。详细信息见 app.log。',
                             parent=self.root)

    def refresh_navigation(self):
        host = self.qt_hub_host
        if host is not None and not host.closed:
            host.refresh()

    def show_usage_dashboard(self):
        return self.show_hub('usage')

    def set_pet_hidden(self, hidden, show_hub=False):
        self.pet_hidden = bool(hidden)
        self.leave()
        if self.pet_hidden:
            self.cancel_pet_click()
            if self.renderer:
                self.renderer.pending_clip = None
        elif getattr(self, 'background', False):
            # Login starts only the tray and services. Create WebEngine once,
            # when the user actually requests the desktop character.
            self.background = False
            if self.renderer is None and self.renderer_mode:
                self.start_renderer()
        if self.renderer:
            self.renderer.state(visible=not self.pet_hidden)
        if show_hub:
            # Keep a visible recovery entrance even when the global hotkey is occupied.
            self.show_hub()

    def toggle_pet_visibility(self):
        self.set_pet_hidden(not self.pet_hidden, show_hub=True)

    def close_hub(self):
        host = getattr(self, 'qt_hub_host', None)
        if host is not None and not host.closed:
            host.hide()
        if self.pet_hidden and not (self.hotkey and self.hotkey.registered):
            self.set_pet_hidden(False)
