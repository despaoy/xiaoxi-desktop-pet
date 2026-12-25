"""Local report panel. Only an explicit click writes to the clipboard."""
from PySide6.QtCore import QSignalBlocker, Qt, QRectF
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QComboBox, QProgressBar, QToolTip, QVBoxLayout, QWidget

from .common import Card, CardColumns, button, label, row


def elapsed(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f'{hours} 小时 {minutes} 分钟'
    return f'{minutes} 分钟' if minutes else (f'{seconds} 秒' if seconds else '不足 1 秒')


class DurationChart(QWidget):
    """Seven dates or 24 clock hours, always drawn at the current device scale."""
    def __init__(self):
        super().__init__()
        self.setFixedHeight(94)
        self.setMouseTracking(True)
        self.values = []

    def plot(self, values, ticks, selected=None):
        self.values, self.ticks, self.selected = values, ticks, selected
        self.setVisible(any(values))
        self.update()

    def mouseMoveEvent(self, event):
        if self.values:
            i = min(len(self.values)-1, int(event.position().x() * len(self.values) / self.width()))
            value = elapsed(self.values[i]) if self.values[i] else '无记录'
            QToolTip.showText(event.globalPosition().toPoint(), f'{self.ticks[i]}   {value}', self)

    def paintEvent(self, event):
        peak = max(self.values, default=0)
        if not peak:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        step = self.width() / len(self.values)
        width = min(30, step * .70)
        hourly = len(self.values) == 24
        font = self.font()
        font.setPixelSize(12)
        p.setFont(font)
        for i, value in enumerate(self.values):
            x = (i + .5) * step
            height = max(3, 64 * value / peak)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor('#8961bf' if i == self.selected else '#bfabe1' if value else '#429c8cb8'))
            p.drawRoundedRect(QRectF(x-width/2, 68-height, width, height), 3, 3)
            if not hourly or i % 4 == 0:
                text = self.ticks[i][:2] if hourly else self.ticks[i]
                if not hourly and step < 39:
                    text = text[-2:]
                p.setPen(self.palette().windowText().color())
                rect = QRectF(max(0, min(self.width()-36, x-18)), 70, 36, 22)
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class ReportPanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.last = None
        self.summary = ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        card = Card('工作报告')
        details = Card('使用明细')
        layout.addWidget(CardColumns(card, details, breakpoint=700))
        self.period = QComboBox()
        self.period.setAccessibleName('报告日期')
        self.period.activated.connect(self.select_period)
        self.copy = button('复制摘要', 'check')
        self.copy.clicked.connect(self.copy_summary)
        self.copy.setEnabled(False)
        card.layout.addWidget(row(self.period, self.copy))
        self.range = label('', 'muted')
        self.total = label('', 'heading')
        self.progress = label()
        for widget in (self.range, self.total, self.progress):
            card.layout.addWidget(widget)
        self.activity = label('', 'muted')
        self.compare = label('', 'muted')
        self.trend_title = label('近七天有效前台', 'muted')
        self.trend = DurationChart()
        self.hour_title = label('', 'muted')
        self.hours = DurationChart()
        for widget in (self.activity, self.compare, self.trend_title, self.trend,
                       self.hour_title, self.hours):
            card.layout.addWidget(widget)
        card.layout.addStretch()
        self.categories = []
        for _ in range(6):
            caption = label()
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            bar.setStyleSheet('QProgressBar{border:none;border-radius:3px;background:rgba(154,131,179,38)}'
                              'QProgressBar::chunk{border-radius:3px;background:#9977c7}')
            details.layout.addWidget(caption)
            details.layout.addWidget(bar)
            self.categories.append((caption, bar))
        self.top = label()
        details.layout.addWidget(self.top)
        details.layout.addWidget(label(
            '按本地日期统计已记录的有效前台时间。分类沿用当前设置。专注按到期日累计完成的计时，'
            '不代表实际工作时长。待办只统计仍保留的完成记录。', 'muted'))
        details.layout.addStretch()
        layout.addStretch()

    def select_period(self, index):
        self.owner.dispatch('report.select', {'period': self.period.itemData(index)}, self.period)

    def copy_summary(self):
        if self.summary:
            QApplication.clipboard().setText(self.summary)
            self.owner.toast('工作报告已复制')

    def update_snapshot(self, s):
        data = s.get('report') or {}
        if self.last == data:
            return
        if self.last is None or self.last.get('today') != data.get('today'):
            with QSignalBlocker(self.period):
                self.period.clear()
                for i, day in enumerate(data.get('dates', [])):
                    self.period.addItem(('今天', '昨天')[i] if i < 2 else day, str(i))
                self.period.addItem('近七天', 'week')
        self.last = data
        with QSignalBlocker(self.period):
            self.period.setCurrentIndex(self.period.findData(data.get('period', '0')))
        self.range.setText(data.get('range', ''))
        self.summary = ''
        self.copy.setEnabled(False)
        for i, (caption, bar) in enumerate(self.categories):
            visible = i < len(data.get('categories', [])) and not data.get('error')
            caption.setVisible(visible)
            bar.setVisible(visible)
        if not data or data.get('error'):
            self.total.setText(data.get('error') or '尚无报告数据')
            self.progress.clear()
            self.top.clear()
            for widget in (self.activity, self.compare, self.trend_title, self.trend, self.hours, self.hour_title):
                widget.hide()
            return
        seconds = data['seconds']
        total = '有效前台  ' + elapsed(seconds) if seconds else '暂无有效前台记录'
        progress = f"完成专注 {data['focus_minutes']:g} 分钟    ·    完成待办 {data['completed']} 项"
        self.total.setText(total)
        self.progress.setText(progress)
        lines = [data['range'] + '  工作报告', total, progress]
        period = data['period']
        activity = data.get('activity') if period == '0' else ''
        self.activity.setVisible(bool(activity))
        self.activity.setText(activity or '')
        compare = data.get('compare')
        self.compare.setVisible(bool(compare))
        if compare:
            delta = round(compare['delta'])
            change = ('多 ' if delta > 0 else '少 ') + elapsed(abs(delta)) if delta else '持平'
            self.compare.setText(f"截至 {compare['hour']:02d}:00，较昨日同期{change}")
            lines.append(self.compare.text())
        self.trend_title.setVisible(any(data.get('trend', [])))
        self.trend.plot(data.get('trend', []), [day[5:] for day in reversed(data['dates'])],
                        None if period == 'week' else 6 - int(period))
        hours = data.get('hours', [])
        self.hours.plot(hours, [f'{h:02d}:00' for h in range(24)])
        self.hour_title.show()
        if any(hours):
            peak = hours.index(max(hours))
            scope = '部分分时记录' if abs(sum(hours) - seconds) > .01 else '分时记录'
            self.hour_title.setText(f'{scope}   ·   峰值 {peak:02d} 时   {elapsed(hours[peak])}')
            lines.append(self.hour_title.text())
        else:
            self.hour_title.setText('暂无分时记录，历史日总量保留。')
        for (caption, bar), item in zip(self.categories, data['categories']):
            share = item['seconds'] / seconds
            text = f"{item['label']}    {elapsed(item['seconds'])}    {share:.1%}"
            caption.setText(text)
            bar.setValue(round(share * 1000))
            lines.append(text)
        top = [f"{i}.  {item['name'][:48]}    {elapsed(item['seconds'])}"
               for i, item in enumerate(data['top'], 1)]
        self.top.setText('\n'.join(['常用应用', *top]) if top else '')
        if top:
            lines.append(self.top.text())
        self.summary = '\n'.join(lines)
        self.copy.setEnabled(True)
