"""Training watchers. Workers return immutable samples; only summaries cross the hub pipe."""
import csv
from .training_analysis import analyze
from .training_reports import TrainingReports
import logging
from . import log_source
from .log_parser import parser_names
from .training_goals import evaluate, validate_config
from .training_records import bounded, decode
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
from datetime import datetime


def read_gpu():
    exe = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/nvidia-smi.exe'
    if not exe.is_file():
        return {'error': '未找到 nvidia-smi，仅支持已安装驱动的 NVIDIA 显卡。'}
    try:
        output = subprocess.run(
            [str(exe), '--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu',
             '--format=csv,noheader,nounits'], timeout=4, check=True, capture_output=True,
            encoding='utf-8', errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return gpu_data(output.stdout)
    except subprocess.TimeoutExpired:
        return {'error': '读取显卡超时，将自动重试。'}
    except (OSError, subprocess.CalledProcessError, ValueError, csv.Error):
        pass
    return {'error': '无法读取显卡数据，请检查 NVIDIA 驱动。'}


def gpu_data(output):
    try:
        devices = []
        for fields in csv.reader(output.splitlines(), skipinitialspace=True):
            index, name, load, used, total, temp = (s.strip() for s in fields)
            devices.append(dict(index=index, name=name, load=load, used=used, total=total, temp=temp))
        if devices:
            return {'devices': devices, 'time': datetime.now().strftime('%H:%M:%S')}
    except (csv.Error, ValueError):
        pass
    return {'error': '未获取到显卡数据。'}


_METRIC = re.compile(
    r'''(?ix)\b(global_step|step|iter(?:ation)?|epoch|train_loss|loss|accuracy|acc)\b["']?[ \t]{0,12}
        [:=]?[ \t]{0,12}[\["']?[ \t]{0,12}([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?)
        (?:\s*/\s*(\d+))?''')
_TERMINAL = re.compile(
    r'(?i)(?P<failed>\b(?:training|train|training job)\s+(?:failed|aborted)\b|'
    r'\b(?:RuntimeError|OutOfMemoryError):|CUDA out of memory|训练失败|训练异常终止)'
    r'|(?P<done>\b(?:training|train|training job)\s+(?:has\s+)?(?:complete[d]?|finished|succeeded)\b|'
    r'训练(?:已)?(?:完成|结束|成功))')


def read_progress(path, previous):
    result = log_source.sample(path)
    if 'error' in result:
        return result
    return progress(result['data'], previous, result['inode'], result['size'], result['mtime'])


def progress(data, previous, inode, size, mtime):
    if b'\0' in data:
        return {'error': '请选择 UTF-8 文本日志。'}
    same = inode == previous.get('inode') and size >= previous.get('size', 0)
    if same and size == previous.get('size') and mtime == previous.get('mtime'):
        return previous
    text = data.decode('utf-8', errors='replace')
    last = None
    for marker in _TERMINAL.finditer(text):
        # A JSON field can contain an old error message or a quoted terminal marker.
        line = text[text.rfind('\n', 0, marker.start()) + 1:marker.start()].lstrip()
        if not line.startswith(('{', '[{')):
            last = marker
    status = last.lastgroup if last else None
    continuing = same and size > previous.get('size', 0)
    if last:
        following = _METRIC.search(text, last.end())
        if following and '\n' in text[last.end():following.start()]:
            text, status = text[last.end():], None
            if previous.get('status'):
                continuing = False
    elif continuing and not _METRIC.search(text):
        status = previous.get('status')
    metrics = previous['metrics'].copy() if continuing else {}
    curves = {'loss': [], 'acc': []}
    for match in _METRIC.finditer(text):
        key, value, total = match.groups()
        key = key.lower().split('_')[-1].replace('iteration', 'iter').replace('accuracy', 'acc')
        if len(value) > 24 or not math.isfinite(float(value)):
            continue
        metrics[key] = value + ('/' + total[:12] if total else '')
        if key in curves:
            curves[key].append(float(value))
    for key in curves:
        curves[key] = curves[key][-60:]
    stamp = mtime / 1e9
    result = dict(inode=inode, size=size, mtime=mtime, timestamp=stamp,
                  time=time.strftime('%m-%d %H:%M:%S', time.localtime(stamp)),
                  metrics=metrics, curves=curves, status=status)
    _estimate(result, previous if continuing else {})
    return result


def _estimate(log, previous):
    # Use the same denominator and timing rule for legacy and structured logs.
    for field in ('anchor', 'pace', 'eta', 'percent'):
        log.pop(field, None)
    for axis in ('epoch', 'step', 'iter'):
        pair = log['metrics'].get(axis, '').split('/')
        if len(pair) != 2 or not all(x.isdigit() for x in pair):
            continue
        count, total = map(int, pair)
        if not total or not 0 <= count <= total:
            continue
        log['percent'] = round(100 * count / total)
        stamp = log['timestamp']
        anchor = previous.get('anchor')
        if (not anchor or anchor[:2] != (axis, total) or stamp <= previous['timestamp']
                or count < int(previous['metrics'][axis].split('/')[0])):
            anchor = (axis, total, count, stamp)
            pace = None
        else:
            pace = previous.get('pace')
        elapsed = stamp - anchor[3]
        if elapsed >= 10 and count > anchor[2]:
            recent = elapsed / (count - anchor[2])
            pace = recent if pace is None else .6 * recent + .4 * pace
            anchor = (axis, total, count, stamp)
        log['anchor'] = anchor
        if pace and not log.get('status') and count < total:
            log['pace'] = pace
            log['eta'] = round(pace * (total - count))
        return


_STALE = 600


def _stale(log):
    return not log.get('status') and 'timestamp' in log and time.time() - log['timestamp'] >= _STALE


def _summary(log, records, config):
    if not records:
        return
    last = next((r for r in reversed(records) if r['epoch'] is not None or r['step'] is not None), records[-1])
    metrics = log['metrics']
    for axis in ('epoch', 'step'):
        value = last[axis]
        if value is None:
            continue
        key = 'total_' + axis + 's'
        total = next((r['fields'][key] for r in reversed(records) if key in r['fields']), None)
        known = metrics.get(axis, '').split('/')
        if total is None and len(known) == 2:
            total = known[1]
        if config['total'] and (axis == 'epoch' or last['epoch'] is None):
            total = config['total']
        metrics[axis] = str(value)
        if total is not None and str(total).isdigit() and 0 <= value <= int(total) and int(total):
            metrics[axis] += '/' + str(total)
        elif total is not None:
            # Never borrow a different axis's denominator when the configured total is invalid.
            log['invalid_total'] = True
    for target, names in [('loss', ('loss', 'train_loss', 'train/loss')),
                          ('acc', ('accuracy', 'acc', 'val_acc', 'val/accuracy'))]:
        values = []
        for row in records:
            value = next((v for k, v in row['values'].items() if k.lower() in names), None)
            if value is not None:
                values.append(value)
        if values:
            log['curves'][target] = values[-60:]
            metrics.setdefault(target, str(values[-1]))


def _collect(job):
    """Read-only worker. Do not capture application or widget references."""
    previous = job.get('sample', {})
    sample = log_source.sample(job['path'], job['remote'], previous)
    if 'error' in sample:
        return sample
    config = job['config']
    if previous and (sample is previous or all(previous.get(k) == v for k, v in sample.items() if k != 'gpu')):
        return {'unchanged': True, 'gpu': sample.get('gpu')}
    path = Path(job['path'])
    binary = config['format'] == 'tensorboard' or (
        config['format'] == 'auto' and 'tfevents' in path.name.lower())
    try:
        records, start = decode(sample, config, path, previous, job['records'], _TERMINAL)
    except ValueError as exc:
        return {'error': str(exc)[:160], 'unparsed': sample}
    records = bounded(records)
    sample = dict(sample, window_run=start)
    active = [r for r in records if r['run'] == records[-1]['run']]
    old = job['log']
    changed_run = bool(job['records'] and active and active[-1]['run'] != job['records'][-1]['run'])
    log = progress(b'' if binary else sample['data'], {} if changed_run else old,
                   sample['inode'], sample['size'], sample['mtime']).copy()
    if 'error' in log:
        return log
    if active:
        status = active[-1]['events'][-1]['fields'].get('status')
        if status in ('done', 'failed'):
            log['status'] = status
    sample['ended'] = bool(log.get('status'))
    if changed_run or (active and active[0]['run'] != start):
        log.update(metrics={}, curves={'loss': [], 'acc': []})
    _summary(log, active, config)
    _estimate(log, {} if changed_run else old)
    if log.pop('invalid_total', False):
        log['error'] = '进度与总数不匹配，请核对实验设置。'
        log.pop('percent', None)
        log.pop('eta', None)
    if job['remote']:
        log['gpu'] = gpu_data(sample['gpu']) if sample.get('gpu') else {}
    keys = list(dict.fromkeys(k for r in reversed(active) for k in r['values']))[:128]
    goal = evaluate(active, config)
    analysis = analyze(active, config, goal=goal, previous=None if changed_run else job.get('analysis'))
    return dict(sample=sample, records=records, log=log, keys=keys, goal=goal, analysis=analysis)


class Research:
    def __init__(self, app):
        self.app = app
        self.enabled = bool(app.store.get('research.gpu', False))
        self.gpu = {}
        self.jobs = {}
        self.reports = TrainingReports(app)
        self.ingress = self.compare = None
        self._token = ''
        self.ingress_error = ''
        self._closed = False
        self._results = queue.SimpleQueue()
        self._pending = set()
        self._versions = {'gpu': 0, 'trial': 0}
        self._next = {'gpu': 0}
        self.desktop = bool(app.store.get('research.desktop', True))
        self._dock = None
        saved = app.store.get('research.sources', [])
        if isinstance(saved, list) and not getattr(app, 'smoke', False):
            for item in saved[:4]:
                try:
                    self._add(item['path'], item['alias'], item['config'])
                except (KeyError, ValueError, TypeError):
                    logging.warning('Invalid training source configuration, not started')

    @property
    def path(self):
        return next((job['path'] for job in self.jobs.values()), None)

    @property
    def log(self):
        return next((job['log'] for job in self.jobs.values()), {})

    def _submit(self, key, func, *args):
        version = self._versions[key]
        self._pending.add(key)

        def work():
            try:
                result = func(*args)
            except Exception:
                logging.error('Training worker failed: %s', key)
                result = {'error': '采集异常，将自动重试。'}
            self._results.put((key, version, result))

        threading.Thread(target=work, daemon=True, name='xiaoxi-' + key).start()

    def tick(self, now):
        if self._closed:
            return
        while True:
            try:
                key, version, result = self._results.get_nowait()
            except queue.Empty:
                break
            self._pending.discard(key)
            if version != self._versions[key]:
                continue
            if key == 'trial':
                job_id, generation, token = self._trial
                if job_id in self.jobs and generation == self._versions[job_id]:
                    self.jobs[job_id]['trial'] = dict(result, token=token)
                continue
            if key == 'gpu':
                history = self.gpu.get('history', [])
                self.gpu = result
                if result.get('devices'):
                    first = result['devices'][0]
                    if first['load'].isdigit():
                        result['history'] = (history + [int(first['load'])])[-60:]
            else:
                self._apply(self.jobs[key], result)
        if self.ingress:
            self._receive()
        self.reports.tick(self.jobs, now)
        t = time.monotonic()
        if self.enabled and 'gpu' not in self._pending and t >= self._next['gpu']:
            self._next['gpu'] = t + (30 if self.gpu.get('error') else 5)
            self._submit('gpu', read_gpu)
        for key, job in self.jobs.items():
            if key in self._pending or t < self._next[key]:
                continue
            host = job['remote']
            self._next[key] = t + (30 if job['log'].get('error') else 10 if host else 2)
            self._submit(key, _collect, job.copy())
        self._sync()

    def _capacity(self, server):
        others = [j for j in self.jobs.values() if 'task_id' not in j]
        server.reserve(j['path'] for j in others if not j['remote'])
        server.capacity = 4 - len(others)

    def _receive(self):
        for task_id, path, cfg in self.ingress.drain():
            try:
                job = next((j for j in self.jobs.values() if j['path'] == Path(path)), None)
                if job is None:
                    job = self.jobs[self._add(str(path), '', cfg)]
                job['task_id'] = task_id
                self.ingress_error = ''
            except ValueError as exc:
                self.ingress.release(task_id)
                self.ingress_error = str(exc)
        self._capacity(self.ingress)

    def _listen(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('请选择是否接收任务')
        if enabled and not self.ingress:
            import secrets
            from .task_ingress import Ingress
            token = secrets.token_urlsafe(32)
            server = Ingress(self.app.store.directory / 'task-cache', token)
            self._capacity(server)
            try:
                self.ingress = server.start()
            except OSError:
                raise ValueError('无法开启本机接收，请检查 18769 端口与数据目录。') from None
            self._token = token
        elif not enabled and self.ingress:
            self.ingress.close()
            self.ingress = None
            self._token = ''
            for job in self.jobs.values():
                job.pop('task_id', None)
        self.ingress_error = ''

    def _compare(self):
        if not self.jobs:
            raise ValueError('请先添加任务。')
        if self.compare is None:
            from desktop_pet.training_compare import CompareDialog
            self.compare = CompareDialog(self._jobs(True))
            self.compare.finished.connect(lambda *_: setattr(self, 'compare', None))
        self.compare.showNormal()
        self.compare.raise_()
        self.compare.activateWindow()

    def _sync(self):
        if self.compare is not None:
            if self.jobs:
                self.compare.set_jobs(self._jobs(True))
            else:
                self.compare.close()
        if getattr(self.app, 'smoke', True) or not hasattr(self.app, 'qt'):
            return
        visible = self.desktop and bool(self.jobs) and not (self.app.pet_hidden or self.app.pet_occluded)
        if visible and self._dock is None:
            from desktop_pet.training_dock import TrainingDock
            self._dock = TrainingDock(self.app)
        if self._dock is not None and not self.jobs:
            self._dock.close()
            self._dock = None
        if self._dock is not None:
            self._dock.sync(self._jobs(details=True) if visible else [], bool(visible))

    def _apply(self, job, result):
        job.pop('unparsed', None)
        if 'error' in result:
            if 'unparsed' in result:
                job['unparsed'] = result['unparsed']
            if not job.get('fault') and job.get('sample') and job['config']['alerts']:
                self.reports.notify(job, (job['config']['name'] or job['filename']) + ' · 采集失败，保留上次数据', 'fault')
            job['fault'] = result['error']
            return
        job.pop('fault', None)
        if result.get('unchanged'):
            if result.get('gpu'):
                job['log']['gpu'] = gpu_data(result['gpu'])
            self._update(job, job['log'])
            return
        previous = job['goal']
        goal = result['goal']
        log = result.pop('log')
        initialized = 'sample' in job
        job.update(result)
        self._update(job, log)
        if (initialized and job['config']['alerts'] and goal['met'] and not previous.get('met')
                and not _stale(log) and not log.get('status') and not log.get('error')):
            label = job['config']['name'] or job['filename']
            self.reports.notify(job, f"{label} · {goal['metric']} {goal['value']:.7g}{goal['unit']}，{goal['summary']}", 'target')

    def _update(self, job, result):
        old, job['log'] = job['log'], result
        status = result.get('status')
        stale = _stale(result)
        prior, job['stale'] = job.get('stale'), stale
        if ('inode' not in old and 'task_id' not in job) or not job.get('config', {}).get('alerts', True):
            return
        if stale and not prior:
            status = 'stale'
        elif not status or status == old.get('status'):
            return
        message = {'done': '检测到任务完成标记', 'failed': '检测到失败标记，请检查进程',
                   'stale': '日志已超过 10 分钟未更新'}[status]
        label = job.get('config', {}).get('name') or job['filename']
        self.reports.notify(job, f'{label} · {message}', status)

    def _jobs(self, details=False):
        jobs = []
        for key, job in self.jobs.items():
            log = {k: v for k, v in job['log'].items() if k not in ('anchor', 'pace', 'size', 'inode', 'mtime')}
            if 'timestamp' in log:
                log['age'] = max(0, int(time.time() - log['timestamp']))
                log['stale'] = _stale(log)
                if log['stale']:
                    log.pop('eta', None)
            goal = job['goal']
            if job.get('fault'):
                log['error'] = job['fault']
                log.pop('eta', None)
                goal = dict(goal, met=None, summary='采集失败，数据冻结')
            item = dict(id=key, filename=job['filename'], remote=job['remote'], log=log,
                        goal=goal, config=job['config'], keys=job['keys'])
            a = job.get('analysis', {})
            best = dict(a.get('best') or {})
            if not details:
                best['saved'] = bool(best.pop('checkpoint', ''))
            item['analysis'] = dict(a, best=best if 'value' in best else {})
            item['push'] = 'task_id' in job
            if not details and 'trial' in job:
                item['trial'] = job['trial']
            if details:
                item['records'] = job['records']
            jobs.append(item)
        return jobs

    def snapshot(self):
        jobs = self._jobs()
        return dict(gpu_enabled=self.enabled, gpu=self.gpu, jobs=jobs, watching=bool(jobs),
                    desktop=self.desktop, formats=list(parser_names()), receiving=bool(self.ingress),
                    ingress_error=self.ingress_error, reports=self.reports.options, digest=self.reports.digest,
                    filename=jobs[0]['filename'] if jobs else '', log=jobs[0]['log'] if jobs else {})

    def _add(self, raw, host, config):
        log_source.validate_source(raw, host)
        path = raw if host else Path(raw)
        if any(j['path'] == path and j['remote'] == host for j in self.jobs.values()):
            raise ValueError('该日志已在监视中')
        key = next((k for k in ('log', 'log2', 'log3', 'log4') if k not in self.jobs), None)
        if not key:
            raise ValueError('最多同时监视 4 项训练')
        config = validate_config(config)
        self.jobs[key] = dict(remote=host, path=path, filename=Path(raw).name, log={},
                              config=config, records=[], keys=[], goal=evaluate([], config))
        self._versions[key] = self._versions.get(key, 0) + 1
        self._next[key] = 0
        return key

    def _remember(self):
        saved = [dict(path=str(j['path']), alias=j['remote'], config=j['config'])
                 for j in self.jobs.values() if j['config']['remember']]
        self.app.store.set('research.sources', saved)

    def execute(self, command, payload):
        if command == 'research.listen':
            return self._listen(payload.get('enabled'))
        if command == 'research.copy_token':
            if not self._token:
                raise ValueError('请先开启本机接收。')
            self.app.qt.clipboard().setText(self._token)
            return '已复制本次令牌，请妥善保管并注意剪贴板同步。'
        if command == 'research.copy_best':
            job = self.jobs.get(payload.get('id'), {})
            best = job.get('analysis', {}).get('best') or {}
            if not best.get('checkpoint'):
                raise ValueError('该记录未提供权重路径。')
            self.app.qt.clipboard().setText(best['checkpoint'])
            return '已复制最佳记录中的权重路径。'
        if command == 'research.reports':
            return self.reports.configure(payload)
        if command == 'research.compare':
            return self._compare()
        if command in ('research.desktop', 'research.gpu'):
            enabled = payload.get('enabled')
            if type(enabled) is not bool:
                raise ValueError('请选择是否启用')
            self.app.store.set(command, enabled)
            if command == 'research.desktop':
                self.desktop = enabled
                self._sync()
                return
            self.enabled = enabled
            key = 'gpu'
            self.gpu = {}
        elif command in ('research.stop', 'research.configure', 'research.preview'):
            key = payload.get('id', 'log')
            if not isinstance(key, str) or key not in self.jobs:
                raise ValueError('该监视已结束')
            old = self.jobs[key]
            if command == 'research.preview':
                from .training_ai import preview
                token = payload.get('token')
                if not isinstance(token, str) or not re.fullmatch('[a-f0-9]{32}', token):
                    raise ValueError('试读标识无效')
                if 'trial' in self._pending:
                    raise ValueError('已有试读正在进行，请稍后重试。')
                sample = old.get('unparsed' if old.get('fault') else 'sample')
                if not sample:
                    raise ValueError('当前无可用样本，请检查日志连接并等待首次采集。')
                cfg = validate_config(payload.get('config'))
                self._trial = key, self._versions[key], token
                self._submit('trial', preview, sample, cfg, Path(old['path']), _TERMINAL)
                return
            if command == 'research.stop':
                del self.jobs[key]
            else:
                config = validate_config(payload.get('config'))
                changed = any(config[k] != old['config'][k] for k in ('format', 'pattern'))
                current = old['records']
                active = [r for r in current if r['run'] == current[-1]['run']] if not changed else []
                updated = dict(old, config=config, goal=evaluate(active, config))
                same = all(config[k] == old['config'][k] for k in ('metric','scale','direction','format','pattern','unit'))
                updated['analysis'] = analyze(active, config, previous=old.get('analysis') if same else None)
                updated.pop('trial', None)
                if changed or config['total'] != old['config']['total']:
                    updated.update(records=[], log={}, keys=[])
                    updated.pop('sample', None)
                self.jobs[key] = updated
            if old['config']['remember'] or (key in self.jobs and self.jobs[key]['config']['remember']):
                try:
                    self._remember()
                except Exception:
                    self.jobs[key] = old
                    raise
            if command == 'research.stop' and self.ingress and 'task_id' in old:
                self.ingress.release(old['task_id'], mute=True)
        elif command in ('research.watch', 'research.remote'):
            alias = payload.get('alias') if command == 'research.remote' else ''
            if command == 'research.remote' and not alias:
                raise ValueError('请输入 SSH 主机别名')
            key = self._add(payload.get('path'), alias, payload.get('config', {}))
            if self.jobs[key]['config']['remember']:
                try:
                    self._remember()
                except Exception:
                    del self.jobs[key]
                    raise
            self.tick(datetime.now())
            return
        else:
            raise ValueError('未知科研操作')
        self._versions[key] = self._versions.get(key, 0) + 1
        self._next[key] = 0
        self.tick(datetime.now())

    def close(self):
        self._closed = True
        self._listen(False)
        self.reports.close()
        if self.compare is not None:
            self.compare.close()
        if self._dock is not None:
            self._dock.close()
            self._dock = None
        self.jobs.clear()
