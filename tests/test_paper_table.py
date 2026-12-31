import csv
from io import StringIO
import unittest

from desktop_pet.services.paper_table import render


def run(seed='1', value=5, **changes):
    return dict(name='Model', status='done', seed=seed, params={'lr': 0.1}, git='v1',
                config={'name': 'Model', 'split': 'val', 'scale': 1, 'comparable': True},
                goal={'metric': 'val/loss', 'value': value, 'protocol': 'dev', 'direction': 'min',
                      'baseline': 6, 'target': 4, 'step': 123456789},
                analysis={'best': {'value': 2}}, notes='private', remote='host', records=[]) | changes


def rows(*runs):
    return list(csv.DictReader(StringIO(render(runs, 'csv', True))))


class PaperTests(unittest.TestCase):
    def test_sample_statistics_and_direction(self):
        a, b = run(), run('2', 3)
        [row] = rows(a, b)
        self.assertEqual(row['n'], '2')
        self.assertEqual(row['最近值均值'], '4')
        self.assertEqual(row['最近值改善量'], '2')
        self.assertEqual(row['Step'], '123456789')
        self.assertAlmostEqual(float(row['样本标准差']), 2 ** .5)
        self.assertNotIn('private', str(row))
        self.assertNotIn('host', str(row))
        a['goal']['direction'] = 'max'
        self.assertEqual(rows(a)[0]['最近值改善量'], '-1')
        a['config']['comparable'] = False
        self.assertNotIn('最近值改善量', rows(a)[0])
        self.assertEqual(render([a, b], 'markdown').count('\n'), 4)

    def test_split_isolation_and_legacy_metric(self):
        a, b = run(), run('2')
        for sample in (a, b):
            sample['goal']['metric'] = 'loss'
        self.assertEqual(rows(a, b)[0]['评测集'], '验证集')
        a['config']['split'] = 'train'
        b['config']['split'] = 'test'
        self.assertEqual([r['评测集'] for r in rows(a, b)], ['训练集', '测试集'])
        for sample in (a, b):
            del sample['config']['split']
        self.assertEqual([r['评测集'] for r in rows(a, b)], ['未标明', '未标明'])
        for sample in (a, b):
            sample['goal']['metric'] = 'val/loss'
        self.assertEqual(rows(a, b)[0]['n'], '2')
        b['config']['split'] = 'train'
        self.assertEqual(rows(a, b)[1]['评测集'], '未标明')

    def test_no_accidental_merge(self):
        for other in (run('01'), run(''), run('2', git='v2'), run('2', params={'lr': 1}),
                      run('2', status='failed'), run('2', value=None),
                      run('2', config=run()['config'] | {'scale': 100})):
            self.assertEqual(len(rows(run(), other)), 2)
        for field, value in [('metric', 'test/loss'), ('unit', '%'), ('protocol', 'test'),
                             ('direction', 'max'), ('baseline', 0), ('step', 123)]:
            other = run('2')
            other['goal'][field] = value
            self.assertEqual(len(rows(run(), other)), 2)
        self.assertEqual(len(rows(run(), run('2'), run('1'))), 3)

    def test_missing_values_and_invalid_formats(self):
        self.assertEqual(rows(run(value=float('nan')))[0]['最近值'], '')
        with self.assertRaises(ValueError):
            render([], 'markdown')
        with self.assertRaises(ValueError):
            render([run()], 'json')

    def test_escape(self):
        sample = run(name=' \t=1+2,foo|<b>\n' + r'\input{x}%&_')
        self.assertTrue(rows(sample)[0]['实验'].startswith("'=1+2,"))
        self.assertIn(r'foo\|\<b\>', render([sample], 'markdown'))
        tex = render([sample], 'latex')
        self.assertIn(r'\textbackslash{}input\{x\}\%\&\_', tex)
        self.assertNotIn(r'\input{', tex)

    def test_exact_params_and_local_references(self):
        row = rows(run(id=8, params={'mode': 'a  b'}))[0]
        self.assertIn('a  b', row['超参数'])
        self.assertEqual(row['实验编号'], '8')
