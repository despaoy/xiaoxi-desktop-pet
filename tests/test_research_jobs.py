import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from desktop_pet.services.research import Research, progress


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
        log = progress(b'Epoch:1', {}, 1, 7, int(time.time()-900)*10**9)
        job = dict(log=log, stale=False, filename='job.log')
        self.svc._update(job, log)
        self.svc._update(job, log)
        self.app.motion_event.assert_called_once_with('research_stale')
        self.svc._update(job, dict(log, status='done'))
        self.app.motion_event.assert_called_with('research_done')

    def test_curves_and_eta_restart(self):
        data = b'Epoch 1/10 loss: 2 acc: 0.3'
        first = progress(data, {}, 1, len(data), 100*10**9)
        data += b'\nEpoch 2/10 loss: .5 accuracy: .4'
        second = progress(data, first, 1, len(data), 120*10**9)
        self.assertEqual(second['eta'], 160)
        self.assertEqual(second['curves'], dict(loss=[2,.5], acc=[.3,.4]))
        data += b'\nTraining finished\nEpoch 1/10 loss: 1'
        third = progress(data, second, 1, len(data), 130*10**9)
        self.assertNotIn('eta', third)
        self.assertEqual(third['curves']['loss'], [1])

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
