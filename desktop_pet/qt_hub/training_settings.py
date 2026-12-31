"""Per-experiment settings. Only submit a complete draft when the user saves."""
import math
import uuid

from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFormLayout,
                               QLineEdit, QScrollArea, QStackedWidget, QWidget)
from ..services.training_goals import SPLITS
from .common import button, label, row
from .productivity import Editor


_FORMATS = {
    'auto': '自动识别', 'text': '普通文本', 'json': 'JSON', 'jsonl': 'JSON Lines',
    'csv': 'CSV', 'tsv': 'TSV', 'tensorboard': 'TensorBoard 标量', 'regex': '自定义正则',
}


def _text(value, hint, limit=160):
    field = QLineEdit()
    field.setMaxLength(limit)
    field.setPlaceholderText(hint)
    if value is not None:
        field.setText(str(value))
    return field


def _choice(options, selected):
    combo = QComboBox()
    for key, caption in options.items():
        combo.addItem(caption, key)
    combo.setCurrentIndex(combo.findData(selected))
    return combo


def _number(field, name):
    value = field.text().strip()
    if not value:
        return None
    try:
        n = float(value)
        if math.isfinite(n):
            return n
    except ValueError:
        pass
    field.setFocus()
    raise ValueError(f'{name}请填写有限数值，或留空。')


class TrainingSettings(Editor):
    def __init__(self, panel, job, formats):
        super().__init__(panel, '实验设置')
        self.job_id = job['id']
        cfg = job.get('config', {})
        self.name = _text(cfg.get('name'), job['filename'], 64)
        self.assistant = None
        self.check = button('接入自检')
        self.check.setAutoDefault(False)
        self.check.clicked.connect(self._check)
        self.health = label('', 'muted')
        self._trial = None
        self.ai = button('DeepSeek 接入')
        self.ai.setAutoDefault(False)
        self.ai.clicked.connect(self._assist)
        self.form.addRow('实验名称', row(self.name, self.ai, self.check))
        self.form.addRow(self.health)
        self.pages = QStackedWidget()
        self.tabs = QButtonGroup(self)
        for i, caption in enumerate(('指标与基准', '日志与提醒')):
            tab = button(caption, 'chart' if not i else 'settings')
            tab.setCheckable(True)
            tab.setProperty('timerTab', True)
            tab.setAutoDefault(False)
            self.tabs.addButton(tab, i)
        self.tabs.button(0).setChecked(True)
        self.tabs.idClicked.connect(self.pages.setCurrentIndex)
        self.form.addRow(row(*self.tabs.buttons()))
        self.form.addRow(self.pages)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._goal(cfg, job)
        self._source(cfg, formats)
        for widget in (self.metric_field, self.direction, self.split, self.scale, self.parser):
            widget.currentTextChanged.connect(self._invalidate)
        for widget in (self.pattern, self.total, self.unit):
            widget.textChanged.connect(self._invalidate)
        self.save_button.clicked.connect(self._save)
        self.save_button.setDefault(True)
        self.resize(540, min(650, self.screen().availableGeometry().height() - 72))

    def _page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setObjectName('pageContent')
        scroll.setWidget(content)
        form = QFormLayout(content)
        form.setContentsMargins(0, 4, 10, 4)
        form.setSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.pages.addWidget(scroll)
        return form

    def _goal(self, cfg, job):
        form = self._page()
        self.metric_field = QComboBox()
        self.metric_field.setEditable(True)
        self.metric_field.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.metric_field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.metric_field.addItem('')
        self.refresh_keys(job)
        self.metric_field.lineEdit().setMaxLength(128)
        current = job.get('goal', {}).get('metric') or '可输入字段名'
        self.metric_field.lineEdit().setPlaceholderText(f'自动识别 · {current}')
        self.metric_field.setCurrentText(cfg.get('metric', ''))
        self.direction = _choice({'auto': '自动判断', 'max': '↑ 越高越好', 'min': '↓ 越低越好'},
                                 cfg.get('direction', 'auto'))
        form.addRow('主指标', self.metric_field)
        self.split = _choice(SPLITS, cfg.get('split', 'auto'))
        self.split.setToolTip('按日志中的 train、val、test 区分同名指标。未标明的数据不会自动合并种子。')
        form.addRow('评测集', self.split)
        form.addRow('优化方向', self.direction)
        self.scale = _choice({1: '原值 × 1', 100: '原值 × 100'}, cfg.get('scale', 1))
        self.unit = _text(cfg.get('unit'), '单位，如 %、m', 16)
        form.addRow('显示换算', row(self.scale, self.unit))
        form.addRow(label('例如 0.85 显示为 85% 选 ×100，85 显示为 85% 选 ×1。目标和基准填写换算后的数值。', 'muted'))
        self.target = _text(cfg.get('target'), '期望达到的值')
        self.baseline = _text(cfg.get('baseline'), '对照实验或论文值')
        self.source = _text(cfg.get('source'), '如论文表 3、复现实验 A')
        self.protocol = _text(cfg.get('protocol'), '数据集、划分、输入及统计方式')
        self.comparable = QCheckBox('对照条件一致，计算与基准的差值')
        self.comparable.setChecked(cfg.get('comparable', False))
        form.addRow('实验目标', self.target)
        form.addRow('对照基准', self.baseline)
        form.addRow('基准来源', self.source)
        form.addRow('评测条件', self.protocol)
        form.addRow(self.comparable)

    def _assist(self):
        from .training_assistant import Assistant
        self.assistant = Assistant(self)
        self.assistant.finished.connect(lambda *_: setattr(self, 'assistant', None))
        self.assistant.open()

    def _check(self):
        try:
            cfg = self._config()
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.error.clear()
        self._trial = uuid.uuid4().hex
        self.health.setText('使用现有日志样本试读当前设置…')
        self.owner.dispatch('research.preview', dict(id=self.job_id, token=self._trial, config=cfg), self.check)

    def _invalidate(self):
        if self._trial:
            self._trial = None
            self.health.setText('设置已更改，请重新自检。')

    def _health(self, job):
        log = job.get('log', {})
        trial = job.get('trial', {})
        if job.get('paused'):
            msg = '已暂停采集，恢复后再检查路径和更新状态。'
        elif log.get('error'):
            msg = str(log['error'])[:110]
        elif not log:
            msg = '等待采集，暂未确认日志路径与读取权限。'
        else:
            info = ('日志已超过 10 分钟未更新' if log.get('stale') else
                    '最近写入 ' + log.get('time', '时间未知'))
            metric = job.get('goal', {}).get('metric', '')
            hint = ('已匹配 ' + metric if metric and metric in job.get('keys', []) else
                    '请核对指标、日志格式或等待评估数据')
            msg = '日志可读 · ' + info + ' · ' + hint
        if self._trial and trial.get('token') == self._trial:
            msg += '\n试读 · ' + (trial.get('error') or trial.get('summary', ''))[:160]
        self.health.setText(msg)

    def refresh_keys(self, job):
        self._health(job)
        if self.assistant:
            self.assistant.receive(job.get('trial', {}))
        # Remote jobs may finish their first sample after the editor has opened.
        # Extend the dropdown without changing what the user is typing.
        keys = job.get('keys', [])
        if getattr(self, '_last_keys', None) == keys:
            return
        self._last_keys = keys
        combo = self.metric_field
        for key in keys:
            if combo.count() >= 129:
                break
            if combo.findText(key) < 0:
                combo.addItem(key)

    def _source(self, cfg, formats):
        form = self._page()
        choices = dict(_FORMATS)
        for name in formats:
            choices.setdefault(name, f'扩展 · {name}')
        value = cfg.get('format', 'auto')
        if value in ('txt', 'log'):
            value = 'text'
        choices.setdefault(value, f'未加载 · {value}')
        self.parser = _choice(choices, value)
        form.addRow('日志格式', self.parser)
        self.pattern = _text(cfg.get('pattern'), r'例如 loss=(?P<loss>[0-9.]+)', 512)
        form.addRow('提取规则', self.pattern)
        hint = label('用命名捕获组提取 epoch、step 和指标值。', 'muted')
        form.addRow(hint)

        def toggle_pattern():
            visible = self.parser.currentData() == 'regex'
            form.setRowVisible(self.pattern, visible)
            hint.setVisible(visible)

        self.parser.currentIndexChanged.connect(toggle_pattern)
        toggle_pattern()
        self.total = _text(cfg.get('total'), '从日志读取', 16)
        form.addRow('训练总数', self.total)
        form.addRow(label('日志缺少分母时可填写。优先按 Epoch 计算，否则按 Step。', 'muted'))
        self.alerts = QCheckBox('接收达标、完成、失败、停更及连接提醒')
        self.alerts.setChecked(cfg.get('alerts', True))
        self.remember = QCheckBox('重启小汐时恢复此项监视')
        self.remember.setChecked(cfg.get('remember', False))
        form.addRow(self.alerts)
        form.addRow(self.remember)
        form.addRow(label('开启恢复会在本机保存日志路径和设置，远程任务还会保存主机别名并自动重新连接。', 'muted'))

    def _config(self):
        cfg = {key: getattr(self, key).text().strip() for key in ('name', 'source', 'protocol', 'unit')}
        cfg.update(metric=self.metric_field.currentText().strip(), direction=self.direction.currentData(),
                   scale=self.scale.currentData(), split=self.split.currentData(), format=self.parser.currentData(),
                   comparable=self.comparable.isChecked(), alerts=self.alerts.isChecked(),
                   remember=self.remember.isChecked())
        try:
            cfg['target'] = _number(self.target, '目标')
            cfg['baseline'] = _number(self.baseline, '基准')
            if not cfg['metric'] and (cfg['target'] is not None or cfg['baseline'] is not None):
                self.metric_field.setFocus()
                raise ValueError('填写目标或基准时请指定主指标，防止自动切换后误判。')
        except ValueError:
            self.tabs.button(0).click()
            raise
        cfg['pattern'] = self.pattern.text() if cfg['format'] == 'regex' else ''
        total = self.total.text().strip()
        if total and not (total.isdecimal() and 0 < int(total) <= 2147483647):
            self.tabs.button(1).click()
            self.total.setFocus()
            raise ValueError('训练总数应为正整数，或留空。')
        cfg['total'] = int(total) if total else None
        return cfg

    def _save(self):
        try:
            cfg = self._config()
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.submit('research.configure', {'id': self.job_id, 'config': cfg})

