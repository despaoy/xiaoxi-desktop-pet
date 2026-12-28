"""Opt-in, loopback-only JSONL cache. One sleeping listener, no per-request workers."""
from collections import deque
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import select
import socket
import tempfile
import threading
import time

from .training_goals import validate_config

_BODY = 32768
_CACHE = 4 * 1024 * 1024
_FILES = 32
_OPTIONS = {'metric', 'direction', 'target', 'unit', 'scale', 'total'}


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value.strip() and value.isprintable()


def _decode(body):
    data = json.loads(body.decode('utf-8'))
    if not isinstance(data, dict) or data.keys() - {'task_id', 'name', 'config', 'kind', 'event'}:
        raise ValueError
    key, name = data['task_id'], data['name']
    kind, cfg = data.get('kind', 'training'), data.get('config', {})
    if not re.fullmatch('[A-Za-z0-9_-]{1,64}', key) or not _text(name, 64) or not _text(kind, 32):
        raise ValueError
    if not isinstance(cfg, dict) or cfg.keys() - _OPTIONS:
        raise ValueError
    config = validate_config(dict(cfg, name=name, format='jsonl'))
    for field in ('metric', 'unit'):
        if config[field] and not config[field].isprintable():
            raise ValueError
    event = data['event']
    if not isinstance(event, dict) or not 1 <= len(event) <= 100:
        raise ValueError
    for field, value in event.items():
        if not _text(field, 128):
            raise ValueError
        if isinstance(value, str):
            if len(value) > 2048 or '\0' in value:
                raise ValueError
        elif not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError
    line = json.dumps({'kind': kind, **event}, ensure_ascii=False, separators=(',', ':'))
    return key, config, (line + '\n').encode('utf-8')


def _append(path, line, protected):
    if path.is_symlink():
        raise OSError
    if not path.exists():
        files = [p for p in path.parent.glob('xiaoxi-*.jsonl')
                 if re.fullmatch(r'xiaoxi-[a-f0-9]{24}\.jsonl', p.name) and not p.is_symlink()]
        if len(files) >= _FILES:
            min((p for p in files if p not in protected), key=lambda p: p.stat().st_mtime_ns).unlink()
    with path.open('a+b') as stream:
        if os.fstat(stream.fileno()).st_nlink != 1:
            raise OSError
        if stream.tell() + len(line) <= _CACHE:
            stream.write(line)
            return
        stream.seek(max(0, stream.tell() - 65536))
        tail = stream.read().partition(b'\n')[2]
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(tail + line)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)


class Ingress:
    def __init__(self, folder, token, *, port=18769):
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9._~-]{16,128}', token):
            raise ValueError('请使用 16 至 128 位的随机接入密钥。')
        self.folder, self.port = Path(folder).absolute(), port
        self._auth = b'Bearer ' + token.encode('ascii')
        self._lock = threading.Lock()
        self._reserved = set()
        self.capacity = 4
        self._active, self._pending = set(), {}
        self._muted = deque(maxlen=64)
        self._credits, self._last = 80, time.monotonic()
        self._thread = None
        self._stopping = threading.Event()

    def start(self):
        if self._thread:
            return self
        self.folder.mkdir(parents=True, exist_ok=True)
        listener = socket.socket()
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(('127.0.0.1', self.port))
            listener.listen(8)
            self.port = listener.getsockname()[1]
            self._wake, signal = socket.socketpair()
        except Exception:
            listener.close()
            raise
        self._stopping.clear()
        self._thread = threading.Thread(target=self._listen, args=(listener, signal),
                                        name='xiaoxi-ingress', daemon=True)
        self._thread.start()
        return self

    def close(self):
        if not self._thread:
            return
        self._stopping.set()
        self._wake.close()
        self._thread.join(.2)
        if not self._thread.is_alive():
            self._thread = None

    def path(self, task_id):
        digest = hashlib.sha256(task_id.encode('ascii')).hexdigest()[:24]
        return self.folder / f'xiaoxi-{digest}.jsonl'

    def drain(self):
        with self._lock:
            new = list(self._pending.values())
            self._pending.clear()
            return new

    def reserve(self, paths):
        """Allow already watched cache files to reconnect even when slots are full."""
        selected = {Path(p) for p in paths}
        with self._lock:
            self._reserved = {p for p in selected if p.parent == self.folder}

    def release(self, task_id, mute=False):
        with self._lock:
            self._active.discard(task_id)
            self._pending.pop(task_id, None)
            if mute:
                self._muted.append(task_id)

    def _listen(self, listener, signal):
        with listener, signal:
            while not self._stopping.is_set():
                ready, _, _ = select.select([listener, signal], [], [])
                if signal in ready:
                    break
                try:
                    with listener.accept()[0] as client:
                        client.settimeout(.1)
                        if self._stopping.is_set():
                            break
                        try:
                            status = self._request(client, signal)
                        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
                            status = '400 Bad Request'
                        except OSError:
                            status = '503 Unavailable'
                        client.sendall(f'HTTP/1.1 {status}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n'.encode())
                        if not status.startswith('204'):
                            # Windows resets a socket closed with unread request data.
                            client.shutdown(socket.SHUT_WR)
                            deadline = time.monotonic() + .05
                            remaining = _BODY + 8192
                            while remaining:
                                client.settimeout(max(0, deadline - time.monotonic()))
                                part = client.recv(remaining)
                                if not part:
                                    break
                                remaining -= len(part)
                except OSError:
                    pass  # Peer disconnected. Never log raw payloads or headers.

    def _request(self, client, signal):
        deadline = time.monotonic() + 1.5
        data = bytearray()

        def read():
            ready, _, _ = select.select([client, signal], [], [], max(0, deadline - time.monotonic()))
            if signal in ready or not ready:
                raise TimeoutError
            part = client.recv(4096)
            if not part:
                raise ValueError
            data.extend(part)

        while b'\r\n\r\n' not in data:
            if len(data) >= 8192:
                return '431 Headers Too Large'
            read()
        head = bytes(data).partition(b'\r\n\r\n')[0]
        request, *lines = head.split(b'\r\n')
        if len(head) > 8192 or request not in (b'POST /v1/events HTTP/1.1', b'POST /v1/events HTTP/1.0'):
            return '400 Bad Request'
        headers = {}
        for line in lines:
            key, value = line.split(b':', 1)
            key = key.lower()
            if key in headers or not re.fullmatch(b'[a-z0-9_-]+', key):
                raise ValueError
            headers[key] = value.strip()
        if (headers.get(b'host') != f'127.0.0.1:{self.port}'.encode()
                or headers.keys() & {b'origin', b'sec-fetch-site', b'transfer-encoding', b'content-encoding'}):
            return '403 Forbidden'
        if not hmac.compare_digest(headers.get(b'authorization', b''), self._auth):
            return '401 Unauthorized'
        if headers.get(b'content-type', b'').lower().split(b';')[0].strip() != b'application/json':
            return '415 Unsupported Media Type'
        size = int(headers[b'content-length'])
        if not 0 < size <= _BODY:
            return '413 Payload Too Large'
        now = time.monotonic()
        self._credits = min(80, self._credits + 40 * (now - self._last))
        self._last = now
        if self._credits < 1:
            return '429 Too Many Requests'
        self._credits -= 1
        del data[:len(head)+4]
        while len(data) < size:
            read()
        if len(data) != size:
            raise ValueError
        key, cfg, line = _decode(data)
        path = self.path(key)
        with self._lock:
            if key in self._muted:
                return '409 Conflict'
            active = {self.path(k) for k in self._active}
            protected = active | self._reserved
            if path not in protected and (len(protected) >= 4 or len(active - self._reserved) >= self.capacity):
                return '429 Too Many Requests'
        _append(path, line, protected)
        with self._lock:
            if key not in self._active and key not in self._muted:
                self._active.add(key)
                self._pending[key] = (key, str(path), cfg)
        return '204 No Content'
