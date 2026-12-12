"""Five categories, a compact home, and alternate entrances to shared actions."""
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox
from desktop_pet.actions import Action, CATEGORIES
from desktop_pet.action_usage import record_usage, recommended_actions
from desktop_pet.ui import safe, duration
from desktop_pet.menu import ContextMenu

class Navigation:
    def init_navigation(self):
        self.registry.on_invoked = lambda key: record_usage(self.store, key)
        self.hub = None
        self.qt_hub_host = None
        self.qt_hub_failed = False
        self.qt_hub_editing = False
        self.usage_dashboard = None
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

    def status_summary(self):
        timer = self.store.get('plugin.productivity.timer')
        if timer:
            if timer.get('paused'):
                return timer['kind'] + '已暂停 · ' + duration(timer['remaining'])
            return timer['kind'] + '还剩 ' + duration(max(0, (datetime.fromisoformat(timer['due'])-datetime.now()).total_seconds()))
        return '今日应用使用 ' + duration(self.store.usage_total(datetime.now().date().isoformat()))

    def show_hub(self, category=None):
        self.leave()
        # A separate Qt process is optional. Never remove the working Tk path.
        if not getattr(self, 'smoke', True) and not getattr(self, 'qt_hub_failed', False):
            from desktop_pet.qt_hub_host import QtHubHost
            host = getattr(self, 'qt_hub_host', None)
            if host is None:
                host = QtHubHost(self, self.qt_hub_failure)
                if host.start():
                    self.qt_hub_host = host
                else:
                    self.qt_hub_failed = True
                    host = None
            if host is not None and not host.closed:
                if self.hub is not None and self.hub.winfo_exists():
                    self.hub.hide()
                host.show(category or 'home')
                return
        return self.show_legacy_hub(category)

    def open_productivity_editor(self, kind):
        self.show_hub('productivity')
        host = getattr(self, 'qt_hub_host', None)
        if host is not None and not host.closed:
            host.show('focus', editor=kind)
            return True
        return False

    def qt_hub_failure(self, reason, was_visible):
        self.qt_hub_failed = True
        self.qt_hub_host = None
        self.qt_hub_editing = False
        if was_visible:
            self.show_legacy_hub()
            self.notify('小屋兼容模式', '新版界面暂时不可用，已恢复原小屋；计时、提醒和数据仍然保留。', character_event=False)

    def show_legacy_hub(self, category=None):
        self.leave()
        from desktop_pet.hub import Hub
        if self.hub is None or not self.hub.winfo_exists():
            self.hub = Hub(self)
        self.panel = self.hub  # Compatibility parent for small existing dialogs.
        self.hub.show()
        if category is not None:
            self.hub.select(category)
        return self.hub

    def refresh_navigation(self):
        host = getattr(self, 'qt_hub_host', None)
        if host is not None and not host.closed:
            host.refresh()
        if self.hub is not None and self.hub.winfo_exists():
            self.hub.refresh()

    def show_usage_dashboard(self):
        self.show_hub('usage')
        host = getattr(self, 'qt_hub_host', None)
        if host is not None and not host.closed:
            return
        page = self.hub.detail_page
        if page is not None and hasattr(page, 'select_tab'):
            page.select_tab('overview')

    def edit_favorites(self):
        win = tk.Toplevel(self.root); win.title('编辑常用操作'); win.geometry('480x420')
        ttk.Label(win,text='选择最多四项用于小屋和快捷键；右键菜单按使用频率自动推荐。',padding=12).pack()
        box = tk.Listbox(win, selectmode='multiple', exportselection=False, font=('Microsoft YaHei UI',11))
        box.pack(fill='both', expand=True, padx=12)
        actions = [a for category in CATEGORIES for a in self.registry.category(category)]
        for i, action in enumerate(actions):
            box.insert('end', CATEGORIES[action.category][0]+' · '+action.title)
            if action.id in self.favorite_ids(): box.selection_set(i)
        def save():
            ids = [actions[i].id for i in box.curselection()]
            if len(ids)>4:
                messagebox.showinfo('常用操作','最多选择四项。',parent=win); return
            self.store.set('navigation.favorites', ids); self.refresh_navigation(); win.destroy()
        ttk.Button(win,text='保存',command=save).pack(pady=12)

    def set_pet_hidden(self, hidden, show_hub=False):
        self.pet_hidden = bool(hidden)
        self.leave()
        if self.live2d:
            self.live2d.state(visible=not self.pet_hidden)
        elif not self.live2d_mode:
            if self.pet_hidden:
                self.pet.withdraw()
            else:
                self.pet.deiconify()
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
        if self.hub is not None and self.hub.winfo_exists():
            self.hub.hide()

    def create_category_menu(self):
        menu = tk.Menu(self.root, tearoff=False, font=('Microsoft YaHei UI',10))
        for action in recommended_actions(self.registry, self.store):
            menu.add_command(label='★ '+action.title,
                             command=lambda key=action.id:self.invoke_action(key))
        menu.add_separator()
        for category, (title, _) in CATEGORIES.items():
            child = tk.Menu(menu, tearoff=False)
            for action in self.registry.category(category):
                child.add_command(label=action.title, state='normal' if self.registry.available(action) else 'disabled',
                                  command=lambda key=action.id:self.invoke_action(key))
            menu.add_cascade(label=title, menu=child)
        menu.add_separator()
        menu.add_command(label='功能小屋', command=self.show_hub)
        menu.add_command(label='显示宠物' if self.pet_hidden else '隐藏宠物', command=self.toggle_pet_visibility)
        menu.add_command(label='退出桌宠', command=self.close)
        return menu
