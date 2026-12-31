"""Report only transitions, using the research service's existing clock and samples."""
from datetime import datetime
import re
import time
from statistics import median

_DEFAULTS = dict(minutes=0, epochs=0, breakthroughs=True, anomalies=True, daily='', quiet=True)
_PRIORITY = {'stage': 0, 'best': 1, 'target': 2, 'warning': 3, 'stale': 4, 'done': 5}
_URGENT = {'fault', 'failed', 'critical'}
_COOLDOWN = 300


def _options(changes):
    if not isinstance(changes, dict) or changes.keys() - _DEFAULTS.keys():
        raise ValueError('不支持的汇报设置')
    opts = _DEFAULTS | changes
    if any(type(value) is not type(_DEFAULTS[key]) for key, value in opts.items()):
        raise ValueError('汇报设置类型错误')
    if not (0 <= opts['minutes'] <= 1440 and 0 <= opts['epochs'] <= 1000000):
        raise ValueError('请设置 0–1440 分钟或 0–1000000 轮，0 表示关闭')
    if opts['daily'] and not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', opts['daily']):
        raise ValueError('简报时间请填写 24 小时制 HH:MM')
    return opts


def _label(job):
    return (job['config'].get('name') or job['filename'])[:48]


def _progress(job):
    log, goal = job['log'], job['goal']
    parts = [_label(job)]
    if job.get('fault'):
        return parts[0] + ' · 采集失败'
    status = {'done': '完成', 'failed': '失败'}.get(log.get('status'))
    if status or job.get('stale') or log.get('error'):
        parts.append(status or ('停更' if job.get('stale') else '进度异常'))
    metrics = log.get('metrics', {})
    for axis in ('epoch', 'step'):
        if axis in metrics:
            parts.append(f"{axis} {metrics[axis]}")
            break
    if goal.get('value') is not None:
        # A sparse validation score belongs to its own observation, not the latest epoch.
        coord = next((f" @ {k} {goal[k]}" for k in ('epoch', 'step') if goal.get(k) is not None), '')
        parts.append(f"{goal['metric'][:40]} {goal['value']:.6g}{goal.get('unit', '')}{coord}")
    if log.get('eta') and not status and not job.get('stale'):
        parts.append(f"预计剩 {(log['eta'] + 59) // 60} 分钟")
    return ' · '.join(parts)


def _ready(job):
    log = job['log']
    return bool(job.get('fault') or log.get('status') or log.get('metrics')
                or job['goal'].get('value') is not None or job.get('records'))


def _digest_line(job):
    if not _ready(job):
        return _label(job) + ' · 等待记录'
    body = _progress(job)
    if job.get('fault'):
        return body
    analysis = job.get('analysis', {})
    best = analysis.get('best', {})
    if best.get('value') is not None:
        body += f" · 最佳 {best['value']:.6g}{job['goal'].get('unit', '')}"
    warning = analysis.get('anomaly') or job.get('pace_warning')
    if warning:
        body += ' · ' + warning[:80]
    return body


def _better(value, previous, direction):
    return value is not None and previous is not None and (
        (direction == 'max' and value > previous) or (direction == 'min' and value < previous))


def _slowdown(state, log):
    """Compare elapsed time per actual unit, even when logs skip epochs."""
    stamp = log.get('timestamp')
    if stamp is None or state.get('stamp') == stamp:
        return state.get('slow', '')
    state['stamp'] = stamp
    for axis in ('epoch', 'step'):
        raw = str(log.get('metrics', {}).get(axis, '')).split('/')[0]
        if not (raw.isascii() and raw.isdigit() and len(raw) < 20):
            continue
        progress = int(raw)
        anchor = state.get('anchor')
        if not anchor or axis != anchor[0] or progress < anchor[1] or stamp <= anchor[2]:
            state.update(anchor=(axis, progress, stamp), samples=[], slow='')
            break
        elapsed = stamp - anchor[2]
        if progress > anchor[1] and elapsed >= 5:
            state['anchor'] = axis, progress, stamp
            recent = state['samples'] = (state['samples'] + [elapsed / (progress - anchor[1])])[-7:]
            state['slow'] = ''
            if len(recent) == 7:
                center = median(recent[:5])
                if min(recent[-2:]) > max(2 * center, max(recent[:5])):
                    state['slow'] = f'最近两个区间每 {axis} 耗时均超此前中位数两倍，请核对训练或评测耗时'
        break
    return state.get('slow', '')


class TrainingReports:
    def __init__(self, app):
        self.app = app
        try:
            self.options = _options(app.store.get('research.reports', {}))
        except ValueError:
            self.options = _DEFAULTS.copy()
        digest = app.store.get('research.digest', '')
        self.digest = digest if isinstance(digest, str) else ''
        self._pending = {}
        self._state = {}
        self._hosts = {}

    def configure(self, changes):
        if not isinstance(changes, dict):
            raise ValueError('汇报设置格式不正确')
        opts = _options(self.options | changes)
        self.app.store.set('research.reports', opts)
        self.options = opts
        self._state.clear()
        self._hosts.clear()
        self._pending = {k: v for k, v in self._pending.items() if v[0] not in ('stage', 'best', 'warning')}

    def _quiet(self):
        return (self.app.store.get('dnd', False) is True
                or getattr(self.app, 'pet_occluded', False) is True
                or getattr(self.app, 'pet_hidden', False) is True
                or (self.options['quiet'] and (getattr(self.app, 'focused', False) is True
                    or getattr(getattr(self.app, 'presence', None), 'quiet', False) is True)))

    def reset(self, job):
        job.pop('pace_warning', None)
        self._pending.pop(id(job), None)
        self._state.pop(id(job), None)

    def notify(self, job, body, event):
        if not job.get('config', {}).get('alerts', True):
            return
        key = id(job)
        if event in ('best', 'target') and key in self._state:
            self._state[key]['announced'] = time.monotonic()
            self._state[key]['target'] = event == 'target'
        quiet = self._quiet()
        if quiet and event not in _URGENT:
            old = self._pending.get(key)
            if not old or _PRIORITY[event] >= _PRIORITY[old[0]]:
                self._pending[key] = (event, body)
            return
        # Serious faults bypass focus mode. The app itself respects global DND
        # and records hidden/full-screen notifications in history only.
        self._pending.pop(key, None)
        self.app.notify('训练监视', body)
        if not quiet and event in ('stale', 'done', 'failed'):
            self.app.motion_event('research_' + event)

    def _observe(self, job, now):
        key = id(job)
        goal, log, analysis = job['goal'], job['log'], job.get('analysis', {})
        records = job.get('records')
        identity = (records[-1]['run'] if records else None, goal.get('metric'))
        epoch = str(log.get('metrics', {}).get('epoch', '')).split('/')[0]
        epoch = int(epoch) if epoch.isascii() and epoch.isdigit() and len(epoch) < 20 else 0
        best = analysis.get('best', {}).get('value')
        warning = analysis.get('anomaly', '')
        state = self._state.get(key)
        if not state or state['identity'] != identity:
            self._state[key] = dict(identity=identity, epoch=epoch, best=best, time=now,
                                    warning=warning, announced=-float('inf'), warned=-float('inf'))
            job.pop('pace_warning', None)
            _slowdown(self._state[key], log)
            if state:
                # A sparse log may switch from val/acc to acc although the same
                # task just crossed its target. Keep its cooldown and quiet notice.
                if state['identity'][0] == identity[0] and state.get('target'):
                    self._state[key].update(announced=state['announced'], target=True)
                else:
                    self._pending.pop(key, None)
            return
        if job.get('fault') or job.get('stale') or log.get('status') or log.get('error'):
            state.pop('anchor', None)
            state.pop('slow', None)
            job.pop('pace_warning', None)
            return
        job['pace_warning'] = _slowdown(state, log)
        warning = warning or job['pace_warning']

        if self._pending.get(key, ('',))[0] == 'stale':
            self._pending.pop(key)
        opts = self.options
        previous = state['best']
        direction = goal.get('direction')
        improved = _better(best, previous, direction)
        if previous is None or improved:
            state['best'] = best
        new_warning = warning and warning != state['warning']
        state['warning'] = warning
        due = ((opts['minutes'] and now - state['time'] >= opts['minutes'] * 60)
               or (opts['epochs'] and epoch - state['epoch'] >= opts['epochs']))
        if due:
            state.update(epoch=epoch, time=now)
        if new_warning and opts['anomalies']:
            urgent = '非有限值' in warning or '范数为负' in warning
            if urgent or now - state['warned'] >= _COOLDOWN:
                state['warned'] = now
                self.notify(job, _label(job) + ' · ' + warning[:140], 'critical' if urgent else 'warning')
                return
        # An automatically picked minibatch loss is not a chosen research goal.
        baseline = goal.get('baseline')
        crossed = (job['config'].get('comparable') and _better(best, baseline, direction)
                   and not _better(previous, baseline, direction))
        selected = job['config'].get('metric')
        cooling = now - state['announced'] < _COOLDOWN
        target = state.pop('target', False)
        if (improved and selected and opts['breakthroughs']
                and (not cooling or (crossed and not target))):
            label = '突破基准' if crossed else '刷新最佳'
            self.notify(job, f"{_label(job)} · {label} · {goal['metric']} {best:.7g}{goal.get('unit', '')}", 'best')
        elif due and now - state['announced'] > 1:
            self.notify(job, _progress(job), 'stage')

    def _memory(self, jobs, now):
        # Shared by all runs on a host. Never attribute a change to one process.
        hosts = {}
        for job in jobs:
            alias = job.get('remote', '').casefold()
            log = job['log']
            if not alias or job.get('fault') or job.get('stale') or log.get('status'):
                continue
            gpu = log.get('gpu', {})
            for device in gpu.get('devices', ()):
                used = device.get('used', '')
                if device.get('index') == 'user' and used.isascii() and used.isdigit() and len(used) <= 12:
                    hosts.setdefault(alias, (job, gpu.get('time'), int(used)))
        for alias in self._hosts.keys() - hosts.keys():
            del self._hosts[alias]
        for alias, (job, stamp, used) in hosts.items():
            state = self._hosts.setdefault(alias, {})
            if not stamp or stamp == state.get('stamp'):
                continue
            state['stamp'] = stamp
            recent = state['values'] = (state.get('values', []) + [used])[-5:]
            if len(recent) < 5 or now - state.get('warned', -float('inf')) < _COOLDOWN:
                continue
            baseline = median(recent[:3])
            if min(recent[-2:]) >= max(baseline + 2048, baseline * 1.5):
                state['warned'] = now
                self.notify(job, f'{alias} · 账户可见显存连续两次明显增加，当前合计 {used} MiB', 'warning')

    def tick(self, jobs, now=None):
        if not jobs:
            self.close()
            return
        active = {}
        for job in jobs.values():
            if job['config'].get('alerts', True):
                active[id(job)] = job
            else:
                job.pop('pace_warning', None)
        for table in (self._state, self._pending):
            for key in table.keys() - active.keys():
                del table[key]
        t = time.monotonic()
        for job in active.values():
            if job['log'] and _ready(job):
                self._observe(job, t)
            elif not job.get('fault'):
                # Truncation can restart the run counter at one. Drop deferred notices too.
                self.reset(job)
        if self.options['anomalies']:
            self._memory(active.values(), t)
        daily = self.options['daily']
        if daily:
            now = now or datetime.now()
            date = now.date().isoformat()
            daily = (not self.digest.startswith(date) and now.strftime('%H:%M') >= daily
                     and any(_ready(j) for j in active.values()))
        if not self._pending and not daily:
            return
        if self._quiet():
            return
        if self._pending:
            self.app.notify('训练监视', '离开期间的进展\n' + '\n'.join(body for _, body in self._pending.values()))
            self._pending.clear()
        if daily:
            body = date + ' · 科研简报\n' + '\n'.join(_digest_line(j) for j in active.values())
            self.app.notify('训练监视', body)
            self.app.store.set('research.digest', body)
            self.digest = body

    def close(self):
        self._pending.clear()
        self._state.clear()
        self._hosts.clear()
