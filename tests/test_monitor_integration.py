import time
import unittest
from unittest.mock import Mock, patch

from desktop_pet.services.research import Research
from desktop_pet.services.training_goals import evaluate, split_label, validate_config
from desktop_pet.services.training_records import assemble


class IntegratedMonitor(unittest.TestCase):
    def test_split_qualified_series(self):
        rows = assemble([dict(epoch=1, phase=phase, fields=dict(acc=value))
                         for phase, value in [('train', .95), ('val', .82), ('test', .89)]])
        for split, expected in [('train', .95), ('val', .82), ('test', .89), ('auto', .82)]:
            cfg = validate_config(dict(metric='acc', split=split))
            goal = evaluate(rows, cfg)
            self.assertEqual(goal['value'], expected)
            if split == 'auto':
                self.assertEqual(split_label(cfg, goal['metric']), '验证集')
        with self.assertRaises(ValueError):
            validate_config(dict(metric='test/acc', split='val'))
        self.assertEqual(split_label({}, 'eval_acc'), '未标明')
        self.assertEqual(split_label({}, 'pretrained_model'), '未标明')
        self.assertEqual(split_label({}, 'train/test_acc'), '未标明')

    @patch('desktop_pet.services.log_source.validate_source')
    @patch('desktop_pet.services.log_source.sample_many')
    def test_batch_backoff_and_resume(self, many, validate):
        app = Mock(smoke=True)
        app.store.get.side_effect = {}.get
        svc = Research(app)
        self.addCleanup(svc.close)
        a = svc._add('/home/a.log', 'lab', {})
        b = svc._add('/home/b.log', 'LAB', {})
        def cycle():
            svc.tick(None)
            end = time.monotonic() + 3
            while svc._pending and time.monotonic() < end:
                time.sleep(.01)
                svc.tick(None)
            self.assertFalse(svc._pending)
        data = b'epoch=1 loss=0.2'
        ok = dict(data=data, size=len(data), inode=1, mtime=time.time_ns(), offset=0)
        many.return_value = [ok, {'error': 'missing'}]
        cycle()
        self.assertEqual(many.call_count, 1)
        self.assertNotIn('fault', svc.jobs[a])
        self.assertGreater(svc._next[b] - time.monotonic(), 25)
        svc._next[a] = svc._next[b] = 0
        many.return_value = [ok, ok]
        cycle()
        self.assertNotIn('failures', svc.jobs[b])
        self.assertNotIn('fault', svc.jobs[b])
        self.assertEqual(svc._next[a], svc._next[b])


    @patch('desktop_pet.services.log_source.validate_source')
    def test_remote_template(self, validate):
        app = Mock(smoke=True)
        app.store.get.side_effect = {}.get
        svc = Research(app)
        self.addCleanup(svc.close)
        svc.projects.save('seg', dict(metric='val/iou', split='val', remember=True))
        with patch.object(svc, '_submit'):
            args = dict(path='/home/run.log', alias='lab', template='seg')
            svc.execute('research.remote', args)
            job = svc.snapshot()['jobs'][0]
            self.assertEqual(job['config']['metric'], 'val/iou')
            self.assertFalse(job['config']['remember'])
            self.assertEqual(svc.snapshot()['templates'], ['seg'])
            with self.assertRaises(ValueError):
                svc.execute('research.remote', dict(args, template='removed'))

    def test_target_summary_keeps_history_distinct_from_current(self):
        from desktop_pet.services.log_parser import parse_records
        events = parse_records(
            b'Epoch [4/6] Iter [99/100] GlobalOptStep=400 Acc=0.9\n'
            b'Epoch [5/6] LR: 0.01 TrainAcc: 0.88 Target(example): 76.25% | MCA: 73% Best: 80% (Epoch 3)\n'
            b'Epoch [5/6] Iter [0/100] GlobalOptStep=401 Acc=0.91\n'
            b'AMP skipped optimizer update at epoch=6 iter=21: scale=8192\n'
            b'Epoch [5/6] Iter [30/100] GlobalOptStep=430 Acc=0.91\n'
            b'Training completed! Best Acc: 80% (Epoch: 3)\n')
        rows = assemble(events)
        self.assertEqual([r['run'] for r in rows], [1] * 6)
        self.assertIsNone(rows[3]["epoch"])
        self.assertEqual(rows[2]['step'], 401)
        self.assertEqual(rows[-1]['fields']['best_epoch'], 3)
        self.assertIsNone(rows[-1]['epoch'])
        self.assertNotIn('Acc', rows[-1]['values'])
        self.assertNotEqual(evaluate(rows, {})['value'], 80)
        goal = evaluate(rows, {'metric': 'target/example/acc'})
        self.assertEqual((goal['epoch'], goal['value']), (5, 76.25))

    def test_large_history_keeps_complete_tail_only(self):
        from desktop_pet.services.log_parser import parse_records
        import json
        records = [dict(epoch=i, val_acc=i/200, sub=[{'a':1}, {'b':2}]) for i in range(1, 201)]
        for indent in (None, 2):
            data = json.dumps(records, indent=indent).encode()
            tail = data[data.index(b'"a"'):]
            events = parse_records(tail, format='json', truncated=True)
            self.assertEqual([e['epoch'] for e in events], list(range(2, 201)))
            self.assertEqual(events[-1]['fields']['val_acc'], 1)
            self.assertEqual(parse_records(tail[:-1], format='json', truncated=True), [])
