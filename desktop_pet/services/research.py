"""Training watchers. Workers return immutable samples; only summaries cross the hub pipe."""
import csv
from datetime import datetime
from itertools import islice
import logging
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

from .log_parser import parser_names
from .project_watch import ProjectWatch
from .training_goals import evaluate, latest_observations, validate_config
from .training_reports import TrainingReports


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


_TERMINAL = re.compile(
    r'(?i)(?P<failed>\b(?:training|train|training job)\s+(?:failed|aborted)\b|'
    r'\b(?:RuntimeError|OutOfMemoryError):|CUDA out of memory|训练失败|训练异常终止)'
    r'|(?P<done>\b(?:training|train|training job)\s+(?:has\s+)?(?:complete[d]?|finished|succeeded)\b|'
    r'训练(?:已)?(?:完成|结束|成功))')


def _estimate(log, previous):
    for axis in ('epoch', 'step'):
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
        if config['total'] and (axis == 'epoch' or last['epoch'] is None):
            total = config['total']
        metrics[axis] = str(value)
        if type(total) is int and 0 < total <= 2**53 and value <= total:
            metrics[axis] += '/' + str(total)
        elif total is not None:
            # Never borrow a different axis's denominator when the configured total is invalid.
            log['error'] = '进度与总数不匹配，请核对实验设置。'
    for target, names in [('loss', ('loss', 'train_loss', 'train/loss')),
                          ('acc', ('accuracy', 'acc', 'val_acc', 'val/accuracy'))]:
        # A sparse update may omit a metric. An explicit invalid value supersedes it.
        for row in reversed(records):
            field = next((k for k in row['fields'] if k.lower() in names), None)
            if field is not None:
                if field in row['values']:
                    metrics[target] = str(row['values'][field])
                break


def _progress(log, active, config, previous):
    _summary(log, active, config)
    if 'error' not in log:
        _estimate(log, previous)


def _collect_host(jobs):
    from . import log_source
    sources = [(j['path'], j.get('sample', {})) for j in jobs]
    samples = log_source.sample_many(jobs[0]['remote'], sources)
    results = []
    for job, sample in zip(jobs, samples, strict=True):
        try:
            results.append(_collect(job, sample))
        except Exception:
            logging.exception('Training log parser failed')
            results.append({'error': '解析异常，请检查日志格式。'})
    return results


def _trend(active, goal, config):
    """Cache the displayed metric on collection only. Missing observations are sparse, invalid ones break the line."""
    metric = goal['metric']
    if not metric:
        return []
    samples = latest_observations(active, metric, config['scale'])
    return [value for _, value in islice(samples, 32)][::-1]


def _collect(job, sample=None):
    """Read-only worker. Do not capture application or widget references."""
    previous = job.get('sample', {})
    if sample is None:
        from . import log_source
        sample = log_source.sample(job['path'], job['remote'], previous)
    if 'error' in sample:
        return sample
    config = job['config']
    if previous and (sample is previous or all(previous.get(k) == v for k, v in sample.items() if k != 'gpu')):
        return {'unchanged': True, 'gpu': sample.get('gpu')}
    from .training_analysis import analyze
    from .training_records import bounded, decode
    sample = sample.copy()
    try:
        records, start = decode(sample, config, Path(job['path']), previous, job['records'], _TERMINAL)
    except ValueError as exc:
        return {'error': str(exc)[:160], 'unparsed': sample}
    records = bounded(records)
    sample['window_run'] = start
    active = [r for r in records if r['run'] == records[-1]['run']]
    history = job['records']
    same_run = bool(active and history and active[-1]['run'] == history[-1]['run'])
    stamp = sample['mtime'] / 1e9
    status = sample.get('terminal')
    if not status and active:
        marker = active[-1]['fields'].get('status')
        if marker in ('done', 'failed'):
            status = marker
    log = dict(timestamp=stamp, time=time.strftime('%m-%d %H:%M:%S', time.localtime(stamp)),
               status=status, metrics={})
    _progress(log, active, config, job['log'] if same_run else {})
    if job['remote']:
        log['gpu'] = gpu_data(sample['gpu']) if sample.get('gpu') else {}
    keys = list(dict.fromkeys(k for r in reversed(active) for k in r['values']))[:128]
    goal = evaluate(active, config)
    analysis = analyze(active, config, goal=goal, previous=job.get('analysis') if same_run else None)
    return dict(sample=sample, records=records, log=log, keys=keys, goal=goal, analysis=analysis,
                trend=_trend(active, goal, config))


def _show_dialog(dialog):
    dialog.showNormal()
    dialog.raise_()
    dialog.activateWindow()


class Research:
    def __init__(self, app):
        self.app = app
        self.enabled = bool(app.store.get('research.gpu', False))
        self.gpu = {}
        self.jobs = {}
        self.archive_enabled = app.store.get('research.archive', False) is True
        self.archive = self.library = self.project_dialog = None
        self.projects = ProjectWatch(self)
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
                    key = self._add(item['path'], item['alias'], item['config'])
                    if item.get('paused') is True and item['alias']:
                        self.jobs[key]['paused'] = True
                except (KeyError, ValueError, TypeError):
                    logging.warning('Invalid training source configuration, not started')

    def _submit(self, key, func, *args):
        batch = isinstance(key, tuple)
        keys = key if batch else (key,)
        versions = [(k, self._versions[k]) for k in keys]
        self._pending.update(keys)

        def work():
            try:
                result = func(*args)
                results = result if batch else [result]
            except Exception:
                logging.error('Training worker failed: %s', key)
                results = [{'error': '采集异常，将自动重试。'}] * len(keys)
            for (k, version), item in zip(versions, results, strict=True):
                self._results.put((k, version, item))

        threading.Thread(target=work, daemon=True, name='xiaoxi-' + keys[0]).start()

    def tick(self, now):
        # No work when all monitors are off. Drain late results after stop, and
        # keep discovery, HTTP and local telemetry independent of the job count.
        if self._closed or not (self.jobs or self.enabled or self.ingress or self.projects.root or self._pending):
            return
        while self._pending:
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
                job = self.jobs[key]
                self._apply(job, result)
                if job['remote']:
                    if job.get('fault'):
                        failures = min(3, job.get('failures', 0) + 1)
                        job['failures'] = failures
                        self._next[key] = time.monotonic() + 30 * 2**(failures-1)
                    else:
                        job.pop('failures', None)
        if self.projects.root:
            self.projects.tick()
        if self.ingress:
            self._receive()

        t = time.monotonic()
        if self.enabled and 'gpu' not in self._pending and t >= self._next['gpu']:
            self._next['gpu'] = t + (30 if self.gpu.get('error') else 5)
            self._submit('gpu', read_gpu)
        if not self.jobs:
            return
        active = {k: j for k, j in self.jobs.items() if not j.get('paused')}
        self.reports.tick(active, now)
        hosts = {}
        for key, job in active.items():
            if key in self._pending:
                continue
            if job['remote']:
                hosts.setdefault(job['remote'].casefold(), []).append(key)
            elif t >= self._next[key]:
                self._next[key] = t + (30 if job.get('fault') else 2)
                self._submit(key, _collect, job.copy())
        for group in hosts.values():
            due = [k for k in group if t >= self._next[k]]
            if not due:
                continue
            # Align healthy sources on one clock. Failed paths keep their own backoff.
            if any(not self.jobs[k].get('fault') for k in due):
                due.extend(k for k in group if k not in due and not self.jobs[k].get('fault'))
            for k in due:
                self._next[k] = t + 10
            if len(due) == 1:
                self._submit(due[0], _collect, self.jobs[due[0]].copy())
            else:
                self._submit(tuple(due), _collect_host, [self.jobs[k].copy() for k in due])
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
        _show_dialog(self.compare)

    def _sync(self):
        details = None
        if self.compare is not None:
            if self.jobs:
                details = self._jobs(True)
                self.compare.set_jobs(details)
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
            if visible and details is None:
                details = self._jobs(True)
            self._dock.sync(details if visible else [], visible)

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
            if job.get('remote'):
                job['log']['gpu'] = gpu_data(result['gpu']) if result.get('gpu') else {}
            self._update(job, job['log'])
            return
        previous = job['goal']
        goal = result['goal']
        log = result.pop('log')
        initialized = 'sample' in job
        if (job['records'] and result['records']
                and job['records'][-1]['run'] != result['records'][-1]['run']):
            # Two short runs may both finish between polls. Deduplicate within a run only.
            self.reports.reset(job)
            previous = {}
            job['log'] = dict(job['log'], status=None)
            job['stale'] = False
        job.update(result)
        self._update(job, log)
        self._archive(job)
        if (initialized and job['config']['alerts'] and goal['met'] and not previous.get('met')
                and not job.get('stale') and not log.get('status') and not log.get('error')):
            label = job['config']['name'] or job['filename']
            self.reports.notify(job, f"{label} · {goal['metric']} {goal['value']:.7g}{goal['unit']}，{goal['summary']}", 'target')

    def _update(self, job, result):
        old, job['log'] = job['log'], result
        status = result.get('status')
        stale = not status and 'timestamp' in result and time.time() - result['timestamp'] >= _STALE
        prior, job['stale'] = job.get('stale'), stale
        if (not old and 'task_id' not in job) or not job.get('config', {}).get('alerts', True):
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
        if not self.jobs:
            return []
        jobs = []
        now = time.time()
        for key, job in self.jobs.items():
            log = job['log'].copy()
            log.pop('anchor', None)
            log.pop('pace', None)
            if 'timestamp' in log:
                log['age'] = max(0, int(now - log['timestamp']))
                log['stale'] = not log.get('status') and log['age'] >= _STALE
                if log['stale']:
                    log.pop('eta', None)
            goal = job['goal']
            if job.get('paused'):
                log['paused'] = True
                for field in ('eta', 'gpu', 'stale'):
                    log.pop(field, None)
                goal = dict(goal, met=None, summary='采集已暂停，保留上次数据')
            elif job.get('fault'):
                log['error'] = job['fault']
                log.pop('eta', None)
                goal = dict(goal, met=None, summary='采集失败，数据冻结')
            item = dict(id=key, paused=bool(job.get('paused')), filename=job['filename'], remote=job['remote'], log=log,
                        goal=goal, config=job['config'], keys=job['keys'])
            a = job.get('analysis', {})
            best = (a.get('best') or {}).copy()
            if not details:
                best['saved'] = bool(best.pop('checkpoint', ''))
            item['analysis'] = dict(a, best=best if 'value' in best else {})
            if not (job.get('paused') or job.get('fault') or a.get('anomaly')) and job.get('pace_warning'):
                item['analysis']['anomaly'] = job['pace_warning']
            item['push'] = 'task_id' in job
            if not details and job.get('trend'):
                item['trend'] = job['trend']
            if not details and 'trial' in job:
                item['trial'] = job['trial']
            if details:
                item['records'] = job['records']
            jobs.append(item)
        return jobs

    def snapshot(self):
        return dict(gpu_enabled=self.enabled, gpu=self.gpu, jobs=self._jobs(),
                    project_status=self.projects.status, templates=list(self.projects.templates),
                    archive_enabled=self.archive_enabled, archive_error=self.archive.error if self.archive else '',
                    desktop=self.desktop, formats=list(parser_names()), receiving=bool(self.ingress),
                    ingress_error=self.ingress_error, reports=self.reports.options, digest=self.reports.digest)

    def _add(self, raw, host, config):
        from . import log_source
        log_source.validate_source(raw, host)
        path = raw if host else Path(raw)
        if any(j['path'] == path and j['remote'].casefold() == host.casefold() for j in self.jobs.values()):
            raise ValueError('该日志已在监视中')
        key = next((k for k in ('log', 'log2', 'log3', 'log4') if k not in self.jobs), None)
        if not key:
            raise ValueError('最多同时监视 4 项训练')
        config = validate_config(config)
        paused = bool(host and any(j.get('paused') and j['remote'].casefold() == host.casefold()
                                   for j in self.jobs.values()))
        self.jobs[key] = dict(remote=host, paused=paused, path=path, filename=Path(raw).name, log={},
                              config=config, records=[], keys=[], goal=evaluate([], config))
        self._versions[key] = self._versions.get(key, 0) + 1
        self._next[key] = 0
        return key

    def _remember(self):
        saved = [dict(path=str(j['path']), alias=j['remote'], config=j['config'], paused=j.get('paused', False))
                 for j in self.jobs.values() if j['config']['remember']]
        self.app.store.set('research.sources', saved)

    def _archive(self, job):
        if self.archive_enabled and job['records']:
            if self.archive is None:
                from .experiment_writer import ExperimentWriter
                self.archive = ExperimentWriter(self.app.store.directory)
            self.archive.submit(job)

    def _pause(self, alias, paused):
        if not isinstance(alias, str) or not alias or type(paused) is not bool:
            raise ValueError('请指定服务器和采集状态')
        keys = [k for k, j in self.jobs.items() if j['remote'].casefold() == alias.casefold()]
        if not keys:
            raise ValueError('该服务器已停止监视')
        old = {k: self.jobs[k].get('paused', False) for k in keys}
        for k in keys:
            self.jobs[k]['paused'] = paused
        try:
            if any(self.jobs[k]['config']['remember'] for k in keys):
                self._remember()
        except Exception:
            for k in keys:
                self.jobs[k]['paused'] = old[k]
            raise
        for k in keys:
            self._versions[k] += 1
            self._next[k] = 0
        self._sync()

    def execute(self, command, payload):
        if command == 'research.project':
            if self.project_dialog is None:
                from desktop_pet.project_dialog import ProjectDialog
                self.project_dialog = ProjectDialog(self)
                self.project_dialog.finished.connect(lambda *_: setattr(self, 'project_dialog', None))
            _show_dialog(self.project_dialog)
            return
        if command == 'research.pause':
            return self._pause(payload.get('alias'), payload.get('paused'))
        if command == 'research.archive':
            enabled = payload.get('enabled')
            if type(enabled) is not bool:
                raise ValueError('请选择是否启用归档')
            self.app.store.set(command, enabled)
            self.archive_enabled = enabled
            if enabled:
                for job in self.jobs.values():
                    self._archive(job)
            elif self.archive:
                self.archive.close()
                self.archive = None
            return
        if command == 'research.library':
            if self.library is None:
                from desktop_pet.experiment_library import ExperimentLibrary
                from .experiment_store import ExperimentStore
                self.library = ExperimentLibrary(ExperimentStore(self.app.store.directory))
                self.library.finished.connect(lambda *_: setattr(self, 'library', None))
            else:
                self.library.refresh()
            _show_dialog(self.library)
            return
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
                self._submit('trial', preview, sample.copy(), cfg, Path(old['path']), _TERMINAL)
                return
            if command == 'research.stop':
                del self.jobs[key]
            else:
                config = validate_config(payload.get('config'))
                changed = any(config[k] != old['config'][k] for k in ('format', 'pattern'))
                current = old['records']
                active = [r for r in current if r['run'] == current[-1]['run']] if not changed else []
                updated = dict(old, config=config, goal=evaluate(active, config))
                same = all(config[k] == old['config'][k] for k in ('metric','scale','direction','format','pattern','unit','split'))
                from .training_analysis import analyze
                updated['analysis'] = analyze(active, config, goal=updated['goal'],
                                              previous=old.get('analysis') if same else None)
                if not same:
                    updated['trend'] = _trend(active, updated['goal'], config)
                updated.pop('trial', None)
                if changed:
                    updated.update(records=[], log={}, keys=[])
                    updated.pop('sample', None)
                elif config['total'] != old['config']['total'] and old['log']:
                    # A new denominator changes the ETA anchor, not the run or its best checkpoint.
                    log = {k: old['log'][k] for k in ('time', 'timestamp', 'status', 'gpu') if k in old['log']}
                    log['metrics'] = {}
                    _progress(log, active, config, {})
                    updated['log'] = log
                self.jobs[key] = updated
            if old['config']['remember'] or (key in self.jobs and self.jobs[key]['config']['remember']):
                try:
                    self._remember()
                except Exception:
                    self.jobs[key] = old
                    raise
            if command == 'research.configure':
                self._archive(updated)
            if command == 'research.stop' and self.ingress and 'task_id' in old:
                self.ingress.release(old['task_id'], mute=True)
        elif command in ('research.watch', 'research.remote'):
            alias = payload.get('alias') if command == 'research.remote' else ''
            if command == 'research.remote' and not alias:
                raise ValueError('请输入 SSH 主机别名')
            config = payload.get('config', {})
            if 'template' in payload:
                name = payload['template']
                if not isinstance(name, str) or name not in self.projects.templates:
                    raise ValueError('模板已移除，请重新选择。')
                config = self.projects.templates[name]
            key = self._add(payload.get('path'), alias, config)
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
        if command == 'research.stop' and not self.jobs:
            self.reports.close()
            self._sync()
        self.tick(datetime.now())

    def close(self):
        self._closed = True
        self._listen(False)
        self.reports.close()
        if self.project_dialog is not None:
            self.project_dialog.close()
        self.projects.close()
        if self.library is not None:
            self.library.close()
        if self.archive:
            self.archive.close()
            self.archive = None
        if self.compare is not None:
            self.compare.close()
        if self._dock is not None:
            self._dock.close()
            self._dock = None
        self.jobs.clear()
