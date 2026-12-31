"""Transient, local-only chart for the research dock. No polling or file reads."""
from math import isfinite

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QWidget

from .menu import menu_palette
from .theme import DARK

_LIGHT_COLORS = {'log': '#6045bf', 'log2': '#097365', 'log3': '#2364a7', 'log4': '#a34925'}
_COLORS = {'log': '#b9a7ff', 'log2': '#71dfcb', 'log3': '#8dc9ff', 'log4': '#ffbb9c'}


def job_color(job, palette=DARK):
    colors = _COLORS if palette == DARK else _LIGHT_COLORS
    return colors.get(job.get('id'), colors['log'])


def _num(value, unit=''):
    if value is None:
        return '—'
    return f'{value:.5g}' + ((' ' if unit and unit != '%' else '') + unit)


def _coordinate(record):
    parts = []
    if record.get('epoch') is not None:
        parts.append('E' + str(record['epoch']))
    if record.get('step') is not None:
        parts.append('S' + str(record['step']))
    return ' · '.join(parts)


def _text(painter, box, text, size=12, color=DARK.ink, bold=False, align=Qt.AlignLeft):
    font = painter.font()
    font.setPixelSize(size)
    font.setBold(bold)
    painter.setFont(font)
    painter.setPen(QColor(color))
    text = painter.fontMetrics().elidedText(str(text), Qt.ElideRight, int(box.width()))
    painter.drawText(box, align | Qt.AlignVCenter | Qt.TextSingleLine, text)


class TrainingCard(QWidget):
    pinRequested = Signal()
    closeRequested = Signal()
    recordRequested = Signal(int)
    editRequested = Signal()

    def __init__(self, colors=None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.setWindowTitle('小汐 · 实验详情')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(364, 440)
        self.setMouseTracking(True)
        font = self.font()
        font.setFamily('Microsoft YaHei UI')
        self.setFont(font)
        self.apply_theme(colors or menu_palette())
        self.job = {}
        self._snapshot = self._pointer = None
        self.metric_key = self.axis = self.hover = self.preferred_axis = None
        self.keys = []
        self.points = []
        self.samples = []
        self.axes = []
        self.bounds = QRectF(70, 273, 255, 105)
        self.pin = self._button('固定', 255, 12, 55, self.pinRequested.emit)
        self._button('×', 318, 12, 28, self.closeRequested.emit, '关闭曲线')
        self._button('编辑目标', 261, 79, 74, self.editRequested.emit)
        self.prev = self._button('‹', 18, 186, 24, lambda: self.cycle(-1), '上一个指标')
        self.next = self._button('›', 184, 186, 24, lambda: self.cycle(1), '下一个指标')
        self.epoch = self._button('Epoch', 222, 186, 62, lambda: self.set_axis('epoch'))
        self.step = self._button('Step', 290, 186, 56, lambda: self.set_axis('step'))
        self.latest = self._button('最新记录', 266, 402, 80, self._latest)
        for button in (self.epoch, self.step):
            button.setCheckable(True)
        self.set_job({})

    def apply_theme(self, colors):
        self.colors = c = colors
        self.amber = '#ffda8e' if c == DARK else '#965900'
        self.setStyleSheet(f"""
            QPushButton {{color:{c.ink};background:{c.soft};font-size:12px;
                         border:none;border-radius:7px}}
            QPushButton:hover {{background:{c.hover}}}
            QPushButton:checked {{background:{c.hover};color:{c.accent};border:1px solid {c.accent}}}
            QPushButton:disabled {{color:{c.disabled};background:{c.soft}}}
        """)
        self.update()

    def _button(self, text, x, y, w, callback, name=None):
        button = QPushButton(text, self)
        button.setGeometry(x, y, w, 26)
        button.setFocusPolicy(Qt.NoFocus)
        button.setAccessibleName(name or text)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(callback)
        return button

    def _latest(self):
        records = self.job.get('records', [])
        if records:
            self.recordRequested.emit(len(records) - 1)

    def set_pinned(self, pinned):
        self.pin.setText('取消固定' if pinned else '固定')

    def set_job(self, job):
        # Updated log ages and ETAs are not painted here. Records are immutable
        # after publication, so the common unchanged tick compares pointers.
        records = job.get('records', [])
        log = job.get('log', {})
        snapshot = (job.get('id'), job.get('filename'), job.get('remote'),
                    job.get('config', {}).copy(), job.get('goal', {}).copy(),
                    log.get('paused'), log.get('error'), log.get('stale'), log.get('status'),
                    job.get('analysis', {}).get('anomaly'), tuple(job.get('keys', ())), tuple(records))
        if snapshot == self._snapshot:
            return
        previous = None
        if self.job.get('id') != job.get('id'):
            self.metric_key = self.axis = self.preferred_axis = None
        elif self.hover is not None:
            previous = self._snapshot[-1][self.samples[self.hover][0]]
        self._snapshot = snapshot
        self.job = job
        self.latest.setEnabled(bool(records))
        self.run = records[-1].get('run', 1) if records else 1
        # Preserve source indices, including intervening rows with other metrics.
        self.rows = [(i, row) for i, row in enumerate(records)
                     if row.get('run', 1) == self.run]
        available = dict.fromkeys(k for _, row in self.rows for k in row.get('values', {}))
        self.keys = [k for k in job.get('keys', []) if k in available]
        ordered = set(self.keys)
        self.keys.extend(k for k in available if k not in ordered)
        if self.metric_key not in self.keys:
            primary = job.get('goal', {}).get('metric')
            loss = next((k for name in ('train_loss', 'train/loss', 'loss') for k in self.keys if k.lower() == name), None)
            self.metric_key = loss or (primary if primary in self.keys else next(iter(self.keys), None))
        self.prev.setEnabled(len(self.keys) > 1)
        self.next.setEnabled(len(self.keys) > 1)
        pointer = self._pointer
        self._rebuild()
        if previous is not None:
            # A new point can rescale the plot under a stationary pointer. Keep
            # the checkpoint selected until the next intentional mouse move.
            for i, (idx, *_) in enumerate(self.samples):
                row = records[idx]
                if row is previous or (_coordinate(previous) and all(
                        row.get(k) == previous.get(k) for k in ('run', 'epoch', 'step'))):
                    self.hover = i
                    self._pointer = pointer
                    break

    def cycle(self, direction):
        if self.keys:
            self.metric_key = self.keys[(self.keys.index(self.metric_key) + direction) % len(self.keys)]
            self._rebuild()

    def set_axis(self, axis):
        if axis in self.axes:
            self.preferred_axis = axis
            self._rebuild()

    def _rebuild(self):
        goal = self.job.get('goal', {})
        self.unit = ''
        scale = 1
        if self.metric_key and self.metric_key == goal.get('metric'):
            self.unit = goal.get('unit', '')
            scale = self.job.get('config', {}).get('scale', 1)
        data = []
        for index, row in self.rows:
            value = row.get('values', {}).get(self.metric_key)
            if value is None or not isfinite(value * scale):
                continue
            val = any(e.get('phase') in ('val', 'validation', 'eval', 'test') for e in row.get('events', ()))
            data.append((index, row, value * scale, val))
        self.axes = [key for key in ('epoch', 'step') if any(r.get(key) is not None for _, r, *_ in data)]
        self.axis = self.preferred_axis
        if self.axis not in self.axes:
            def score(key):
                xs = [r[key] for _, r, *_ in data if r.get(key) is not None]
                count = len(set(xs))
                return count > 1 and all(a <= b for a, b in zip(xs, xs[1:])), count
            self.axis = max(self.axes, key=score, default=None)
        for key, button in [('epoch', self.epoch), ('step', self.step)]:
            button.setEnabled(key in self.axes)
            button.setChecked(key == self.axis)
        # Never impute a missing axis or join the preceding run to this curve.
        self.samples = [(idx, r.get(self.axis) if self.axis else idx + 1, value, val)
                        for idx, r, value, val in data if self.axis is None or r.get(self.axis) is not None]
        self.points = []
        self.segments = []
        self.hover = self._pointer = None
        if self.samples:
            _, xs, ys, _ = zip(*self.samples)
            low, high = min(ys), max(ys)
            self.limits = low, high
            start, span = min(xs), max(xs) - min(xs)
            rect = self.bounds
            for x, y in zip(xs, ys):
                u = (x - start) / span if span else .5
                v = (y/2 - low/2) / (high/2 - low/2) if high/2 != low/2 else .5
                self.points.append(QPointF(rect.left() + rect.width()*u, rect.bottom() - rect.height()*v))
            # Step can be a per-epoch batch counter. Never join it across a reset.
            cuts = [0] + [i for i in range(1, len(xs)) if xs[i] < xs[i-1]] + [len(xs)]
            self.segments = [self.points[a:b] for a, b in zip(cuts, cuts[1:])]
            if self.underMouse():
                self._pointer = self.mapFromGlobal(self.cursor().pos())
                self.hover = self.nearest(self._pointer)
        self.update()

    def nearest(self, point):
        if self.points and self.bounds.adjusted(-10, -12, 10, 12).contains(point):
            # Resolve multiple samples within the same epoch by their ordinate.
            return min(range(len(self.points)), key=lambda i: (
                abs(point.x() - self.points[i].x()), abs(point.y() - self.points[i].y()), -i))

    def mouseMoveEvent(self, event):
        self._pointer = event.position().toPoint()
        hit = self.nearest(event.position())
        if self.hover != hit:
            self.hover = hit
            self.setCursor(Qt.PointingHandCursor if hit is not None else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        self.hover = self._pointer = None
        self.unsetCursor()
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            same = self.hover is not None and self._pointer == event.position().toPoint()
            hit = self.hover if same else self.nearest(event.position())
            if hit is not None:
                self.recordRequested.emit(self.samples[hit][0])

    def wheelEvent(self, event):
        if event.angleDelta().y():
            self.cycle(-1 if event.angleDelta().y() > 0 else 1)
        else:
            event.ignore()

    def paintEvent(self, event):
        color = job_color(self.job, self.colors)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QColor(self.colors.line))
            p.setBrush(QColor(self.colors.card))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 18, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.colors.soft))
            p.drawRoundedRect(QRectF(17, 70, 330, 106), 11, 11)
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(23, 25), 4, 4)
            self._header(p, color)
            _text(p, QRectF(44, 186, 138, 26), self.metric_key or '等待指标', 13, self.colors.ink, True, Qt.AlignCenter)
            if self.samples:
                self._plot(p, color)
            else:
                _text(p, QRectF(16, 222, 332, 153), '等待可绘制的数值记录', 13, self.colors.muted,
                      align=Qt.AlignCenter)
                _text(p, QRectF(18, 402, 240, 26), '可通过最新记录查看现有字段', 12, self.colors.muted)

    def _header(self, p, color):
        job = self.job
        title = job.get('config', {}).get('name') or job.get('filename') or '实验详情'
        _text(p, QRectF(35, 12, 212, 26), title, 15, self.colors.ink, True)
        log = job.get('log', {})
        state = ''
        if log.get('paused'):
            state = '采集已暂停'
        elif log.get('error'):
            state = '采集失败，显示上次记录' if self.rows else '采集失败'
        elif log.get('stale'):
            state = '日志停更'
        elif log.get('status') == 'failed':
            state = '训练失败标记'
        warning = job.get('analysis', {}).get('anomaly')
        if warning and not state:
            state = '指标预警'
        origin = job.get('remote') or '本地'
        location = _coordinate(self.rows[-1][1]) if self.rows else '等待数据'
        where = f'{origin} · 第 {self.run} 段 · {location}'
        _text(p, QRectF(18, 40, 328, 22), state + ' · ' + where if state else where, 12,
              self.amber if state else self.colors.muted)
        goal = job.get('goal', {})
        name = goal.get('metric')
        arrow = {'max': ' ↑ 越高越好', 'min': ' ↓ 越低越好'}.get(goal.get('direction'), '')
        _text(p, QRectF(29, 79, 222, 25), name + arrow if name else '实验目标', 13, self.colors.ink, True)
        unit = goal.get('unit', '')
        value = _num(goal.get('value'), unit)
        _text(p, QRectF(29, 104, 167, 26), value, 18, color, True)
        target = goal.get('target')
        test = {'max': '≥ ', 'min': '≤ '}.get(goal.get('direction'), '')
        label = '目标 ' + test + _num(target, unit) if target is not None else '未设目标'
        _text(p, QRectF(197, 104, 138, 26), label, 13, self.colors.ink, align=Qt.AlignRight)
        source = goal.get('source') or '基线'
        reference = source + ' ' + _num(goal['baseline'], unit) if goal.get('baseline') is not None else ''
        protocol = ' · '.join(filter(None, (_coordinate(goal), reference, goal.get('protocol'))))
        _text(p, QRectF(29, 130, 306, 20), protocol or '在工作台选择主指标和评测条件', 11, self.colors.muted)
        note = '暂停判断，请检查日志或连接' if state else goal.get('summary') or '点击编辑目标，添加基线'
        if state == '指标预警':
            note = warning
        _text(p, QRectF(29, 150, 306, 20), note, 12, self.amber if state else self.colors.ink)

    def _plot(self, p, color):
        rect = self.bounds
        i = self.hover if self.hover is not None else len(self.samples) - 1
        idx, _, y, _ = self.samples[i]
        low, high = self.limits
        info = f'最低 {_num(low, self.unit)}     最高 {_num(high, self.unit)}'
        _text(p, QRectF(18, 218, 328, 20), info, 12, self.colors.muted)
        note = '点击圆点查看详情   ·   金色含验证或测试'
        if not self.axis:
            note = '未记录 Epoch 或 Step，横轴使用记录序号'
        _text(p, QRectF(18, 238, 328, 20), note, 11, self.amber if not self.axis else self.colors.muted)
        for k in range(4):
            v = k / 3
            height = rect.bottom() - v * rect.height()
            p.setPen(QPen(QColor(self.colors.line), 1, Qt.DashLine))
            p.drawLine(QPointF(rect.left(), height), QPointF(rect.right(), height))
            if low != high:
                label = f'{low * (1-v) + high * v:.3g}'
                _text(p, QRectF(5, height-9, 59, 18), label, 11, self.colors.muted, align=Qt.AlignRight)
        if low == high:
            _text(p, QRectF(5, rect.center().y()-9, 59, 18), f'{low:.3g}', 11, self.colors.muted, align=Qt.AlignRight)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        tint = QColor(color)
        tint.setAlpha(64)
        gradient.setColorAt(0, tint)
        tint.setAlpha(0)
        gradient.setColorAt(1, tint)
        for segment in self.segments:
            path = QPainterPath(segment[0])
            for pt in segment[1:]:
                path.lineTo(pt)
            if len(self.segments) == 1:
                fill = QPainterPath(path)
                fill.lineTo(segment[-1].x(), rect.bottom())
                fill.lineTo(segment[0].x(), rect.bottom())
                p.fillPath(fill, gradient)
            p.strokePath(path, QPen(QColor(color), 1.7))
        selected = self.points[i]
        p.setPen(QPen(QColor(self.colors.disabled), 1, Qt.DashLine))
        p.drawLine(QPointF(selected.x(), rect.top()), QPointF(selected.x(), rect.bottom()))
        for index, pt in enumerate(self.points):
            val = self.samples[index][3]
            radius = 4.5 if i == index else (3 if val else 2)
            p.setPen(QColor(self.colors.card))
            p.setBrush(QColor(self.amber if val else color))
            p.drawEllipse(pt, radius, radius)
        last = -100
        end = max(pt.x() for pt in self.points)
        for pt, sample in sorted(zip(self.points, self.samples), key=lambda item: item[0].x()):
            if pt.x() - last >= 68 and (pt.x() == end or end - pt.x() >= 68):
                _text(p, QRectF(pt.x()-34, 381, 68, 18), sample[1], 11, self.colors.muted, align=Qt.AlignCenter)
                last = pt.x()
        at = _coordinate(self.job['records'][idx]) or f'记录 {idx+1}'
        _text(p, QRectF(18, 402, 244, 26), f'{at}   ·   {_num(y, self.unit)}', 13, color, True)
