import http.client
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import patch

from desktop_pet.services.task_ingress import Ingress

TOKEN = 'test-session-token'
TASK = dict(task_id='exp_a', name='验证实验', kind='training',
            config=dict(metric='val_acc', direction='max', scale=100, target=85, unit='%', total=150),
            event=dict(run_id='r1', epoch=130, val_acc=.874, checkpoint='epoch130.pt'))


class IngressTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache = Path(folder.name)
        self.server = Ingress(self.cache, TOKEN, port=0).start()
        self.addCleanup(self.server.close)

    def post(self, data=TASK, headers=None, method='POST'):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.port, timeout=3)
        try:
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
            defaults = {'Authorization': 'Bearer ' + TOKEN, 'Content-Type': 'application/json'}
            conn.request(method, '/v1/events', body, defaults | (headers or {}))
            result = conn.getresponse()
            self.assertIsNone(result.getheader('Access-Control-Allow-Origin'))
            return result.status
        finally:
            conn.close()

    def test_once_per_task(self):
        self.assertEqual(self.post(), 204)
        (key, source, cfg), = self.server.drain()
        self.assertEqual((key, cfg['name'], cfg['format'], cfg['target']), ('exp_a', '验证实验', 'jsonl', 85))
        self.assertEqual(Path(source).parent, self.cache)
        self.assertEqual(self.post(dict(TASK, event=dict(epoch=150, status='done'))), 204)
        self.assertEqual(self.server.drain(), [])
        rows = Path(source).read_text(encoding='utf8').splitlines()
        self.assertEqual(json.loads(rows[0]), TASK['event'] | {'kind': 'training'})
        self.assertEqual(json.loads(rows[1])['status'], 'done')
        self.assertNotIn(TOKEN, str(rows))

    def test_limits_and_release(self):
        self.server.capacity = 1
        self.assertEqual(self.post(), 204)
        self.assertEqual(self.post(dict(TASK, task_id='b')), 429)
        self.server.release('exp_a', mute=True)
        self.assertEqual(self.post(), 409)
        self.assertEqual(self.server.drain(), [])
        self.server.capacity = 4
        for name in 'bcde':
            self.assertEqual(self.post(dict(TASK, task_id=name)), 204)
        self.assertEqual(self.post(dict(TASK, task_id='f')), 429)
        self.server.release('e')
        self.assertEqual(self.post(dict(TASK, task_id='f')), 204)

    def test_resume_full(self):
        self.server.capacity = 0
        self.server.reserve(self.server.path(k) for k in ('exp_a', 'b', 'c', 'd'))
        self.assertEqual(self.post(), 204)
        self.assertEqual(self.post(dict(TASK, task_id='other')), 429)
        self.assertEqual(self.server.drain()[0][0], 'exp_a')
        self.server.capacity = 2
        self.server.reserve([self.server.path('b'), self.server.path('c')])
        self.assertEqual(self.post(dict(TASK, task_id='other')), 204)
        self.assertEqual(self.post(dict(TASK, task_id='d')), 429)

    def test_reject_unsafe(self):
        self.assertEqual(self.post(headers={'Origin': 'null'}), 403)
        self.assertEqual(self.post(headers={'Host': 'example.org'}), 403)
        self.assertEqual(self.post(headers={'Authorization': 'Bearer bad'}), 401)
        self.assertEqual(self.post(headers={'Content-Type': 'text/plain'}), 415)
        self.assertEqual(self.post(method='GET'), 400)
        self.assertEqual(self.post(headers={'Content-Length': '32769'}), 413)
        for item in [b'\xff', [], b'{'*20, dict(TASK, task_id='../bad'), dict(TASK, path='other'),
                     dict(TASK, config={'remember':True}), dict(TASK, event={'val_acc':float('nan')}),
                     dict(TASK, event={'a':[]}), dict(TASK, event={'a':'b'*2049})]:
            self.assertEqual(self.post(item), 400)
        self.assertFalse(list(self.cache.iterdir()))
        self.assertEqual(self.post(), 204)

    def test_bound_and_compact(self):
        self.assertEqual(self.post(), 204)
        source = self.server.path('exp_a')
        with source.open('ab') as stream:
            stream.write(b'{"epoch":131}\n'*6000)
        with patch('desktop_pet.services.task_ingress._CACHE', 72000):
            self.assertEqual(self.post(), 204)
        self.assertLess(source.stat().st_size, 66000)
        self.assertEqual(json.loads(source.read_bytes().splitlines()[0]), {'epoch':131})
        with patch('desktop_pet.services.task_ingress._FILES', 2):
            self.assertEqual(self.post(dict(TASK,task_id='b')), 204)
            self.server.release('b')
            self.assertEqual(self.post(dict(TASK,task_id='c')), 204)
        self.assertTrue(source.exists())
        self.assertFalse(self.server.path('b').exists())

    def test_shutdown_during_request(self):
        with socket.create_connection(('127.0.0.1', self.server.port)) as peer:
            peer.sendall(b'POST ')
            time.sleep(.05)
            thread = self.server._thread
            self.server.close()
            self.assertFalse(thread.is_alive())
        self.server.close()
        with self.assertRaises(ValueError):
            Ingress(self.cache, '')
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', self.server.port), timeout=.2)
