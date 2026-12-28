"""Five categories, a compact home, and alternate entrances to shared actions."""
import logging
from PySide6.QtWidgets import QMessageBox
from desktop_pet.actions import Action
from desktop_pet.action_usage import record_usage
from desktop_pet.ui import safe
from desktop_pet.menu import ContextMenu

def apply_dnd(app, enabled):
    app.notifications.set_dnd(enabled)
    if enabled and app.bubble:
        app.dismiss_bubble()


class Navigation:
    click_job = None
    second_press = False

    def init_navigation(self):
        self.registry.on_invoked = lambda key: record_usage(self.store, key)
        self.qt_hub_host = None
        self.qt_hub_editing = False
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
        if popup is not None:
            popup.close()
        return 'break'

    def toggle_context_popup(self, x, y):
        popup = getattr(self, 'context_popup', None)
        if popup is not None:
            self.close_context_popup()
            return
        self.context_popup = ContextMenu(self, x, y)

    def favorite_ids(self):
        keys = self.store.get('navigation.favorites',
            ['companion.idle', 'productivity.focus', 'shortcuts.mute', 'usage.today'])
        return [k for k in keys if k in self.registry.items][:4]

    def pet_press(self):
        # A second press can turn into a drag. Don't open the hub mid-gesture.
        second = self.click_job is not None
        self.cancel_pet_click()
        self.second_press = second

    def pet_shortcut(self, name):
        from desktop_pet.hub_backend import HubBackend
        self.cancel_pet_click()
        self.leave()
        self.close_context_popup()
        if name == 'workbench':
            self.show_hub('workbench')
        elif name == 'nod':
            self.invoke_action('companion.nod')
        elif name in ('grow', 'shrink'):
            step = .05 if name == 'grow' else -.05
            scale = min(1.25, max(.5, round(self.renderer_scale + step, 2)))
            if scale != self.renderer_scale:
                safe(self.root, lambda: HubBackend(self).execute('settings.scale', {'scale': scale}))

    def pet_click(self):
        if getattr(self, 'context_popup', None) is not None:
            self.close_context_popup()
            return
        if self.click_job or self.second_press:
            self.cancel_pet_click()
            key = self.store.get('navigation.double_click', 'companion.wave')
            self.invoke_action(key)
        else:
            self.click_job = self.scheduler.call_later(280, self.single_pet_click)

    def gesture_response(self, event):
        if self.workbench.rules.bindings.get(event):
            self.character_response(event)

    def single_pet_click(self):
        self.click_job = None
        self.gesture_response('pet_tap')
        host = self.qt_hub_host
        if host and not host.closed and host.visible and not host.minimized:
            self.close_hub()
        elif host and not host.closed:
            host.show()
        else:
            self.show_hub()

    def cancel_pet_click(self):
        self.second_press = False
        if self.click_job:
            self.scheduler.cancel(self.click_job)
            self.click_job = None

    def show_hub(self, category=None, *, editor=None):
        self.cancel_pet_click()
        self.close_context_popup()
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
        QMessageBox.critical(self.root, '小汐 · 功能小屋不可用',
                             f'{reason or "小屋连接中断"}\n\n请重新打开小屋重试。详细信息见 app.log。')

    def refresh_navigation(self):
        host = self.qt_hub_host
        if host is not None and not host.closed:
            host.refresh()

    def show_usage_dashboard(self):
        return self.show_hub('usage')

    def set_pet_hidden(self, hidden):
        if not hidden and getattr(self, 'pet_occluded', False):
            self.reveal_after_fullscreen()
        self.pet_hidden = bool(hidden)
        self.leave()
        if self.pet_hidden:
            self.cancel_pet_click()
            self.close_context_popup()
            if self.renderer:
                self.renderer.pending_clip = None
        elif getattr(self, 'background', False):
            # Login starts only the tray and services. Create the character window once,
            # when the user actually requests the desktop character.
            self.background = False
            if self.renderer is None and self.renderer_mode:
                self.start_renderer()
        if self.renderer:
            self.renderer.state(visible=not self.pet_hidden)
        if getattr(self, 'tray', None):
            self.tray.refresh()

    def toggle_pet_visibility(self):
        self.set_pet_hidden(not (self.pet_hidden or getattr(self, 'pet_occluded', False)))

    def recall_pet(self):
        self.cancel_pet_click()
        self.close_context_popup()
        self.set_pet_hidden(False)
        if self.renderer:
            self.renderer.state(recall=True)

    def close_hub(self):
        host = getattr(self, 'qt_hub_host', None)
        if host is not None and not host.closed:
            host.hide()
