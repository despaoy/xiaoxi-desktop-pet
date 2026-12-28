import json
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from desktop_pet.core.storage import Store
from desktop_pet.services.research import Research


class TrainingPipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store = Store(self.root)
        self.addCleanup(store.close)
        self.app = SimpleNamespace(store=store, notify=Mock(), motion_event=Mock())
        self.service = Research(self.app)
        self.addCleanup(self.service.close)

    def sample(self):
        svc = self.service
        svc._next['log'] = 0
        svc.tick(None)
        deadline = time.monotonic() + 4
        while svc._pending and time.monotonic() < deadline:
            time.sleep(.01)
            svc.tick(None)
        self.assertFalse(svc._pending)
        return svc._jobs(True)[0]

    def watch(self, data, suffix='.jsonl', **config):
        self.path = self.root / ('training' + suffix)
        self.path.write_text(data, encoding='utf8')
        self.service.execute('research.watch', dict(path=str(self.path), config=config))
        return self.sample()

    def append(self, text):
        with self.path.open('a', encoding='utf8') as f:
            f.write(text)
        return self.sample()

    def test_sparse_records_and_independent_phases(self):
        j = self.watch('{"epoch":120,"step":12000,"phase":"train","loss":0.2}\n'
                       '{"epoch":120,"step":12000,"phase":"val","loss":0.22,"accuracy":0.85}\n'
                       '{"epoch":120,"step":12000,"phase":"save","file":"secret_model.pt"}\n'
                       '{"epoch":123,"step":12300,"loss":0.19}\n',
                       metric='accuracy', target=86, total=200, unit='%', scale=100)
        self.assertEqual([r['epoch'] for r in j['records']], [120, 123])
        first, second = j['records']
        self.assertEqual(len(first['events']), 3)
        self.assertEqual(first['values']['train/loss'], .2)
        self.assertEqual(first['values']['val/loss'], .22)
        self.assertNotIn('accuracy', second['values'])
        self.assertEqual((j['goal']['epoch'],j['goal']['value']), (120, 85))
        self.assertEqual(j['log']['percent'], 62)
        self.assertNotIn('secret_model.pt', json.dumps(self.service.snapshot()))
        self.app.notify.assert_not_called()
        j = self.append('{"epoch":125,"step":12500,"accuracy":0.87}\n')
        self.assertTrue(j['goal']['met'])
        self.append('{"epoch":130,"step":13000,"accuracy":0.88}\n')
        self.app.notify.assert_called_once()
        self.assertEqual(len(first['events']), 3)

    def test_run_isolation_and_partial_lines(self):
        self.watch('{"run_id":"one","step":8,"acc":0.82}\n{"run_id":"one","step":1', metric='acc')
        j = self.append('0,"loss":0.33}\n')
        self.assertEqual([r['step'] for r in j['records']], [8, 10])
        j = self.append('{"run_id":"two","step":13,"loss":3.1}\n')
        self.assertIsNone(j['goal']['value'])
        self.assertEqual(j['records'][-1]['run'], 2)
        j = self.append('{"step":1,"loss":0.1}\n')
        self.assertEqual(j['records'][-1]['run'], 3)
        self.path.write_text('{"step":4,"loss":0.2}\n')
        self.assertEqual(self.sample()['records'][-1]['run'], 4)

    def test_edit_total_retains_best_outside_history(self):
        self.watch('{"epoch":1,"acc":0.99,"checkpoint":"best.pt"}\n', metric='acc', total=200)
        job = self.append(''.join(json.dumps(dict(epoch=i, acc=.2)) + '\n' for i in range(2,183)))
        self.assertGreater(job['records'][0]['epoch'], 1)
        for total in (100, 300):
            self.service.execute('research.configure', dict(id='log', config=dict(job['config'], total=total)))
            job = self.sample()
            self.assertEqual(job['analysis']['best']['checkpoint'], 'best.pt')
            self.assertEqual(job['analysis']['best']['value'], .99)
            self.assertEqual('error' in job['log'], total == 100)
        self.assertEqual(job['log']['percent'], 61)
        self.assertNotIn('eta', job['log'])

    def test_short_runs_do_not_suppress_each_others_completion(self):
        self.watch('{"run_id":"A","step":9,"status":"done"}\n')
        self.app.focused = True
        self.append('{"run_id":"B","step":9,"status":"done"}\n')
        self.app.notify.assert_not_called()
        self.app.focused = False
        self.sample()
        self.sample()
        self.app.notify.assert_called_once()
        self.assertIn('完成', self.app.notify.call_args.args[1])
        self.append('{"run_id":"C","step":9,"status":"done"}\n')
        self.assertEqual(self.app.notify.call_count, 2)

    def test_spaced_invalid_loss_does_not_reuse_old_score(self):
        self.watch('Epoch 1/20 loss 0.3\n', '.log', metric='loss')
        for i, value in enumerate(('NaN', '+inf', '-Infinity'), start=2):
            job = self.append(f'Epoch {i}/20 loss {value}\n')
            self.assertIsNone(job['goal']['value'])
            self.assertIn('非有限', job['analysis']['anomaly'])

    def test_save_after_terminal_belongs_to_finished_step(self):
        self.watch('{"step":8,"loss":0.1,"status":"done"}\n', metric='loss')
        job = self.append('{"step":8,"phase":"save","checkpoint":"a.pt"}\n')
        self.assertEqual(job['log']['status'], 'done')
        self.assertEqual(job['analysis']['best']['checkpoint'], 'a.pt')
        job = self.append('{"step":9,"loss":0.3}\n')
        self.assertEqual(job['analysis']['best']['value'], .3)
        self.assertIsNone(job['log']['status'])

    def test_csv_and_reopen(self):
        self.watch('step,RMSE,notes\n1,0.42,abc\n', '.csv', metric='RMSE',
                   target=.35, baseline=.43, comparable=True, remember=True, total=50)
        j = self.append('14,0.33,xyz\n')
        self.assertEqual(j['log']['percent'], 28)
        self.assertTrue(j['goal']['met'])
        restored = Research(self.app)
        self.addCleanup(restored.close)
        self.assertEqual(restored.jobs['log']['path'], self.path)
        self.assertEqual(restored.jobs['log']['config']['metric'], 'RMSE')
        self.service.execute('research.stop', {})
        self.assertEqual(self.app.store.get('research.sources'), [])

    def test_regex_and_freeze_on_read_error(self):
        j = self.watch('E4 ~ 0.21\n', '.txt', format='regex',
                       pattern=r'E(?P<epoch>\d+) ~ (?P<rmse>[\d.]+)', metric='rmse', target=.25)
        self.assertTrue(j['goal']['met'])
        self.path.unlink()
        j = self.sample()
        self.assertIn('error', j['log'])
        self.assertIsNone(j['goal']['met'])
        self.assertEqual(j['records'][0]['values']['rmse'], .21)
        self.sample()
        self.app.notify.assert_called_once()

    def test_window_and_terminal(self):
        j = self.watch(''.join(f'Epoch {n}/500 loss=0.5\n' for n in range(200)), '.log')
        self.assertEqual(len(j['records']), 180)
        j = self.append('Training finished\nEpoch 205/500 loss=1\n')
        self.assertEqual(j['records'][-1]['run'], 2)
        self.assertEqual([r['values']['loss'] for r in j['records'] if r['run'] == 2], [1])
        self.assertEqual(j['log']['percent'], 41)
        self.assertIsNone(j['log']['status'])

    def test_notes_and_partial_json_do_not_change_progress(self):
        j = self.watch('{"epoch":2,"loss":0.4,"note":"previous loss: 99 at epoch 99/100"}\n', metric='loss')
        self.assertEqual(j['log']['metrics'], {'epoch':'2', 'loss':'0.4'})
        self.assertNotIn('percent', j['log'])
        j = self.append('{"epoch":3,"loss":0.03')
        self.assertEqual(j['log']['metrics'], {'epoch':'2', 'loss':'0.4'})
        self.assertEqual(j['goal']['value'], .4)
        j = self.append('}\n')
        self.assertEqual(j['log']['metrics'], {'epoch':'3', 'loss':'0.03'})
        j = self.append('{"epoch":4,"loss":"NaN"}\n')
        self.assertNotIn('loss', j['log']['metrics'])
        self.assertIsNone(j['goal']['value'])
        self.assertTrue(j['analysis']['anomaly'])

    def test_empty_file_discards_best_and_deferred_report(self):
        self.app.store.set('dnd', True)
        self.watch('{"epoch":9,"acc":0.8}\n', metric='acc', target=.9)
        j = self.append('{"epoch":10,"acc":0.91,"checkpoint":"old.pt"}\n')
        self.assertEqual(j['analysis']['best']['checkpoint'], 'old.pt')
        self.path.write_text('')
        self.assertFalse(self.sample()['analysis']['best'])
        self.app.store.set('dnd', False)
        j = self.append('{"epoch":1,"acc":0.45}\n')
        self.assertEqual(j['analysis']['best']['value'], .45)
        self.assertFalse(j['analysis']['best']['checkpoint'])
        self.app.notify.assert_not_called()

    def test_structured_terminal_and_incomplete_followup(self):
        j = self.watch('{"epoch":5,"loss":0.4,"status":"done"}\n', metric='loss')
        self.assertEqual(j['log']['status'], 'done')
        j = self.append('{"epoch":6,"loss":0.2')
        self.assertEqual(j['log']['status'], 'done')
        self.assertEqual(j['goal']['value'], .4)
        j = self.append(',"status":"failed"}\n')
        self.assertEqual(j['log']['status'], 'failed')
        self.assertEqual(j['goal']['value'], .2)

    def test_invalid_denominator_does_not_produce_eta(self):
        j = self.watch('{"epoch":12,"total_epochs":3,"step":8,"total_steps":20}\n')
        self.assertIn('error', j['log'])
        self.assertNotIn('eta', j['log'])
        self.assertNotIn('percent', j['log'])

    def test_quoted_failure_is_not_a_status_change(self):
        self.watch('{"step":10,"loss":0.3}\n')
        job = self.append('{"step":11,"note":"training failed in previous run","loss":0.1}\n')
        self.assertIsNone(job['log']['status'])
        self.app.notify.assert_not_called()

    def test_budget_keeps_newest_record_and_details(self):
        from desktop_pet.services.training_records import bounded
        items = [dict(events=[dict(raw='x'*4096, fields={})]*4) for _ in range(180)]
        recent = bounded(items)
        self.assertLess(len(recent), 180)
        self.assertIs(recent[-1], items[-1])
