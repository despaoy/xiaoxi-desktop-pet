"""Filtered activity cards for recent local Codex sessions."""
from datetime import datetime
import time
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QCheckBox, QComboBox

from .common import Card, duration, label, row, set_checked


LABELS = {'running': '执行中', 'waiting': '待确认', 'done': '已完成',
          'failed': '失败', 'stopped': '已中止', 'stale': '状态待更新'}


class SessionCard(Card):
    def __init__(self):
        super().__init__(margins=(12, 9, 12, 9), spacing=4)
        self.name = label('', wrap=False)
        self.status = label('', 'eyebrow', False)
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.layout.addWidget(row(self.name, self.status))
        self.info = label('', 'muted')
        self.layout.addWidget(self.info)

    def show_session(self, entry, now):
        state, at = entry['state'], entry['at']
        started = entry.get('started')
        project = entry.get('project') or '本地会话'
        self.name.setText(self.name.fontMetrics().elidedText(project, Qt.TextElideMode.ElideMiddle, 180))
        self.status.setText(LABELS.get(state, '未知'))
        parts = ['#' + entry['id'], datetime.fromtimestamp(at).strftime('%H:%M 更新')]
        if state == 'waiting':
            parts.append('已等待 ' + duration(now - at))
        elif state == 'stale':
            parts.append('超过 30 分钟无状态事件')
        elif started and started <= at:
            running = state == 'running'
            parts.append(('已运行 ' if running else '耗时 ') + duration((now if running else at) - started))
        elif state == 'running':
            parts.append('上次事件距今 ' + duration(now - at))
        self.info.setText('   ·   '.join(parts))


class CodexPanel(Card):
    def __init__(self, owner):
        super().__init__('Codex 任务')
        self.owner = owner
        self.enabled = QCheckBox('读取本机任务状态')
        self.alerts = QCheckBox('完成、失败及等待确认时提醒')
        for key in ('enabled', 'alerts'):
            box = getattr(self, key)
            box.toggled.connect(lambda v, k=key, b=box: owner.dispatch(
                'codex.' + k, {'enabled': v}, b))
            self.layout.addWidget(box)
        self.layout.addWidget(label('近 24 小时 · 最多 32 个主会话。仅展示项目目录名与事件状态，不保存对话。', 'muted'))
        self.summary = label('', 'eyebrow')
        self.filter = QComboBox()
        self.filter.addItem('全部状态', '')
        for key, name in LABELS.items():
            self.filter.addItem(name, key)
        self.filter.currentIndexChanged.connect(self.refresh_cards)
        self.layout.addWidget(row(self.summary, self.filter))
        self.message = label('', 'muted')
        self.layout.addWidget(self.message)
        self.cards = []
        self.rows = []
        self.notice = ''

    def update_snapshot(self, s):
        data = s.get('codex', {})
        active = data.get('enabled', False)
        for key in ('enabled', 'alerts'):
            box = getattr(self, key)
            if not self.owner.is_pending(box):
                set_checked(box, data.get(key, False))
                box.setEnabled(bool(data) and (active or key == 'enabled'))
        self.alerts.setVisible(active)
        self.filter.setVisible(active)
        self.rows = data.get('rows', []) if active else []
        self.notice = data.get('message', '') if active else ''
        if active:
            counts = data.get('counts') or {k: sum(r['state'] == k for r in self.rows) for k in LABELS}
            self.summary.setText('   ·   '.join(f'{LABELS[k]} {counts.get(k, 0)}'
                                              for k in ('waiting', 'running', 'failed')))
        else:
            self.summary.setText('未开启' if data else '状态服务不可用')
            with QSignalBlocker(self.filter):
                self.filter.setCurrentIndex(0)
        self.refresh_cards()

    def refresh_cards(self):
        selected = self.filter.currentData()
        rows = [r for r in self.rows if not selected or r['state'] == selected]
        message = self.notice
        if not rows and not self.filter.isHidden() and not message:
            message = '暂无符合条件的会话' if selected else '近 24 小时暂无可识别的状态事件'
        self.message.setText(message)
        self.message.setVisible(bool(message))
        while len(self.cards) < len(rows):
            card = SessionCard()
            self.cards.append(card)
            self.layout.addWidget(card)
        now = time.time()
        for i, card in enumerate(self.cards):
            card.setVisible(i < len(rows))
            if i < len(rows):
                card.show_session(rows[i], now)
