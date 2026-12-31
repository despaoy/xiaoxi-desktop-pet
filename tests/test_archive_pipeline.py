import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from desktop_pet.services.experiment_store import ExperimentStore
from desktop_pet.services.paper_table import render
from desktop_pet.services.research import Research, _collect


class ArchivePipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = Mock(smoke=True)
        self.app.store.directory = self.root
        self.settings = {}
        self.app.store.get.side_effect = self.settings.get
        self.app.store.set.side_effect = self.settings.__setitem__
        self.svc = Research(self.app)
        self.addCleanup(self.svc.close)

    def test_opt_in_to_paper(self):
        svc = self.svc
        config = dict(name='A', protocol='val', split='val', metric='acc', direction='max')
        for seed in (1, 2):
            file = self.root / f'{seed}.jsonl'
            file.write_text(json.dumps(dict(epoch=1, acc=0.4, seed=seed, lr=.001)) + '\n'
                            + json.dumps(dict(epoch=4, acc=.6 + .1 * seed, status='done')) + '\n')
            job = svc.jobs[svc._add(str(file), '', config)]
            svc._apply(job, _collect(job))
        self.assertFalse((self.root / 'experiments.sqlite3').exists())
        svc.execute('research.archive', dict(enabled=True))
        writer = svc.archive
        svc.execute('research.archive', dict(enabled=False))
        self.assertFalse(writer.error)
        self.assertFalse(writer._thread.is_alive())
        store = ExperimentStore(self.root)
        runs = store.list_runs()
        self.assertEqual(len(runs), 2)
        self.assertEqual([r['epoch'] for r in store.detail(runs[0]['id'])['records']], [1, 4])
        self.assertEqual({r['seed'] for r in runs}, {'1', '2'})
        self.assertIn('0.75', render(runs, 'markdown', True))
        self.assertNotIn(str(self.root), render(runs, 'csv'))
        self.assertNotIn('params', svc.snapshot()['jobs'][0])

    @patch('desktop_pet.services.log_source.validate_source')
    def test_pause_is_per_alias_and_drops_inflight_results(self, validate):
        svc = self.svc
        for i, alias in enumerate(('lab', 'LAB', 'office')):
            svc._add(f'/tmp/{i}.log', alias, dict(remember=True))
        version = svc._versions['log']
        svc.execute('research.pause', dict(alias='Lab', paused=True))
        svc._results.put(('log', version, {'error': 'late'}))
        with patch.object(svc, '_submit') as send:
            svc.tick(None)
            self.assertEqual([c.args[0] for c in send.call_args_list], ['log3'])
        self.assertNotIn('fault', svc.jobs['log'])
        self.assertEqual([j['paused'] for j in svc.snapshot()['jobs']], [True, True, False])
        self.app.smoke = False
        restored = Research(self.app)
        self.addCleanup(restored.close)
        self.assertTrue(restored.jobs['log']['paused'])
        svc.execute('research.pause', dict(alias='LAB', paused=False))
        self.assertFalse(any(j['paused'] for j in svc.snapshot()['jobs']))
        job = svc.jobs['log']
        job['log'] = dict(timestamp=time.time(), metrics={}, gpu={'devices': [{}]})
        svc._apply(job, dict(unchanged=True, gpu=''))
        self.assertEqual(job['log']['gpu'], {})
