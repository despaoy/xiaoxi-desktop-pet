"""Read-only GPU and training progress cards."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPen, QPolygonF, QColor
from PySide6.QtWidgets import QCheckBox, QLineEdit, QSizePolicy, QFileDialog, QVBoxLayout, QWidget
from .common import Card, button, label, row, duration, set_checked


def _unit(value, unit):
    return value + unit if value.isdigit() else '—'


def gpu_text(data):
    if not data.get('devices'):
        return data.get('error', '正在读取显卡…')
    lines = []
    for d in data['devices']:
        load = _unit(d['load'], '%')
        temp = _unit(d['temp'], ' °C')
        memory = f"{_unit(d['used'], '')} / {_unit(d['total'], '')} MiB"
        lines.append(f"GPU {d['index']} · {d['name']}\n负载 {load}    温度 {temp}    显存 {memory}")
    return '\n\n'.join(lines)


class Trend(QWidget):
    def __init__(self):
        super().__init__()
        self.values = []
        self.setFixedHeight(40)
        self.hide()

    def show_values(self, values, name):
        if self.values != values:
            self.values = values
            self.setVisible(len(values) > 1)
            self.setToolTip(f'{name} · 最近 {len(values)} 个采样点')
            self.update()

    def paintEvent(self, _):
        if len(self.values) < 2:
            return
        low, high = min(self.values), max(self.values)
        span = high - low
        points = QPolygonF([QPointF(2 + i * (self.width()-4)/(len(self.values)-1),
                                     36 - 32*((v-low)/span if span and span < float('inf') else .5))
                            for i, v in enumerate(self.values)])
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor('#a088dc'), 2, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPolyline(points)


class JobCard(Card):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.file = label('', 'cardTitle')
        self.file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.stop = button('停止监视', 'close')
        self.stop.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.stop.clicked.connect(lambda: owner.dispatch('research.stop', {'id': self.key}, self.stop))
        self.metrics = label()
        self.status = label('', 'muted')
        self.remote = label()
        self.layout.addWidget(row(self.file, self.stop))
        self.layout.addWidget(self.status)
        self.layout.addWidget(self.remote)
        self.layout.addWidget(self.metrics)
        self.charts = {}
        for key in ('loss', 'acc'):
            title, chart = label('', 'muted'), Trend()
            self.charts[key] = (title, chart)
            self.layout.addWidget(title)
            self.layout.addWidget(chart)

    def display(self, job):
        self.key = job['id']
        self.stop.setEnabled(not self.owner.is_pending(self.stop))
        origin = job.get('remote') or '本地'
        self.file.setText(f"{origin}  ·  {job['filename']}")
        log = job['log']
        self.remote.setVisible(bool(log.get('gpu')))
        if log.get('gpu'):
            self.remote.setText(gpu_text(log['gpu']))
        values = log.get('metrics', {})
        parts = [f'{k.title()}  {values[k]}' for k in ('epoch', 'step', 'iter', 'loss', 'acc') if k in values]
        self.metrics.setText('     '.join(parts) or '等待训练指标')
        self.metrics.setVisible(not log.get('error'))
        state = {'done': '检测到完成标记', 'failed': '检测到失败标记'}.get(log.get('status'), '监视中')
        if log.get('stale'):
            state = f"{log['age']//60} 分钟未更新"
        details = [state, log.get('time', '')]
        if 'percent' in log:
            details.append(f"{log['percent']}%")
        if 'eta' in log:
            details.append('预计剩余 ' + duration(log['eta']))
        self.status.setText(log.get('error') or '  ·  '.join(filter(None, details)))
        for key, (title, chart) in self.charts.items():
            series = log.get('curves', {}).get(key, [])
            title.setVisible(len(series) > 1)
            if len(series) > 1:
                title.setText(f"{key.title()}   {series[0]:.4g}   →   {series[-1]:.4g}")
            chart.show_values(series, key.title())


class ResearchPanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        gpu = Card('本机显卡')
        self.enabled = QCheckBox('监测 NVIDIA 显卡')
        self.enabled.toggled.connect(lambda v: owner.dispatch('research.gpu', {'enabled': v}, self.enabled))
        self.values = label()
        self.stamp = label('', 'muted')
        self.chart = Trend()
        for item in (self.enabled, self.values, self.chart, self.stamp):
            gpu.layout.addWidget(item)
        layout.addWidget(gpu)

        training = Card('训练监视')
        self.choose = button('添加日志', 'folder', True)
        self.choose.clicked.connect(self._choose)
        remote = button('远程 SSH', 'chart')
        remote.setCheckable(True)
        training.layout.addWidget(row(self.choose, remote))
        self.alias = QLineEdit()
        self.alias.setPlaceholderText('SSH 配置中的 Host 别名')
        self.path = QLineEdit()
        self.path.setPlaceholderText('Linux 日志绝对路径，例如 /data/run.log')
        self.connect_button = button('开始远程监视', 'chart')
        self.connect_button.clicked.connect(self._watch_remote)
        for item in (self.alias, self.path, self.connect_button,
                     label('需要已信任的免密 SSH 和远端 Python 3。每 10 秒读取显卡与日志末尾。', 'muted')):
            item.hide()
            remote.toggled.connect(item.setVisible)
            training.layout.addWidget(item)
        training.layout.addWidget(label(
            '本次运行可同时监视 4 份 UTF-8 日志。本地每 2 秒采样，完成、失败或 10 分钟未更新时提醒。', 'muted'))
        layout.addWidget(training)
        self.cards = [JobCard(owner) for _ in range(4)]
        self.stop, self.metrics = self.cards[0].stop, self.cards[0].metrics
        for card in self.cards:
            card.hide()
            layout.addWidget(card)
        layout.addStretch()

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择训练日志', '', '训练日志 (*.log *.txt *.jsonl *.out)')
        if path:
            self.owner.dispatch('research.watch', {'path': path}, self.choose)

    def _watch_remote(self):
        self.owner.dispatch('research.remote', {'alias': self.alias.text().strip(),
                            'path': self.path.text().strip()}, self.connect_button)

    def update_snapshot(self, s):
        data = s.get('research', {})
        if not self.owner.is_pending(self.enabled):
            set_checked(self.enabled, data.get('gpu_enabled', False))
        gpu = data.get('gpu', {})
        self.values.setText(gpu_text(gpu) if data.get('gpu_enabled') else '开启后显示负载、显存用量和温度。')
        self.stamp.setVisible(bool(gpu.get('time')))
        self.stamp.setText(f"首卡负载  ·  {gpu.get('time', '')} 更新  ·  每 5 秒采样")
        self.chart.show_values(gpu.get('history', []), '首卡负载')
        jobs = data.get('jobs', [])
        if not jobs and data.get('watching'):
            jobs = [dict(id='log', filename=data.get('filename', ''), log=data['log'])]
        for i, card in enumerate(self.cards):
            card.setVisible(i < len(jobs))
            if i < len(jobs):
                card.display(jobs[i])
