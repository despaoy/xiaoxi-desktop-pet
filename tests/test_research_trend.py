import unittest
from pathlib import Path
from unittest.mock import Mock

from desktop_pet.services.research import Research, _collect, _trend


class TrendTests(unittest.TestCase):
    def test_sparse_invalid_and_scale(self):
        rows = [dict(values={'acc': 0.29}), dict(values={'loss': 0.2}), dict(values={}, fields={'acc': 'NaN'}),
                dict(values={'acc': 0}), dict(values={'acc': 1e308})]
        self.assertEqual(_trend(rows, {'metric': 'acc'}, {'scale': 100}), [29, None, 0, None])

    def test_bounded_run_and_reconfigure(self):
        app = Mock()
        app.store.get.return_value = False
        svc = Research(app)
        self.addCleanup(svc.close)
        svc._add(str(Path('train.log').resolve()), '', {'metric': 'loss'})
        job = svc.jobs['log']
        data = b'\n'.join(f'Epoch {i}/100 loss: {i} acc: 0.7'.encode() for i in range(1, 36))
        job.update(_collect(job, dict(inode=1, size=len(data), mtime=10**9, data=data)))
        summary = svc.snapshot()['jobs'][0]
        self.assertEqual(summary['trend'], list(range(4, 36)))
        self.assertNotIn('records', summary)
        svc.execute('research.configure', {'id': 'log', 'config': {'metric': 'acc', 'scale': 100}})
        job = svc.jobs['log']
        self.assertEqual(svc.snapshot()['jobs'][0]['trend'], [70] * 32)
        data += b'\nTraining finished\nEpoch 1/100 loss: 1 acc: 0.9'
        job.update(_collect(job, dict(inode=1, size=len(data), mtime=2*10**9, data=data)))
        self.assertEqual(svc.snapshot()['jobs'][0]['trend'], [90])
