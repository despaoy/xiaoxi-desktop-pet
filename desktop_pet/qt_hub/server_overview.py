"""A read-only summary for each SSH alias, without any additional polling."""
from PySide6.QtWidgets import QSizePolicy
from .common import Card, _button_icon, button, label, row


def personal_memory(data):
    for device in data.get('devices', []):
        if device['index'] == 'user' and device['used'].isdigit():
            return f"当前账户可见的计算进程合计 · {device['used']} MiB"
    return ''


def summary(jobs):
    logs = [j['log'] for j in jobs]
    available = [log for log in logs if not log.get('error') and log]
    errors = sum(bool(log.get('error')) for log in logs)
    if errors == len(logs):
        return '采集失败，请查看下方任务详情'
    if not available:
        return '正在连接…'
    state = f'{errors} 项采集失败' if errors else f'{len(available)} 项已连接'
    # The account total is shared across jobs. Never sum these snapshots.
    for log in available:
        memory = personal_memory(log.get('gpu', {}))
        if memory:
            return state + '  ·  ' + memory
    return state + '  ·  无可见计算进程或显存不可读'


class ServerOverview(Card):
    def __init__(self, panel):
        super().__init__(margins=(16, 10, 16, 10), spacing=6)
        self.panel = panel
        self.rows = {}
        self.hide()

    def _add(self, alias):
        name = label('', 'cardTitle', False)
        name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        reuse = button('添加日志', 'plus')
        reuse.clicked.connect(lambda: self.panel.reuse_host(name.toolTip()))
        pause = button('暂停采集', 'pause')
        pause.setToolTip('仅控制此主机的日志和显存采集，训练继续运行。')
        pause.clicked.connect(lambda: self.panel.owner.dispatch(
            'research.pause', {'alias': alias, 'paused': not pause.property('paused')}, pause))
        for control in (reuse, pause):
            control.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header = row(name, reuse, pause)
        status = label('', 'muted')
        self.layout.addWidget(header)
        self.layout.addWidget(status)
        self.rows[alias] = header, name, pause, status

    def display(self, jobs):
        groups = {}
        for job in jobs:
            if job.get('remote'):
                groups.setdefault(job['remote'].lower(), []).append(job)
        for alias in self.rows.keys() - groups.keys():
            header, _, _, status = self.rows.pop(alias)
            for widget in (header, status):
                widget.hide()
                widget.deleteLater()
        for alias, group in groups.items():
            if alias not in self.rows:
                self._add(alias)
            _, name, pause, status = self.rows[alias]
            paused = all(j.get('paused') for j in group)
            host = group[0]['remote']
            name.setToolTip(host)
            name.setText(f"{host}  ·  {len(group)} 项")
            if paused != pause.property('paused'):
                pause.setProperty('paused', paused)
                pause.setIcon(_button_icon('play' if paused else 'pause', '#9174b6'))
                action = '恢复采集' if paused else '暂停采集'
                pause.setText(action)
                pause.setAccessibleName(f'{host} {action}')
            status.setText('已暂停采集，保留上次记录' if paused else summary(group))
        self.setVisible(bool(groups))
