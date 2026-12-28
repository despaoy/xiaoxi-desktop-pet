"""XiaoXi task tracker. Copy this single Python file or install the sdk directory."""
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import threading
import uuid


_PORT = 18769


def _scalar(value):
    if isinstance(value, os.PathLike):
        value = os.fsdecode(value)
    elif hasattr(value, 'item'):
        value = value.item()  # Single NumPy / tensor scalars, without framework imports.
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if type(value) in (bool, int, float) or (isinstance(value, str) and len(value) <= 2048):
        return value
    raise ValueError('expected a scalar')


def _post(token, body):
    # Fixed loopback, no proxy, redirects, retries or credentials in URLs.
    from http.client import HTTPConnection
    conn = HTTPConnection('127.0.0.1', _PORT, timeout=0.4)
    try:
        conn.request('POST', '/v1/events', body, {
            'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        status = conn.getresponse().status
        return '' if 200 <= status < 300 else f'HTTP {status}'
    finally:
        conn.close()


class Tracker:
    """One writer per task. Explicit path always selects JSONL, even with XIAOXI_TOKEN."""

    def __init__(self, name, total=None, metric='', target=None, *, direction='auto',
                 unit='', scale=1, task_id=None, kind='training', path=None, token=None,
                 run_id=None):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
            raise ValueError('name must be 1–64 characters')
        name = name.strip()
        self.task_id = task_id or hashlib.sha256(name.encode()).hexdigest()[:16]
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', self.task_id):
            raise ValueError('task_id must contain 1–64 letters, digits, _ or -')
        self.run_id = run_id or uuid.uuid4().hex
        self._token = '' if path is not None else (
            os.environ.get('XIAOXI_TOKEN', '') if token is None else token).strip()
        self.path = None if self._token else Path(path or f'xiaoxi-{self.task_id}.jsonl')
        self._meta = dict(task_id=self.task_id, name=name, kind=kind, config=dict(
            metric=metric, target=target, direction=direction, unit=unit, scale=scale, total=total))
        self._last = {}
        self._closed = False
        self._worker = None
        if self._token:
            self._lock = threading.Lock()
            self._pending = queue.Queue(maxsize=16)
        self.last_error = ''
        self.dropped = 0

    def log(self, step=None, *, epoch=None, **fields):
        """Append one point. True means locally written or queued for HTTP."""
        return self._emit(step, epoch, fields, '')

    def finish(self, **fields):
        return self._emit(fields.pop('step', None), fields.pop('epoch', None), fields, 'done')

    def fail(self, reason='', **fields):
        if reason:
            fields['reason'] = reason
        return self._emit(fields.pop('step', None), fields.pop('epoch', None), fields, 'failed')

    def _emit(self, step, epoch, fields, status):
        if self._closed:
            return False
        try:
            if step is None:
                step = fields.pop('global_step', None)
            point = {k: _scalar(v) for k, v in (('step', step), ('epoch', epoch)) if v is not None}
            if not point:
                point = self._last.copy() if status else {'step': self._last.get('step', 0) + 1}
            if any(type(v) is not int or not 0 <= v <= 2**53 for v in point.values()):
                raise ValueError
            event = {k: _scalar(v) for k, v in fields.items() if v is not None}
            event.update(point, run_id=self.run_id)
            total = self._meta['config']['total']
            if total is not None:
                event['total_epochs' if 'epoch' in point else 'total_steps'] = total
            if status:
                event['status'] = status
            if len(event) > 100 or any(not 1 <= len(k) <= 128 for k in event):
                raise ValueError
            payload = dict(self._meta, event=event) if self._token else event
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
            if len(body) > 32768:
                raise ValueError
            if self._token:
                ok = self._enqueue(body, bool(status))
            else:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open('ab') as stream:
                    stream.write(body + b'\n')
                self.last_error = ''
                ok = True
            self._last = point
            self._closed = bool(status)
            return ok
        except Exception as exc:
            # Never propagate a logging failure into the training loop or echo secrets.
            self.last_error = type(exc).__name__
            self.dropped += 1
            return False

    def _enqueue(self, body, final):
        with self._lock:
            if self._worker is None:
                worker = threading.Thread(target=self._drain, daemon=True, name='xiaoxi-http')
                worker.start()
                self._worker = worker
            if self._pending.full():
                try:
                    self._pending.get_nowait()  # Prefer fresh progress over stale backlog.
                    self.dropped += 1
                except queue.Empty:
                    pass
            self._pending.put_nowait((body, final))
        if not final:
            return True
        self._worker.join(timeout=1.5)
        if self._worker.is_alive():
            self.last_error = 'flush timeout'
            return False
        return not self.last_error

    def _drain(self):
        while True:
            try:
                body, final = self._pending.get(timeout=10)
            except queue.Empty:
                with self._lock:
                    if self._pending.empty():
                        self._worker = None
                        return
                continue
            try:
                self.last_error = _post(self._token, body)
            except Exception as exc:
                self.last_error = type(exc).__name__
            if self.last_error:
                self.dropped += 1
            if final:
                return

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.finish()
        else:
            self.fail(exc_type.__name__)  # No traceback, local paths or exception details.
