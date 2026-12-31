"""Non-activating training monitor. Only the visible task opens a plot."""
from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QApplication, QToolButton, QWidget

from .menu import menu_font, menu_palette
from .training_chart import TrainingCard, job_color
from .training_detail import RecordDialog
from .ui import safe


def _within(point, size, area):
    return QPoint(max(area.x(), min(point.x(), area.right() + 1 - size.width())),
                  max(area.y(), min(point.y(), area.bottom() + 1 - size.height())))


def _beside(panel, size, area):
    """Prefer the side facing the centre of the display, then above/below."""
    w, h = size.width(), size.height()
    x, y = panel.center().x() - w // 2, panel.center().y() - h // 2
    sides = [QPoint(panel.left() - w - 10, y), QPoint(panel.right() + 11, y)]
    if panel.center().x() < area.center().x():
        sides.reverse()
    candidates = sides + [QPoint(x, panel.top() - h - 10), QPoint(x, panel.bottom() + 11)]
    clipped = [_within(p, size, area) for p in candidates]

    def overlap(point):
        r = panel.intersected(QRect(point, size))
        return r.width() * r.height() if not r.isEmpty() else 0

    return min(clipped, key=overlap)


def _summary(job, colors):
    log, goal = job.get('log', {}), job.get('goal', {})
    title = job.get('config', {}).get('name') or job['filename']
    percent = log.get('percent')
    status = {'failed': '训练失败', 'done': '已完成'}.get(log.get('status'))
    if log.get('paused'):
        status = '已暂停'
    elif log.get('error'):
        status = '采集异常'
    elif log.get('stale'):
        status = '未更新'
    elif job.get('analysis', {}).get('anomaly') and status != '训练失败':
        status = '指标预警' if not status else '完成 · 预警'
    color = colors.danger if status and status not in ('已完成', '已暂停') else job_color(job, colors)
    right = status or (f'{percent}%' if percent is not None else '—')
    metrics = log.get('metrics', {})
    progress = next((f'{k.title()} {metrics[k]}' for k in ('epoch', 'step', 'iter') if k in metrics), '')
    origin = (job.get('remote') or '本地') + (' · ' + progress if progress else '')
    eta = ''
    if not status and log.get('eta') is not None:
        minutes = (int(log['eta']) + 59) // 60
        eta = '约剩 ' + (f'{minutes//60} 时 ' if minutes >= 60 else '') + f'{minutes%60} 分'
    elif status and percent is not None:
        eta = f'{percent}%'
    metric, unit = goal.get('metric', ''), goal.get('unit', '')
    value, target = goal.get('value'), goal.get('target')
    sign, limit = {'max': (' ↑ ', '≥ '), 'min': (' ↓ ', '≤ ')}.get(goal.get('direction'), (' ', ''))
    if unit and unit not in ('%', '％'):
        unit = ' ' + unit
    current = '等待数据'
    if metric:
        current = metric + sign + ('—' if value is None else f'{value:.5g}{unit}')
        if value is not None and goal.get('epoch') is not None and 'epoch' in metrics:
            if str(goal['epoch']) != str(metrics['epoch']).split('/')[0]:
                current += f" · E{goal['epoch']}"
        if value is not None and status in ('未更新', '采集异常'):
            current = '上次 ' + current
    aim = '' if target is None else limit + f'{target:.5g}{unit}'
    return title, right, origin, eta, current, aim, percent, color


class _Row(QAbstractButton):
    def __init__(self, dock, key):
        super().__init__(dock)
        self.dock, self.key, self.data = dock, key, ()
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.clicked.connect(lambda: dock.choose(key))

    def enterEvent(self, event):
        if not self.dock.pinned:
            self.dock.leave.stop()
            self.dock.pending = self.key
            self.dock.hover.start(160)

    def leaveEvent(self, event):
        self.dock.delay_hide()

    def refresh(self, data):
        if self.data != data:
            self.data = data
            self.setAccessibleName(' '.join(data[:6]))
            self.update()

    def paintEvent(self, event):
        title, right, origin, eta, current, aim, percent, color = self.data
        compact, c = self.dock.compact, self.dock.colors
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if self.dock.selected == self.key or self.underMouse():
                tone = QColor(color)
                tone.setAlpha(29)
                p.setBrush(tone)
                tone.setAlpha(61)
                p.setPen(tone)
                p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)

            def line(top, left, text, size, bold=False, shade=c.ink, accent=color):
                p.setFont(menu_font(size, bold))
                fm = p.fontMetrics()
                box = QRect(10, top, self.width() - 20, 19)
                text = fm.elidedText(text, Qt.ElideRight, box.width() // 2)
                p.setPen(QColor(accent))
                p.drawText(box, Qt.AlignRight | Qt.AlignVCenter, text)
                box.setRight(box.right() - fm.horizontalAdvance(text) - 5)
                p.setPen(QColor(shade))
                p.drawText(box, Qt.AlignLeft | Qt.AlignVCenter,
                           fm.elidedText(left, Qt.ElideMiddle, box.width()))

            line(4, title, right, 12 if compact else 13, True)
            bar = QRectF(10, 26, self.width() - 20, 4 if compact else 5)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c.line))
            p.drawRoundedRect(bar, 2, 2)
            if percent:
                bar.setWidth(bar.width() * min(100, max(0, percent)) / 100)
                p.setBrush(QColor(color))
                p.drawRoundedRect(bar, 2, 2)
            if not compact:
                line(34, origin, eta, 11, shade=c.muted, accent=c.muted)
            line(33 if compact else 55, current, aim, 11 if compact else 12)


class TrainingDock(QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.app = app
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle('小汐 · 训练监控')
        self.jobs, self.rows = {}, {}
        self.selected = self.pending = self.card = self.dialog = self.grip = None
        self.pinned = False
        self.hover, self.leave = QTimer(self), QTimer(self)
        self.hover.setSingleShot(True)
        self.leave.setSingleShot(True)
        self.hover.timeout.connect(lambda: self._show_card(self.pending))
        self.leave.timeout.connect(self._dismiss)
        mode = app.store.get('research.dock_mode', 'normal')
        self.folded = mode == 'folded'
        self.compact = mode == 'compact'
        pos = app.store.get('research.dock_position', None)
        self.anchor = None
        if isinstance(pos, list) and len(pos) == 2 and all(type(v) is int and abs(v) < 100000 for v in pos):
            self.anchor = QPoint(*pos)
        self.resize_button = self._button('≡', '切换紧凑与标准模式', self._resize_rows)
        self.fold_button = self._button('−', '折叠或展开', self._fold)
        self.exit_button = self._button('×', '关闭桌面监控，继续采集', self._disable)
        self.caption = ''
        self.colors = None
        self._theme()

    def _theme(self):
        c = menu_palette()
        if c == self.colors:
            return
        self.colors = c
        self.setStyleSheet(f'QToolButton{{background:transparent;border:0;border-radius:7px;'
                           f'font:17px "Segoe UI";color:{c.muted}}}'
                           f'QToolButton:hover{{background:{c.hover};color:{c.accent}}}')
        if self.card:
            self.card.apply_theme(c)
        self.update()

    def _button(self, text, title, action):
        button = QToolButton(self)
        button.setText(text)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedSize(25, 25)
        button.clicked.connect(action)
        return button

    def _disable(self):
        safe(self, lambda: self.app.workbench.parts['research'].execute('research.desktop', {'enabled': False}))

    def _resize_rows(self):
        self.compact = not self.compact
        self._mode_changed()

    def _fold(self):
        self.folded = not self.folded
        if self.folded:
            self._dismiss()
        self._mode_changed()

    def _mode_changed(self):
        mode = 'folded' if self.folded else 'compact' if self.compact else 'normal'
        self.app.store.set('research.dock_mode', mode)
        self._layout()

    def _layout(self):
        screen = QApplication.screenAt(self.anchor) if self.anchor is not None else None
        if not screen:
            screen = getattr(getattr(self.app, 'renderer', None), 'widget', self).screen()
        area = (screen or QApplication.primaryScreen()).availableGeometry()
        count = len(self.rows)
        width = 196 if self.folded else 245 if self.compact else 286
        row_height = 56 if self.compact else 79
        self.setFixedSize(min(width, area.width()), 40 if self.folded else 46 + (row_height + 2) * count)
        self.resize_button.setVisible(not self.folded)
        self.fold_button.setText('+' if self.folded else '−')
        for i, b in enumerate((self.exit_button, self.fold_button, self.resize_button)):
            b.move(self.width() - 33 - i*26, 7)
        for i, row in enumerate(self.rows.values()):
            row.setGeometry(9, 38 + i * (row_height + 2), self.width() - 18, row_height)
            row.setVisible(not self.folded)
        if self.anchor is None:
            x = area.right() - self.width() - 23
            y = min(getattr(self.app, 'pet_y', area.bottom()) - self.height() - 14,
                    area.bottom() - self.height() - 22)
            if y < area.top():
                y = area.top() + 20
                x = getattr(self.app, 'pet_x', area.right()) - self.width() - 18
            position = QPoint(x, y)
        else:
            position = self.anchor
        self.move(_within(position, self.size(), area))
        self._position_card()
        self.update()

    def _position_card(self):
        if self.selected is not None:
            area = self.screen().availableGeometry()
            self.card.move(_beside(self.geometry(), self.card.size(), area))

    def sync(self, jobs, visible):
        if not jobs or not visible:
            if not self.isVisible():
                return
            self.grip = None
            self.unsetCursor()
            self._dismiss()
            self.hide()
            self.jobs.clear()
            return
        self._theme()
        self.jobs = {j['id']: j for j in jobs}
        changed = list(self.rows) != list(self.jobs)
        if self.selected is not None and self.selected not in self.jobs:
            self._dismiss()
        if changed:
            for key in self.rows.keys() - self.jobs.keys():
                row = self.rows[key]
                row.hide()
                row.deleteLater()
            self.rows = {k: self.rows.get(k) or _Row(self, k) for k in self.jobs}
        for k, row in self.rows.items():
            row.refresh(_summary(self.jobs[k], self.colors))
        logs = [j.get('log', {}) for j in jobs]
        alerts = sum(bool(log.get('error') or log.get('stale') or log.get('status') == 'failed'
                          or job.get('analysis', {}).get('anomaly')) for job, log in zip(jobs, logs) if not log.get('paused'))
        title = f'监控 · {len(jobs)} 项'
        if alerts:
            title = f'关注 · {alerts} 项异常'
        elif all(log.get('paused') for log in logs):
            title = '采集已暂停'
        elif all(log.get('status') == 'done' for log in logs):
            title = '训练已结束'
        if self.caption != title:
            self.caption = title
            self.update()
        if changed or not self.isVisible() or not self.screen().availableGeometry().contains(self.geometry()):
            self._layout()
        if self.selected is not None:
            old, job = self.card.job, self.jobs[self.selected]
            # Age ticks alone leave the chart and its hover position unchanged.
            if (old.get('records') is not job.get('records')
                    or any(old.get(k) != job.get(k) for k in ('goal', 'config', 'filename', 'remote', 'keys'))
                    or old.get('analysis', {}).get('anomaly') != job.get('analysis', {}).get('anomaly')
                    or any(old['log'].get(k) != job['log'].get(k) for k in ('paused', 'stale', 'error', 'status'))):
                self.card.set_job(job)
        if not self.isVisible():
            self.show()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QColor(self.colors.line))
            p.setBrush(QColor(self.colors.card))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 17, 17)
            if not self.folded:
                p.setPen(QColor(self.colors.line))
                p.drawLine(14, 37, self.width() - 14, 37)
            p.setPen(QPen(QColor(self.colors.disabled), 2.5, Qt.SolidLine, Qt.RoundCap))
            for x in (16, 21):
                for y in (15, 20, 25):
                    p.drawPoint(x, y)
            p.setFont(menu_font(13, True))
            p.setPen(QColor(self.colors.ink))
            p.drawText(QRect(31, 0, self.width() - (94 if self.folded else 120), 39), Qt.AlignLeft | Qt.AlignVCenter, self.caption)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.position().y() <= 38:
            self.grip = event.globalPosition().toPoint() - self.pos()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.grip is not None:
            global_pos = event.globalPosition().toPoint()
            screen = QApplication.screenAt(global_pos) or self.screen()
            self.anchor = _within(global_pos - self.grip, self.size(), screen.availableGeometry())
            self.move(self.anchor)
            self._position_card()

    def mouseReleaseEvent(self, event):
        if self.grip is not None and event.button() == Qt.LeftButton:
            self.grip = None
            self.unsetCursor()
            self.anchor = self.pos()
            self.app.store.set('research.dock_position', [self.x(), self.y()])

    def choose(self, key):
        if self.pinned and self.selected == key:
            self._dismiss()
        else:
            self.pinned = True
            self._show_card(key)

    def _show_card(self, key):
        if key not in self.jobs or self.folded or not self.isVisible():
            return
        self.hover.stop()
        self.leave.stop()
        if self.card is None:
            card = self.card = TrainingCard(self.colors)
            card.installEventFilter(self)
            card.pinRequested.connect(self._pin)
            card.closeRequested.connect(self._dismiss)
            card.editRequested.connect(self._edit)
            card.recordRequested.connect(self._record)
        if self.selected != key:
            self._close_record()
            if self.selected in self.rows:
                self.rows[self.selected].update()
            self.selected = key
            self.rows[key].update()
            self.card.set_job(self.jobs[key])
        self.card.set_pinned(self.pinned)
        self._position_card()
        self.card.show()

    def _pin(self):
        self.pinned = not self.pinned
        self.card.set_pinned(self.pinned)
        if not self.pinned and not self.card.underMouse():
            self.delay_hide()

    def _edit(self):
        key = self.selected
        self._dismiss()
        self.app.show_hub('workbench', editor='research:' + key)

    def _record(self, index):
        job = self.jobs.get(self.selected)
        if not job or not 0 <= index < len(job.get('records', [])):
            return
        self.leave.stop()
        self._close_record()
        if not self.pinned:
            self._pin()
        dialog = self.dialog = RecordDialog(job, index)
        dialog.finished.connect(self._finished)
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint)
        area = self.screen().availableGeometry()
        dialog.move(area.center() - dialog.rect().center())
        dialog.show()

    def _finished(self):
        self.dialog = None

    def _close_record(self):
        if self.dialog is not None:
            self.dialog.close()

    def delay_hide(self):
        self.hover.stop()
        if not self.pinned:
            self.leave.start(350)

    def eventFilter(self, obj, event):
        if obj is self.card:
            if event.type() == QEvent.Enter:
                self.leave.stop()
            elif event.type() == QEvent.Leave:
                self.delay_hide()
        return False

    def _dismiss(self):
        self.hover.stop()
        self.leave.stop()
        self.pinned = False
        if self.selected in self.rows:
            self.rows[self.selected].update()
        self.pending = self.selected = None
        self._close_record()
        if self.card:
            self.card.hide()
            self.card.set_job({})

    def closeEvent(self, event):
        self._dismiss()
        if self.card:
            self.card.close()
            self.card.deleteLater()
            self.card = None
        super().closeEvent(event)
