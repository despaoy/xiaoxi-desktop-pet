"""Training and GPU overview with on-demand connection and reporting controls."""
from PySide6.QtCore import QPointF, Qt, QTime
from PySide6.QtGui import QPainter, QPen, QPolygonF, QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QLineEdit, QProgressBar, QSizePolicy,
                               QSpinBox, QTimeEdit, QVBoxLayout, QWidget)
from .productivity import Editor
from .server_overview import ServerOverview, personal_memory
from .common import Card, button, label, row, duration, set_checked


def attention_count(jobs):
    return sum(bool(j['log'].get('error') or j['log'].get('stale') or j['log'].get('status') == 'failed'
                    or j.get('analysis', {}).get('anomaly')) for j in jobs if not j.get('paused'))


def _unit(value, unit):
    return value + unit if value.isdigit() else '—'


def gpu_text(data):
    if not data.get('devices'):
        return data.get('error', '正在读取显卡…')
    memory = personal_memory(data)
    if memory:
        return memory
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


class ReportSettings(Editor):
    def __init__(self, panel):
        super().__init__(panel, '主动汇报')
        cfg = panel.options
        self.minutes = QSpinBox()
        self.epochs = QSpinBox()
        for key, control, title, limit, suffix in (
                ('minutes', self.minutes, '按时间', 1440, ' 分钟'),
                ('epochs', self.epochs, '按进度', 1000000, ' Epoch')):
            control.setRange(0, limit)
            control.setSpecialValueText('关闭')
            control.setSuffix(suffix)
            control.setValue(cfg.get(key, 0))
            self.form.addRow(title, control)
        self.daily = QCheckBox('每日简报')
        self.time = QTimeEdit()
        self.time.setDisplayFormat('HH:mm')
        self.time.setTime(QTime.fromString(cfg.get('daily') or '08:30', 'HH:mm'))
        self.daily.toggled.connect(self.time.setEnabled)
        self.daily.setChecked(bool(cfg.get('daily')))
        self.time.setEnabled(self.daily.isChecked())
        self.form.addRow(row(self.daily, self.time))
        self.flags = {}
        for key, title in [('breakthroughs', '刷新最佳成绩或超过可比基准'),
                           ('anomalies', '异常数值、梯度或损失变化'),
                           ('quiet', '全屏或专注时延迟普通汇报')]:
            box = QCheckBox(title)
            box.setChecked(cfg.get(key, True))
            self.flags[key] = box
            self.form.addRow(box)
        self.form.addRow(label('适用于已开启提醒的任务。将间隔调为 0 可关闭对应汇报。', 'muted'))
        self.save_button.clicked.connect(self._save)

    def _save(self):
        cfg = {key: box.isChecked() for key, box in self.flags.items()}
        cfg.update(minutes=self.minutes.value(), epochs=self.epochs.value(),
                   daily=self.time.time().toString('HH:mm') if self.daily.isChecked() else '')
        self.submit('research.reports', cfg)


class JobCard(Card):
    def __init__(self, panel):
        super().__init__(margins=(17, 12, 17, 12), spacing=7)
        self.key = None
        owner = panel.owner
        self.edit = button('实验设置', 'settings')
        self.edit.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.edit.clicked.connect(lambda: panel.open_settings(self.key))
        self.goal = label('', 'eyebrow')
        self.owner = owner
        self.file = label('', 'cardTitle')
        self.file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.stop = button('停止监视', 'close')
        self.stop.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.stop.clicked.connect(lambda: owner.dispatch('research.stop', {'id': self.key}, self.stop))
        self.metrics = label()
        self.status = label('', 'muted')
        self.percent = label('', 'eyebrow', False)
        self.percent.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(9)
        self.progress.setAccessibleName('任务进度')
        self.more = button('详情')
        self.more.setCheckable(True)
        self.more.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.layout.addWidget(row(self.file, self.percent, self.edit, self.more))
        self.layout.addWidget(self.progress)
        self.layout.addWidget(self.goal)
        self.best = label('', 'muted')
        self.warning = label('', 'error')
        self.warning.setStyleSheet('color:#c77563')
        self.copy_best = button('复制权重路径', 'folder')
        self.copy_best.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.copy_best.clicked.connect(lambda: owner.dispatch('research.copy_best', {'id': self.key}, self.copy_best))

        self.layout.addWidget(self.warning)
        self.layout.addWidget(self.status)
        self.details = QWidget()
        detail_layout = QVBoxLayout(self.details)
        detail_layout.setContentsMargins(0, 2, 0, 0)
        for control in (self.metrics, self.best, row(self.copy_best, self.stop)):
            detail_layout.addWidget(control)
        self.layout.addWidget(self.details)
        self.details.hide()
        self.more.toggled.connect(self.details.setVisible)

    def display(self, job):
        if self.key != job['id']:
            self.more.setChecked(False)
            self.key = job['id']
        self.stop.setEnabled(not self.owner.is_pending(self.stop))
        origin = job.get('remote') or ('推送' if job.get('push') else '本地')
        cfg = job.get('config', {})
        title = cfg.get('name') or job['filename']
        self.file.setText(title)
        self.file.setToolTip(title + '\n' + job['filename'])
        goal = job.get('goal', {})
        metric = goal.get('metric', '')
        if goal.get('value') is not None:
            metric += f"  {goal['value']:.7g}{goal.get('unit', '')}"
            if goal.get('epoch') is not None:
                metric += f"  ·  E{goal['epoch']}"
            if goal.get('step') is not None:
                metric += f"  ·  Step {goal['step']}"
            if job.get('paused') or job['log'].get('error') or job['log'].get('stale'):
                metric = '上次记录  ·  ' + metric
        self.goal.setText('  ·  '.join(filter(None, (metric, goal.get('summary')))))
        self.goal.setVisible(bool(self.goal.text()))
        analysis = job.get('analysis', {})
        best = analysis.get('best', {})
        self.best.setVisible(bool(best))
        self.copy_best.setVisible(bool(best.get('saved')))
        if best:
            info = [f"最佳  {best['value']:.7g}{goal.get('unit','')}"]
            for axis, prefix in [('epoch', 'E'), ('step', 'Step ')]:
                if best.get(axis) is not None:
                    info.append(prefix + str(best[axis]))
            gap = analysis.get('gap', '').split(' · ')[0]
            if gap:
                info.append(gap)
            self.best.setText('  ·  '.join(info))
        self.warning.setText(analysis.get('anomaly', ''))
        self.warning.setVisible(bool(self.warning.text()))
        log = job['log']
        values = log.get('metrics', {})
        parts = [f'{k.title()}  {values[k]}' for k in ('epoch', 'step', 'iter', 'loss', 'acc') if k in values]
        self.metrics.setText('     '.join(parts) or '等待训练指标')
        self.metrics.setVisible(not log.get('error'))
        state = {'done': '已完成', 'failed': '失败'}.get(log.get('status'), '监视中')
        if log.get('stale'):
            state = f"{log['age']//60} 分钟未更新"
        valid = 'percent' in log and not log.get('error')
        self.progress.setVisible(valid)
        self.percent.setVisible(valid)
        if valid:
            self.progress.setValue(log['percent'])
            self.percent.setText(f"{log['percent']}%")
        details = [origin, state]
        for key, caption in (('epoch', 'Epoch'), ('step', 'Step'), ('iter', 'Iter')):
            if key in values:
                details.append(f'{caption} {values[key]}')
                break
        if 'eta' in log and not job.get('paused'):
            details.append('剩余 ' + duration(log['eta']))
        elif log.get('time'):
            details.append(log['time'])
        if job.get('paused'):
            details[1] = '采集已暂停'
        elif log.get('error'):
            details = [origin, log['error']]
        self.status.setText('   ·   '.join(details))


class ResearchPanel(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self._editors = []
        self.jobs = {}
        self.formats = []
        self.more = button('更多设置', 'settings')
        self.more.setCheckable(True)
        self.more.setToolTip('自动归档、Python / HTTP 接收和本机显卡')
        self.advanced = Card(spacing=10)
        self.advanced.hide()
        self.more.toggled.connect(self.advanced.setVisible)
        self.enabled = QCheckBox('监测 NVIDIA 显卡')
        self.enabled.toggled.connect(lambda v: owner.dispatch('research.gpu', {'enabled': v}, self.enabled))
        self.values = label()
        self.stamp = label('', 'muted')
        self.chart = Trend()

        self.count = label('', 'cardTitle')
        self.count.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.add = button('接入任务', 'folder', True)
        self.add.setCheckable(True)
        training = Card(spacing=8)
        self.add.toggled.connect(training.setVisible)
        training.hide()
        self._initial = True
        self._templates = []
        self.options = {}
        self.compare = button('曲线对比', 'chart')
        self.compare.clicked.connect(lambda: owner.dispatch('research.compare', {}, self.compare))
        self.report = button('主动汇报', 'bell')
        self.report.clicked.connect(lambda: ReportSettings(self).open())
        self.library = button('实验库', 'history')
        self.library.clicked.connect(lambda: owner.dispatch('research.library', {}, self.library))
        self.patch = button('生成日志补丁')
        self.patch.clicked.connect(self._patch)
        for control in (self.add, self.compare, self.library, self.report, self.more):
            control.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        layout.addWidget(row(self.count, self.compare, self.library, self.add))
        self.digest = label('', 'muted')
        self.choose = button('本地日志', 'folder')
        self.choose.clicked.connect(self._choose)
        self.remote = remote = button('远程 SSH', 'terminal')
        remote.setCheckable(True)
        self.desktop = QCheckBox('桌面进度条')
        self.desktop.setToolTip('在桌面显示训练进度，悬停查看曲线')
        self.desktop.toggled.connect(lambda v: owner.dispatch('research.desktop', {'enabled': v}, self.desktop))
        self.project = button('项目接入', 'folder')
        self.project.clicked.connect(lambda: owner.dispatch('research.project', {}, self.project))
        training.layout.addWidget(row(self.project, self.choose, remote))
        self.project_status = label('', 'muted')
        layout.addWidget(self.project_status)
        self.alias = QLineEdit()
        self.alias.setPlaceholderText('SSH 配置中的 Host 别名')
        self.path = QLineEdit()
        self.path.setPlaceholderText('Linux 日志绝对路径，例如 /data/run.log')
        self.template = QComboBox()
        self.template.setAccessibleName('远程日志模板')
        self.template.addItem('自动识别 · 不使用模板')
        self.connect_button = button('开始远程监视', 'chart')
        self.connect_button.clicked.connect(self._watch_remote)
        for item in (self.alias, self.path, self.template, self.connect_button,
                     label('使用已信任的免密 SSH 和 Python 3。每 10 秒只读日志末尾和当前账户的计算进程显存。', 'muted')):
            item.hide()
            remote.toggled.connect(item.setVisible)
            training.layout.addWidget(item)
        self.patch.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        training.layout.addWidget(row(label('支持文本、表格、JSON 和 TensorBoard', 'muted'), self.patch))
        layout.addWidget(training)
        layout.addWidget(row(self.desktop, self.report, self.more))
        self.listen = QCheckBox('接收本机 Python / HTTP 任务')
        self.listen.toggled.connect(lambda v: owner.dispatch('research.listen', {'enabled': v}, self.listen))
        self.copy_token = button('复制令牌')
        self.copy_token.clicked.connect(lambda: owner.dispatch('research.copy_token', {}, self.copy_token))
        self.copy_token.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.guide = label('127.0.0.1:18769/v1/events  ·  将令牌设为训练进程的 XIAOXI_TOKEN。关闭接收或重启后失效。', 'muted')
        self.guide.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.archive = QCheckBox('自动归档到本机')
        self.archive.setToolTip('为监视中的任务保存实验记录。关闭后，已有记录仍可在实验库中查看。')
        self.archive.toggled.connect(lambda v: owner.dispatch('research.archive', {'enabled': v}, self.archive))
        self.archive_error = label('', 'error')
        for item in (self.archive, row(self.listen, self.copy_token), self.guide,
                     self.enabled, self.values, self.chart, self.stamp):
            self.advanced.layout.addWidget(item)
        layout.addWidget(self.advanced)
        layout.addWidget(self.archive_error)
        self.cards = [JobCard(self) for _ in range(4)]
        for card in self.cards:
            card.hide()
            layout.addWidget(card)
        self.servers = ServerOverview(self)
        layout.addWidget(self.servers)
        layout.addWidget(self.digest)
        layout.addStretch()

    def _patch(self):
        from .training_assistant import Assistant
        Assistant(parent=self).open()

    def open_settings(self, job_id):
        if self._editors:
            self._editors[-1].raise_()
            return
        job = self.jobs.get(job_id)
        if job is None:
            self.owner.toast('监视已结束，请重新选择实验。', True)
            return
        from .training_settings import TrainingSettings
        TrainingSettings(self, job, self.formats).present()

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(
            self, '选择训练日志', '', '训练日志 (*.log *.txt *.json *.jsonl *.out *.csv *.tsv events.out.tfevents.*);;'
            'TensorBoard (events.out.tfevents.*)')
        if path:
            self.owner.dispatch('research.watch', {'path': path}, self.choose)

    def reuse_host(self, alias):
        self.add.setChecked(True)
        self.remote.setChecked(True)
        self.alias.setText(alias)
        self.path.selectAll()
        self.path.setFocus()

    def _watch_remote(self):
        payload = dict(alias=self.alias.text().strip(), path=self.path.text().strip())
        if self.template.currentData():
            payload['template'] = self.template.currentData()
        self.owner.dispatch('research.remote', payload, self.connect_button)

    def update_snapshot(self, s):
        data = s.get('research', {})
        names = data.get('templates', [])
        if names != self._templates:
            self._templates = list(names)
            selected = self.template.currentData()
            self.template.clear()
            self.template.addItem('自动识别 · 不使用模板')
            for name in names:
                self.template.addItem(name, name)
            self.template.setCurrentIndex(max(0, self.template.findData(selected)))
        self.project_status.setText(data.get('project_status') or '')
        self.project_status.setVisible(bool(self.project_status.text()))
        self.options = data.get('reports', {})
        self.digest.setText(data.get('digest', ''))
        self.digest.setVisible(bool(self.digest.text()))
        receiving = data.get('receiving', False)
        if not self.owner.is_pending(self.listen):
            set_checked(self.listen, receiving)
        self.copy_token.setVisible(receiving)
        self.guide.setVisible(receiving)
        self.more.setText('设置 · 接收中' if receiving else '更多设置')
        self.compare.setEnabled(bool(data.get('jobs')) and not self.owner.is_pending(self.compare))
        if not self.owner.is_pending(self.desktop):
            set_checked(self.desktop, data.get('desktop', True))
        self.formats = data.get('formats', [])
        if not self.owner.is_pending(self.enabled):
            set_checked(self.enabled, data.get('gpu_enabled', False))
        gpu = data.get('gpu', {})
        self.values.setVisible(bool(data.get('gpu_enabled') and not gpu.get('error')))
        self.values.setText(gpu_text(gpu) if data.get('gpu_enabled') else '')
        self.stamp.setVisible(bool(gpu.get('time')))
        self.stamp.setText(f"首卡负载  ·  {gpu.get('time', '')} 更新  ·  每 5 秒采样")
        self.chart.show_values(gpu.get('history', []), '首卡负载')
        if not self.owner.is_pending(self.archive):
            set_checked(self.archive, data.get('archive_enabled', False))
        errors = (data.get('archive_error'), data.get('ingress_error'), gpu.get('error'))
        self.archive_error.setText('\n'.join(filter(None, errors)))
        self.archive_error.setVisible(bool(self.archive_error.text()))
        jobs = data.get('jobs', [])
        self.servers.display(jobs)
        if self._initial and 'research' in s:
            self.add.setChecked(not jobs)
            self._initial = False
        alerts = attention_count(jobs)
        self.count.setText(f'任务  {len(jobs)} / 4' + (f'    {alerts} 项需关注' if alerts else ''))
        self.jobs = {job['id']: job for job in jobs}
        for editor in self._editors[:]:
            if editor.job_id not in self.jobs:
                editor.reject()
            else:
                editor.refresh_keys(self.jobs[editor.job_id])
        for i, card in enumerate(self.cards):
            card.setVisible(i < len(jobs))
            if i >= len(jobs):
                card.key = None
            else:
                card.display(jobs[i])
