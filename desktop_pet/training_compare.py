"""Two linked views of in-memory experiment points. No polling or file reads."""
from bisect import bisect_left
from collections import Counter
from html import escape
from math import isfinite
from statistics import mean, pstdev

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QImage
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QSlider, QVBoxLayout, QWidget,
)

from .menu import menu_font
from .services.training_goals import _kind, split_label
from .training_chart import _num, _text, job_color
from .training_detail import RecordDialog


def _name(job):
    return job.get('config', {}).get('name') or job.get('filename') or job['id']


def _split(job, metric):
    # The configured split belongs to the goal. Do not label a secondary
    # training loss as validation merely because accuracy is measured there.
    cfg = job.get('config', {})
    primary = job.get('goal', {}).get('metric') or cfg.get('metric')
    return split_label(cfg if not primary or metric == primary else {}, metric)


def _key(job, metric):
    unit = job.get('goal', {}).get('unit', '') if metric == job.get('goal', {}).get('metric') else ''
    # Normalized percentages can have different raw scales (0.8 × 100 and 80 × 1).
    return metric, unit, 1 if unit else _scale(job, metric)


def _scale(job, metric):
    return job.get('config', {}).get('scale', 1) if job.get('goal', {}).get('metric') == metric else 1


def _points(job, rows, metric, axis):
    factor = _scale(job, metric)
    for index, record in rows:
        val = record['values'].get(metric)
        x = record.get(axis)
        if x is not None and val is not None and isfinite(val * factor):
            yield index, x, val * factor


def _ema(line, weight):
    if not weight:
        return line
    result = []
    for i, x, y in line:
        if result and x >= result[-1][1]:
            y = weight * result[-1][2] + (1 - weight) * y
        result.append((i, x, y))
    return result


def _marks(line, job, metric):
    """Mark raw observations even when the trend is smoothed."""
    goal = job.get('goal', {})
    direction = goal.get('direction') if metric == goal.get('metric') else None
    if direction not in ('min', 'max'):
        direction = _kind(metric)[0]
    lowest = min(line, key=lambda row: row[2])
    result = [('最低', lowest), ('末点', line[-1])]
    if direction in ('min', 'max'):
        result.append(('最佳', lowest if direction == 'min' else max(line, key=lambda row: row[2])))
    return result


def _stats(line, start, end):
    values = [v for _, x, v in line if start <= x <= end]
    if not values:
        return '无采样'
    return (f'n={len(values)}  ·  均值 {mean(values):.5g}  ·  标准差 {pstdev(values):.4g}'
            f'  ·  首末变化 {values[-1]-values[0]:+.4g}')


class _Plot(QWidget):
    selected = Signal(str, int)
    cursorAt = Signal(object)
    viewport = Signal(object)
    interval = Signal(object)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(380, 126)
        self.setMouseTracking(True)
        self.series = {}
        self.points = {}
        self.cache = self.drag = self.band = self.hover = self.cursor_x = None

    def draw(self, jobs, series, metric, unit, weight):
        self.jobs, self.series, self.metric_name, self.unit = jobs, series, metric, unit
        self.drag = None
        self.lines = {k: _ema(line, weight) for k, line in series.items()}
        self.marks = {k: _marks(line, jobs[k], metric) for k, line in series.items()}
        self.at = {}
        for key, line in series.items():
            for i, x, y in line:
                self.at.setdefault(x, {})[key] = i, y
        self.xs = sorted(self.at)
        ys = [y for line in series.values() for _, _, y in line]
        self.range = (min(ys), max(ys)) if ys else (0, 0)

    def resizeEvent(self, event):
        if self.series:
            self.layout_points(self.extent)
        self.cache = None

    def _px(self, x):
        a, b = self.extent
        return self.area.left() + self.area.width() * ((x-a)/(b-a) if a != b else .5)

    def _x(self, pos):
        a, b = self.extent
        fraction = max(0, min(1, (pos.x()-self.area.left())/self.area.width()))
        return a + round(fraction * (b-a))

    def _point(self, x, y):
        lo, hi = self.range
        ratio = (y/2-lo/2)/(hi/2-lo/2) if hi/2 != lo/2 else .5
        return QPointF(self._px(x), self.area.bottom()-ratio*self.area.height())

    def layout_points(self, extent):
        self.extent = extent
        self.cache = self.hover = self.cursor_x = self.band = None
        self.area = QRectF(self.rect()).adjusted(75, 25, -40, -28)
        a, b = extent
        self.hit_bins = {}
        self.points = {(key, i): self._point(x, y) for key, line in self.series.items()
                       for i, x, y in line if a <= x <= b}
        for key, point in self.points.items():
            self.hit_bins.setdefault(int(point.x() // 16), []).append(key)
        self.update()

    def _hit(self, pos):
        closest, best = None, 15**2
        cell = int(pos.x() // 16)
        near = (key for n in (cell-1, cell, cell+1) for key in self.hit_bins.get(n, ()))
        for key in near:
            point = self.points[key]
            distance = (point.x()-pos.x())**2 + (point.y()-pos.y())**2
            if distance <= best:
                closest, best = key, distance
        return closest

    def wheelEvent(self, event):
        if self.series and event.angleDelta().y():
            start, end = self.extent
            x = self._x(event.position())
            factor = .72 if event.angleDelta().y() > 0 else 1.4
            size = max(1, round((end-start)*factor))
            left = x - round((x-start)*size/max(1, end-start))
            self.viewport.emit((left, left+size))
            event.accept()

    def mousePressEvent(self, event):
        if self.series and event.button() == Qt.LeftButton:
            self.drag = event.position(), self.extent, bool(event.modifiers() & Qt.ShiftModifier)

    def mouseReleaseEvent(self, event):
        if not self.drag or event.button() != Qt.LeftButton:
            return
        pos, _, selecting = self.drag
        self.drag = self.band = None
        self.unsetCursor()
        self.update()
        if abs(event.position().x()-pos.x()) > 4:
            if selecting:
                self.interval.emit(sorted((self._x(pos), self._x(event.position()))))
        else:
            hit = self._hit(event.position())
            if hit:
                self.selected.emit(*hit)

    def leaveEvent(self, event):
        self.hover = None
        self.cursorAt.emit(None)

    def mouseMoveEvent(self, event):
        if not self.series:
            return
        pos = event.position()
        if self.drag:
            origin, (left, right), selecting = self.drag
            if selecting:
                self.band = sorted((self._x(origin), self._x(pos)))
                self.update()
            else:
                self.setCursor(Qt.ClosedHandCursor)
                delta = round((origin.x()-pos.x()) / self.area.width() * (right-left))
                self.viewport.emit((left+delta, right+delta))
            return
        x = self._x(pos)
        i = bisect_left(self.xs, x)
        choices = [v for v in self.xs[max(i-1, 0):i+1] if self.extent[0] <= v <= self.extent[1]]
        self.hover = self._hit(pos) if choices else None
        self.setCursor(Qt.PointingHandCursor if self.hover else Qt.CrossCursor)
        if self.hover:
            key, idx = self.hover
            x = self.jobs[key]['records'][idx][self.axis]
        elif choices:
            x = min(choices, key=lambda v: abs(x-v))
        self.cursorAt.emit(x)

    def samples_at(self, x):
        # A repeated step may have several observations. The hovered point wins.
        hits = self.at.get(x, {})
        for key in self.series:
            if key not in hits:
                continue
            index, value = hits[key]
            if self.hover and self.hover[0] == key:
                hovered = self.hover[1]
                job = self.jobs[key]
                record = job['records'][hovered]
                if record[self.axis] == x:
                    index = hovered
                    value = record['values'][self.metric_name] * _scale(job, self.metric_name)
            yield key, index, value

    def crosshair(self, x):
        self.cursor_x = x
        self.update()

    def paintEvent(self, event):
        # Keep expensive path work out of the pointer-motion path.
        if self.cache is None or self.cache.devicePixelRatio() != self.devicePixelRatioF():
            self.cache = QImage(self.size() * self.devicePixelRatioF(), QImage.Format_ARGB32_Premultiplied)
            self.cache.setDevicePixelRatio(self.devicePixelRatioF())
            self.cache.fill(Qt.transparent)
            with QPainter(self.cache) as painter:
                self._base(painter)
        with QPainter(self) as p:
            p.drawImage(0, 0, self.cache)
            if not self.series:
                return
            r = self.area
            if self.band:
                a, b = map(self._px, self.band)
                p.fillRect(QRectF(a, r.top(), b-a, r.height()), QColor(151, 132, 255, 68))
            elif self.cursor_x is not None:
                p.setRenderHint(QPainter.Antialiasing)
                px = self._px(self.cursor_x)
                p.setPen(QPen(QColor('#bac2e3'), 1, Qt.DashLine))
                p.drawLine(QPointF(px, r.top()), QPointF(px, r.bottom()))
                if self.hover in self.points:
                    y = self.points[self.hover].y()
                    p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
                p.setPen(QPen(QColor('#ffffff'), 1.5))
                for key, idx, _ in self.samples_at(self.cursor_x):
                    p.setBrush(QColor(job_color(self.jobs[key])))
                    p.drawEllipse(self.points[key, idx], 4, 4)

    def _base(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#1d2134'))
        p.drawRoundedRect(QRectF(self.rect()), 12, 12)
        _text(p, QRectF(12, 2, self.width()-24, 18), self.metric_name + (' · '+self.unit if self.unit else ''), 12, bold=True)
        if not self.points:
            _text(p, QRectF(self.rect()), '此范围无采样，请复位或切换指标与坐标轴', 13, align=Qt.AlignCenter)
            return
        r = self.area
        lo, hi = self.range
        ticks = (0, .25, .5, .75, 1) if r.height() >= 124 else (0, .5, 1)
        for t in (ticks if lo != hi else (.5,)):
            y = r.bottom() - t*r.height()
            p.setPen(QPen(QColor('#424863'), 1, Qt.DashLine))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            _text(p, QRectF(3, y-10, 64, 20), f'{lo*(1-t)+hi*t:.5g}', 11, '#adb7d1', align=Qt.AlignRight)
        start, end = self.extent
        n = max(1, int(r.width()/90))
        for x in dict.fromkeys(start + (end-start)*i//n for i in range(n+1)):
            _text(p, QRectF(self._px(x)-40, r.bottom()+4, 80, 20), x, 11, '#adb7d1', align=Qt.AlignCenter)
        for key, line in self.lines.items():
            color = QColor(job_color(self.jobs[key]))
            path = QPainterPath()
            previous = None
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            for idx, x, y in line:
                point = self.points.get((key, idx))
                if point is None:
                    previous = None
                    continue
                # A minibatch step can restart with each epoch. Never draw backwards.
                loc = point if line is self.series[key] else self._point(x, y)
                if previous is None or x < previous:
                    path.moveTo(loc)
                else:
                    path.lineTo(loc)
                if len(self.points) < 100 or line is not self.series[key] or previous is None:
                    p.setOpacity(.38 if line is not self.series[key] else .95)
                    p.drawEllipse(point, 2.5, 2.5)
                previous = x
            p.setOpacity(1)
            p.strokePath(path, QPen(color, 2))
            p.setPen(QPen(color, 1.8))
            p.setBrush(Qt.NoBrush)
            for label, (idx, _, _) in self.marks[key]:
                point = self.points.get((key, idx))
                if point is not None:
                    if label == '末点':
                        p.drawRect(QRectF(point.x()-6, point.y()-6, 12, 12))
                    elif label == '最佳':
                        p.drawEllipse(point, 5, 5)
                    else:
                        p.drawLine(point+QPointF(-4, -4), point+QPointF(0, 3))
                        p.drawLine(point+QPointF(4, -4), point+QPointF(0, 3))


class CompareDialog(QDialog):
    def __init__(self, jobs):
        super().__init__()
        self.setWindowTitle('小汐 · 多实验对比')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setFont(menu_font())
        self.setStyleSheet("""
            QDialog {background:#252a40}
            QLabel {color:#ccd2ec}
            QPushButton,QComboBox,QComboBox QAbstractItemView {
              background:#343b56;color:#edf1ff;border:none;border-radius:8px;padding:7px}
            QPushButton:hover,QComboBox:hover {background:#454c6d}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        controls = QHBoxLayout()
        heading = QLabel('实验对比')
        heading.setFont(menu_font(17, True))
        controls.addWidget(heading)
        self.metric_combo, self.secondary = QComboBox(), QComboBox()
        for box, title in ((self.metric_combo, '主指标'), (self.secondary, '副指标')):
            box.setAccessibleName(title)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            controls.addWidget(box, 1)
        self.axis = QComboBox()
        self.axis.setAccessibleName('横坐标')
        self.axis.addItems(['Epoch', 'Step'])
        controls.addWidget(self.axis)
        layout.addLayout(controls)
        toolbar = QHBoxLayout()
        self.smooth = QSlider(Qt.Horizontal)
        self.smooth.setRange(0, 95)
        self.smooth.setMaximumWidth(145)
        self.smooth.setAccessibleName('指数平滑，前值权重百分比')
        self.smooth.setToolTip('指数平滑只影响趋势线，圆点、统计和极值使用原始采样。')
        self.weight = QLabel()
        toolbar.addWidget(self.weight)
        toolbar.addWidget(self.smooth)
        toolbar.addStretch()
        toolbar.addWidget(QLabel('○ 最佳   ∨ 最低   □ 末点'))
        self.reset = QPushButton('复位')
        self.export = QPushButton('导出图表')
        for button in (self.reset, self.export):
            button.setAutoDefault(False)
            toolbar.addWidget(button)
        layout.addLayout(toolbar)
        self.legend = QGridLayout()
        self.buttons = {}
        layout.addLayout(self.legend)
        self.warning = QLabel()
        self.warning.setStyleSheet('color:#ffcd91')
        layout.addWidget(self.warning)
        self.plot, self.other = _Plot(), _Plot()
        for plot in (self.plot, self.other):
            layout.addWidget(plot, 1)
            plot.selected.connect(self._record)
            plot.viewport.connect(self._viewport)
            plot.cursorAt.connect(self._cursor)
            plot.interval.connect(self._interval)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setMinimumWidth(1)
        layout.addWidget(self.note)
        self.metric_combo.currentIndexChanged.connect(self._choose_axis)
        self.secondary.currentIndexChanged.connect(self._draw)
        self.axis.currentIndexChanged.connect(self._choose_view)
        self.smooth.valueChanged.connect(self._draw)
        self.reset.clicked.connect(lambda: self._viewport(None))
        self.export.clicked.connect(self._export)
        self.detail = self.snapshot = self.zoom = None
        self.set_jobs(jobs)
        area = (QApplication.screenAt(QCursor.pos()) or self.screen()).availableGeometry()
        self.resize(min(770, area.width()-16), min(594, area.height()-64))
        self.move(area.center()-self.rect().center())

    def set_jobs(self, jobs):
        snapshot = [(j['id'], _name(j), j.get('config', {}).copy(),
                     j.get('goal', {}).copy(), j.get('paused'),
                     bool(j.get('log', {}).get('error')), tuple(j.get('records', ()))) for j in jobs]
        if self.snapshot == snapshot:
            return
        self.snapshot = snapshot
        self.jobs = {j['id']: j for j in jobs}
        self.rows = {}
        self.mixed = {}
        counts = Counter()
        primary = set()
        for j in jobs:
            records = j.get('records', [])
            rows = [(i, r) for i, r in enumerate(records) if r.get('run') == records[-1].get('run')]
            self.rows[j['id']] = rows
            keys = dict.fromkeys(k for _, row in reversed(rows) for k in row['values'])
            phases = Counter(k.split('/', 1)[1] for k in keys if k.startswith(('train/', 'val/', 'test/')))
            # Suppress aliases already represented by a qualified series. An
            # independently logged, unqualified metric is still selectable.
            self.mixed[j['id']] = {
                k for k, n in phases.items() if k in keys and (n > 1 or all(
                    k not in r['values'] or any(r['values'].get(prefix + k) == r['values'][k]
                                                for prefix in ('train/', 'val/', 'test/'))
                    for _, r in rows))
            }
            for k in self.mixed[j['id']]:
                keys.pop(k, None)
            goal = j.get('goal', {}).get('metric')
            if goal in keys:
                primary.add(_key(j, goal))
                keys.pop(goal)
                counts[_key(j, goal)] += 1
            counts.update(_key(j, k) for k in list(keys)[:128])

        if list(self.jobs) != list(self.buttons):
            for b in self.buttons.values():
                self.legend.removeWidget(b)
                b.hide()
                b.deleteLater()
            self.buttons.clear()
            for i, key in enumerate(self.jobs):
                b = self.buttons[key] = QPushButton()
                b.setCheckable(True)
                b.setChecked(True)
                b.setAutoDefault(False)
                b.setCursor(Qt.PointingHandCursor)
                b.toggled.connect(self._draw)
                self.legend.addWidget(b, i//2, i%2)
        order = sorted(counts, key=lambda k: (-counts[k], k not in primary, k))
        old = self.metric_combo.currentData()
        for box in (self.metric_combo, self.secondary):
            previous = box.currentData()
            box.blockSignals(True)
            box.clear()
            if box is self.secondary:
                box.addItem('＋ 添加副指标')
            for key in order:
                field, unit, scale = key
                suffix = unit or ('原值' if scale == 1 else f'×{scale}')
                box.addItem(f'{field}   ·   {suffix}   ·   {counts[key]} 项', key)
            if previous in order:
                box.setCurrentIndex(order.index(previous) + int(box is self.secondary))
            box.blockSignals(False)
        if old not in order:
            self._choose_axis()
        else:
            self._draw()

    def _choose_axis(self):
        selected = self.metric_combo.currentData()
        if selected:
            def score(axis):
                coords = [{r[axis] for _, r in self.rows[k] if r.get(axis) is not None
                           and selected[0] in r['values']} for k, j in self.jobs.items()
                          if selected[0] not in self.mixed[k] and _key(j, selected[0]) == selected]
                return sum(bool(c) for c in coords), sum(map(len, coords))

            preferred = max(('epoch', 'step'), key=score)
            self.axis.blockSignals(True)
            self.axis.setCurrentIndex(int(preferred == 'step'))
            self.axis.blockSignals(False)
        self._choose_view()

    def _choose_view(self):
        self.zoom = None
        self._draw()

    def _draw(self):
        selected, secondary = self.metric_combo.currentData(), self.secondary.currentData()
        self.plots = [self.plot]
        if secondary and secondary != selected:
            self.plots.append(self.other)
        self.other.setVisible(len(self.plots) == 2)
        self.weight.setText(f'平滑 {self.smooth.value()}%')
        splits = set()
        for plot, selection in zip(self.plots, (selected, secondary)):
            plot.axis = self.axis.currentText().lower()
            metric, unit, _ = selection or ('', '', 1)
            data = {}
            for key, job in self.jobs.items():
                if self.buttons[key].isChecked() and metric not in self.mixed[key] and _key(job, metric) == selection:
                    line = list(_points(job, self.rows[key], metric, plot.axis))
                    if line:
                        data[key] = line
                        splits.add(_split(job, metric))
            plot.draw(self.jobs, data, metric, unit, self.smooth.value()/100)
        for key, job in self.jobs.items():
            b = self.buttons[key]
            charts = [p for p in self.plots if key in p.series]
            if not b.isChecked():
                status = '已隐藏'
            elif not charts:
                status = '无匹配数据'
            else:
                p = charts[0]
                status = _num(p.series[key][-1][2], p.unit) if p is self.plot else '仅副图'
                if job.get('paused') or job.get('log', {}).get('error'):
                    status += ' · 已冻结'
            color = job_color(job) if charts else '#a7aec6'
            b.setStyleSheet(f'color:{color}')
            title = b.fontMetrics().elidedText(_name(job), Qt.ElideRight, 108)
            split = '/'.join(dict.fromkeys(_split(job, p.metric_name) for p in charts))
            b.setText(f'●  {title}   {split}   {status}'.replace('&', '&&'))
            b.setAccessibleName(_name(job) + ' · ' + split + ' · ' + status)
        self.warning.setText('评测集不同或未标明，仅查看趋势，请勿直接比较结果。')
        self.warning.setVisible(len(splits) > 1 or '未标明' in splits)
        xs = [x for p in self.plots for x in p.xs]
        self.bounds = (min(xs), max(xs)) if xs else (0, 0)
        self._viewport(self.zoom)

    def _viewport(self, requested):
        a, b = self.bounds
        self.zoom = None
        if requested:
            left, right = requested
            width = right-left
            if 0 < width < b-a:
                left = max(a, min(b-width, left))
                self.zoom = left, left+width
        for p in self.plots:
            p.layout_points(self.zoom or self.bounds)
        self.export.setEnabled(any(p.points for p in self.plots))
        self._cursor(None)

    def _cursor(self, x):
        items = []
        for plot in self.plots:
            plot.crosshair(x)
            if x is not None:
                labels = []
                for key, idx, val in plot.samples_at(x):
                    flags = [name for name, point in plot.marks[key] if point[0] == idx]
                    labels.append(f'{_name(self.jobs[key])} {_num(val, plot.unit)}' + ' '.join(flags))
                items.append(plot.metric_name + '  ' + ('  /  '.join(labels) or '无采样'))
        if x is None:
            text = '滚轮缩放 · 拖动平移 · Shift 拖选统计 · 点击采样点查看记录'
        else:
            text = f'{self.axis.currentText()} {x}   ·   ' + '   ·   '.join(items)
        self.note.setAccessibleName(text)
        self.note.setToolTip(f"<qt>{escape(text)}</qt>")
        self.note.setText(self.note.fontMetrics().elidedText(text, Qt.ElideRight, max(380, self.width()-34)))

    def _interval(self, bounds):
        rows = [f'{self.axis.currentText()} {bounds[0]} – {bounds[1]}    ·    原始采样，按记录顺序统计']
        for plot in self.plots:
            rows.append(f'\n{plot.metric_name}  {plot.unit}')
            for key, line in plot.series.items():
                rows.append(f'{_name(self.jobs[key])} · {_split(self.jobs[key], plot.metric_name)}    {_stats(line, *bounds)}')
        dialog = QMessageBox(self)
        dialog.setWindowTitle('小汐 · 区间统计')
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText('\n'.join(rows))
        dialog.open()

    def _export(self):
        from .training_export import export_dialog
        smooth = self.smooth.value()
        panels = []
        for p in self.plots:
            if not p.points:
                continue
            series = [(f'{_name(self.jobs[k])} · {_split(self.jobs[k], p.metric_name)}',
                       job_color(self.jobs[k]), [(x, y) for _, x, y in line]) for k, line in p.lines.items()]
            panels.append(dict(title=p.metric_name + (f' · EMA {smooth}%' if smooth else ''),
                               unit=p.unit, extent=p.extent, axis=self.axis.currentText(), series=series))
        export_dialog(self, panels)

    def _record(self, key, index):
        if self.detail:
            self.detail.close()
        self.detail = RecordDialog(self.jobs[key], index)
        self.detail.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.detail.finished.connect(lambda *_: setattr(self, 'detail', None))
        self.detail.show()

    def done(self, result):
        for plot in self.plots:
            plot.cache = None
        if self.detail:
            self.detail.close()
        super().done(result)
