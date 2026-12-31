"""One bounded background writer per opted-in desktop session."""
import logging
import queue
import threading

from .experiment_store import ExperimentStore


class ExperimentWriter:
    def __init__(self, directory):
        self.error = ''
        self._directory = directory
        self._queue = queue.Queue(maxsize=8)
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._write, daemon=True, name='xiaoxi-archive')
        self._thread.start()

    def submit(self, job):
        # Samples and records are replaced, never mutated after publication.
        try:
            self._queue.put_nowait(dict(job, log=job['log'].copy()))
        except queue.Full:
            self.error = '本地写入过慢，部分采样未归档。'

    def _write(self):
        store = None
        while True:
            job = self._queue.get()
            if job is None:
                return
            try:
                if store is None:
                    store = ExperimentStore(self._directory)
                store.save(job)
            except ValueError as exc:
                self.error = (str(exc) if str(exc).startswith('实验库已满')
                              else '实验字段不符合归档要求，部分数据未保存。')
            except Exception:
                logging.exception('Experiment archive write failed')
                self.error = '部分实验未能归档，请检查本地存储空间及写入权限。'
            if self._closing.is_set() and self._queue.empty():
                return

    def close(self):
        self._closing.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        self._thread.join(timeout=3)
        if self._thread.is_alive():
            logging.warning('Experiment archive still draining on shutdown')
