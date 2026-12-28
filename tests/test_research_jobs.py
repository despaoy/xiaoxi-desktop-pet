import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from desktop_pet.services.research import Research, _collect


class JobsTests(unittest.TestCase):
    def setUp(self):
        self.app = Mock()
        self.app.store.get.return_value = False
        self.svc = Research(self.app)
        self.addCleanup(self.svc.close)

    def drain(self):
        deadline = time.monotonic() + 4
        while self.svc._pending and time.monotonic() < deadline:
            time.sleep(.01)
            self.svc.tick(None)
        self.assertFalse(self.svc._pending)

    def test_watch_limit_and_stop_one(self):
        with tempfile.TemporaryDirectory() as directory:
            for i in range(4):
                p = Path(directory) / f'{i}.log'
                p.write_text(f'Epoch: {i}/10')
                self.svc.execute('research.watch', {'path': str(p)})
            self.drain()
            for path in (p, p.with_suffix('.txt')):
                with self.assertRaises(ValueError):
                    self.svc.execute('research.watch', {'path': str(path)})
            self.svc.execute('research.stop', {'id': 'log2'})
            jobs = self.svc.snapshot()['jobs']
            self.assertEqual([j['log']['percent'] for j in jobs], [0, 20, 30])
            self.assertNotIn(directory, json.dumps(jobs))

    def test_stale_once_then_done(self):
        log = dict(timestamp=time.time()-900, metrics={'epoch':'1'})
        job = dict(log=log, stale=False, filename='job.log')
        self.svc._update(job, log)
        self.svc._update(job, log)
        self.app.motion_event.assert_called_once_with('research_stale')
        self.svc._update(job, dict(log, status='done'))
        self.app.motion_event.assert_called_with('research_done')

    @patch('desktop_pet.services.log_source.sample')
    def test_records_and_eta_restart(self, sample):
        self.svc._add(str(Path('train.log').resolve()), '', {})
        job = self.svc.jobs['log']

        def update(data, seconds):
            sample.return_value = dict(inode=1, size=len(data), mtime=seconds*10**9, data=data)
            job.update(_collect(job))

        data = b'Epoch 1/10 loss: 2 acc: 0.3'
        update(data, 100)
        data += b'\nEpoch 2/10 loss: .5 accuracy: .4'
        update(data, 120)
        self.assertEqual(job['log']['eta'], 160)
        self.assertEqual([r['values']['loss'] for r in job['records']], [2, .5])
        self.assertEqual(job['log']['metrics']['acc'], '0.4')
        update(data + b'\nTraining finished\nEpoch 1/10 loss: 1', 130)
        self.assertNotIn('eta', job['log'])
        self.assertEqual(job['records'][-1]['values']['loss'], 1)
        self.assertEqual(job['records'][-1]['run'], 2)

    @patch('desktop_pet.services.remote_sample.validate_remote')
    @patch('desktop_pet.services.remote_sample.read_remote')
    def test_remote(self, probe, validate):
        probe.return_value = dict(gpu='0, Test, 70, 512, 1024, 45', data=b'loss: 2',
                                  inode=1, size=7, mtime=time.time_ns())
        self.svc.execute('research.remote', dict(alias='lab', path='/home/private/x.log'))
        self.drain()
        jobs = self.svc.snapshot()['jobs']
        self.assertEqual(jobs[0]['log']['gpu']['devices'][0]['load'], '70')
        self.assertNotIn('private', json.dumps(jobs))
