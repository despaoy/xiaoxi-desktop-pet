"""Separate-process Qt hub. The main Qt process remains the sole data owner."""
from collections import OrderedDict
import importlib.util
import json
import logging
import multiprocessing
from pathlib import Path
import queue
import sys
import threading
import time
import traceback

from desktop_pet.hub_backend import HubBackend

BASE = Path(__file__).resolve().parent.parent


def run(connection, motion_dir=None):
    """Spawn target: no Store, PluginManager or pet renderer is created in this process."""
    from desktop_pet import windowing
    windowing.initialize()
    sys.path.insert(0, str(BASE / '.runtime-live2d'))
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from desktop_pet.qt_hub import HubWindow
        qt = QApplication([])
        qt.setProperty('motion_dir', motion_dir)
        qt.setQuitOnLastWindowClosed(False)
        closed = False

        def send(message):
            nonlocal closed
            if closed:
                return
            try:
                connection.send(message)
            except (EOFError, OSError, BrokenPipeError):
                closed = True
                qt.quit()

        def minimized(value):
            timer.setInterval(125 if value else 40)
            send({'event': 'minimized', 'value': value})

        timer = QTimer()
        window = HubWindow(send, on_minimized=minimized)

        def poll():
            nonlocal closed
            try:
                for _ in range(50):
                    if not connection.poll():
                        break
                    message = connection.recv()
                    kind = message.get('event')
                    if kind == 'snapshot':
                        window.apply_snapshot(message['snapshot'])
                    elif kind == 'result':
                        window.apply_result(message)
                    elif kind == 'show':
                        editor = message.get('editor')
                        research = isinstance(editor, str) and editor.startswith('research:')
                        if research:
                            window.select_page('workbench', tool='research')
                        elif editor in ('reminder', 'todo'):
                            window.select_page('focus')
                        elif message.get('page'):
                            window.select_page(message['page'])
                        window.restore()
                        timer.setInterval(40)
                        if research:
                            panel = window.page_widgets['workbench'].panels['research']
                            panel.open_settings(editor.partition(':')[2])
                        elif editor in ('reminder', 'todo'):
                            page = window.page_widgets['focus']
                            if page._editors:
                                page._editors[-1].raise_()
                            else:
                                getattr(page, '_' + editor + '_editor')(create=True)
                    elif kind == 'hide':
                        window.hide()
                        timer.setInterval(125)
                        window.focus_changed(None, None)
                    elif kind == 'shutdown':
                        closed = True
                        window.close()
                        qt.quit()
                        break
            except (EOFError, OSError, BrokenPipeError):
                closed = True
                qt.quit()
            except Exception:
                send({'event': 'error', 'error': traceback.format_exc()[-3000:]})
                qt.quit()

        timer.timeout.connect(poll)
        timer.start(40)
        send({'event': 'ready'})
        qt.exec()
        # Destroy all widget-owned pixmaps before the QApplication is torn down.
        timer.stop()
        window.deleteLater()
        qt.processEvents()
    except Exception:
        try:
            connection.send({'event': 'error', 'error': traceback.format_exc()[-3000:]})
        except Exception:
            pass
    finally:
        connection.close()


class QtHubHost:
    def __init__(self, app, on_failure):
        self.app, self.on_failure = app, on_failure
        self.backend = HubBackend(app)
        self.process = self.connection = None
        self.ready = False
        self.visible = False
        self.minimized = False
        self.closed = False
        self.started_at = 0
        self.last_snapshot = float('-inf')
        self.snapshot_failed = False
        self.pending_page = None
        self.pending_editor = None
        self.replies = OrderedDict()
        self.outgoing = queue.Queue(maxsize=64)
        self.writer = None
        self.stop_writer = threading.Event()
        self.writer_error = None
        self.job = None

    @staticmethod
    def available():
        runtime = str(BASE / '.runtime-live2d')
        if runtime not in sys.path:
            sys.path.insert(0, runtime)
        try:
            return importlib.util.find_spec('PySide6') is not None
        except (ImportError, ValueError):
            return False

    def start(self):
        if self.process is not None:
            return True
        if not self.available():
            return False
        parent, child = multiprocessing.get_context('spawn').Pipe()
        self.connection = parent
        folder = getattr(getattr(self.app, 'custom', None), 'folder', None)
        self.process = multiprocessing.get_context('spawn').Process(
            target=run, args=(child, str(folder) if folder else None), daemon=True, name='XiaoXiHub')
        try:
            self.process.start()
        except Exception:
            parent.close()
            child.close()
            self.process = self.connection = None
            logging.exception('Qt hub startup failed')
            return False
        child.close()
        self.started_at = time.monotonic()
        self.writer = threading.Thread(target=self._write_loop, name='hub-pipe-writer', daemon=True)
        self.writer.start()
        self.job = self.app.scheduler.call_later(50, self.poll)
        return True

    def _write_loop(self):
        while not self.stop_writer.is_set():
            message = self.outgoing.get()
            if message is None:
                return
            try:
                self.connection.send(message)
            except (OSError, EOFError, BrokenPipeError) as exc:
                self.writer_error = str(exc)
                return

    def send(self, message):
        if self.closed:
            return False
        try:
            self.outgoing.put_nowait(message)
            return True
        except queue.Full:
            # Snapshots are replaceable; command acknowledgements are not.
            if message.get('event') != 'snapshot':
                self.writer_error = '界面消息队列已满'
            return False

    def show(self, page=None, editor=None):
        if self.ready and not self.visible and self.job is not None:
            self.app.scheduler.cancel(self.job)
            self.job = self.app.scheduler.call_later(40, self.poll)
        self.visible = True
        self.pending_page = page
        self.pending_editor = editor
        if self.ready:
            self.refresh(force=True)
            self.send({'event': 'show', 'page': page, 'editor': editor})

    def hide(self):
        self.visible = False
        self.app.qt_hub_editing = False
        self.send({'event': 'hide'})

    def refresh(self, force=False, response=None):
        if not self.ready or not self.visible or self.minimized:
            return
        now = time.monotonic()
        if not force and now - self.last_snapshot < 1.0:
            return
        # A failed read must not cause every poll to query SQLite and emit a toast.
        self.last_snapshot = now
        try:
            snapshot = self.backend.snapshot()
            # Keep the deduplication cache small. Only the outgoing packet carries state.
            packet = dict(response or {'event': 'snapshot'}, snapshot=snapshot)
            if self.send(packet):
                self.snapshot_failed = False
                return True
        except Exception as exc:
            if not self.snapshot_failed:
                self.snapshot_failed = True
                self._log_failure('snapshot', exc)
                self.send({'event': 'result', 'id': 'snapshot', 'ok': False,
                           'error': '数据读取失败，正在重试。详情见 app.log。'})

    @staticmethod
    def _log_failure(stage, exc):
        # Exception text can include local filenames, URLs or user-entered text.
        # Report the failing code location without copying these into app.log.
        frames = traceback.extract_tb(exc.__traceback__)
        where = f'{Path(frames[-1].filename).name}:{frames[-1].lineno}' if frames else '?'
        logging.error('Qt hub %s failed (%s at %s)', stage, type(exc).__name__, where)

    def handle(self, message):
        if not isinstance(message, dict):
            raise ValueError('无效界面消息')
        if message.get('event') == 'ready':
            self.ready = True
            if self.visible:
                self.refresh(force=True)
                self.send({'event': 'show', 'page': self.pending_page, 'editor': self.pending_editor})
            return
        if message.get('event') == 'minimized':
            self.minimized = HubBackend.boolean(message.get('value'))
            if self.minimized:
                self.app.qt_hub_editing = False
            elif self.visible:
                self.refresh(force=True)
            return
        if message.get('event') == 'error':
            raise RuntimeError(str(message.get('error', '未知界面错误')))
        request_id = message.get('id')
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 100:
            raise ValueError('请求标识无效')
        if len(json.dumps(message, ensure_ascii=False, allow_nan=False)) > 65536:
            raise ValueError('请求内容过长')
        if request_id in self.replies:
            self.send(self.replies[request_id])
            return
        response = {'event': 'result', 'id': request_id}
        try:
            result = self.backend.execute(message.get('action'), message.get('payload', {}))
            response.update(ok=True, result=result if isinstance(result, (str, int, float, bool, dict, list, type(None))) else None)
        except Exception as exc:
            self._log_failure('action', exc)
            response.update(ok=False, error=str(exc))
        self.replies[request_id] = response
        while len(self.replies) > 256:
            self.replies.popitem(last=False)
        if message.get('action') == 'window.editing' or not self.refresh(force=True, response=response):
            self.send(response)

    def poll(self):
        self.job = None
        if self.closed:
            return
        try:
            if self.writer_error:
                raise RuntimeError(self.writer_error)
            if not self.ready and time.monotonic() - self.started_at > 12:
                raise RuntimeError('小屋启动超时')
            if self.connection is None:
                raise RuntimeError('小屋连接中断')
            for _ in range(40):
                if not self.connection.poll():
                    break
                try:
                    self.handle(self.connection.recv())
                    if self.closed:
                        return
                except EOFError as exc:
                    raise RuntimeError('小屋进程已断开连接') from exc
            if self.process is None or not self.process.is_alive():
                raise RuntimeError("小屋进程已退出")
            self.refresh()
        except Exception as exc:
            logging.exception('Qt hub unavailable')
            was_visible = self.visible
            self.close()
            self.on_failure(str(exc), was_visible)
            return
        interval = 80 if (self.visible and not self.minimized) or not self.ready else 250
        self.job = self.app.scheduler.call_later(interval, self.poll)

    def close(self):
        if self.closed:
            return
        self.send({'event': 'shutdown'})
        self.closed = True
        self.app.qt_hub_editing = False
        self.app.scheduler.cancel(self.job)
        self.job = None
        if self.process:
            self.process.join(timeout=.35)
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(timeout=.35)
        self.stop_writer.set()
        if self.writer:
            try:
                self.outgoing.put_nowait(None)
            except queue.Full:
                pass  # An active writer will see stop_writer on its next iteration.
        if self.connection:
            self.connection.close()
        if self.writer and self.writer is not threading.current_thread():
            self.writer.join(timeout=.2)
        self.ready = self.visible = False
