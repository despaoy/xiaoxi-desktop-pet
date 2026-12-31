"""Local project picker. Templates contain settings, never paths or training code."""
import sqlite3

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout,
)

from .menu import menu_font, menu_palette
from .services.log_parser import parser_names
from .services.project_watch import pattern_for, scan_async, verified
from .services.training_goals import validate_config


def _button(layout, label, action):
    button = QPushButton(label)
    button.setAutoDefault(False)
    button.clicked.connect(action)
    layout.addWidget(button)
    return button


def _label():
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


class ProjectDialog(QDialog):
    def __init__(self, research):
        super().__init__()
        self.research = research
        self.projects = research.projects
        self.scan = None
        self.setWindowTitle('小汐 · 接入本地训练项目')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(640, 460)
        self.setFont(menu_font())
        p = menu_palette()
        self.setStyleSheet(f"""
            QDialog {{background:{p.card}}}
            QLabel {{color:{p.ink}}}
            QPushButton,QComboBox,QLineEdit,QComboBox QAbstractItemView {{
                background:{p.soft};color:{p.ink};border:1px solid {p.line};border-radius:8px;
                padding:6px 9px;selection-background-color:{p.hover};selection-color:{p.accent}}}
            QPushButton:hover {{background:{p.hover};color:{p.accent}}}
            QPushButton:disabled {{color:{p.disabled}}}
            QPushButton#primary:enabled {{background:{p.accent};color:{p.card}}}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        header = QHBoxLayout()
        layout.addLayout(header)
        title = QLabel('本地训练项目')
        title.setFont(menu_font(18, True))
        header.addWidget(title)
        header.addStretch()
        self.pick = _button(header, '选择项目目录', self.choose)
        self.info = _label()
        self.info.setText('只识别文件名与路径，不执行项目代码。建议选择项目或训练输出子目录。')
        layout.addWidget(self.info)
        self.logs = QComboBox()
        self.logs.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.logs.currentIndexChanged.connect(self._suggest)
        self.templates = QComboBox()
        self.templates.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.templates.currentIndexChanged.connect(self._load)
        self.format = QComboBox()
        self.format.addItem('自动识别', 'auto')
        for fmt in ('text', 'json', 'jsonl', 'csv', 'tsv', 'tensorboard', *parser_names()):
            self.format.addItem(fmt, fmt)
        self.metric_input = QLineEdit()
        self.metric_input.setPlaceholderText('主指标留空自动识别')
        self.metric_input.setMaxLength(128)
        self.name = QLineEdit()
        self.name.setPlaceholderText('模板名称')
        self.name.setMaxLength(64)
        self.pattern = QLineEdit()
        self.pattern.setMaxLength(128)
        self.pattern.setPlaceholderText('新文件名规则，如 train*.log')
        form = QFormLayout()
        layout.addLayout(form)
        form.addRow('候选日志', self.logs)
        form.addRow('沿用设置', self.templates)
        settings = QHBoxLayout()
        settings.addWidget(self.format)
        settings.addWidget(self.metric_input)
        form.addRow('格式与指标', settings)
        row = QHBoxLayout()
        row.addWidget(self.name)
        _button(row, '保存模板', self._save)
        self.remove = _button(row, '移除模板', self._remove)
        form.addRow('本机模板', row)
        self.rule = _label()
        self.rule.setText('自动发现仅本次运行有效。每 20 秒检查一次所选目录，仅接入新匹配的文件，最多同时监视 4 项。')
        layout.addWidget(self.rule)
        discovery = QHBoxLayout()
        layout.addLayout(discovery)
        discovery.addWidget(self.pattern)
        self.start = _button(discovery, '开始发现', self._start)
        self.stop = _button(discovery, '停止发现', self._stop)
        self.status = _label()
        layout.addWidget(self.status)
        layout.addStretch()
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.note = _label()
        actions.addWidget(self.note, 1)
        self.connect_log = _button(actions, '接入所选日志', self._connect)
        self.connect_log.setObjectName('primary')
        self.connect_log.setEnabled(False)
        self.start.setEnabled(False)
        self._options()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self._state)
        self._state()

    def _state(self):
        self.status.setText(self.projects.status)
        self.stop.setEnabled(bool(self.projects.root))
        self.start.setEnabled(bool(self.scan and not self.projects.root))
        if self.projects.root:
            if not self.status_timer.isActive():
                self.status_timer.start(2500)
            self.status.setToolTip(f'{self.projects.root} · {self.projects.pattern}')
        else:
            self.status_timer.stop()
            self.status.setToolTip('')

    def choose(self):
        root = QFileDialog.getExistingDirectory(self, '选择训练项目目录', '', QFileDialog.DontResolveSymlinks)
        if root:
            self.read(root)

    def read(self, root):
        self.scan = None
        self.logs.clear()
        self.connect_log.setEnabled(False)
        self.pick.setEnabled(False)
        self._state()
        self.info.setText('正在识别入口、配置和日志…')
        self.note.clear()
        self.output = scan_async(root)
        self.timer.start(80)

    def _poll(self):
        if self.output.empty():
            return
        self.timer.stop()
        self.pick.setEnabled(True)
        result = self.output.get_nowait()
        if 'error' in result:
            self.info.setText(result['error'])
            return
        self.scan = result
        root = result['root']
        for path in result['logs'][:100]:
            self.logs.addItem(str(path.relative_to(root)), path)
        self.connect_log.setEnabled(bool(self.logs.count()))
        self.pattern.setText(pattern_for(result['logs'][0]) if result['logs'] else '*.log')
        notes = [f"{root.name}  ·  {len(result['logs'])} 份候选日志"]
        for key, title in [('entry', '入口'), ('config', '配置')]:
            if result[key]:
                notes.append(title + '  ' + '、'.join(result[key][:2]))
        if result['partial'] or len(result['logs']) > 100:
            notes.append('范围受限，最多列出最近 100 份。可改选更具体的子目录。')
        self.info.setText('\n'.join(self.info.fontMetrics().elidedText(line, Qt.ElideMiddle, 520) for line in notes))
        self.info.setToolTip('\n'.join([str(root), *notes]))
        self._state()

    def _suggest(self):
        path = self.logs.currentData()
        if path:
            self.pattern.setText(pattern_for(path))

    def _options(self, select=''):
        self.saved = list(self.projects.templates)
        self.templates.blockSignals(True)
        self.templates.clear()
        self.templates.addItem('默认设置', {})
        for name, cfg in self.projects.templates.items():
            self.templates.addItem('模板 · ' + name, cfg)
            if name == select:
                self.templates.setCurrentIndex(self.templates.count()-1)
        for key, job in self.research.jobs.items():
            self.templates.addItem(f"任务 {key} · {job['filename']}", job['config'])
        self.templates.blockSignals(False)
        self._load()

    def _load(self):
        cfg = self.templates.currentData() or {}
        fmt = cfg.get('format', 'auto')
        if self.format.findData(fmt) < 0:
            self.format.addItem(fmt, fmt)
        self.format.setCurrentIndex(self.format.findData(fmt))
        self.metric_input.setText(cfg.get('metric', ''))
        is_saved = 0 < self.templates.currentIndex() <= len(self.saved)
        self.name.setText(self.saved[self.templates.currentIndex()-1] if is_saved else '')
        self.remove.setEnabled(is_saved)
        self.note.setText('沿用目标、单位和协议。更改指标将清除这些设置。' if cfg else '')

    def _config(self):
        cfg = dict(self.templates.currentData() or {})
        metric = self.metric_input.text().strip()
        if metric != cfg.get('metric', ''):
            for key in ('unit', 'target', 'baseline', 'direction', 'scale', 'split', 'comparable', 'protocol', 'source'):
                cfg.pop(key, None)
        if self.format.currentData() != 'regex':
            cfg.pop('pattern', None)
        return validate_config(dict(cfg, metric=metric, format=self.format.currentData(), remember=False))

    def _save(self):
        name = self.name.text().strip()
        if name in self.projects.templates and QMessageBox.question(
                self, '保存模板', '覆盖同名模板？', QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.projects.save(name, self._config())
            self._options(name)
            self.note.setText('模板已保存，其他项目可直接沿用。')
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.note.setText(str(exc))

    def _remove(self):
        if QMessageBox.question(self, '移除模板', '移除当前选中的模板？已接入任务不受影响。',
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.projects.save(self.saved[self.templates.currentIndex()-1], None)
            self._options()
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.note.setText(str(exc))

    def _connect(self):
        try:
            path = verified(self.logs.currentData())
            if not path.is_file():
                raise ValueError('日志已移动，请重新选择目录。')
            self.research.execute('research.watch', dict(path=str(path), config=self._config()))
            self.note.setText('已接入，可在科研监控中查看详情并调整设置。')
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))

    def _start(self):
        try:
            self.projects.start(self.scan, self.pattern.text().strip(), self._config())
            self._state()
            self.note.setText('已开始发现。已有日志请单独接入。')
        except ValueError as exc:
            self.note.setText(str(exc))

    def _stop(self):
        self.projects.close()
        self._state()
        self.note.setText('已停止发现，现有监视不受影响。')
