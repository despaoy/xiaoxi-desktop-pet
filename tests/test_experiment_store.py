from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from desktop_pet.services import experiment_store as archive
from desktop_pet.services.training_records import assemble


def job(*events, data=b'hello', inode=1, host='lab'):
    records = assemble([dict(epoch=e['epoch'], fields=e, raw='PRIVATE-RAW') for e in events])
    return dict(records=records, remote=host, path='/personal/home/data.log', filename='data.log',
                config=dict(metric='acc', pattern='PRIVATE-PATTERN'), log={},
                sample=dict(data=data, size=len(data), inode=inode))


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = archive.ExperimentStore(Path(directory.name))

    def test_reopen_append_sparse_edited_and_privacy(self):
        first = dict(epoch=1, acc=.94, seed=42, git_commit='abc', lr=.02,
                     checkpoint='/private/run/a.pt', password=123, **{'params.batch_size': 16})
        i = self.db.save(job(first))
        self.db.edit(i, dict(notes='baseline', tags='paper', git='123', seed='0'))
        db = archive.ExperimentStore(self.db.path.parent)
        second = job(dict(epoch=30, acc=.81, lr=.01), data=b'hello world')
        self.assertEqual(db.save(second), i)
        self.assertEqual(db.save(second), i)
        summary, = db.list_runs()
        self.assertNotIn('records', summary)
        self.assertEqual(summary['params'], {'lr': .02, 'batch_size': 16})
        self.assertEqual((summary['git'], summary['seed'], summary['notes']), ('123', '0', 'baseline'))
        self.assertEqual(summary['analysis']['best']['checkpoint'], 'a.pt')
        self.assertEqual(summary['analysis']['best']['value'], .94)
        self.assertEqual(summary['goal']['value'], .81)
        self.assertEqual([r['epoch'] for r in db.detail(i)['records']], [1, 30])
        raw = db.path.read_bytes()
        for part in (b'/personal', b'/private', b'PRIVATE', b'password'):
            self.assertNotIn(part, raw)

    def test_new_file_rewrite_truncate_and_reset(self):
        event = dict(epoch=4, acc=.82)
        ids = [self.db.save(j) for j in (
            job(event), job(event, data=b'other'), job(event, data=b'ot'),
            job(event, data=b'ot', inode=2), job(dict(epoch=1, acc=.1), data=b'ott', inode=2),
            job(event, host='lab2'))]
        self.assertEqual(len(set(ids)), 6)
        self.assertEqual([row['id'] for row in self.db.list_runs(2)], ids[-2:][::-1])
        self.assertEqual(self.db.detail(ids[-2])['analysis']['best']['value'], .1)

    def test_changed_metric_and_sparse_coordinates(self):
        obj = job(dict(epoch=1, acc=.2, loss=.1), dict(epoch=2, acc=.9, loss=.8))
        i = self.db.save(obj)
        obj['remote'] = 'LAB'
        obj['config']['metric'] = 'loss'
        self.assertEqual(self.db.save(obj), i)
        self.assertEqual(self.db.detail(i)['analysis']['best']['epoch'], 1)
        obj = job(dict(epoch=None, acc=.4), host='other')
        obj['records'][0]['step'] = 12
        j = self.db.save(obj)
        obj['records'][0]['epoch'] = 3
        self.assertEqual(self.db.save(obj), j)
        self.assertEqual(len(self.db.detail(j)['records']), 1)

    def test_parent_removal_and_validation(self):
        a = self.db.save(job(dict(epoch=1)))
        b = self.db.save(job(dict(epoch=1), host='lab2'))
        self.db.edit(b, {'parent': a})
        for bad in ({'parent': b}, {'parent': 100}, {'params': {'api_key': 'value'}},
                    {'params': {'nested': []}}, {'params': {'p': float('nan')}}, {'seed': []}):
            with self.assertRaises(ValueError):
                self.db.edit(a, bad)
        self.db.delete(a)
        self.assertIsNone(self.db.detail(b)['parent'])
        with self.assertRaises(ValueError):
            self.db.detail(a)

    @patch.multiple(archive, _POINTS=2, _RUNS=2, _TOTAL=3)
    def test_limits(self):
        rows = [dict(epoch=i, acc=1/i) for i in range(1, 4)]
        a = self.db.save(job(*rows))
        self.assertEqual(len(self.db.detail(a)['records']), 2)
        self.db.save(job(*rows, host='lab2'))
        self.assertEqual(len(self.db.detail(a)['records']), 1)
        self.assertEqual(self.db.detail(a)['analysis']['best']['value'], 1)
        with self.assertRaises(ValueError):
            self.db.save(job(*rows, host='lab3'))
