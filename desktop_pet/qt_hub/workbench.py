"""One in-place workspace for companion controls and local tools."""
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QVBoxLayout, QWidget, QSizePolicy)

from .common import Card, button, label, clear_layout, set_checked
from .presence_panel import PresencePanel
from .custom_panel import CustomPanel
from .report_panel import ReportPanel
from .research_panel import ResearchPanel
from .codex_panel import CodexPanel
from ..services.workbench import CONDITIONS, DELAYS, EVENTS


class RulesPanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.clips = {}
        self.bindings = {}
        self.conditions = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        events = Card('事件回应')
        self.event = QComboBox()
        for key, title in EVENTS.items():
            self.event.addItem(title, key)
        self.action = QComboBox()
        self.action.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.preview = button('试播', 'play', True)
        self.preview.setMinimumWidth(90)
        fields = QGridLayout()
        fields.setHorizontalSpacing(12)
        fields.setVerticalSpacing(6)
        events.layout.addLayout(fields)
        self.event.currentIndexChanged.connect(self.refresh_selection)
        self.action.activated.connect(self.bind)
        self.preview.clicked.connect(lambda: owner.dispatch('rules.preview', {
            'event': self.event.currentData()}, self.preview))
        self.delay = QComboBox()
        for seconds in DELAYS:
            self.delay.addItem(f'{seconds} 秒', seconds)
        self.delay.activated.connect(lambda i: owner.dispatch(
            'rules.delay', {'seconds': self.delay.itemData(i)}, self.delay))
        for i, (title, control) in enumerate((
                ('触发事件', self.event), ('播放动作', self.action), ('最短间隔', self.delay))):
            control.setAccessibleName(title)
            fields.addWidget(label(title, 'eyebrow'), 0, i)
            fields.addWidget(control, 1, i)
        fields.setColumnStretch(0, 3)
        fields.setColumnStretch(1, 3)
        fields.setColumnStretch(2, 2)
        self.condition = QComboBox()
        self.condition.setAccessibleName('应用条件')
        for key, title in CONDITIONS.items():
            self.condition.addItem(title, key)
        self.condition.activated.connect(lambda i: owner.dispatch('rules.condition', {
            'event': self.event.currentData(), 'condition': self.condition.itemData(i)}, self.condition))
        check = button('检查条件', 'check')
        check.clicked.connect(lambda: owner.dispatch('rules.check', {'event': self.event.currentData()}, check))
        fields.addWidget(self.condition, 2, 0)
        fields.addWidget(check, 2, 1)
        fields.addWidget(self.preview, 2, 2)
        self.delay.setToolTip('同一动作两次自动回应的最短间隔')
        events.layout.addWidget(label('检查条件不会播放。试播会显示角色。最短间隔适用于所有事件。', 'muted'))
        layout.addWidget(events)
        pool = Card('待机动作池')
        pool.layout.addWidget(label('小汐会在待机时随机播放已选动作。取消全选可关闭随机播放。', 'muted'))
        self.boxes = {}
        self.choices = QGridLayout()
        self.choices.setHorizontalSpacing(12)
        pool.layout.addLayout(self.choices)
        pool.layout.addWidget(label('播放频率可在「设置」中调整。', 'muted'))
        layout.addWidget(pool)
        history = Card('最近触发')
        self.log = label('', 'muted')
        history.layout.addWidget(self.log)
        layout.addWidget(history)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_names()

    def fit_names(self):
        width = max(64, (self.width() - 72) // 3 - 38)
        for key, check in self.boxes.items():
            text = check.fontMetrics().elidedText(self.clips[key], Qt.TextElideMode.ElideRight, width)
            check.setText(text.replace('&', '&&'))

    def bind(self, index):
        self.owner.dispatch('rules.bind', {'event': self.event.currentData(),
                            'clip': self.action.itemData(index)}, self.action)

    def refresh_selection(self):
        clip = self.bindings.get(self.event.currentData(), '')
        with QSignalBlocker(self.action):
            self.action.setCurrentIndex(self.action.findData(clip))
        if not self.owner.is_pending(self.condition):
            self.condition.setCurrentIndex(self.condition.findData(self.conditions.get(self.event.currentData(), '')))
        self.preview.setEnabled(bool(clip) and not self.owner.is_pending(self.preview))

    def update_snapshot(self, s):
        data = s['rules']
        self.setEnabled(data['available'])
        if data['clips'] != self.clips:
            self.clips = data['clips']
            self.action.clear()
            self.action.addItem('不播放', '')
            clear_layout(self.choices)
            self.boxes.clear()
            for i, (key, title) in enumerate(self.clips.items()):
                self.action.addItem(title, key)
                check = QCheckBox()
                check.setToolTip(title)
                check.setAccessibleName(title)
                check.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                check.toggled.connect(lambda enabled, k=key, b=check:
                    self.owner.dispatch('rules.pool', {'clip': k, 'enabled': enabled}, b))
                self.boxes[key] = check
                self.choices.addWidget(check, i // 3, i % 3)
            self.fit_names()
        for key, check in self.boxes.items():
            if not self.owner.is_pending(check):
                set_checked(check, key in data['pool'])
        if not self.owner.is_pending(self.delay):
            self.delay.setCurrentIndex(self.delay.findData(data['delay']))
        self.bindings = data['bindings']
        self.conditions = data.get('conditions', {})
        self.log.setText('\n'.join(f'{stamp}    {EVENTS.get(event, event)}    ·    {reason}'
                                    for stamp, event, reason in data.get('history', []))
                         or '本次启动后暂无记录。手动试播不计入自动触发。')
        if not self.owner.is_pending(self.action):
            self.refresh_selection()


class WorkbenchPage(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.tabs = QButtonGroup(self)
        self.panels = {}
        self.data = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(label('工作台', 'heading'))
        self.overview = {}
        strip = QHBoxLayout()
        strip.setSpacing(8)
        for key, icon in [('report', 'clock'), ('research', 'chart'), ('codex', 'terminal')]:
            tile = button('', icon)
            tile.setProperty('metric', True)
            tile.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            tile.clicked.connect(lambda _, k=key: self.open_metric(k))
            self.overview[key] = tile
            strip.addWidget(tile)
        layout.addLayout(strip)
        bar = QFrame()
        bar.setObjectName('studioBar')
        self.grid = QGridLayout(bar)
        self.grid.setSpacing(4)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.columns = 0
        layout.addWidget(bar)
        self.notice = label('', 'muted')
        layout.addWidget(self.notice)
        for i, (key, title, cls) in enumerate((
            ('presence', '智能陪伴', PresencePanel),
            ('custom', '动作库', CustomPanel),
            ('rules', '触发规则', RulesPanel),
            ('codex', 'Codex', CodexPanel),
            ('research', '科研监控', ResearchPanel),
            ('report', '每日报告', ReportPanel),
        )):
            tab = button(title)
            tab.setCheckable(True)
            tab.setIcon(QIcon())
            tab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            tab.setProperty('studio', True)
            self.tabs.addButton(tab, i)
            self.panels[key] = panel = cls(owner)
            layout.addWidget(panel)
        layout.addStretch()
        self.arrange_tabs()
        self.tabs.idClicked.connect(self.select)
        self.select(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange_tabs()

    def arrange_tabs(self):
        tabs = self.tabs.buttons()
        required = max(tab.sizeHint().width() for tab in tabs) + 8
        columns = 6 if self.width() >= max(630, required * len(tabs)) else 3
        if columns == self.columns:
            return
        self.columns = columns
        for tab in tabs:
            self.grid.removeWidget(tab)
        for i, tab in enumerate(tabs):
            self.grid.addWidget(tab, i // columns, i % columns)

    def open_metric(self, key):
        self.select(list(self.panels).index(key))
        panel = self.panels[key]
        if key == 'codex':
            waiting = self.data.get('codex', {}).get('counts', {}).get('waiting')
            panel.filter.setCurrentIndex(panel.filter.findData('waiting' if waiting else ''))
        elif key == 'report' and self.data.get('report', {}).get('period', '0') != '0':
            panel.select_period(panel.period.findData('0'))

    def update_overview(self, s):
        minutes = int(s.get('summary', {}).get('focus_minutes', 0))
        focus = f'{minutes//60}h {minutes%60:02}m' if minutes >= 60 else f'{minutes} 分'
        research = s.get('research', {})
        gpu = research.get('gpu', {})
        jobs = research.get('jobs', [])
        alerts = sum(bool(log.get('error') or log.get('stale') or log.get('status') == 'failed')
                     for log in (job['log'] for job in jobs))
        if alerts:
            monitor = f'{alerts} 项需关注'
        elif gpu.get('devices'):
            load = gpu['devices'][0]['load']
            monitor = f'GPU {load}%' if str(load).isdigit() else 'GPU 未知'
        elif jobs:
            monitor = f'监控 {len(jobs)} 项'
        elif research.get('gpu_enabled'):
            monitor = 'GPU 异常' if gpu.get('error') else 'GPU 读取中'
        else:
            monitor = '添加监控'
        codex = s.get('codex', {})
        counts = codex.get('counts', {})
        status = '启用 Codex'
        if codex.get('enabled'):
            status = next((f'{name} {counts[k]}' for k, name in (
                ('waiting', '待确认'), ('failed', '失败'), ('running', '执行中')) if counts.get(k)),
                '检查状态' if codex.get('message') else '近期会话 ' + str(len(codex.get('rows', []))))
        for key, caption, hint in (
                ('report', '专注 ' + focus, '今日已完成的计划专注时长 · 查看日报'),
                ('research', monitor, '查看 GPU 和实验进度'),
                ('codex', status, '查看 Codex 任务')):
            tile = self.overview[key]
            if key in s.get('workbench_errors', {}):
                caption = '读取异常'
            if tile.text() != caption:
                tile.setText(caption)
                tile.setAccessibleName(hint + ' ' + caption)
                tile.setToolTip(hint)

    def select(self, index):
        self.tabs.button(index).setChecked(True)
        self.key = list(self.panels)[index]
        for key, panel in self.panels.items():
            panel.setVisible(key == self.key)
        self.update_snapshot(self.data)

    def update_snapshot(self, s):
        self.data = s
        self.update_overview(s)
        key = self.key
        error = s.get('workbench_errors', {}).get(key)
        if key not in s:
            error = error or '等待桌宠连接…'
        elif key == 'rules' and not s[key]['available']:
            error = '请在设置中启用陪伴插件。'
        self.notice.setVisible(bool(error))
        self.notice.setText(error or '')
        ready = key in s and key not in s.get('workbench_errors', {})
        self.panels[key].setVisible(ready)
        if ready:
            self.panels[key].update_snapshot(s)
