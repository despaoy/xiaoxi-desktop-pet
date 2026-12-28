"""End-to-end JSONL and bounded HTTP sender tests, no actual user settings."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from desktop_pet.services.log_parser import parse_records
from desktop_pet.services.training_records import assemble
from sdk.xiaoxi import Tracker


class TrackerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'logs'/'events.jsonl'

    def events(self):
        return [json.loads(line) for line in self.path.read_bytes().splitlines()]

    @patch.dict(os.environ, XIAOXI_TOKEN='never-leave-the-device')
    def test_explicit_file_wins_and_sparse_steps_roundtrip(self):
        with Tracker('实验', total=12, path=self.path) as task:
            self.assertTrue(task.log(10, epoch=1, phase='train', loss=0.3))
            self.assertTrue(task.log(90, epoch=9, phase='train', loss=.22))
            self.assertTrue(task.log(90, epoch=9, phase='val', acc=.8, checkpoint=Path('best.pt')))
        self.assertIsNone(task._worker)
        rows = assemble(parse_records(self.path.read_bytes(), format='jsonl'))
        self.assertEqual([r['step'] for r in rows], [10, 90])
        self.assertNotIn('acc', rows[0]['values'])
        self.assertEqual(rows[-1]['values']['val/acc'], .8)
        self.assertEqual(rows[-1]['fields']['status'], 'done')
        self.assertEqual(rows[-1]['fields']['checkpoint'], 'best.pt')
        self.assertEqual(rows[-1]['fields']['total_epochs'], 12)
        self.assertEqual(len(self.events()), 4)
        self.assertFalse(task.finish())

    def test_general_task_failure_does_not_swallow_error(self):
        with self.assertRaisesRegex(RuntimeError, 'private'):
            with Tracker('预处理', kind='data', total=3, path=self.path) as task:
                task.log(items=50)
                task.log(items=100)
                raise RuntimeError('private file')
        events = self.events()
        self.assertEqual([e['step'] for e in events], [1, 2, 2])
        self.assertEqual(events[-1]['status'], 'failed')
        self.assertEqual(events[-1]['total_steps'], 3)
        self.assertNotIn('private', self.path.read_text(encoding='utf-8'))

    def test_nonfinite_and_bad_events(self):
        task = Tracker('实验', path=self.path)
        self.assertFalse(task.log(loss=[1, 2]))
        self.assertFalse(task.log(message='a'*2049))
        self.assertTrue(task.log(loss=float('nan'), lr=None))
        self.assertEqual(self.events()[0]['loss'], 'nan')
        self.assertNotIn('lr', self.events()[0])
        self.assertEqual(task.dropped, 2)
        self.assertFalse(Tracker('bad', path=self.path.parent).log(loss=2))

    @patch.dict(os.environ, XIAOXI_TOKEN='x'*32)
    @patch('http.client.HTTPConnection')
    def test_http_contract(self, factory):
        conn = factory.return_value
        conn.getresponse.return_value.status = 202
        with Tracker('测试', 300, 'val_acc', 88.5, task_id='eval', unit='%', scale=100) as task:
            task.log(epoch=17, val_acc=.85)
        self.assertIsNone(task.path)
        self.assertEqual(task.dropped, 0)
        self.assertEqual(factory.call_args.args, ('127.0.0.1', 18769))
        verb, uri, body, headers = conn.request.call_args_list[0].args
        self.assertEqual((verb, uri), ('POST', '/v1/events'))
        self.assertEqual(headers['Authorization'], 'Bearer ' + 'x'*32)
        self.assertNotIn(b'x'*32, body)
        payload = json.loads(body)
        self.assertEqual(payload['task_id'], 'eval')
        self.assertEqual(payload['config']['target'], 88.5)
        self.assertEqual(payload['event']['val_acc'], .85)
        self.assertEqual(json.loads(conn.request.call_args.args[2])['event']['status'], 'done')

    @patch('sdk.xiaoxi._post', side_effect=TimeoutError('private'))
    def test_http_error_does_not_leak_secrets(self, post):
        task = Tracker('task', token='a'*32)
        self.assertFalse(task.finish())
        self.assertEqual(task.last_error, 'TimeoutError')
        self.assertEqual(task.dropped, 1)

    def test_queue_bounded_and_final_event_reserved(self):
        ready = threading.Event()
        unblock = threading.Event()
        received = []

        def slow_post(token, data):
            ready.set()
            unblock.wait(2)
            received.append(json.loads(data)['event'])
            return ''

        with patch('sdk.xiaoxi._post', slow_post):
            task = Tracker('test', token='a'*32)
            task.log(step=0)
            self.assertTrue(ready.wait(2))
            for step in range(1, 101):
                task.log(step)
            self.assertEqual(task.dropped, 84)
            unblock.set()
            self.assertTrue(task.finish())
        self.assertEqual(received[-1]['step'], 100)
        self.assertEqual(received[-1]['status'], 'done')

    def test_real_loopback(self):
        from desktop_pet.services.task_ingress import Ingress
        server = Ingress(self.path.parent, 'z'*32, port=0).start()
        self.addCleanup(server.close)
        with patch('sdk.xiaoxi._PORT', server.port):
            task = Tracker('验证数据', total=100, unit='%', scale=100, metric='val_acc',
                           target=90, direction='max', token='z'*32, task_id='eval')
            self.assertTrue(task.log(epoch=7, global_step=1200, val_acc=.876))
            self.assertTrue(task.finish(), task.last_error)
            self.assertEqual(task.dropped, 0)
            bad = Tracker('invalid', token='y'*32)
            self.assertFalse(bad.finish())
            self.assertEqual(bad.last_error, 'HTTP 401')
        [(task_id, path, cfg)] = server.drain()
        self.assertEqual(task_id, 'eval')
        self.assertEqual(cfg['metric'], 'val_acc')
        self.assertEqual(cfg['scale'], 100)
        self.assertEqual(cfg['name'], '验证数据')
        rows = assemble(parse_records(Path(path).read_bytes(), format='jsonl'))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['step'], 1200)
        self.assertEqual(rows[0]['values']['val_acc'], .876)
        self.assertEqual(rows[0]['fields']['status'], 'done')
