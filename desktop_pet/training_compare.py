"""Compare the bounded active runs already in memory. No new data reader or timer."""
from collections import Counter
from math import isfinite

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QVBoxLayout, QWidget,
)

from .menu import menu_font
from .training_chart import _coordinate, _num, _text, job_color
from .training_detail import RecordDialog


def _name(job):
    return job.get('config', {}).get('name') or job.get('filename') or job['id']


def _key(job, metric):
    goal = job.get('goal', {})
    unit = goal.get('unit', '') if metric == goal.get('metric') else ''
    # Explicit percentages can have different raw scales (0.8 × 100 and 80 × 1).
    # Without a declared unit, separate rescaled and raw values.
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


class _Plot(QWidget):
    selected = Signal(str, int)
    hint = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 180)
        self.setMouseTracking(True)
        self.series = {}
        self.hover = None
        self.points = {}

    def draw(self, jobs, data, unit):
        self.jobs, self.series, self.unit = jobs, data, unit
        self._layout()

    def resizeEvent(self, event):
        self._layout()

    def _layout(self):
        self.hover = None
        self.hint.emit('')
        self.unsetCursor()
        self.points = {}
        self.update()
        if not self.series:
            return
        r = self.area = QRectF(self.rect()).adjusted(81, 20, -43, -36)
        xs, ys = zip(*((x, y) for line in self.series.values() for _, x, y in line))
        start, end = self.extent = min(xs), max(xs)
        lo, hi = self.range = min(ys), max(ys)
        for key, line in self.series.items():
            for index, x, y in line:
                u = (x-start)/(end-start) if start != end else .5
                v = (y/2-lo/2)/(hi/2-lo/2) if hi/2 != lo/2 else .5
                self.points[key, index] = QPointF(r.left()+u*r.width(), r.bottom()-v*r.height())

    def _hit(self, pos):
        def distance(item):
            delta = self.points[item] - pos
            return QPointF.dotProduct(delta, delta)

        nearest = min(self.points, key=distance, default=None)
        if nearest and distance(nearest) <= 15**2:
            return nearest

    def mouseReleaseEvent(self, event):
        hit = self._hit(event.position())
        if hit and event.button() == Qt.LeftButton:
            self.selected.emit(*hit)

    def leaveEvent(self, event):
        self._show(None)

    def mouseMoveEvent(self, event):
        self._show(self._hit(event.position()))

    def _show(self, hit):
        if self.hover == hit:
            return
        self.hover = hit
        self.setCursor(Qt.PointingHandCursor if hit else Qt.ArrowCursor)
        text = ''
        if hit:
            key, index = hit
            job = self.jobs[key]
            value = next(y for i, _, y in self.series[key] if i == index)
            at = _coordinate(job['records'][index])
            text = f'{at}     ·     {_num(value, self.unit)}     ·     {_name(job)}'
        self.hint.emit(text)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#1d2134'))
            p.drawRoundedRect(QRectF(self.rect()), 12, 12)
            if not self.points:
                _text(p, QRectF(self.rect()), '暂无可绘制的坐标，请切换指标或坐标轴', 13, align=Qt.AlignCenter)
                return
            r = self.area
            lo, hi = self.range
            for t in ((0, .25, .5, .75, 1) if lo != hi else (.5,)):
                y = r.bottom() - t*r.height()
                p.setPen(QPen(QColor('#424863'), 1, Qt.DashLine))
                p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
                _text(p, QRectF(3, y-10, 67, 20), f'{lo*(1-t)+hi*t:.5g}', 11, '#adb7d1', align=Qt.AlignRight)
            start, end = self.extent
            n = max(1, int(r.width()/90))
            for x in dict.fromkeys(start + (end-start)*i//n for i in range(n+1)):
                px = r.left() + r.width()*((x-start)/(end-start) if start != end else .5)
                _text(p, QRectF(px-43, r.bottom()+7, 86, 20), x, 11, '#adb7d1', align=Qt.AlignCenter)
            for key, line in self.series.items():
                color = QColor(job_color(self.jobs[key]))
                path = QPainterPath()
                points = []
                previous = None
                for index, x, _ in line:
                    point = self.points[key, index]
                    # A minibatch step can restart with each epoch. Do not draw backwards.
                    if previous is None or x < previous:
                        path.moveTo(point)
                    else:
                        path.lineTo(point)
                    previous = x
                    points.append(point)
                p.strokePath(path, QPen(color, 2))
                p.setBrush(color)
                p.setPen(QColor('#1d2134'))
                radius = 3 if len(line) < 60 else 2
                for point in points:
                    p.drawEllipse(point, radius, radius)
            if self.hover:
                p.setPen(QPen(QColor('#ffffff'), 2))
                p.setBrush(QColor(job_color(self.jobs[self.hover[0]])))
                p.drawEllipse(self.points[self.hover], 5, 5)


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
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        controls = QHBoxLayout()
        heading = QLabel('实验对比')
        heading.setFont(menu_font(18, True))
        controls.addWidget(heading)
        self.metric_combo = QComboBox()
        self.metric_combo.setAccessibleName('指标与显示单位')
        self.metric_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        controls.addWidget(self.metric_combo, 1)
        self.axis = QComboBox()
        self.axis.setAccessibleName('横坐标')
        self.axis.addItems(['Epoch', 'Step'])
        controls.addWidget(self.axis)
        layout.addLayout(controls)
        self.legend = QGridLayout()
        self.buttons = {}
        layout.addLayout(self.legend)
        self.plot = _Plot()
        layout.addWidget(self.plot, 1)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setMinimumWidth(1)
        layout.addWidget(self.note)
        self.plot.hint.connect(self._hint)
        self.plot.selected.connect(self._record)
        self.metric_combo.currentIndexChanged.connect(self._choose_axis)
        self.axis.currentIndexChanged.connect(self._draw)
        self.detail = self.snapshot = None
        self.set_jobs(jobs)
        screen = QApplication.screenAt(QCursor.pos()) or self.screen()
        area = screen.availableGeometry()
        self.resize(min(716, area.width()-16), min(482, area.height()-64))
        self.move(area.center()-self.rect().center())

    def set_jobs(self, jobs):
        snapshot = [(j['id'], _name(j), j.get('config', {}).get('scale'),
                     j.get('goal', {}).get('metric'), j.get('goal', {}).get('unit'),
                     bool(j.get('log', {}).get('error')), tuple(j.get('records', ()))) for j in jobs]
        if self.snapshot == snapshot:
            return
        self.snapshot = snapshot
        self.jobs = {j['id']: j for j in jobs}
        self.rows = {}
        counts = Counter()
        primary = set()
        for j in jobs:
            records = j.get('records', [])
            rows = [(i, r) for i, r in enumerate(records) if r.get('run') == records[-1].get('run')]
            self.rows[j['id']] = rows
            keys = dict.fromkeys(k for _, row in reversed(rows) for k in row['values'])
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
        old = self.metric_combo.currentData()
        self.metric_combo.blockSignals(True)
        self.metric_combo.clear()
        for key in sorted(counts, key=lambda k: (-counts[k], k not in primary, k)):
            field, unit, scale = key
            suffix = unit or ('原值' if scale == 1 else f'×{scale}')
            self.metric_combo.addItem(f'{field}   ·   {suffix}   ·   {counts[key]} 项', key)
        index = next((i for i in range(self.metric_combo.count()) if self.metric_combo.itemData(i) == old), -1)
        self.metric_combo.setCurrentIndex(max(0, index))
        self.metric_combo.blockSignals(False)
        if index < 0:
            self._choose_axis()
        else:
            self._draw()

    def _choose_axis(self):
        selected = self.metric_combo.currentData()
        if selected:
            def score(axis):
                coords = [{r[axis] for _, r in self.rows[k] if r.get(axis) is not None
                           and selected[0] in r['values']} for k, j in self.jobs.items()
                          if _key(j, selected[0]) == selected]
                return sum(bool(c) for c in coords), sum(map(len, coords))

            preferred = max(('epoch', 'step'), key=score)
            self.axis.blockSignals(True)
            self.axis.setCurrentIndex(int(preferred == 'step'))
            self.axis.blockSignals(False)
        self._draw()

    def _draw(self):
        selected = self.metric_combo.currentData()
        metric, unit, _ = selected or ('', '', 1)
        axis = self.axis.currentText().lower()
        data = {}
        for key, job in self.jobs.items():
            b = self.buttons[key]
            line = list(_points(job, self.rows[key], metric, axis))
            if not any(metric in r['values'] for _, r in self.rows[key]):
                status = '缺少指标'
            elif _key(job, metric) != selected:
                status = '单位不同'
            elif not line:
                status = '缺少坐标'
            elif not b.isChecked():
                status = '已隐藏'
            else:
                data[key] = line
                status = _num(line[-1][2], unit)
                if job.get('log', {}).get('error'):
                    status += ' · 已冻结'
            color = job_color(job) if key in data else '#a7aec6'
            b.setStyleSheet(f'color:{color}')
            title = b.fontMetrics().elidedText(_name(job), Qt.ElideRight, 119)
            b.setText(f'●  {title}    {status}'.replace('&', '&&'))
            b.setAccessibleName(_name(job) + ' · ' + status)
        self.plot.draw(self.jobs, data, unit)

    def _hint(self, text):
        if not text:
            text = '仅当前训练段 · 点击图例显隐曲线，点击圆点查看原始记录 · 请核对评测条件'
        self.note.setText(self.note.fontMetrics().elidedText(text, Qt.ElideRight, max(420, self.width()-42)))

    def _record(self, key, index):
        if self.detail:
            self.detail.close()
        self.detail = RecordDialog(self.jobs[key], index)
        self.detail.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.detail.finished.connect(lambda *_: setattr(self, 'detail', None))
        self.detail.show()

    def done(self, result):
        if self.detail:
            self.detail.close()
        super().done(result)
