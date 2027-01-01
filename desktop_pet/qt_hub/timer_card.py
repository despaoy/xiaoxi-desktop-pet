"""Shared countdown controls for the home and productivity pages."""
from datetime import datetime
import math

from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtCore import QRectF, Qt, QSignalBlocker, QTimer, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QVBoxLayout,
    QPushButton, QSlider, QSpinBox, QMessageBox, QSizePolicy)

from ..theme import DARK, LIGHT
from ..services.timer import DEFAULTS
from .common import Card, button, label, row, duration


class TimeButton(QPushButton):
    stepped = Signal(int)
    progress = None
    running = False
    caption = '剩余时间'

    def set_progress(self, value):
        if (value is None) != (self.progress is None):
            self.setFixedHeight(122 if value is not None else 54)
        if value != self.progress:
            self.progress = value
            self.update()

    def paintEvent(self, event):
        if self.progress is None:
            super().paintEvent(event)
            return
        colors = DARK if getattr(self.window(), 'dark', False) else LIGHT
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(self.width() / 2, self.height() / 2 + 1)
            size = min(self.width(), self.height()) - 10
            rect = QRectF(-size/2, -size/2, size, size)
            gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
            if self.research:
                gradient.setColorAt(0, QColor('#b1c9ff' if colors is DARK else '#385acc'))
                gradient.setColorAt(1, QColor('#5492f4'))
            else:
                gradient.setColorAt(0, QColor(colors.accent))
                gradient.setColorAt(1, QColor('#8388ee'))
            for brush, fraction in ((QColor(colors.line), 1), (gradient, self.progress)):
                if fraction:
                    painter.setPen(QPen(brush, 6, Qt.SolidLine, Qt.RoundCap))
                    painter.drawArc(rect, 240 * 16, -round(300 * 16 * fraction))
            font = self.font()
            font.setPixelSize(24 if len(self.text()) > 5 else 32)
            painter.setFont(font)
            painter.setPen(QColor(colors.ink))
            painter.drawText(rect.translated(0, -4), Qt.AlignCenter, self.text())
            font.setPixelSize(12)
            painter.setFont(font)
            painter.setPen(QColor(colors.muted))
            painter.drawText(rect.translated(0, 27), Qt.AlignCenter, self.caption)


    def wheelEvent(self, event):
        if not self.running and event.angleDelta().y():
            self.stepped.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
        else:
            event.ignore()


class TimerCard(Card):
    def __init__(self, owner, stop=None, *, research=False):
        super().__init__()
        self.owner = owner
        self.mode = 'focus'
        self.options = DEFAULTS.copy()
        self.timer = None
        self.revision = 0
        self.layout.setSpacing(6)
        self.setMinimumHeight(262)
        head = QHBoxLayout()
        self.title = label('计时', 'cardTitle', False)
        head.addWidget(self.title)
        head.addStretch()
        self.tabs = {}
        for key, text in [('focus', '专注'), ('break', '休息')]:
            tab = QPushButton(text)
            tab.setCheckable(True)
            tab.setProperty('timerTab', True)
            tab.clicked.connect(lambda _, k=key: self.switch(k))
            self.tabs[key] = tab
            head.addWidget(tab)
        self.layout.addLayout(head)
        self.minus, self.plus = QPushButton('−5'), QPushButton('+5')
        for b, step in [(self.minus,-5), (self.plus,5)]:
            b.setFixedSize(36,36)
            b.setProperty('stepper', True)
            b.setAccessibleName('减少五分钟' if step < 0 else '增加五分钟')
            b.setToolTip(b.accessibleName() + '，计时中只调整本轮')
            b.clicked.connect(lambda _, d=step: self.step(d))
        self.clock = TimeButton()
        self.clock.research = research
        self.clock.setObjectName('clockFace')
        self.clock.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.clock.setFixedHeight(122)
        self.clock.clicked.connect(self.edit)
        self.clock.stepped.connect(self.step)
        self.minutes = QSpinBox()
        # Qt 6.12 on Windows can collapse the styled NoButtons editor to 1 px.
        self.minutes.setStyleSheet(
            "QSpinBox::up-button, QSpinBox::down-button { width:0; height:0; border:none; }"
        )
        self.minutes.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.minutes.setAccessibleName('输入分钟数')
        self.minutes.setSuffix(' 分钟')
        self.minutes.setObjectName('clockInput')
        self.minutes.setFixedHeight(54)
        self.minutes.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.minutes.setKeyboardTracking(False)
        self.minutes.editingFinished.connect(self.finish_edit)
        self.minutes.valueChanged.connect(self.display_value)
        self.minutes.hide()
        time_row = row(self.minus, self.clock, self.minutes, self.plus)
        time_row.setFixedHeight(122)
        self.time_row = time_row
        time_row.layout().setStretch(1, 1)
        time_row.layout().setStretch(2, 1)
        self.layout.addWidget(time_row)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName('选择时长（分钟）')
        self.slider.setFixedHeight(21)
        self.slider.valueChanged.connect(self.minutes.setValue)
        self.slider.sliderReleased.connect(self.save)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.save)
        self.slider.valueChanged.connect(self.queue_save)
        self.layout.addWidget(self.slider)
        self.presets = []
        for i in range(4):
            b = QPushButton()
            b.setProperty('timerTab', True)
            b.setCheckable(True)
            b.setMinimumHeight(32)
            b.clicked.connect(lambda _, index=i: self.choose(index))
            self.presets.append(b)
        self.edit_presets = button('', 'edit')
        self.edit_presets.setFixedWidth(34)
        self.edit_presets.setAccessibleName('编辑四个预设')
        self.edit_presets.setToolTip('编辑四个预设')
        self.edit_presets.clicked.connect(self.customize)
        self.preset_row = row(*self.presets, self.edit_presets)
        self.preset_row.layout().setSpacing(4)
        self.layout.addWidget(self.preset_row)
        self.hint = label('', 'muted')
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.layout.addWidget(self.hint)
        self.start = button('开始专注', 'play', True)
        self.pause = button('暂停', 'pause', True)
        self.resume = button('继续', 'play', True)
        self.stop = button('结束', 'stop')
        self.start.clicked.connect(self.begin)
        self.pause.clicked.connect(lambda: owner.dispatch('timer.pause', {}, self.pause))
        self.resume.clicked.connect(lambda: owner.dispatch('timer.resume', {}, self.resume))
        self.stop.clicked.connect(stop or self.confirm_stop)
        self.layout.addWidget(row(self.start, self.pause, self.resume, self.stop))
        self.switch('focus')
        self.update_snapshot({})

    def confirm_stop(self):
        revision = self.revision
        if QMessageBox.question(self, '结束计时', '结束这一轮？未到期的计时不会计入完成记录。') == QMessageBox.StandardButton.Yes:
            self.owner.dispatch('timer.stop', {'timer_revision': revision}, self.stop)

    def switch(self, key):
        if self.timer:
            return
        if self.debounce.isActive():
            self.save()
        self.mode = key
        self.paint_options()

    def paint_options(self):
        for key, tab in self.tabs.items():
            tab.setChecked(key == self.mode)
        limit = 240 if self.mode == 'focus' else 60
        with QSignalBlocker(self.minutes), QSignalBlocker(self.slider):
            self.minutes.setRange(1, limit)
            self.slider.setRange(1, limit)
            self.minutes.setValue(self.options[self.mode])
        self.start.setText('开始专注' if self.mode == 'focus' else '开始休息')
        self.start.setAccessibleName(self.start.text())
        self.display_value(self.minutes.value())

    def display_value(self, value):
        if self.timer:
            return
        self.clock.setText(duration(value * 60))
        self.minus.setEnabled(value > 1)
        self.plus.setEnabled(value < self.minutes.maximum())
        with QSignalBlocker(self.slider):
            self.slider.setValue(value)
        presets = self.options[self.mode + '_presets']
        suffix = '' if max(presets) >= 100 else ' 分'
        for b, m in zip(self.presets, presets):
            b.setText(str(m) + suffix)
            b.setToolTip(f'{m} 分钟')
            b.setAccessibleName(f'{m} 分钟')
            b.setChecked(value == m)

    def edit(self):
        if self.timer:
            return
        self.clock.hide()
        self.minutes.show()
        self.minutes.setFocus()
        self.minutes.selectAll()

    def finish_edit(self):
        if self.minutes.isHidden():
            return
        self.minutes.hide()
        self.clock.show()
        if not self.timer:
            self.save()

    def choose(self, i):
        self.minutes.setValue(self.options[self.mode + '_presets'][i])
        self.display_value(self.minutes.value())
        self.save()

    def queue_save(self, value):
        if not self.slider.isSliderDown():
            self.debounce.start(250)

    def save(self):
        self.debounce.stop()
        value = self.minutes.value()
        if not self.timer and self.options[self.mode] != value:
            self.options[self.mode] = value
            self.owner.dispatch('timer.configure', {self.mode: value})

    def step(self, delta):
        if self.timer:
            self.owner.dispatch('timer.adjust', {'delta':delta, 'timer_revision':self.revision},
                                self.plus if delta > 0 else self.minus)
        else:
            self.minutes.setValue(self.minutes.value() + delta)
            if abs(delta) == 5:
                self.save()
            else:
                self.debounce.start(230)

    def hideEvent(self, event):
        if self.debounce.isActive():
            self.save()
        super().hideEvent(event)

    def begin(self):
        self.debounce.stop()
        self.owner.dispatch('timer.start' if self.mode == 'focus' else 'timer.break',
                            {'minutes': self.minutes.value()}, self.start)

    def customize(self):
        key = self.mode + '_presets'
        dialog = QDialog(self)
        dialog.setWindowTitle('编辑' + self.tabs[self.mode].text() + '预设')
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(f'四个不同的快捷时长，每项 1–{self.minutes.maximum()} 分钟。'))
        inputs = []
        for value in self.options[key]:
            field = QSpinBox()
            field.setRange(1, self.minutes.maximum())
            field.setValue(value)
            field.setSuffix(' 分')
            inputs.append(field)
        layout.addWidget(row(*inputs))
        buttons = QDialogButtonBox()
        ok = buttons.addButton('保存', QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton('取消', QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(lambda: self.owner.dispatch('timer.configure',
            {key: [f.value() for f in inputs]}, ok, lambda _:dialog.accept()))
        layout.addWidget(buttons)
        self.owner.keep_dialog(dialog)
        dialog.open()

    def update_snapshot(self, s):
        was_active = bool(self.timer)
        self.timer = timer = s.get('timer')
        active = bool(timer)
        self.revision = s.get('timer_revision', 0)
        paused = active and bool(timer.get('paused'))
        for widget in (*self.tabs.values(), self.start, self.slider, self.preset_row):
            widget.setVisible(not active)
        self.start.setEnabled(not active)
        self.minutes.setEnabled(not active)
        for b, show in ((self.stop, active), (self.pause, active and not paused), (self.resume, paused)):
            b.setVisible(show)
            b.setEnabled(show)
        self.clock.setCursor(Qt.CursorShape.ArrowCursor if active else Qt.CursorShape.PointingHandCursor)
        if active:
            self.debounce.stop()
            self.minutes.hide()
            self.clock.show()
            self.title.setText(timer.get('kind','专注') + (' · 已暂停' if paused else ' · 进行中'))
            if paused:
                remaining = timer.get('remaining',0)
            elif 'remaining_seconds' in timer:
                remaining = timer['remaining_seconds']
            else:
                try:
                    remaining = (datetime.fromisoformat(timer['due']) - datetime.fromisoformat(s['now'])).total_seconds()
                except (ValueError, KeyError, TypeError):
                    remaining = 0
            remaining = max(0, float(remaining))
            total = max(1, float(timer.get('minutes',25))*60)
            self.clock.running = True
            self.clock.caption = '剩余时间'
            self.clock.setText(duration(math.ceil(remaining)))
            self.clock.set_progress(max(0, 1-remaining/total))
            elapsed = duration(max(0, total - remaining))
            self.hint.setText(f'已用 {elapsed}   ·   本轮 {total/60:g} 分钟')
            self.hint.setVisible(True)
            self.minus.setEnabled(remaining > 300)
            self.plus.setEnabled(remaining > 0 and total <= 235*60)
        else:
            self.clock.running = False
            self.clock.caption = '点击调整'
            self.clock.set_progress(0.0)
            self.title.setText('计时')
            self.hint.setText('点击数字输入分钟数，滚轮微调 1 分钟')
            self.hint.setVisible(False)
            options = s.get('timer_options')
            editing = self.debounce.isActive() or self.slider.isSliderDown() or not self.minutes.isHidden()
            if not editing and (was_active or (options and options != self.options)):
                self.options = dict(options or self.options)
                self.paint_options()
        self.clock.setToolTip(self.hint.text())
