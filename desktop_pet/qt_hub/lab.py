"""Research overview with shared task controls and sample-ordered metric plots."""
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QPainter, QPen, QColor, QPainterPath, QIcon
from PySide6.QtWidgets import QWidget, QVBoxLayout, QSizePolicy, QToolTip
from .common import Card, CardColumns, button, label, row
from .pages import TodayCard
from .research_panel import JobCard, attention_count
from .timer_card import TimerCard


class LabColumns(CardColumns):
    def reflow(self, columns):
        super().reflow(columns)
        if columns == 2:
            self.grid.setColumnStretch(0, 65)
            self.grid.setColumnStretch(1, 35)


class Sparkline(QWidget):
    """Only plot reported observations. Missing or invalid values break the path."""
    def __init__(self):
        super().__init__()
        self.values = []
        self.hover = None
        self.setMouseTracking(True)
        self.setFixedHeight(54)
        self.setMinimumWidth(110)
        self.hide()

    def display(self, values, metric, unit=''):
        self.metric_name, self.unit = metric, unit
        self.setAccessibleName(f'{metric} · 最近 {len(values)} 条记录，按采样顺序排列')
        if self.values != values:
            self.hover = None
            self.values = values
            self.setVisible(sum(v is not None for v in values) >= 2)
            self.update()

    def mouseMoveEvent(self, event):
        if len(self.values) < 2:
            return
        x = max(0, min(1, (event.position().x()-4) / (self.width()-8)))
        index = round(x * (len(self.values)-1))
        if index != self.hover:
            self.hover = index
            value = self.values[index]
            text = '无有效值' if value is None else f'{value:.7g}{self.unit}'
            QToolTip.showText(event.globalPosition().toPoint(),
                              f'采样 {index+1}/{len(self.values)}    {self.metric_name}  {text}', self)
            self.update()

    def leaveEvent(self, event):
        self.hover = None
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        samples = [v for v in self.values if v is not None]
        if len(samples) < 2:
            return
        low, high = min(samples), max(samples)
        span = high - low
        color = QColor('#9bbafa' if self.window().dark else '#385acc')
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            grid = QColor(color)
            grid.setAlpha(45)
            painter.setPen(QPen(grid, 1, Qt.DashLine))
            for y in (7, 27, 47):
                painter.drawLine(4, y, self.width()-4, y)
            path = QPainterPath()
            start = True
            painter.setPen(QPen(color, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            for i, v in enumerate(self.values):
                if v is None:
                    start = True
                    continue
                ratio = (v-low)/span if 0 < span < float('inf') else .5
                point = QPointF(4+i*(self.width()-8)/(len(self.values)-1), 47-40*ratio)
                if start:
                    path.moveTo(point)
                    painter.drawPoint(point)
                    start = False
                else:
                    path.lineTo(point)
                if i == self.hover or (self.hover is None and i == len(self.values)-1):
                    painter.setBrush(color)
                    painter.drawEllipse(point, 2, 2)
                    painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)


class LabJob(JobCard):
    def __init__(self, panel):
        super().__init__(panel)
        self.edit.setText('')
        self.edit.setToolTip('实验设置')
        self.edit.setFixedWidth(38)
        self.edit.setProperty('chrome', True)
        self.more.setIcon(QIcon())
        self.more.setProperty('chrome', True)
        self.chart = Sparkline()
        self.goal.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        metrics = row(self.goal, self.chart)
        metrics.layout().setStretch(0, 3)
        metrics.layout().setStretch(1, 2)
        self.layout.insertWidget(1, metrics)
        self.layout.setSpacing(10)
        self.progress.setStyleSheet('QProgressBar, QProgressBar::chunk { border-radius: 4px; }')
        self.state = None

    def display(self, job):
        super().display(job)
        goal = job.get('goal', {})
        self.chart.display(job.get('trend', []), goal.get('metric', ''), goal.get('unit', ''))
        log = job['log']
        if job.get('paused'):
            state = ('已暂停', '#65738a')
        elif log.get('error') or log.get('status') == 'failed':
            state = ('异常', '#ba3b51')
        elif attention_count([job]):
            state = ('需关注', '#a65515')
        elif log.get('status') == 'done':
            state = ('已完成', '#147762')
        else:
            state = ('', '')
        if state[0]:
            self.percent.setText(state[0] + ('  ' + self.percent.text() if not self.percent.isHidden() else ''))
            self.percent.show()
        if self.state != state:
            self.state = state
            self.percent.setStyleSheet(f'background:{state[1]};color:white;border-radius:8px;padding:3px 7px;'
                                       if state[1] else '')


class LabPage(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self.add = button('接入任务', 'plus', True)
        self.add.clicked.connect(lambda: self.monitor().add.setChecked(True))
        self.compare = button('曲线对比', 'chart')
        self.library = button('实验库', 'history')
        for control, action in ((self.compare, 'research.compare'), (self.library, 'research.library')):
            control.clicked.connect(lambda _, c=control, a=action: owner.dispatch(a, {}, c))
        for control in (self.compare, self.library, self.add):
            control.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        layout.addWidget(row(label('科研概览', 'heading'), self.compare, self.library, self.add))

        tasks = QWidget()
        self.tasks = QVBoxLayout(tasks)
        self.tasks.setContentsMargins(0, 0, 0, 0)
        self.tasks.setSpacing(12)
        banner = Card(margins=(20, 15, 20, 15), spacing=4)
        banner.setProperty('painted', False)
        banner.setStyleSheet("""
            QFrame#cozyCard { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
                stop:0 #233a73,stop:1 #405ab5); border:none; border-radius:20px }
            QLabel { color:white; }
            QLabel[role="muted"] { color:#d8e4ff; }
        """)
        self.counts = [label('', 'heading', False) for _ in range(3)]
        banner.layout.addWidget(row(*(label(title, 'muted', False)
                                      for title in ('已接入', '已完成', '需关注'))))
        banner.layout.addWidget(row(*self.counts))
        self.tasks.addWidget(banner)
        self.empty = Card(spacing=14)
        self.message = label('', 'cardTitle')
        self.empty.layout.addWidget(self.message)
        self.sources = []
        for name, icon, tip, key in (
            ('本地日志', 'folder', '选择日志、表格或 TensorBoard 文件', 'local'),
            ('远程 SSH', 'terminal', '通过已有的 SSH 配置只读采集日志', 'remote'),
            ('Python 上报', 'grid', '配置本机 HTTP 接收与令牌', 'push'),
        ):
            action = button(name, icon)
            action.setFixedWidth(136)
            action.clicked.connect(lambda _, k=key: self.connect_source(k))
            entry = row(action, label(tip, 'muted'))
            self.empty.layout.addWidget(entry)
            self.sources.append(entry)
        self.tasks.addWidget(self.empty)
        self.cards = []
        self.tasks.addStretch()
        shared = QWidget()
        side = QVBoxLayout(shared)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(12)
        self.today = TodayCard(owner)
        self.countdown = TimerCard(owner, research=True)
        side.addWidget(self.today)
        side.addWidget(self.countdown)
        side.addStretch()
        columns = LabColumns(tasks, shared, breakpoint=745)
        columns.reflow(2 if owner.width() - 214 >= columns.breakpoint else 1)
        layout.addWidget(columns)
        layout.addStretch()

    def connect_source(self, key):
        panel = self.monitor()
        if key == 'local':
            panel.choose.click()
        elif key == 'remote':
            panel.add.setChecked(True)
            panel.remote.setChecked(True)
            panel.alias.setFocus()
        else:
            panel.more.setChecked(True)
            panel.listen.setFocus()
            self.owner.scrolls['workbench'].ensureWidgetVisible(panel.listen)

    def monitor(self):
        self.owner.select_page('workbench', tool='research')
        bench = self.owner.page_widgets['workbench']
        self.owner.scrolls['workbench'].verticalScrollBar().setValue(0)
        return bench.panels['research']

    def open_settings(self, key):
        self.monitor().open_settings(key)

    def update_snapshot(self, s):
        self.today.update_snapshot(s)
        self.countdown.update_snapshot(s)
        error = s.get('workbench_errors', {}).get('research')
        ready = 'research' in s and not error
        jobs = s['research'].get('jobs', []) if ready else []
        self.add.setEnabled(bool(ready))
        self.library.setEnabled(bool(ready) and not self.owner.is_pending(self.library))
        self.compare.setEnabled(bool(jobs) and not self.owner.is_pending(self.compare))
        done = sum(j['log'].get('status') == 'done' for j in jobs)
        for count, value in zip(self.counts, (len(jobs), done, attention_count(jobs))):
            count.setText(str(value) if ready else '—')
        self.empty.setVisible(not jobs)
        self.message.setText(error or ('接入第一项训练' if ready else '正在连接桌宠…'))
        for entry in self.sources:
            entry.setVisible(bool(ready))
        while len(self.cards) < len(jobs):
            card = LabJob(self)
            self.cards.append(card)
            self.tasks.insertWidget(self.tasks.count()-1, card)
        for i, card in enumerate(self.cards):
            card.setVisible(i < len(jobs))
            if i < len(jobs):
                card.display(jobs[i])
