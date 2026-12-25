"""Read-only, opt-in Codex event summaries. No transcripts cross the scanner boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import time


STATES = {
    'task_started': 'running', 'turn_started': 'running',
    'task_complete': 'done', 'turn_completed': 'done',
    'task_failed': 'failed', 'turn_failed': 'failed', 'error': 'failed',
    'turn_aborted': 'stopped',
    'exec_approval_request': 'waiting', 'apply_patch_approval_request': 'waiting',
    'request_permissions': 'waiting', 'request_user_input': 'waiting',
    'exec_command_begin': 'running', 'patch_apply_begin': 'running',
    'approval_resolved': 'running', 'user_input_received': 'running',
}
NOTICES = {
    'done': ('已完成', 'codex_done'), 'waiting': ('等待确认', 'codex_wait'),
    'failed': ('执行失败', 'codex_error'), 'stopped': ('已中止', 'codex_error'),
}
# Only recognize envelope metadata at the beginning of a complete record.
# In particular a quoted message or a command containing fake JSON cannot match.
HEADER = re.compile(
    rb'^\s*\{\s*"timestamp"\s*:\s*"([^"]{1,48})"\s*,\s*(?:"ordinal"\s*:\s*\d+\s*,\s*)?"type"\s*:\s*"event_msg"\s*,'
    rb'\s*"payload"\s*:\s*\{\s*"type"\s*:\s*"([a-z_]{1,48})"\s*[,}]')
MAX_BYTES = 512 * 1024


PRIORITY = ('waiting', 'failed', 'running', 'stale', 'stopped', 'done')


def latest_event(path, offset, previous=None):
    """Bounded tail, retaining incomplete lines for the next poll."""
    with path.open('rb') as stream:
        size = stream.seek(0, 2)
        if offset > size:
            offset = 0
        start = max(offset, size - MAX_BYTES)
        latest = previous if offset and start == offset else None
        stream.seek(start)
        if start > offset:
            stream.readline(MAX_BYTES)
        data = stream.read(max(0, size - stream.tell()))
    end = data.rfind(b'\n') + 1
    for line in data[:end].split(b'\n'):
        match = HEADER.match(line[:320])
        if not match:
            continue
        state = STATES.get(match[2].decode('ascii'))
        if state:
            try:
                stamp = datetime.fromisoformat(match[1].decode('ascii'))
                if stamp.tzinfo is None:
                    continue
                at = stamp.timestamp()
                # Avoid inventing a start time if we only saw the tail of a turn.
                started = latest[2] if latest and len(latest) > 2 and latest[1] in ('running', 'waiting') else None
                if match[2] in (b'task_started', b'turn_started'):
                    started = at
                latest = (at, state, started)
            except (ValueError, OSError, OverflowError):
                continue
    return size - len(data) + end, latest


def scan(home, previous, now):
    """Select at most 32 recently updated thread metadata rows, skip agents."""
    sessions = (home / 'sessions').resolve()
    index = home / 'state_5.sqlite'
    if not index.is_file() or not sessions.is_dir():
        return {}, '未找到本机 Codex 会话索引。'
    try:
        with closing(sqlite3.connect(index.as_uri() + '?mode=ro', uri=True, timeout=.15)) as db:
            db.execute('PRAGMA query_only=ON')
            fields = {r[1] for r in db.execute('PRAGMA table_info(threads)')}
            project = 'cwd' if 'cwd' in fields else 'NULL'
            rows = db.execute(
                f'SELECT rollout_path, {project} FROM threads '
                "WHERE NOT archived AND COALESCE(agent_nickname, '') = '' AND updated_at >= ? "
                'ORDER BY updated_at DESC LIMIT 32', (now - 86400,)).fetchall()
    except sqlite3.Error:
        return previous, '暂时无法读取本地索引，正在重试。'
    results = {}
    skipped = False
    for raw, cwd in rows:
        if not isinstance(raw, str):
            continue
        try:
            if re.match(r'^\\\\\?\\[A-Za-z]:\\', raw):
                raw = raw[4:]
            path = Path(raw)
            if not path.is_absolute() or raw.startswith(('\\\\', '//')):
                continue
            path = path.resolve()
            if not path.is_relative_to(sessions) or not path.match('rollout-*.jsonl'):
                continue
            token = hashlib.blake2s(path.name.encode(), digest_size=6).hexdigest()
            offset, event = previous.get(token, (0, None))
            project = Path(cwd).name if isinstance(cwd, str) else ''
            project = ''.join(c for c in project if c.isprintable())[:64]
            size = path.stat().st_size
            if size != offset:
                offset, event = latest_event(path, offset, event)
            results[token] = (offset, (*event[:3], project) if event else None)
        except (OSError, ValueError, RuntimeError):
            skipped = True
    return results, '部分会话暂不可读。' if skipped else ''


class CodexStatus:
    def __init__(self, app):
        self.app = app
        self.enabled = app.store.get('codex.enabled', False) is True
        self.alerts = app.store.get('codex.alerts', True) is True
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='codex-status')
        self._reset()

    def _reset(self):
        self._records = {}
        self._future = None
        self._next = 0
        self._since = time.time()
        self._message = '正在读取状态…' if self.enabled else ''

    def execute(self, command, payload):
        if command not in ('codex.enabled', 'codex.alerts') or type(payload.get('enabled')) is not bool:
            raise ValueError('无效的 Codex 状态设置')
        value = payload['enabled']
        self.app.store.set(command, value)
        if command == 'codex.enabled':
            self.enabled = value
            self._reset()
        else:
            self.alerts = value
            self._since = time.time()
        return '设置已保存'

    def tick(self, now):
        if not self.enabled:
            return
        timestamp = now.timestamp()
        if self._future is not None:
            if not self._future.done():
                return
            future, self._future = self._future, None
            try:
                records, self._message = future.result()
            except Exception:
                self._message = '状态解析失败，正在重试。'
                return
            previous, self._records = self._records, records
            counts = {}
            for key, (_, event) in records.items():
                prior = previous.get(key, (0, None))[1]
                if not event or (prior and prior[:2] == event[:2]):
                    continue
                stamp, state = event[:2]
                if state in NOTICES and self._since <= stamp <= timestamp + 2 and timestamp - stamp < 60:
                    counts[state] = counts.get(state, 0) + 1
            if counts and self.alerts:
                text = '，'.join(f'{count} 个会话{NOTICES[s][0]}' for s, count in counts.items())
                self.app.notify('Codex', text)
                if not self.app.store.get('dnd', False):
                    state = next(s for s in PRIORITY if s in counts)
                    self.app.motion_event(NOTICES[state][1])
        if time.monotonic() >= self._next:
            self._next = time.monotonic() + 4
            home = Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').absolute()
            self._future = self._pool.submit(scan, home, self._records, timestamp)

    def snapshot(self):
        rows = []
        now = time.time()
        for token, (_, event) in self._records.items():
            if not event:
                continue
            stamp, state = event[:2]
            if not -2 <= now-stamp <= 86400:
                continue
            if state in ('running', 'waiting') and now-stamp > 1800:
                state = 'stale'
            rows.append({'id': token[:5], 'at': stamp, 'state': state,
                         'started': event[2] if len(event) > 2 else None,
                         'project': event[3] if len(event) > 3 else ''})
        rows.sort(key=lambda r: (PRIORITY.index(r['state']), -r['at']))
        counts = {state: sum(r['state'] == state for r in rows) for state in PRIORITY}
        return {'enabled': self.enabled, 'alerts': self.alerts, 'message': self._message, 'rows': rows, 'counts': counts}

    def close(self):
        self.enabled = False
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._reset()
