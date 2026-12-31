"""On-demand local experiment browser. Only selected curves load record bodies."""
from html import escape
import json
import sqlite3
from datetime import datetime

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QStackedWidget,
)

from .menu import menu_font, menu_palette
from .services.paper_table import run_split, serialize, table_rows
from .training_chart import _num

_ERRORS = (ValueError, OSError, sqlite3.Error)
_FORMATS = {'Markdown': ('markdown', 'md'), 'CSV': ('csv', 'csv'), 'LaTeX': ('latex', 'tex')}


def _button(layout, title, slot):
    button = QPushButton(title)
    button.setAutoDefault(False)
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(slot)
    layout.addWidget(button)
    return button


def _title(row):
    return f"#{row['id']}  {row['name'] or row['filename']}"


def _split_warning(rows):
    splits = {run_split(row) for row in rows}
    if len(splits) > 1:
        return '评测集不同，结果仅供并列查看，禁止跨集汇总。'
    if '未标明' in splits:
        return '评测集未标明，不能自动汇总。'
    return ''


def _settings(row):
    cfg, goal = row['config'], row['goal']
    fields = {'评测集': run_split(row), '评测协议': goal.get('protocol'), '指标': goal.get('metric'),
              '方向': {'min': '越低越好', 'max': '越高越好'}.get(goal.get('direction'), '自动'),
              '单位': goal.get('unit'), '倍率': cfg.get('scale'), '目标': goal.get('target'),
              '基准': goal.get('baseline'), '基准来源': goal.get('source'),
              '已确认可比': '是' if cfg.get('comparable') else '否', '训练总量': cfg.get('total'),
              'Git 版本': row['git'], '随机种子': row['seed']}
    # JSON spelling distinguishes false, zero, null, an absent key and strings.
    return {k: str(v) if v is not None and v != '' else '—' for k, v in fields.items()} | {
        '参数 · ' + key: json.dumps(val, ensure_ascii=False) for key, val in sorted(row['params'].items())}


class _Differences(QDialog):
    def __init__(self, owner, rows):
        super().__init__(owner)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('配置差异')
        self.resize(owner.size())
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        layout.addLayout(header)
        header.addWidget(QLabel('对照实验'))
        self.base = QComboBox()
        self.base.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        names = [_title(row) for row in rows]
        self.base.addItems(names)
        header.addWidget(self.base, 1)
        self.only_changes = QCheckBox('只看差异')
        self.only_changes.setChecked(True)
        header.addWidget(self.only_changes)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(['配置项', *names])
        self.table.header().setSectionResizeMode(QHeaderView.Stretch)
        self.table.header().setMinimumSectionSize(112)
        for i, name in enumerate(names, 1):
            self.table.headerItem().setToolTip(i, '<qt>' + escape(name) + '</qt>')
        layout.addWidget(self.table)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        warning = _split_warning(rows)
        if warning:
            layout.addWidget(QLabel(warning))
        settings = [_settings(row) for row in rows]
        p = menu_palette()
        self.mark = QColor(p.accent)
        for key in dict.fromkeys(key for group in settings for key in group):
            cells = [key, *(group.get(key, '—') for group in settings)]
            item = QTreeWidgetItem(self.table, cells)
            for i, text in enumerate(cells):
                item.setToolTip(i, '<qt>' + escape(text) + '</qt>')
        self.base.currentIndexChanged.connect(self._update)
        self.only_changes.toggled.connect(self._update)
        self._update()

    def _update(self):
        index = self.base.currentIndex() + 1
        count = 0
        for i in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(i)
            changed = False
            for j in range(1, item.columnCount()):
                difference = item.text(j) != item.text(index)
                item.setData(j, Qt.ForegroundRole, self.mark if difference else None)
                item.setFont(j, menu_font(13, difference))
                changed |= difference
            count += changed
            item.setHidden(self.only_changes.isChecked() and not changed)
        self.summary.setText(f'共 {count} 项差异。加粗标记与对照不同的值，— 表示未记录。' if count
                             else '已记录的配置相同。未记录的参数无法核对。')


class _Metadata(QDialog):
    def __init__(self, owner, row):
        super().__init__(owner)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('编辑实验 · ' + _title(row))
        self.resize(480, 430)
        form = QFormLayout(self)
        form.setContentsMargins(18, 18, 18, 18)
        form.setSpacing(10)
        self.fields = {}
        for key, text in [('tags', '标签'), ('seed', '随机种子'), ('git', 'Git 版本')]:
            self.fields[key] = QLineEdit(row[key])
            form.addRow(text, self.fields[key])
        self.parent_run = QComboBox()
        self.parent_run.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.parent_run.addItem('无上游实验', None)
        for other in owner.rows:
            if other['id'] != row['id']:
                self.parent_run.addItem(_title(other), other['id'])
        if row['parent'] is not None:
            self.parent_run.setCurrentIndex(self.parent_run.findData(row['parent']))
        form.addRow('派生自', self.parent_run)
        self.params = QPlainTextEdit(json.dumps(row['params'], ensure_ascii=False, indent=2))
        self.params.setPlaceholderText('{"lr": 0.001, "batch_size": 32}')
        form.addRow('超参数 JSON', self.params)
        self.notes = QPlainTextEdit(row['notes'])
        form.addRow('备注', self.notes)
        actions = QHBoxLayout()
        actions.addStretch()
        _button(actions, '取消', self.reject)
        _button(actions, '保存', self.accept)
        form.addRow(actions)
        self.row = row

    def accept(self):
        try:
            data = {key: field.text().strip() for key, field in self.fields.items()}
            try:
                params = json.loads(self.params.toPlainText().strip() or '{}')
            except (ValueError, RecursionError):
                raise ValueError('请用 JSON 对象填写超参数，例如 {"lr": 0.001}。') from None
            data.update(parent=self.parent_run.currentData(), params=params, notes=self.notes.toPlainText())
            changes = {k: v for k, v in data.items() if self.row[k] != v}
            if changes:
                self.parent().store.edit(self.row['id'], changes)
        except _ERRORS as exc:
            QMessageBox.warning(self, '保存失败', str(exc))
            return
        super().accept()


class _Paper(QDialog):
    def __init__(self, owner, rows):
        super().__init__(owner)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.rows = rows
        self.setWindowTitle(f'论文表格 · {len(rows)} 项实验')
        self.resize(owner.size())
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.format = QComboBox()
        self.format.addItems(list(_FORMATS))
        header.addWidget(self.format)
        self.aggregate = QCheckBox('多种子汇总')
        header.addWidget(self.aggregate)
        source = QCheckBox('查看源码')
        header.addWidget(source)
        header.addStretch()
        self.copy = _button(header, '复制', self._copy)
        self.save = _button(header, '另存为', self._save)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.stack = QStackedWidget()
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.header().setStretchLastSection(False)
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.preview)
        source.toggled.connect(lambda checked: self.stack.setCurrentIndex(int(checked)))
        layout.addWidget(self.stack)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        warning = _split_warning(rows)
        if warning:
            layout.addWidget(QLabel(warning))
        self.format.currentIndexChanged.connect(self._render)
        self.aggregate.toggled.connect(self._render)
        self._render()

    def _render(self):
        fmt, self.extension = _FORMATS[self.format.currentText()]
        try:
            self.table.clear()
            data = table_rows(self.rows, self.aggregate.isChecked())
            self.output = serialize(data, fmt)
            labels = data[0]
            self.table.setColumnCount(len(labels))
            self.table.setHeaderLabels(labels)
            for row in data[1:]:
                item = QTreeWidgetItem(self.table, row)
                for i, value in enumerate(row):
                    if len(value) > 12:
                        item.setToolTip(i, '<qt>' + escape(value) + '</qt>')
            order = ['实验', '评测集', '指标', '最近值', '最近值均值', '单位', '样本标准差', '最佳值', '最佳值均值', '最近值改善量']
            header = self.table.header()
            for pos, index in enumerate(sorted(range(len(labels)), key=lambda i:
                    order.index(labels[i]) if labels[i] in order else len(order))):
                header.moveSection(header.visualIndex(index), pos)
                self.table.resizeColumnToContents(index)
                self.table.setColumnWidth(index, min(260, self.table.columnWidth(index) + 12))
            self.preview.setPlainText(self.output)
            self.note.setText('仅汇总已完成、评测集明确且相同、实验名和协议一致、超参数非空且相同、版本与评测坐标相同的有效记录。'
                              '按不同种子的最近值计算，重复或缺失种子逐条展示。'
                              if self.aggregate.isChecked() else '发表前请核对协议、单位、种子与评测集。')
        except ValueError as exc:
            self.stack.setCurrentWidget(self.preview)
            self.output = ''
            self.preview.setPlainText(str(exc))
            self.note.setText('请检查实验元信息或关闭汇总。')
        self.copy.setEnabled(bool(self.output))
        self.save.setEnabled(bool(self.output))

    def _copy(self):
        QApplication.clipboard().setText(self.output)
        self.note.setText('已复制到剪贴板')

    def _save(self):
        ext = self.extension
        path, _ = QFileDialog.getSaveFileName(self, '保存论文表格', f'experiments.{ext}',
                                              f'{self.format.currentText()} (*.{ext})')
        if not path:
            return
        data = self.output.encode('utf-8-sig' if ext == 'csv' else 'utf-8')
        file = QSaveFile(path)
        if not file.open(QIODevice.WriteOnly) or file.write(data) != len(data) or not file.commit():
            QMessageBox.warning(self, '保存失败', file.errorString())
            return
        self.note.setText('表格已保存')


class ExperimentLibrary(QDialog):
    def __init__(self, store):
        super().__init__()
        self.setWindowTitle('小汐 · 本地实验库')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFont(menu_font())
        self.store = store
        self.rows = []
        self.chart = None
        p = menu_palette()
        self.setStyleSheet(f"""
            QDialog {{background:{p.card}}}
            QLabel,QCheckBox {{color:{p.ink}}}
            QPushButton,QComboBox,QLineEdit,QPlainTextEdit,QTreeWidget,QComboBox QAbstractItemView {{
                background:{p.soft};color:{p.ink};border:1px solid {p.line};border-radius:8px;
                padding:6px 9px;selection-background-color:{p.hover};selection-color:{p.accent}}}
            QPushButton:hover,QComboBox:hover {{background:{p.hover};color:{p.accent}}}
            QPushButton:disabled {{color:{p.disabled}}}
            QHeaderView::section {{background:{p.soft};color:{p.muted};border:none;padding:6px}}
            QTreeWidget::item {{padding:6px 2px}}
            QTreeWidget::item:selected {{background:{p.hover};color:{p.accent}}}
            QTreeWidget::item:selected:first {{border-left:3px solid {p.accent}}}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        header = QHBoxLayout()
        layout.addLayout(header)
        title = QLabel('实验库')
        title.setFont(menu_font(19, True))
        header.addWidget(title)
        header.addSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索实验、服务器、指标、标签或参数')
        self.search.setClearButtonEnabled(True)
        header.addWidget(self.search, 1)
        _button(header, '刷新', self.refresh)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        self.tree.setHeaderLabels(['实验 / 来源', '主指标', '最佳值', '评测集', '标签', '最近更新'])
        head = self.tree.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        head.setMinimumSectionSize(85)
        for i, width in enumerate((108, 90, 85, 92, 118), 1):
            head.resizeSection(i, width)
        layout.addWidget(self.tree, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty, 1)
        self.note = QLabel()
        self.note.setStyleSheet(f'color:{p.muted}')
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.edit = _button(actions, '编辑信息', self._edit)
        self.remove = _button(actions, '删除归档', self._remove)
        actions.addStretch()
        self.diff = _button(actions, '配置差异', lambda: _Differences(self, self.selected()).exec())
        self.compare = _button(actions, '历史曲线', self._compare)
        self.paper = _button(actions, '论文表格', lambda: _Paper(self, self.selected()).exec())
        self.paper.setStyleSheet(f'QPushButton:enabled {{background:{p.hover};color:{p.accent}}}')
        self.search.textChanged.connect(self._filter)
        self.tree.itemSelectionChanged.connect(self._selection)
        self.tree.itemDoubleClicked.connect(self._edit)
        area = self.screen().availableGeometry()
        self.resize(min(820, area.width()-24), min(490, area.height()-64))
        self.refresh()

    def selected(self):
        return [self.rows[i] for i in sorted(self.tree.indexOfTopLevelItem(item)
                                             for item in self.tree.selectedItems())]

    def refresh(self):
        ids = {r['id'] for r in self.selected()}
        try:
            self.rows = self.store.list_runs(limit=500)
        except _ERRORS as exc:
            self._selection()
            QMessageBox.warning(self, '读取实验库失败', str(exc))
            return
        self.tree.blockSignals(True)
        self.tree.clear()
        for r in self.rows:
            goal = r['goal']
            best = r['analysis'].get('best') or {}
            label = _title(r) + '  ·  ' + (r['remote'] or '本机')
            if r['parent'] is not None:
                label += f"  ← #{r['parent']}"
            item = QTreeWidgetItem(self.tree, [
                label, goal.get('metric') or '—', _num(best.get('value'), goal.get('unit', '')),
                run_split(r), r['tags'], datetime.fromtimestamp(r['updated']).strftime('%m-%d %H:%M')])
            item.setSelected(r['id'] in ids)
        self.tree.blockSignals(False)
        self._filter()

    def _filter(self):
        query = self.search.text().casefold().strip()
        self.tree.blockSignals(True)
        shown = 0
        for i, row in enumerate(self.rows):
            item = self.tree.topLevelItem(i)
            hide = bool(query and query not in ' '.join([
                item.text(0), item.text(1), item.text(3), row['tags'], row['notes'], row['seed'], row['git'],
                row['filename'], row['config'].get('protocol', ''), str(row['params'])]).casefold())
            if hide:
                item.setSelected(False)
            item.setHidden(hide)
            shown += not hide
        self.empty.setText('没有匹配的实验，请更换关键词。' if self.rows else
                           '尚无实验。请在训练监控中开启本地归档，等待有效记录。')
        self.empty.setVisible(not shown)
        self.tree.setVisible(bool(shown))
        self.tree.blockSignals(False)
        self._selection()

    def _selection(self):
        selected = self.selected()
        n = len(selected)
        self.edit.setEnabled(n == 1)
        self.remove.setEnabled(n == 1)
        self.diff.setEnabled(2 <= n <= 4)
        self.compare.setEnabled(1 <= n <= 4)
        self.paper.setEnabled(n > 0)
        hint = _split_warning(selected) if n > 1 else ''
        self.note.setText(f'共 {len(self.rows)} 项  ·  已选 {n} 项    ' + (hint or 'Ctrl / Shift 多选，配置差异和曲线最多支持 4 项。'))

    def _edit(self):
        if self.edit.isEnabled() and _Metadata(self, self.selected()[0]).exec():
            self.refresh()

    def _remove(self):
        row, = self.selected()
        text = f"删除本机实验 #{row['id']} 的归档与备注？原日志不受影响。监控中的实验可能再次归档。"
        if QMessageBox.question(self, '删除归档', text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.store.delete(row['id'])
        except _ERRORS as exc:
            QMessageBox.warning(self, '删除失败', str(exc))
        self.refresh()

    def _compare(self):
        from .training_compare import CompareDialog
        jobs = []
        try:
            for key, row in zip(('log', 'log2', 'log3', 'log4'), self.selected()):
                detail = self.store.detail(row['id'])
                jobs.append(dict(detail, id=key, config=dict(detail['config'], name=_title(row))))
        except _ERRORS as exc:
            QMessageBox.warning(self, '读取曲线失败', str(exc))
            return
        if self.chart:
            self.chart.close()
        self.chart = CompareDialog(jobs)
        self.chart.finished.connect(lambda *_: setattr(self, 'chart', None))
        self.chart.show()

    def done(self, result):
        if self.chart:
            self.chart.close()
        super().done(result)
