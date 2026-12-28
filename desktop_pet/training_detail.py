"""On-demand inspection of a bounded training snapshot."""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal, DecimalException
from html import escape

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from .menu import menu_font, menu_palette


_PHASES = {'train': '训练', 'val': '验证', 'test': '测试', 'save': '权重保存',
           'system': '运行环境', '': '其他记录'}
_EMPTY = '—'


def _caption(record, index):
    parts = [f'{label} {record[key]}' for key, label in (('epoch', 'Epoch'), ('step', 'Step'))
             if record.get(key) is not None]
    return '  ·  '.join(parts) or f'记录 {index + 1}'


def _rows(record):
    """Pair repeated keys by phase and occurrence, never by unrelated row positions."""
    counts = defaultdict(int)
    groups = {}
    seen = {}
    for event in record.get('events', []):
        phase = event.get('phase') or ''
        for name, value in event.get('fields', {}).items():
            counts[phase, name] += 1
            groups.setdefault(phase, {})[name, counts[phase, name]] = value
            seen[name] = value
    for name, value in record.get('fields', {}).items():
        if name not in seen:
            groups.setdefault('', {})[name, 1] = value
    return groups


def _delta(current, reference):
    try:
        a, b = Decimal(str(current)), Decimal(str(reference))
        if a.is_finite() and b.is_finite():
            return f'{a - b:+g}'
    except (DecimalException, OverflowError):
        pass
    return _EMPTY


def _label(layout, color, size=12, bold=False):
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    label.setFont(menu_font(size, bold))
    label.setStyleSheet(f'color: {color}')
    layout.addWidget(label)
    return label


class RecordDialog(QDialog):
    """Opened only on explicit point selection. No polling or access to log sources."""

    def __init__(self, job, index):
        super().__init__()
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('小汐 · 训练记录')
        self.records = deepcopy(job.get('records', []))
        if not 0 <= index < len(self.records):
            raise ValueError('这条训练记录已不可用')
        self.index = index
        self.colors = p = menu_palette()
        self.setFont(menu_font())
        self.setStyleSheet(f"""
            QDialog {{background:{p.card}}}
            QPushButton,QComboBox {{background:{p.soft};color:{p.ink};border:1px solid {p.line};
                                   padding:6px 10px;border-radius:8px}}
            QPushButton:hover,QPushButton:checked,QComboBox:hover {{background:{p.hover};color:{p.accent}}}
            QPushButton:disabled {{color:{p.disabled}}}
            QPlainTextEdit,QTreeWidget,QComboBox QAbstractItemView {{
                background:{p.soft};color:{p.ink};border:1px solid {p.line};border-radius:9px;
                selection-background-color:{p.hover};selection-color:{p.accent}}}
            QPlainTextEdit {{padding:6px;font-family:Consolas}}
            QHeaderView::section {{background:{p.soft};color:{p.muted};border:none;padding:6px}}
            QTreeWidget::item {{padding:4px 5px}}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(9)
        name = job.get('config', {}).get('name') or job.get('filename') or '训练'
        label = _label(layout, p.muted)
        label.setText(f"{name}　/　{job.get('remote') or '本机'}　·　打开时快照")
        label.setWordWrap(True)
        self.heading = _label(layout, p.ink, 19, True)
        self.heading.setWordWrap(True)
        self.info = _label(layout, p.accent, 13)
        self.info.setWordWrap(True)

        self.compare = QComboBox()
        self.compare.setCursor(Qt.PointingHandCursor)
        self.compare.setAccessibleName('选择对照记录')
        self.compare.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.compare.addItem('选择另一条记录进行对比…')
        for i, rec in enumerate(self.records):
            self.compare.addItem(f"第 {rec.get('run', 1)} 段　·　{_caption(rec, i)}　·　#{i+1}", i)
        layout.addWidget(self.compare)
        self.table = QTreeWidget()
        self.table.setAccessibleName('训练记录字段')
        self.table.setColumnCount(4)
        self.table.setRootIsDecorated(False)
        self.table.setIndentation(3)
        self.table.setItemsExpandable(False)
        self.table.setUniformRowHeights(True)
        header = self.table.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(90)
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        header.resizeSection(0, 170)
        self.table.setMinimumHeight(120)
        layout.addWidget(self.table, 3)

        self.toggle = QPushButton('原始记录　·　展开或收起')
        self.toggle.setCheckable(True)
        self.toggle.setAutoDefault(False)
        layout.addWidget(self.toggle)
        self.raw = QPlainTextEdit()
        self.raw.setAccessibleName('原始记录')
        self.raw.setReadOnly(True)
        self.raw.hide()
        self.toggle.toggled.connect(self.raw.setVisible)
        layout.addWidget(self.raw, 2)
        nav = QHBoxLayout()
        layout.addLayout(nav)
        self.prev = QPushButton('‹  上一条')
        self.next = QPushButton('下一条  ›')
        self.prev.setAutoDefault(False)
        self.next.setAutoDefault(False)
        nav.addWidget(self.prev)
        self.position = _label(nav, p.muted)
        self.position.setAlignment(Qt.AlignCenter)
        nav.addWidget(self.next)

        self.compare.currentIndexChanged.connect(self._render)
        self.prev.clicked.connect(lambda: self._move(-1))
        self.next.clicked.connect(lambda: self._move(1))
        for widget in (self, self.prev, self.next, self.toggle, self.table, self.compare):
            widget.installEventFilter(self)
        self._render()
        screen = QApplication.screenAt(QCursor.pos()) or self.screen()
        area = screen.availableGeometry()
        self.resize(min(554, area.width() - 18), min(650, area.height() - 60))
        self.move(area.center() - self.rect().center())

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and not event.modifiers():
            if event.key() in (Qt.Key_Left, Qt.Key_Right):
                self._move(-1 if event.key() == Qt.Key_Left else 1)
                return True
        return super().eventFilter(obj, event)

    def _move(self, delta):
        if 0 <= self.index + delta < len(self.records):
            self.index += delta
            self._render()

    def _render(self):
        i = self.index
        record = self.records[i]
        events = record.get('events', [])
        run = record.get('run', 1)
        ref = self.compare.currentData()
        reference = self.records[ref] if ref is not None else None
        self.heading.setText(_caption(record, i))
        phases = {e.get('phase') for e in events}
        notes = [f'第 {run} 段', f'{len(events)} 条事件']
        if record.get('dropped'):
            notes.append(f"已截断最早 {record['dropped']} 行")
        if reference and reference.get('dropped'):
            notes.append(f"对照已截断最早 {reference['dropped']} 行")
        if 'val' not in phases:
            notes.append('未单独标注验证阶段')
        if reference is not None:
            notes.append('差值为当前减对照，按原值计算' if run == reference.get('run', 1)
                         else '跨训练段对比，差值为当前减对照')
        self.info.setText('　·　'.join(notes))
        self.prev.setEnabled(i > 0)
        self.next.setEnabled(i + 1 < len(self.records))
        self.position.setText(f'{i+1} / {len(self.records)}')
        self._populate(record, reference)
        lines = []
        for title, rec in (('当前', record), ('对照', reference)):
            if rec is not None:
                if reference is not None:
                    lines.append('—— ' + title + ' ——')
                lines.extend(str(e.get('raw') or '未提供原始记录') for e in rec.get('events', []))
        self.raw.setPlainText('\n'.join(lines))

    def _populate(self, record, reference):
        p = self.colors
        table = self.table
        table.clear()
        table.setHeaderLabels(['字段', '当前', '对照', '差值'])
        for column in (1, 2, 3):
            table.headerItem().setTextAlignment(column, Qt.AlignRight | Qt.AlignVCenter)
        for column in (2, 3):
            table.setColumnHidden(column, reference is None)
        current, other = _rows(record), _rows(reference or {})
        for phase in dict.fromkeys([*current, *other]):
            group = QTreeWidgetItem(table, [_PHASES.get(phase, phase)])
            group.setFirstColumnSpanned(True)
            group.setBackground(0, QColor(p.card))
            group.setForeground(0, QColor(p.accent))
            group.setFont(0, menu_font(13, True))
            group.setExpanded(True)
            left, right = current.get(phase, {}), other.get(phase, {})
            for key in dict.fromkeys([*left, *right]):
                name, n = key
                a, b = left.get(key, _EMPTY), right.get(key, _EMPTY)
                cells = [name if n == 1 else f'{name} ({n})', str(a), str(b),
                         _delta(a, b) if reference is not None else '']
                item = QTreeWidgetItem(group, cells)
                for col, text in enumerate(cells):
                    if col:
                        item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
                    item.setToolTip(col, '<qt>' + escape(text) + '</qt>')
        table.scrollToTop()

