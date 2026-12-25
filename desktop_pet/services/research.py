"""Opt-in training metrics. Workers never touch SQLite or send raw lines to Qt."""
import csv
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
_TAIL = 65536


def read_progress(path, previous):
    """Bound reads to a tail window. Baseline terminal markers are never announced."""
    try:
        if not path.is_file():
            return {'error': '日志不存在或不是普通文件，请检查后重新选择。'}
        with path.open('rb') as stream:
            stat = os.fstat(stream.fileno())
            size = stat.st_size
            previous = previous or {}
            if (stat.st_ino == previous.get('inode') and size == previous.get('size')
                    and stat.st_mtime_ns == previous.get('mtime')):
                return previous
            stream.seek(max(0, size - _TAIL))
            data = stream.read(_TAIL)
    except OSError:
        return {'error': '日志读取失败，请检查访问权限。'}
    return progress(data, previous, stat.st_ino, size, stat.st_mtime_ns)


def remote_progress(alias, path, previous):
    from .remote_sample import read_remote
    sample = read_remote(alias, path)
    if 'error' in sample:
        return sample
    result = progress(sample['data'], previous, sample['inode'], sample['size'], sample['mtime'])
    return {**result, 'gpu': gpu_data(sample['gpu']) if sample.get('gpu') else {}}


def progress(data, previous, inode, size, mtime):
    if b'\0' in data:
        return {'error': '请选择 UTF-8 文本日志。'}
    same = inode == previous.get('inode') and size >= previous.get('size', 0)
    if same and size == previous.get('size') and mtime == previous.get('mtime'):
        return previous
    text = data.decode('utf-8', errors='replace')
    last = None
    for marker in _TERMINAL.finditer(text):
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
    # Estimate only from a stable denominator and successive file updates.
    for key in ('epoch', 'step', 'iter'):
        pair = metrics.get(key, '').split('/')
        if len(pair) != 2 or not all(v.isdigit() for v in pair):
            continue
        current, total = map(int, pair)
        if not 0 <= current <= total or not total:
            continue
        result['percent'] = round(100 * current / total)
        anchor = previous.get('anchor') if continuing else None
        if (not anchor or anchor[:2] != (key, total) or stamp <= previous['timestamp']
                or current < int(previous['metrics'][key].split('/')[0])):
            anchor = (key, total, current, stamp)
        result['anchor'] = anchor
        elapsed = stamp - anchor[3]
        if not status and elapsed >= 10 and anchor[2] < current < total:
            result['eta'] = round(elapsed * (total - current) / (current - anchor[2]))
        break
    return result


_STALE = 600


def _stale(log):
    return not log.get('status') and 'timestamp' in log and time.time() - log['timestamp'] >= _STALE


class Research:
    def __init__(self, app):
        self.app = app
        self.enabled = bool(app.store.get('research.gpu', False))
        self.gpu = {}
        self.jobs = {}
        self._closed = False
        self._results = queue.SimpleQueue()
        self._pending = set()
        self._versions = {'gpu': 0}
        self._next = {'gpu': 0}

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
            if key == 'gpu':
                history = self.gpu.get('history', [])
                self.gpu = result
                if result.get('devices'):
                    first = result['devices'][0]
                    if first['load'].isdigit():
                        result['history'] = (history + [int(first['load'])])[-60:]
            else:
                self._update(self.jobs[key], result)
        t = time.monotonic()
        if self.enabled and 'gpu' not in self._pending and t >= self._next['gpu']:
            self._next['gpu'] = t + (30 if self.gpu.get('error') else 5)
            self._submit('gpu', read_gpu)
        for key, job in self.jobs.items():
            if key in self._pending or t < self._next[key]:
                continue
            host = job['remote']
            self._next[key] = t + (30 if job['log'].get('error') else 10 if host else 2)
            if host:
                self._submit(key, remote_progress, host, job['path'], job['log'])
            else:
                self._submit(key, read_progress, job['path'], job['log'])

    def _update(self, job, result):
        old, job['log'] = job['log'], result
        status = result.get('status')
        stale = _stale(result)
        prior, job['stale'] = job.get('stale'), stale
        if 'inode' not in old:
            return
        if stale and not prior:
            status = 'stale'
        elif not status or status == old.get('status'):
            return
        message = {'done': '检测到训练完成标记', 'failed': '检测到失败标记，请检查进程',
                   'stale': '日志已超过 10 分钟未更新'}[status]
        self.app.notify('训练监视', f"{job['filename']} · {message}")
        if not self.app.store.get('dnd', False):
            self.app.motion_event('research_' + status)

    def snapshot(self):
        jobs = []
        for key, job in self.jobs.items():
            log = {k: v for k, v in job['log'].items() if k not in ('anchor', 'size', 'inode', 'mtime')}
            if 'timestamp' in log:
                log['age'] = max(0, int(time.time() - log['timestamp']))
                log['stale'] = _stale(log)
                if log['stale']:
                    log.pop('eta', None)
            jobs.append(dict(id=key, filename=job['filename'], remote=job['remote'], log=log))
        return dict(gpu_enabled=self.enabled, gpu=self.gpu, jobs=jobs, watching=bool(jobs),
                    filename=jobs[0]['filename'] if jobs else '', log=jobs[0]['log'] if jobs else {})

    def execute(self, command, payload):
        if command == 'research.gpu':
            enabled = payload.get('enabled')
            if type(enabled) is not bool:
                raise ValueError('请选择是否启用 GPU 监控')
            self.app.store.set('research.gpu', enabled)
            self.enabled = enabled
            key = 'gpu'
            self.gpu = {}
        elif command == 'research.stop':
            key = payload.get('id', 'log')
            if not isinstance(key, str) or key not in self.jobs:
                raise ValueError('该监视已结束')
            del self.jobs[key]
        elif command in ('research.watch', 'research.remote'):
            raw = payload.get('path')
            host = ''
            if command == 'research.remote':
                from .remote_sample import validate_remote
                host = payload.get('alias')
                validate_remote(host, raw)
                path = raw
            else:
                if not isinstance(raw, str) or '\0' in raw or len(raw) > 4096:
                    raise ValueError('请选择本地日志')
                path = Path(raw)
                if (not path.is_absolute() or path.drive.startswith(('\\', '/')) or
                        ':' in raw[len(path.drive):] or path.suffix.lower() not in ('.log', '.txt', '.jsonl', '.out')):
                    raise ValueError('仅支持本地 .log、.txt、.jsonl 或 .out 文件')
            if any(j['path'] == path and j['remote'] == host for j in self.jobs.values()):
                raise ValueError('该日志已在监视中')
            key = next((k for k in ('log', 'log2', 'log3', 'log4') if k not in self.jobs), None)
            if not key:
                raise ValueError('最多同时监视 4 项训练')
            self.jobs[key] = dict(remote=host, path=path, filename=Path(raw).name, log={})
        else:
            raise ValueError('未知科研操作')
        self._versions[key] = self._versions.get(key, 0) + 1
        self._next[key] = 0
        self.tick(datetime.now())

    def close(self):
        self._closed = True
        self.jobs.clear()
