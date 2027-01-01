"""Snapshot-only hub pages. Mutations always go through the host command bridge."""
from datetime import date
from PySide6.QtCore import Qt, QSignalBlocker, QTimer
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,
    QCheckBox,QComboBox,QPushButton,QSlider,QSpinBox,QLineEdit,QDialog,
    QDialogButtonBox,QMessageBox,
    QProgressBar,QInputDialog,QSizePolicy)
from .timer_card import TimerCard
from .common import Card, CardColumns, Scene, button, clear_layout, duration, label, row, set_checked


def _clear_rows(layout):
    # deleteLater alone leaves the old controls on screen for one frame.
    for i in range(layout.count()):
        layout.itemAt(i).widget().hide()
    clear_layout(layout)


class TodayCard(Card):
    """Shared tasks and next reminder for daily and research views."""
    def __init__(self, owner):
        super().__init__(bare=True)
        self.owner = owner
        manage = button('管理', 'edit')
        manage.setProperty('chrome', True)
        manage.setFixedWidth(76)
        manage.clicked.connect(lambda: owner.select_page('focus'))
        self.layout.addWidget(row(label('待办与提醒', 'cardTitle'), manage))
        self.task_rows = QVBoxLayout()
        self.task_rows.setSpacing(4)
        self.task_signature = None
        self.layout.addLayout(self.task_rows)
        self.layout.addStretch()
        self.reminder_time = label('', 'eyebrow', False)
        self.next_reminder = label('', 'muted')
        self.next_reminder.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.reminder = row(self.reminder_time, self.next_reminder)
        self.reminder.layout().setStretch(1, 1)
        self.layout.addWidget(self.reminder)
        report = button('今日报告', 'chart')
        report.setProperty('chrome', True)
        def open_report():
            owner.select_page('workbench', tool='report')
            owner.dispatch('report.select', {'period':'0'}, report)
        report.clicked.connect(open_report)
        add_task = button('添加待办', 'plus')
        def add():
            owner.select_page('focus')
            owner.page_widgets['focus'].quick_todo.setFocus()
        add_task.clicked.connect(add)
        self.layout.addWidget(row(add_task, report))

    def update_snapshot(self, s):
        today = date.today()
        todos = s.get('todos', [])
        pending = [item for item in todos if not item.get('done')]
        visible = pending[:3]
        if len(visible) < 3:
            for item in todos:
                if item.get('done'):
                    visible.append(item)
                    if len(visible) == 3:
                        break
        signature = [(item.get('id'), item.get('title'), item.get('done')) for item in visible]
        if signature != self.task_signature:
            self.task_signature = signature
            _clear_rows(self.task_rows)
            if not visible:
                empty = label('暂无待办', 'muted')
                empty.setAlignment(Qt.AlignCenter)
                empty.setMinimumHeight(84)
                self.task_rows.addWidget(empty)
            for item in visible:
                check = QCheckBox()
                title = item.get('title', '')
                check.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                check.setAccessibleName(title)
                check.setToolTip(title)
                font = check.font()
                font.setStrikeOut(bool(item.get('done')))
                check.setFont(font)
                check.setChecked(bool(item.get('done')))
                task_id = item.get('id')
                check.setEnabled(bool(task_id))
                check.clicked.connect(lambda done, key=task_id, box=check: self.toggle_task(key, done, box))
                self.task_rows.addWidget(check)
            self._fit_tasks()
        reminder = min((r for r in s.get('reminders', []) if not r.get('done') and not r.get('paused')),
                       key=lambda r: str(r.get('due', '')), default=None)
        self.reminder.setVisible(bool(reminder))
        if reminder:
            due = str(reminder.get('due', ''))[5:16].replace('T', ' ')
            if str(reminder.get('due', '')).startswith(today.isoformat()):
                due = due[-5:]
            self.reminder_time.setText(f'提醒  ·  {due}')
        self.next_reminder.setText(reminder.get('title', '') if reminder else '')
        return len(pending)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_tasks()

    def _fit_tasks(self):
        for i, (_, title, _) in enumerate(self.task_signature or ()):
            check = self.task_rows.itemAt(i).widget()
            text = check.fontMetrics().elidedText(title, Qt.ElideRight, max(90, self.width()-76))
            check.setText(text.replace('&', '&&'))

    def toggle_task(self, key, done, box):
        box.setChecked(not done)
        self.owner.dispatch('todo.toggle', {'id': key, 'done': done}, box)


class HomePage(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.signature = None
        self.columns = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        self.scene = Scene('home')
        self.scene.setMinimumHeight(148)
        self.scene.setMaximumHeight(282)
        outer.addWidget(self.scene, 1)
        self.countdown = TimerCard(owner)
        self.today = TodayCard(owner)
        self.task_rows = self.today.task_rows
        self.reminder = self.today.reminder
        self.next_reminder = self.today.next_reminder
        self.reminder_time = self.today.reminder_time
        outer.addWidget(CardColumns(self.countdown, self.today, breakpoint=715))
        self.fav_card = Card(margins=(18, 8, 18, 14), spacing=5, bare=True)
        self.favorites = QGridLayout()
        edit = button('编辑', 'edit')
        edit.setFixedWidth(76)
        edit.setProperty('chrome', True)
        edit.clicked.connect(owner.edit_favorites)
        self.fav_card.layout.addWidget(row(label('常用操作', 'cardTitle'), edit))
        self.empty = label('将常用动作和工具添加到这里。', 'muted')
        self.fav_card.layout.addWidget(self.empty)
        self.fav_card.layout.addLayout(self.favorites)
        outer.addWidget(self.fav_card)
        self.input = QLineEdit()
        self.input.setObjectName('commandInput')
        self.input.setPlaceholderText('输入指令，如「10 分钟后提醒我喝水」')
        self.input.setClearButtonEnabled(True)
        self.input.setMinimumHeight(26)
        self.input.setToolTip('本地规则解析，不上传输入内容。')
        self.input.setMaxLength(1000)
        self.send = button('执行', 'play')
        self.send.clicked.connect(self.run_command)
        self.input.returnPressed.connect(self.run_command)
        self.send.setFixedSize(96, 42)
        outer.addWidget(row(self.input, self.send))

    def run_command(self):
        text = self.input.text().strip()
        if not text:
            return

        def done(_):
            if self.input.text().strip() == text:
                self.input.clear()

        self.owner.dispatch('command.run', {'text': text}, self.send, done)

    def update_snapshot(self, s):
        self.countdown.update_snapshot(s)
        pending = self.today.update_snapshot(s)
        today = date.today()
        self.scene.set_moment(s)
        self.scene.kicker.setText(f"{today.month} 月 {today.day} 日    ·    星期{'一二三四五六日'[today.weekday()]}")
        minutes = s.get('summary', {}).get('focus_minutes', 0)
        self.scene.caption.setText(f'今日专注 {minutes:g} 分钟    ·    {pending} 件待办')
        actions = {a['id']: a for a in s.get('actions', [])}
        sig = [(key, actions[key]['title'], actions[key].get('enabled', True))
               for key in s.get('favorites', []) if key in actions]
        if sig != self.signature:
            self.empty.setVisible(not sig)
            self.signature = sig
            _clear_rows(self.favorites)
            icons = {'companion': 'heart', 'productivity': 'clock'}
            for key, title, enabled in sig:
                shortcut = button(title, icons.get(key.partition('.')[0], 'spark'))
                shortcut.setToolTip(title)
                shortcut.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                shortcut.setEnabled(enabled)
                shortcut.clicked.connect(lambda checked=False, k=key, w=shortcut: self.invoke(k, w))
                self.favorites.addWidget(shortcut, 0, self.favorites.count())
            self.columns = len(sig)
            self._arrange_favorites()

    def invoke(self, key, control):
        if key.startswith('companion.'):
            self.owner.dispatch('action.invoke', {'id': key}, control, lambda _: self.scene.play_clip(key))
        else:
            self.owner.dispatch('action.invoke', {'id': key}, control)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange_favorites()

    def _arrange_favorites(self):
        if not self.signature:
            return
        width = self.width() - 38
        count = len(self.signature)
        columns = count if width >= count * 170 else min(2, count)
        if columns != self.columns:
            self.columns = columns
            buttons = [self.favorites.takeAt(0).widget() for _ in range(count)]
            for i, shortcut in enumerate(buttons):
                self.favorites.addWidget(shortcut, i // columns, i % columns)
        for i, (_, title, _) in enumerate(self.signature):
            shortcut = self.favorites.itemAt(i).widget()
            text = shortcut.fontMetrics().elidedText(title, Qt.ElideRight, max(40, width // columns - 66))
            shortcut.setText(text.replace('&', '&&'))

class InteractionPage(QWidget):
    def __init__(self,owner):
        super().__init__();self.owner=owner;self.sig=None
        l=QVBoxLayout(self);l.setContentsMargins(0,0,0,0);l.setSpacing(15)
        h=QVBoxLayout();self.scene=Scene('interaction','嗨，今天也一起加油呀。');self.scene.setMinimumHeight(280);h.addWidget(self.scene)
        side=Card('播放动作');sl=side.layout
        self.actions=QGridLayout();sl.addLayout(self.actions);h.setSpacing(16);h.addWidget(side);l.addLayout(h)
        library = button('管理动作库', 'grid')
        library.setFixedWidth(142)
        def open_library():
            owner.select_page('workbench', tool='custom')
        library.clicked.connect(open_library)
        sl.addWidget(row(label('播放结束后自动回到待机', 'muted'), library))
        l.addStretch()
    def update_snapshot(self,s):
        self.scene.set_moment(s, greet=False)
        actions=[a for a in s.get('actions',[]) if a.get('category')=='companion']
        sig=repr(actions)
        if sig!=self.sig:
            self.sig=sig;clear_layout(self.actions)
            for i,a in enumerate(actions):
                b=button(a['title'],'heart');b.setMinimumHeight(55);b.setEnabled(a.get('enabled',True));b.clicked.connect(lambda checked=False,k=a['id'],w=b:self.owner.dispatch('action.invoke',{'id':k},w,lambda _:self.scene.play_clip(k)));self.actions.addWidget(b,i//2,i%2)
            if not actions:self.actions.addWidget(label('互动插件未启用，请前往设置查看。','muted'),0,0)


class _UsageItem(QWidget):
    """Update a visible record without recreating its controls or losing focus."""
    def __init__(self, page, is_app):
        super().__init__()
        self.record = None
        self.is_app = is_app
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        self.name = label('', wrap=False)
        self.elapsed = label('', wrap=False)
        self.elapsed.setMinimumWidth(self.elapsed.fontMetrics().horizontalAdvance('000:00:00'))
        self.elapsed.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if is_app:
            details = QVBoxLayout()
            details.setSpacing(2)
            self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.note = label('', 'muted')
            details.addWidget(self.name)
            details.addWidget(self.note)
            layout.addLayout(details, 1)
            layout.addWidget(self.elapsed)
            for title, icon, action in (('分类', 'folder', page.change_category), ('限时', 'clock', page.change_limit)):
                control = button(title, icon)
                control.clicked.connect(lambda checked=False, fn=action: fn(self.record))
                layout.addWidget(control)
        else:
            self.name.setMinimumWidth(48)
            self.bar = QProgressBar()
            self.bar.setRange(0, 1000)
            self.bar.setTextVisible(False)
            self.bar.setFixedHeight(10)
            layout.addWidget(self.name)
            layout.addWidget(self.bar, 1)
            layout.addWidget(self.elapsed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.is_app and self.record:
            self._fit_name()

    def _fit_name(self):
        title = self.record.get('display') or self.record['id']
        self.name.setText(self.name.fontMetrics().elidedText(title, Qt.ElideRight, self.name.width()))

    def sync(self, record, maximum):
        seconds = record.get('seconds', 0)
        if not self.is_app:
            self.bar.setValue(round(seconds / maximum * 1000))
        if self.record == record:
            return
        old = self.record
        self.record = record.copy()
        self.elapsed.setText(duration(seconds))
        if old and all(old.get(key) == record.get(key) for key in ('display', 'category', 'limit')):
            return
        if not self.is_app:
            self.name.setText(record['day'][5:] if 'day' in record else record['name'])
        else:
            self._fit_name()
            self.name.setToolTip(record.get('display') or record['id'])
            limit = f"每日 {record['limit']} 分钟" if record.get('limit') else '不限时'
            self.note.setText(f"{record.get('category', '其他')} · {limit}")


class UsagePage(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.snapshot = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.status = label('正在读取使用记录…', 'muted')
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addWidget(row(label('时间回顾', 'heading'), self.status))
        self.range = QComboBox()
        for title, days in [('今天', 1), ('近 7 天', 7), ('近 30 天', 30)]:
            self.range.addItem(title, days)
        self.range.activated.connect(lambda index: owner.dispatch(
            'usage.range', {'days': self.range.itemData(index)}, self.range))
        self.scope = QComboBox()
        self.scope.addItem('全部记录', 'all')
        self.scope.addItem('屏幕上的应用', 'screen')
        self.scope.activated.connect(lambda index: owner.dispatch(
            'usage.scope', {'scope': self.scope.itemData(index)}, self.scope))
        self.pause = button('暂停统计', 'pause')
        self.pause.clicked.connect(lambda: owner.dispatch(
            'usage.enabled', {'enabled': not self.snapshot.get('usage', {}).get('enabled', True)}, self.pause))
        layout.addWidget(row(self.range, self.scope, self.pause))
        self.total = label('—', 'timer')
        self.total.setStyleSheet('font-size:32px;font-weight:600;')
        self.total.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.daily = Card()
        self.daily.layout.addWidget(row(label('累计使用', 'cardTitle'), self.total))
        self.apps = Card('应用使用排行')
        self.categories = Card('分类使用分布')
        self.groups = {}
        for card, key in [(self.daily, 'day'), (self.apps, 'id'), (self.categories, 'name')]:
            rows = QVBoxLayout()
            rows.setSpacing(8)
            empty = label('暂无使用记录', 'muted')
            card.layout.addLayout(rows)
            card.layout.addWidget(empty)
            card.layout.addStretch()
            self.groups[key] = (rows, empty, {})
        rest = Card('连续使用提醒')
        self.break_minutes = QSpinBox()
        self.break_minutes.setRange(0, 1440)
        self.break_minutes.setSuffix(' 分钟')
        self.break_minutes.setSpecialValueText('关闭')
        self.break_dirty = False
        self.break_minutes.valueChanged.connect(lambda value: setattr(self, 'break_dirty', True))
        save = button('保存', 'check')
        save.clicked.connect(lambda: owner.dispatch('usage.break', {'minutes': self.break_minutes.value()},
                                                     save, lambda result: setattr(self, 'break_dirty', False)))
        rest.layout.addWidget(row(self.break_minutes, save))
        rest.layout.addWidget(label('设为 0 可关闭提醒。使用统计只记录应用时长。', 'muted'))
        rest.layout.addStretch()
        layout.addWidget(CardColumns(self.daily, self.apps, breakpoint=830))
        layout.addWidget(CardColumns(self.categories, rest))
        layout.addStretch()

    def _sync_rows(self, key, records):
        layout, empty, items = self.groups[key]
        empty.setVisible(not records)
        maximum = max(1, max((r.get('seconds', 0) for r in records), default=0)) if key != 'id' else 1
        for old in items.keys() - {rec[key] for rec in records}:
            item = items.pop(old)
            layout.removeWidget(item)
            item.hide()
            item.deleteLater()
        for position, record in enumerate(records):
            identity = record[key]
            if identity not in items:
                items[identity] = _UsageItem(self, key == 'id')
            item = items[identity]
            if position >= layout.count() or layout.itemAt(position).widget() is not item:
                layout.insertWidget(position, item)
            item.sync(record, maximum)

    def update_snapshot(self, s):
        self.snapshot = s
        usage = s.get('usage', {})
        error = usage.get('error')
        enabled = usage.get('enabled', True)
        self.status.setText(f'读取失败 · {error}' if error else ('正在记录' if enabled else '统计已暂停'))
        self.total.setText('—' if error else duration(usage.get('total', 0)))
        self.pause.setText('暂停统计' if enabled else '恢复统计')
        for combo, value in [(self.range, usage.get('days', 1)), (self.scope, usage.get('scope', 'all'))]:
            with QSignalBlocker(combo):
                combo.setCurrentIndex(max(0, combo.findData(value)))
        if not self.break_dirty:
            with QSignalBlocker(self.break_minutes):
                self.break_minutes.setValue(int(usage.get('break_minutes', 0) or 0))
        for key, group in [('day', 'daily'), ('id', 'records'), ('name', 'categories')]:
            self._sync_rows(key, [] if error else usage.get(group, []))
            self.groups[key][1].setText('记录暂不可用' if error else '暂无使用记录')

    def change_category(self, app):
        dialog = QDialog(self.owner)
        dialog.setWindowTitle('应用分类')
        dialog.setMinimumWidth(380)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label('应用分类', 'cardTitle'))
        choice = QComboBox()
        choice.addItems([x['label'] for x in self.snapshot.get('usage', {}).get('category_choices', [])])
        choice.setCurrentText(app.get('category') or '')
        layout.addWidget(choice)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(lambda: self.owner.dispatch(
            'usage.category', {'id': app['id'], 'category': choice.currentText()},
            buttons.button(QDialogButtonBox.StandardButton.Save), lambda _: dialog.accept()))
        self.owner.keep_dialog(dialog)
        dialog.open()

    def change_limit(self,a):
        value,ok=QInputDialog.getInt(self,'每日限时','分钟（0 为关闭；只提醒，不结束进程）',int(a.get('limit',0) or 0),0,1440)
        if ok:self.owner.dispatch('usage.limit',{'id':a['id'],'minutes':value})


class SettingsPage(QWidget):
    def __init__(self,owner):
        super().__init__();self.owner=owner;self.plugin_sig=None
        l=QVBoxLayout(self);l.setContentsMargins(0,0,0,0);l.setSpacing(15)
        l.addWidget(label('设置', 'heading'))
        display=Card('角色显示');self.visible=QCheckBox('显示桌面角色');self.visible.toggled.connect(lambda v:owner.dispatch('settings.visible',{'visible':v},self.visible))
        self.recall = button('找回角色', 'eye')
        self.recall.setToolTip('显示小汐并移到鼠标所在屏幕的右下角')
        self.recall.clicked.connect(lambda: owner.dispatch('settings.recall', {}, self.recall))
        display.layout.addWidget(row(self.visible, self.recall))

        self.scale_group = QWidget()
        sizes = QVBoxLayout(self.scale_group)
        sizes.setContentsMargins(0, 0, 0, 0)
        self.scale = QSlider(Qt.Orientation.Horizontal)
        self.scale.setRange(50, 125)
        self.scale.setAccessibleName('角色大小')
        self.scale.setToolTip('拖动调整大小，也可按住 Ctrl 在角色上滚动鼠标')
        self.scale_value = label('80%')
        self.scale_presets = {}
        for title, value in [('小巧', 60), ('标准', 80), ('放大', 100)]:
            preset = QPushButton(f'{title} {value}%')
            preset.setProperty('timerTab', True)
            preset.setCheckable(True)
            preset.setCursor(Qt.CursorShape.PointingHandCursor)
            preset.clicked.connect(lambda _, v=value: self._apply_scale(v))
            self.scale_presets[value] = preset
        sizes.addWidget(row(label('角色大小'), self.scale, self.scale_value))
        sizes.addWidget(row(*self.scale_presets.values()))
        display.layout.addWidget(self.scale_group)
        self.scale_commit = QTimer(self)
        self.scale_commit.setSingleShot(True)
        self.scale_commit.setInterval(160)
        self.scale.valueChanged.connect(self._show_scale)
        self.scale.sliderPressed.connect(self.scale_commit.stop)
        self.scale_commit.timeout.connect(self._apply_scale)
        self.scale.actionTriggered.connect(lambda _: self.scale_commit.start() if not self.scale.isSliderDown() else None)
        self.scale.sliderReleased.connect(self._apply_scale)
        self.drag_mode = QComboBox()
        for title, mode in [('直接拖动', 'free'), ('按住 Shift 拖动', 'shift'), ('固定位置', 'locked')]:
            self.drag_mode.addItem(title, mode)
        self.drag_mode.setToolTip('固定位置时，单击、双击和右键仍可使用。')
        self.drag_mode.activated.connect(lambda index: owner.dispatch(
            'settings.drag_mode', {'mode': self.drag_mode.itemData(index)}, self.drag_mode))
        display.layout.addWidget(row(label('拖动方式'), self.drag_mode))
        general=Card('通用');self.startup=QCheckBox('开机启动');self.startup.toggled.connect(lambda v:owner.dispatch('settings.startup',{'enabled':v},self.startup));general.layout.addWidget(self.startup)
        self.focused=QCheckBox('专注模式：减少角色动作与闲聊');self.focused.toggled.connect(lambda v:owner.dispatch('settings.focused',{'enabled':v},self.focused));general.layout.addWidget(self.focused)
        self.double=QComboBox();self.double.activated.connect(lambda index:owner.dispatch('settings.double_click',{'id':self.double.itemData(index)},self.double));general.layout.addWidget(row(label('双击角色'),self.double));l.addWidget(general)
        desktop = Card('桌面交互')
        self.desktop_controls = {}
        for key, title, hint in (
            ('snap', '靠近屏幕边缘时吸附', '在屏幕边缘附近松开鼠标，角色会自动贴边。'),
            ('fullscreen', '全屏时自动避让', '同一屏幕上有全屏应用时暂时隐藏角色。'),
            ('smooth', '平滑动效与点击回弹', '点击轻弹、快速甩动后滑行、显隐淡入淡出。开启贴边吸附时会平滑靠边。'),
            ('passthrough', '透明区域允许点击穿透', '点击角色周围的透明区域时，直接操作下方窗口。'),
        ):
            box = QCheckBox(title)
            box.setToolTip(hint)
            box.toggled.connect(lambda checked, k=key, b=box: owner.dispatch(
                'settings.desktop', {'key': k, 'enabled': checked}, b))
            self.desktop_controls[key] = box
            desktop.layout.addWidget(box)
        self.motion_card = Card('陪伴动作')
        self.motion_controls = {}
        for key, title in [('actions', '自主动作与离开后迎接'), ('responses', '待办、计时、Codex 与提醒联动')]:
            box = QCheckBox(title)
            box.toggled.connect(lambda checked, k=key, b=box: owner.dispatch(
                'settings.behavior', {'key': k, 'enabled': checked}, b))
            self.motion_controls[key] = box
            self.motion_card.layout.addWidget(box)
        self.frequency = QComboBox()
        for text, key in [('偶尔 · 4–7 分钟','low'), ('适中 · 100–180 秒','normal'), ('活泼 · 45–90 秒','high')]:
            self.frequency.addItem(text, key)
        self.frequency.activated.connect(lambda i: owner.dispatch(
            'settings.frequency', {'value': self.frequency.itemData(i)}, self.frequency))
        self.motion_card.layout.addWidget(row(label('间隔'), self.frequency))
        self.motion_card.layout.addWidget(label('专注或免打扰时暂停，仍可手动点播。','muted'))
        notify=Card('通知');self.dnd=QCheckBox('免打扰');self.dnd.toggled.connect(lambda v:owner.dispatch('settings.dnd',{'enabled':v},self.dnd));notify.layout.addWidget(self.dnd)
        notify.layout.addWidget(label('开启后提醒只进入记录，不显示气泡；与专注模式不同。','muted'))
        history=button('通知记录','history');history.clicked.connect(owner.show_history);notify.layout.addWidget(history);l.addWidget(notify)
        shortcuts=Card('鼠标与快捷键')
        shortcuts.layout.addWidget(label('单击收放小屋  ·  右键开关菜单  ·  中键点头\nCtrl + 单击打开工作台  ·  Ctrl + 滚轮缩放角色', 'muted'))
        self.hotkey=label('呼出小屋：Ctrl + Alt + P','muted');shortcuts.layout.addWidget(self.hotkey)
        self.favorite_hotkeys=QCheckBox('启用收藏热键（重启生效）');self.favorite_hotkeys.toggled.connect(lambda v:owner.dispatch('settings.favorite_hotkeys',{'enabled':v},self.favorite_hotkeys));shortcuts.layout.addWidget(self.favorite_hotkeys)
        self.favorite_status = label('', 'muted')
        self.favorite_status.setWordWrap(True)
        shortcuts.layout.addWidget(self.favorite_status)
        f=button('编辑四个常用操作','edit');f.clicked.connect(owner.edit_favorites);shortcuts.layout.addWidget(f);l.addWidget(shortcuts)
        self.plugins=Card('插件');self.plugin_rows=QVBoxLayout();self.plugins.layout.addLayout(self.plugin_rows);self.plugins.layout.addWidget(label('更改启用状态后重启生效。插件按当前用户权限运行，只安装可信代码。','muted'))
        folder=button('打开插件目录','folder');folder.clicked.connect(lambda:owner.dispatch('plugins.open',{},folder));self.plugins.layout.addWidget(folder);l.addWidget(self.plugins)
        data=Card('本地数据');data.layout.addWidget(label('数据保存在本机。备份前请完全退出桌宠，再复制整个 data 文件夹。','muted'))
        opened=button('打开数据目录','folder');opened.clicked.connect(lambda:owner.dispatch('data.open',{},opened))
        data.layout.addWidget(opened);l.addWidget(data)
        for card in (general,notify,shortcuts,self.plugins,data):l.removeWidget(card)
        run=Card('后台运行');run.layout.addWidget(label('收起小屋不会退出桌宠，计时和提醒继续运行。','muted'))
        quit_button=button('退出桌宠','close');quit_button.clicked.connect(owner.confirm_exit);run.layout.addWidget(quit_button)
        l.addWidget(CardColumns(display,general,desktop,self.motion_card,notify,shortcuts,self.plugins,data,run))
        self.focused.setText('专注模式：减少动作与闲聊')
        opened.setText('数据目录')
        l.addStretch()

    def _show_scale(self, value):
        self.scale_value.setText(f'{value}%')
        for percent, preset in self.scale_presets.items():
            set_checked(preset, percent == value)

    def _apply_scale(self, value=None):
        self.scale_commit.stop()
        if value is not None:
            self.scale.setValue(value)
            self._show_scale(value)
        self.owner.dispatch('settings.scale', {'scale': self.scale.value()/100}, self.scale_group)

    def update_snapshot(self,s):
        settings=s.get('settings',{})
        if not self.owner.is_pending(self.visible):set_checked(self.visible,settings.get('pet_visible',True))
        pending = self.owner.is_pending(self.scale_group)
        if not self.scale.isSliderDown() and not self.scale_commit.isActive() and not pending:
            self.scale.setValue(round(settings.get('scale', .8)*100))
            self._show_scale(self.scale.value())
        self.scale_group.setEnabled(bool(settings.get('renderer_mode')) and not pending)
        desktop = settings.get('desktop', {})
        for key, box in self.desktop_controls.items():
            if not self.owner.is_pending(box):
                set_checked(box, desktop.get(key, True))
        if not self.owner.is_pending(self.drag_mode):
            with QSignalBlocker(self.drag_mode):
                self.drag_mode.setCurrentIndex(max(0, self.drag_mode.findData(settings.get('drag_mode', 'free'))))
        prefs = settings.get('behavior', {})
        if not isinstance(prefs, dict):
            prefs = {}
        self.motion_card.setVisible(bool(settings.get('renderer_mode', False)))
        for key, box in self.motion_controls.items():
            if not self.owner.is_pending(box):
                set_checked(box, prefs.get(key, True))
        if not self.owner.is_pending(self.frequency):
            with QSignalBlocker(self.frequency):
                self.frequency.setCurrentIndex(self.frequency.findData(prefs.get('frequency', 'normal')))
            self.frequency.setEnabled(self.motion_controls['actions'].isChecked())
        if not self.owner.is_pending(self.startup):
            startup = settings.get('startup')
            self.startup.setEnabled(startup is not None)
            self.startup.setText('开机启动' if startup is not None else '开机启动（读取失败）')
            set_checked(self.startup, bool(startup))
        for control,value in [(self.focused,s.get('focused',False)),(self.dnd,s.get('dnd',False)),(self.favorite_hotkeys,settings.get('favorite_hotkeys',False))]:
            if not self.owner.is_pending(control):set_checked(control,value)
        actions=[a for a in s.get('actions',[]) if a.get('category')=='companion'];ids=[self.double.itemData(i) for i in range(self.double.count())]
        if ids!=[a['id'] for a in actions] and not self.double.view().isVisible():
            with QSignalBlocker(self.double):
                self.double.clear()
                for a in actions:self.double.addItem(a['title'],a['id'])
        if not self.owner.is_pending(self.double):
            with QSignalBlocker(self.double):self.double.setCurrentIndex(self.double.findData(settings.get('double_click','companion.wave')))
        info = '收藏操作：Ctrl + Alt + 1～4'
        if settings.get('favorite_hotkeys_active'):
            registered = settings.get('favorite_registered', [])
            missing = [str(slot + 1) for slot in range(4) if slot not in registered]
            if missing:
                info += ' · 未注册成功的数字键 ' + '、'.join(missing)
        self.favorite_status.setText(info)
        self.hotkey.setText('呼出小屋：Ctrl + Alt + P'+('' if settings.get('hotkey_registered') else ' · 未注册成功，可单击角色或使用托盘'))
        sig=repr(s.get('plugins',[]))
        if sig!=self.plugin_sig:
            self.plugin_sig=sig;clear_layout(self.plugin_rows)
            for p in s.get('plugins',[]):
                c=QCheckBox(p.get('name',p['id'])+'  '+str(p.get('version','')));c.setChecked(p.get('enabled',True));c.setToolTip(p.get('description','')+'\n能力：'+str(p.get('permissions',[])))
                c.toggled.connect(lambda value,key=p['id'],w=c:self.owner.dispatch('plugin.enabled',{'id':key,'enabled':value},w))
                info=button('说明','info');info.clicked.connect(lambda checked=False,record=p:QMessageBox.information(self,record.get('name',record['id']),record.get('description','暂无说明')+'\n\n使用能力：'+ '、'.join(record.get('permissions',[]))))
                self.plugin_rows.addWidget(row(c,label(str(p.get('status','')),'muted'),info))
            if not s.get('plugins'):self.plugin_rows.addWidget(label('未发现插件，请检查插件目录。','muted'))
