"""Small presence card using only a host snapshot."""
from PySide6.QtCore import QSignalBlocker, QTime, Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QTimeEdit, QVBoxLayout, QWidget
from desktop_pet.apps import resolve_key
from desktop_pet.services.presence import DEFAULTS, THRESHOLDS
from .common import Card, CardColumns, label, row, set_checked


class PresencePanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        card = Card()
        layout.addWidget(card)
        self.status = label('', 'cardTitle')
        self.hint = label('', 'muted')
        card.layout.addWidget(self.status)
        card.layout.addWidget(self.hint)
        self.controls = {}
        for key, title in [('daylight', '定时安静'),
                           ('activity', '按应用调整动作'),
                           ('welcome', '离开后返回时打招呼')]:
            check = QCheckBox(title)
            check.toggled.connect(lambda value, k=key, b=check: self._set(k, value, b))
            self.controls[key] = check
        routine, context = Card('日常节奏'), Card('应用感知')
        layout.addWidget(CardColumns(routine, context, breakpoint=680))
        self.times = {}
        for key, title in [('start', '开始安静'), ('end', '结束安静')]:
            field = QTimeEdit()
            field.setAlignment(Qt.AlignmentFlag.AlignCenter)
            field.setAccessibleName(title)
            field.setDisplayFormat('HH:mm')
            field.editingFinished.connect(lambda k=key: self._save_time(k))
            self.times[key] = field
        self.interval = label('', 'muted')
        routine.layout.addWidget(row(self.controls['daylight'], self.interval))
        separator = label('至', wrap=False)
        separator.setFixedWidth(20)
        routine.layout.addWidget(row(self.times['start'], separator, self.times['end']))
        routine.layout.addWidget(self.controls['welcome'])
        self.minutes = QComboBox()
        for value in THRESHOLDS:
            self.minutes.addItem(f'{value} 分钟', value)
        self.minutes.activated.connect(
            lambda index: self._set('minutes', self.minutes.itemData(index), self.minutes))
        routine.layout.addWidget(row(label('离开至少'), self.minutes))
        context.layout.addWidget(self.controls['activity'])
        context.layout.addWidget(label('沿用使用统计分类。工作时轻量陪伴，娱乐时自动安静。', 'muted'))
        self.apps = QComboBox()
        self.apps.setAccessibleName('从使用统计中选择应用')
        self.apps.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.apps.setMinimumContentsLength(10)
        self.apps.setPlaceholderText('暂无应用记录')
        self.muted = QCheckBox('使用此应用时安静')
        self.apps.currentIndexChanged.connect(self._sync_app)
        self.muted.clicked.connect(self._set_app)
        self.choices = {}
        context.layout.addWidget(self.apps)
        context.layout.addWidget(self.muted)
        context.layout.addStretch()

    def _save_time(self, key):
        field = self.times[key]
        value = field.time().msecsSinceStartOfDay() // 60000
        if self.isEnabled() and value != self.options[key] and not self.owner.is_pending(field):
            self._set(key, value, field)

    def _sync_app(self):
        if not self.owner.is_pending(self.muted):
            self.muted.setEnabled(self.apps.isEnabled() and bool(self.apps.currentData()))
            self.muted.setChecked(self.apps.currentData() in self.options['quiet_apps'])

    def _set_app(self, muted):
        app = self.apps.currentData()
        apps = [k for k in self.options['quiet_apps'] if k != app]
        self._set('quiet_apps', apps + [app] if muted else apps, self.muted)

    def _set(self, key, value, widget):
        self.owner.dispatch('presence.set', {'key': key, 'value': value}, widget)

    def update_snapshot(self, s):
        data = s.get('presence', {})
        self.setEnabled(bool(data))
        mode = '安静中' if data.get('quiet') else '陪伴中'
        self.status.setText(' · '.join([mode, data.get('period', ''), data.get('activity', '')]) if data else '暂不可用')
        self.hint.setText(data.get('hint', ''))
        options = self.options = {**DEFAULTS, **data.get('options', {})}
        start, end = options['start'], options['end']
        self.interval.setText('全天安静' if start == end else '次日结束' if start > end else '当日结束')
        self.interval.setVisible(options['daylight'])
        for key, field in self.times.items():
            if not self.owner.is_pending(field) and not field.hasFocus():
                field.setEnabled(options['daylight'])
                field.setTime(QTime(*divmod(options[key], 60)))
        choices = {a['id']: a.get('display', a['id']) for a in s.get('usage', {}).get('records', [])}
        for key in options['quiet_apps']:
            name = choices.get(key) or resolve_key(key).display
            choices[key] = f'{name}  ·  静默'
        if choices != self.choices and not self.apps.view().isVisible():
            previous = self.apps.currentData()
            self.choices = choices
            with QSignalBlocker(self.apps):
                self.apps.clear()
                for key, name in choices.items():
                    self.apps.addItem(name, key)
                if choices:
                    self.apps.setCurrentIndex(max(0, self.apps.findData(previous)))
        self.apps.setEnabled(options['activity'] and bool(choices))
        self._sync_app()
        for key, widget in self.controls.items():
            if not self.owner.is_pending(widget):
                set_checked(widget, options[key])
        if not self.owner.is_pending(self.minutes):
            self.minutes.setEnabled(options['welcome'])
            with QSignalBlocker(self.minutes):
                self.minutes.setCurrentIndex(self.minutes.findData(options['minutes']))
