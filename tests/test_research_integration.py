"""Exercise the complete desktop receive / snapshot / report chain with a private port."""
import json
from http.client import HTTPConnection
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from desktop_pet.core.storage import Store
from desktop_pet.services.research import Research, _estimate
from desktop_pet.services.task_ingress import Ingress
from sdk.xiaoxi import Tracker


class ResearchIntegration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = Store(Path(folder.name))
        self.addCleanup(store.close)
        self.app = SimpleNamespace(store=store, notify=Mock(), motion_event=Mock(), qt=Mock(), smoke=True)
        self.svc = Research(self.app)
        self.addCleanup(self.svc.close)

    def refresh(self):
        s = self.svc
        s._next.update(dict.fromkeys(s.jobs, 0))
        s.tick(None)
        deadline = time.monotonic() + 4
        while s._pending and time.monotonic() < deadline:
            time.sleep(.01)
            s.tick(None)
        self.assertFalse(s._pending)
        return s.snapshot()['jobs']

    def listen(self):
        with patch('desktop_pet.services.task_ingress.Ingress', lambda root, key: Ingress(root, key, port=0)):
            self.svc.execute('research.listen', {'enabled':True})
        self.svc.execute('research.copy_token', {})
        key = self.app.qt.clipboard().setText.call_args.args[0]
        self.assertNotIn(key, json.dumps(self.svc.snapshot()))
        return key

    def connection(self, host, port, **kw):
        self.assertEqual((host, port), ('127.0.0.1', 18769))
        return HTTPConnection(host, self.svc.ingress.port, **kw)

    def test_full_chain(self):
        self.assertFalse(self.svc.snapshot()['receiving'])
        with patch('http.client.HTTPConnection', self.connection):
            task = Tracker('segment', 30, 'miou', 80, scale=100, unit='%', token=self.listen())
            task.log(epoch=10, miou=.81, checkpoint='private/model.pt')
            task.log(epoch=12, loss=.2)
            self.assertTrue(task.finish(), task.last_error)
        jobs = self.refresh()
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertNotIn('private/model.pt', json.dumps(job))
        self.assertEqual(job['analysis']['best']['epoch'], 10)
        self.assertEqual(job['goal']['value'], 81)
        self.assertEqual(job['log']['status'], 'done')
        self.assertEqual(job['log']['percent'], 40)
        self.svc.execute('research.copy_best', {'id':job['id']})
        self.app.qt.clipboard().setText.assert_called_with('private/model.pt')
        self.refresh()
        self.app.notify.assert_called_once()
        self.svc.execute('research.listen', {'enabled':False})
        self.assertFalse(self.svc._token)

    def test_reopen_with_four_tasks(self):
        with patch('http.client.HTTPConnection', self.connection):
            token = self.listen()
            for i in range(4):
                self.assertTrue(Tracker(str(i), kind='download', token=token).finish(step=40))
            self.assertEqual(len(self.refresh()), 4)
            self.svc.execute('research.listen', {'enabled':False})
            token = self.listen()
            self.assertTrue(Tracker('2', token=token).fail('read error', step=42))
            jobs = self.refresh()
            self.assertEqual(len(jobs), 4)
            self.assertEqual(jobs[2]['log']['status'], 'failed')
            self.svc.execute('research.stop', {'id':jobs[2]['id']})
            self.assertFalse(Tracker('2', token=token).finish(step=43))
            self.assertEqual(len(self.refresh()), 3)

    def test_recent_pace(self):
        previous = {}
        for n,stamp in [(1,100),(2,120),(3,130)]:
            log = dict(metrics={'epoch':f'{n}/10'}, timestamp=stamp)
            _estimate(log, previous)
            previous = log
        self.assertEqual(previous['eta'], 98)
        reset = dict(metrics={'epoch':'1/10'}, timestamp=140)
        _estimate(reset, previous)
        self.assertNotIn('eta', reset)
