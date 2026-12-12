"""Native home pages sharing the same cards, controls and plugin backends."""
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox

from desktop_pet import platform_win
from desktop_pet.graphics import rounded_rect
from desktop_pet.ui import CARD, SOFT, INK, MUTED, ACCENT, BORDER, UI_FONT, text_button, safe
from desktop_pet.menu import clock_text


def label(parent, text='', size=9, color=INK, bold=False, **options):
    return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=color,
                    font=(UI_FONT, size, 'bold' if bold else 'normal'), **options)


def controls(parent, items):
    """Wrap action buttons by their measured width, without truncating names."""
    row = tk.Frame(parent, bg=parent.cget('bg'))
    row.pack(fill='x', pady=(8, 4))
    buttons = [text_button(row, text, command, primary=index == 0)
               for index, (text, command) in enumerate(items)]
    def arrange(event=None):
        width = max(80, row.winfo_width())
        x, line, column = 0, 0, 0
        for button in buttons:
            required = button.winfo_reqwidth() + 8
            if x and x + required > width:
                line, column, x = line + 1, 0, 0
            button.grid(row=line, column=column, sticky='w', padx=(0, 8), pady=4)
            x, column = x + required, column + 1
    row.bind('<Configure>', arrange)
    arrange()
    return buttons


class Section(tk.Frame):
    """A smooth, rounded background that follows its native child controls."""
    def __init__(self, parent, title=None):
        super().__init__(parent, bg=CARD)
        self.density = 1
        self._job = None
        self.canvas = tk.Canvas(self, bg=CARD, highlightthickness=0, bd=0, height=80)
        self.canvas._density_managed = True
        self.canvas.pack(fill='both', expand=True)
        self.body = tk.Frame(self.canvas, bg=SOFT)
        self.item = self.canvas.create_window(16, 16, window=self.body, anchor='nw')
        if title:
            label(self.body, title, bold=True).pack(anchor='w', pady=(0, 10))
        self.canvas.bind('<Configure>', self._schedule)
        self.body.bind('<Configure>', self._schedule)
        self.bind('<Destroy>', self._cancel, add='+')

    def set_density(self, scale):
        self.density = scale
        self._schedule()

    def _cancel(self, event):
        if event.widget is self and self._job:
            self.after_cancel(self._job)
            self._job = None

    def _schedule(self, event=None):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after_idle(self._draw)

    def _draw(self):
        self._job = None
        inset = round(16 * self.density)
        width = max(40, self.winfo_width())
        self.canvas.coords(self.item, inset, inset)
        self.canvas.itemconfigure(self.item, width=max(20, width - inset * 2))
        height = max(60, self.body.winfo_reqheight() + inset * 2)
        if int(str(self.canvas.cget('height'))) != height:
            self.canvas.configure(height=height)
        self.canvas.delete('background')
        rounded_rect(self.canvas, 0, 0, width, height, round(12 * self.density), SOFT, ('background',))
        self.canvas.tag_lower('background')


class HomePage(tk.Frame):
    def __init__(self, hub, plugin=None):
        super().__init__(hub.content, bg=CARD)
        self.hub, self.app, self.plugin = hub, hub.app, plugin
        self.density = 1
        self.style_name = f'Home{id(self)}.Treeview'
        self._tables = []
        self._tab_frames, self._tab_buttons = {}, {}
        self._active_tab = None
        self._fit_job = None
        self.bind('<Destroy>', self._cancel_fit, add='+')
        if plugin:
            plugin.page = self

    def set_density(self, scale):
        self.density = scale
        style = ttk.Style(self)
        style.configure(self.style_name, font=(UI_FONT, round(9 * scale)),
                        rowheight=round(38 * scale), background=CARD, fieldbackground=CARD,
                        foreground=INK, borderwidth=0)
        style.configure(self.style_name + '.Heading', font=(UI_FONT, round(9 * scale)),
                        background=SOFT, foreground=MUTED, padding=round(7 * scale))
        style.map(self.style_name, background=[('selected', '#DFEBDD')], foreground=[('selected', INK)])

    def tabs(self, names):
        row = tk.Frame(self, bg=CARD)
        row.pack(fill='x', pady=(0, 16))
        for key, title in names:
            button = text_button(row, title, lambda k=key: self.select_tab(k), quiet=True)
            button.pack(side='left', padx=(0, 6))
            self._tab_buttons[key] = button
            self._tab_frames[key] = tk.Frame(self, bg=CARD)
        self.select_tab(names[0][0])
        return self._tab_frames

    def select_tab(self, key):
        if key == self._active_tab or key not in self._tab_frames:
            return
        for name, frame in self._tab_frames.items():
            frame.pack_forget()
            button = self._tab_buttons[name]
            button.primary = name == key
            button.foreground = 'white' if name == key else ACCENT
            button._draw()
        self._tab_frames[key].pack(fill='both', expand=True)
        self._active_tab = key
        self.hub.viewport.yview_moveto(0)
        self.refresh()
        if self.hub.detail_page is self:
            self.hub._adapt_layout()

    def section(self, parent, title=None):
        section = Section(parent, title)
        section.pack(fill='x', pady=(0, 14))
        return section.body

    def field(self, parent, title, variable=None):
        label(parent, title, color=MUTED).pack(anchor='w', pady=(8, 4))
        entry = ttk.Entry(parent, textvariable=variable, font=(UI_FONT, 10))
        entry.pack(fill='x', pady=(0, 4))
        return entry

    def tree(self, parent, columns, height=6):
        host = tk.Frame(parent, bg=CARD)
        host.pack(fill='both', expand=True, pady=(8, 6))
        tree = ttk.Treeview(host, columns=[key for key, _ in columns], show='headings',
                            selectmode='browse', height=height, style=self.style_name)
        for key, title in columns:
            tree.heading(key, text=title)
            tree.column(key, width=100, minwidth=45, stretch=True)
        tree.pack(side='left', fill='both', expand=True)
        scroll = ttk.Scrollbar(host, orient='vertical', command=tree.yview)
        scroll.pack(side='right', fill='y')
        tree.configure(yscrollcommand=scroll.set)
        self._tables.append(tree)
        return tree

    def command_box(self, parent):
        body = self.section(parent, '用一句话安排')
        self.command_entry = self.field(body, '用一句话设置提醒、待办或快捷入口')
        self.command_status = label(body, '例如：每小时提醒我休息 / 添加待办 买牛奶', color=MUTED, anchor='w', justify='left')
        self.command_status.pack(fill='x', pady=4)
        def submit():
            text = self.command_entry.get().strip()
            if text:
                result = self.app.plugins.command(text)
                self.command_status.configure(text=result)
                if not result.startswith(('未完成', '暂时')):
                    self.command_entry.delete(0, 'end')
                self.refresh()
        self.command_entry.bind('<Return>', lambda event: submit())
        controls(body, [('执行设置', lambda: safe(self, submit))])

    @staticmethod
    def replace_rows(tree, rows):
        signature = tuple((str(key), tuple(str(v) for v in values)) for key, values in rows)
        if getattr(tree, '_rows', None) == signature:
            return
        selected = tree.selection()
        tree.delete(*tree.get_children())
        for key, values in rows:
            tree.insert('', 'end', iid=str(key), values=values)
        if selected and tree.exists(selected[0]):
            tree.selection_set(selected[0])
        tree._rows = signature

    def resize(self, width, density):
        self._layout_width, self._layout_density = width, density
        if self._fit_job:
            self.after_cancel(self._fit_job)
        self._fit_job = self.after_idle(self._fit_contents)

    def _cancel_fit(self, event):
        if event.widget is self and self._fit_job:
            self.after_cancel(self._fit_job)
            self._fit_job = None

    def _fit_contents(self):
        self._fit_job = None
        width, density = self._layout_width, self._layout_density
        for tree in self._tables:
            columns = tree['columns']
            available = max(120, tree.winfo_width() - 6)
            for column in columns:
                tree.column(column, width=max(45, int(available / len(columns))))
        if hasattr(self, 'command_status'):
            self.command_status.configure(wraplength=max(160, width - 64 * density))
        def fit_checks(parent):
            for widget in parent.winfo_children():
                if isinstance(widget, tk.Checkbutton):
                    widget.configure(wraplength=max(140, widget.master.winfo_width() - 32 * density),
                                     justify='left', anchor='w')
                    if not getattr(widget, '_fit_bound', False):
                        def fit(event, check=widget):
                            if event.widget is check.master and check.winfo_exists():
                                check.configure(wraplength=max(140, event.width - 32 * self.density))
                        widget.master.bind('<Configure>', fit, add='+')
                        widget._fit_bound = True
                fit_checks(widget)
        fit_checks(self)

    def refresh(self):
        pass


class ProductivityPage(HomePage):
    def __init__(self, hub, plugin):
        super().__init__(hub, plugin)
        self._ready = False
        self.minutes = tk.IntVar(value=25)
        self.todo_title, self.reminder_title = tk.StringVar(), tk.StringVar()
        self.repeat = tk.BooleanVar(value=False)
        self.delay = tk.IntVar(value=30)
        self.clock = tk.StringVar(value='15:00')
        self.reminder_mode = tk.StringVar(value='多少分钟后')
        frames = self.tabs([('focus', '专注计时'), ('reminders', '提醒清单'), ('todos', '今日待办')])
        self.focus_grid = tk.Frame(frames['focus'], bg=CARD)
        self.focus_grid.pack(fill='x')
        self.timer_card, self.side_card = Section(self.focus_grid), Section(self.focus_grid)
        for card in (self.timer_card, self.side_card):
            card._density_layout = True
        body = self.timer_card.body
        label(body, '给自己一段不被打扰的时间', color=MUTED).pack(pady=(10, 4))
        self.timer_label = label(body, '25:00', size=30)
        self.timer_label.pack(pady=8)
        self.timer_note = label(body, '专注结束后，可以开始 5 分钟休息', color=MUTED, size=8)
        self.timer_note.pack()
        controls(body, [(f'{value} 分钟', lambda n=value: self.set_minutes(n)) for value in (25, 45, 60)])
        custom = tk.Frame(body, bg=SOFT)
        custom.pack(pady=4)
        label(custom, '自定时长').pack(side='left', padx=(0, 8))
        ttk.Spinbox(custom, from_=1, to=240, width=5, textvariable=self.minutes,
                    font=(UI_FONT, 10)).pack(side='left')
        label(custom, '分钟').pack(side='left', padx=6)
        self.focus_button = controls(body, [('开始专注', self.focus), ('结束', plugin.stop_focus),
                                            ('休息 5 分钟', self.start_break)])[0]
        self.focus_mode = tk.BooleanVar(value=self.app.focused)
        tk.Checkbutton(body, text='专注时减少桌宠动作与提醒', variable=self.focus_mode,
                        command=self.toggle_focus, bg=SOFT, activebackground=SOFT,
                        fg=MUTED, selectcolor=SOFT, font=(UI_FONT, 9)).pack(anchor='w', pady=10)
        side = self.side_card.body
        label(side, '下一次提醒', bold=True).pack(anchor='w', pady=(0, 8))
        self.next_reminder = label(side, '', color=MUTED, justify='left', anchor='w')
        self.next_reminder.pack(fill='x')
        controls(side, [('管理提醒', lambda: self.select_tab('reminders'))])
        label(side, '今日待办', bold=True).pack(anchor='w', pady=(18, 8))
        self.todo_summary = label(side, '', color=MUTED, anchor='w', justify='left')
        self.todo_summary.pack(fill='x')
        def fit_side(event):
            for text in (self.next_reminder, self.todo_summary):
                text.configure(wraplength=max(160, event.width - 8 * self.density))
        side.bind('<Configure>', fit_side, add='+')
        controls(side, [('管理待办', lambda: self.select_tab('todos')), ('今日小结', plugin.summary)])
        body = self.section(frames['reminders'], '安排下一次提醒')
        self.field(body, '提醒内容', self.reminder_title)
        mode = ttk.Combobox(body, values=['多少分钟后', '指定时间'], textvariable=self.reminder_mode,
                             state='readonly', width=18, font=(UI_FONT, 9))
        mode.pack(anchor='w', pady=8)
        label(body, '分钟数').pack(anchor='w', pady=(6, 4))
        ttk.Spinbox(body, from_=1, to=525600, width=7, textvariable=self.delay, font=(UI_FONT, 10)).pack(anchor='w')
        label(body, '指定时间（时:分）').pack(anchor='w', pady=(8, 4))
        ttk.Entry(body, textvariable=self.clock, width=7, font=(UI_FONT, 10)).pack(anchor='w')
        tk.Checkbutton(body, text='按上述分钟数重复提醒', variable=self.repeat, bg=SOFT,
                       selectcolor=SOFT, activebackground=SOFT, font=(UI_FONT, 9)).pack(anchor='w', pady=8)
        controls(body, [('添加提醒', lambda: safe(self, self.add_reminder))])
        self.reminder_tree = self.tree(frames['reminders'], [('title', '提醒内容'), ('due', '下次提醒'), ('status', '状态')])
        controls(frames['reminders'], [('开启 / 暂停', self.toggle_reminder), ('移除提醒', self.delete_reminder)])
        body = self.section(frames['todos'], '今天，先做好这几件事')
        entry = self.field(body, '添加待办', self.todo_title)
        entry.bind('<Return>', lambda event: self.add_todo())
        controls(body, [('加入待办', self.add_todo)])
        self.todo_tree = self.tree(frames['todos'], [('title', '待办事项'), ('status', '状态')])
        self.todo_tree.bind('<Double-1>', lambda event: self.toggle_todo())
        controls(frames['todos'], [('完成 / 恢复', self.toggle_todo), ('移除待办', self.delete_todo), ('今日小结', plugin.summary)])
        self.command_box(frames['todos'])
        self._ready = True
        self.refresh()

    def set_minutes(self, value):
        self.minutes.set(value)
        self.refresh()

    def focus(self):
        def start():
            if self.plugin.ctx.get('timer'):
                self.plugin.toggle_pause()
            else:
                self.plugin.start_focus(self.minutes.get())
        safe(self, start)

    def start_break(self):
        if self.plugin.ctx.get('timer'):
            messagebox.showinfo('休息计时', '请先结束当前计时。', parent=self)
            return
        self.plugin.start_break()
        self.refresh()

    def toggle_focus(self):
        self.app.focused = self.focus_mode.get()
        self.app.store.set('focused', self.app.focused)

    def add_reminder(self):
        title = self.reminder_title.get().strip()
        if not title:
            raise ValueError('请填写提醒内容。')
        if self.reminder_mode.get() == '指定时间':
            hour, minute = (int(part) for part in self.clock.get().split(':'))
            self.plugin.add_at(title, hour, minute)
        else:
            minutes = self.delay.get()
            self.plugin.add_reminder(title, minutes, minutes if self.repeat.get() else 0)
        self.reminder_title.set('')

    def add_todo(self):
        title = self.todo_title.get().strip()
        if title:
            self.plugin.add_todo(title)
            self.todo_title.set('')

    def toggle_todo(self):
        selected = self.todo_tree.selection()
        if not selected:
            return
        rows = self.plugin.ctx.get('todos', [])
        for item in rows:
            if item['id'] == selected[0]:
                item['done'] = not item.get('done')
                item['completed'] = datetime.now().isoformat() if item['done'] else None
                if item['done']:
                    self.plugin.ctx.emit('success')
        self.plugin.ctx.set('todos', rows)
        self.refresh()

    def toggle_reminder(self):
        selected = self.reminder_tree.selection()
        if not selected:
            return
        rows = self.plugin.ctx.get('reminders', [])
        for item in rows:
            if item['id'] == selected[0]:
                item['done'] = not item.get('done')
        self.plugin.ctx.set('reminders', rows)
        self.refresh()

    def _delete(self, tree, key):
        selected = tree.selection()
        if selected and messagebox.askyesno('移除事项', '确定移除选中的事项？', parent=self):
            self.plugin.ctx.set(key, [row for row in self.plugin.ctx.get(key, []) if row['id'] != selected[0]])
            self.refresh()

    def delete_todo(self):
        self._delete(self.todo_tree, 'todos')

    def delete_reminder(self):
        self._delete(self.reminder_tree, 'reminders')

    def resize(self, width, density):
        super().resize(width, density)
        columns = 2 if width >= 800 * density else 1
        for column in range(2):
            self.focus_grid.columnconfigure(column, weight=(3 if column == 0 else 2) if column < columns else 0)
        for index, card in enumerate((self.timer_card, self.side_card)):
            card.grid(row=index // columns, column=index % columns, sticky='new',
                      padx=(0, round(14 * density)) if columns == 2 and index == 0 else 0,
                      pady=(0, round(14 * density)))

    def _fit_contents(self):
        super()._fit_contents()
        for text in (self.next_reminder, self.todo_summary):
            text.configure(wraplength=max(160, self.side_card.body.winfo_width() - 8 * self.density))

    def refresh(self):
        if not self._ready:
            return
        ctx = self.plugin.ctx
        timer = ctx.get('timer')
        if timer:
            seconds = timer.get('remaining', 0) if timer.get('paused') else max(0, (datetime.fromisoformat(timer['due']) - datetime.now()).total_seconds())
            self.timer_label.configure(text=clock_text(seconds))
            self.timer_note.configure(text=timer['kind'] + ('已暂停' if timer.get('paused') else '进行中'))
            self.focus_button.configure(text=self.plugin.focus_label())
        else:
            try:
                minutes = self.minutes.get()
            except tk.TclError:
                minutes = 25
            self.timer_label.configure(text=f'{minutes:02d}:00')
            self.timer_note.configure(text='专注结束后，可以开始 5 分钟休息')
            self.focus_button.configure(text='开始专注')
        self.focus_mode.set(self.app.focused)
        todos, reminders = ctx.get('todos', []), ctx.get('reminders', [])
        self.replace_rows(self.todo_tree, [(row['id'], (row['title'], '已完成' if row.get('done') else '待完成')) for row in todos])
        self.replace_rows(self.reminder_tree, [(row['id'], (row['title'], datetime.fromisoformat(row['due']).strftime('%m-%d %H:%M'),
            '已暂停 / 已提醒' if row.get('done') else f'每 {row["interval"]:g} 分钟' if row.get('interval') else '已开启')) for row in reminders])
        upcoming = sorted((row for row in reminders if not row.get('done')), key=lambda row: row['due'])
        self.next_reminder.configure(text=(f'{upcoming[0]["title"]}\n{datetime.fromisoformat(upcoming[0]["due"]):%m-%d %H:%M}' if upcoming else '暂无提醒，按自己的节奏来。'))
        pending = [row['title'] for row in todos if not row.get('done')]
        self.todo_summary.configure(text='\n'.join(pending[:3]) or '暂时没有待办，先休息一下也很好。')


class ShortcutsPage(HomePage):
    def __init__(self, hub, plugin):
        super().__init__(hub, plugin)
        body = self.section(self, '常用入口与工作场景')
        label(body, '双击入口即可打开；工作场景可以一次打开一组应用。', color=MUTED, size=8).pack(anchor='w')
        self.tree_view = self.tree(body, [('name', '名称'), ('kind', '类型'), ('target', '目标')])
        plugin.tree = self.tree_view
        self.tree_view.bind('<Double-1>', lambda event: plugin.run())
        controls(body, [('打开', plugin.run), ('添加入口', plugin.add), ('编辑', plugin.edit),
                        ('移除', plugin.delete), ('新建场景', plugin.scene)])
        body = self.section(self, '系统快捷操作')
        controls(body, [('静音 / 恢复', lambda: plugin.system('mute')), ('音量 −', lambda: plugin.system('volume_down')),
                        ('音量 ＋', lambda: plugin.system('volume_up')), ('锁定电脑', lambda: plugin.system('lock'))])
        self.command_box(self)
        self.refresh()

    def refresh(self):
        if not hasattr(self, 'tree_view'):
            return
        self.replace_rows(self.tree_view, [(item['id'], (item['name'], item['kind'], item['target'])) for item in self.plugin.items()])


class UsagePage(HomePage):
    def __init__(self, hub, plugin):
        super().__init__(hub, plugin)
        self._ready = False
        frames = self.tabs([('overview', '应用概览'), ('manage', '分类与限时')])
        from desktop_pet.usage_dashboard import UsageContent
        self.charts = UsageContent(self.app, frames['overview'], manage=lambda: self.select_tab('manage'))
        self.charts.pack(fill='both', expand=True)
        self.charts.pack_propagate(False)
        self.app.usage_dashboard = self.charts
        body = self.section(frames['manage'], '应用分类与每日限时')
        label(body, '先选择应用，再修改分类或限时。修改保存在本机。', color=MUTED, size=8).pack(anchor='w')
        self.tree_view = self.tree(body, [('app', '应用'), ('category', '分类'), ('duration', '使用时长'), ('limit', '每日限时')])
        plugin.tree = self.tree_view
        controls(body, [('设置分类', plugin.category), ('设置每日限时', plugin.limit)])
        controls(body, [('连续使用提醒', plugin.break_setting), ('暂停 / 恢复统计', plugin.toggle)])
        self.status = label(body, '', color=MUTED, anchor='w', justify='left')
        self.status.pack(fill='x', pady=10)
        self._ready = True
        self.refresh()

    def resize(self, width, density):
        super().resize(width, density)
        height = max(360, self.hub.viewport.winfo_height() - self.winfo_y() - round(80 * density))
        self.charts.configure(height=height)
        self.charts._schedule_draw()

    def refresh(self):
        if not self._ready:
            return
        self.charts.refresh()
        records = self.charts._records
        self.plugin.current_records = records
        from desktop_pet.ui import duration
        limits = self.plugin._limits_by_id()
        self.replace_rows(self.tree_view, [(record.id, (record.display, record.label, duration(record.seconds),
            f'{limits[record.id]:g} 分钟' if limits.get(record.id) else '未设置')) for record in records])
        self.status.configure(text=('正在统计' if self.plugin.ctx.get('enabled', True) else '已暂停统计') +
                              f' · 连续使用 {self.plugin.ctx.get("break_minutes", 50)} 分钟后提醒休息')


class SettingsRecoveryPage(HomePage):
    """Only a recovery route; settings and appearance have one Qt implementation."""
    def __init__(self, hub, category):
        super().__init__(hub)
        body = self.section(self, '打开新版小屋')
        label(body, '外观、动作和设置已整合到新版界面。', color=MUTED).pack(anchor='w')
        def retry():
            self.app.qt_hub_failed = False
            host = getattr(self.app, 'qt_hub_host', None)
            if host is not None and host.closed:
                self.app.qt_hub_host = None
            self.app.show_hub(category)
        controls(body, [('重试打开', retry)])


def build_page(hub, key):
    """Plugins may override a category with build_page(parent) -> Tk widget."""
    if key == 'settings':
        return SettingsRecoveryPage(hub, key)
    plugin = hub.app.plugins.plugins.get(key)
    if plugin is None:
        return None
    if key == 'companion':
        return SettingsRecoveryPage(hub, key)
    custom = getattr(plugin, 'build_page', None)
    if custom:
        page = custom(hub.content)
        if page is not None:
            plugin.page = page
        return page
    page_type = {'productivity': ProductivityPage, 'shortcuts': ShortcutsPage,
                 'usage': UsagePage}.get(key)
    return page_type(hub, plugin) if page_type else None
