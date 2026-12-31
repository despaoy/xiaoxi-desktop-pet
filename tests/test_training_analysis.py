"""Analysis contracts against actual parser and history records."""
from copy import deepcopy
import json
from unittest import TestCase

from desktop_pet.services.log_parser import parse_records
from desktop_pet.services.training_analysis import analyze
from desktop_pet.services.training_records import assemble


def rows(*events):
    return assemble(parse_records(json.dumps(events).encode()))


def series(key, values):
    return rows(*[{'step': i, key: v} for i, v in enumerate(values)])


class AnalysisTests(TestCase):
    def test_sparse_coordinates_display_scale_and_gaps(self):
        data = rows(dict(epoch=2, val_acc=.847, ckpt_path='2.pt'),
                    dict(epoch=7, val_acc=.823), dict(epoch=21, train_loss=.3))
        cfg = dict(metric='val_acc', unit='%', scale=100, target=90, baseline=80, comparable=True)
        copy = deepcopy(data)
        result = analyze(data, cfg)
        self.assertEqual(result['best'], dict(value=84.7, epoch=2, step=None, checkpoint='2.pt'))
        self.assertEqual(result['gap'], '距最佳 2.4 个百分点 · 距目标 7.7 个百分点 · 超过基准 2.3 个百分点')
        self.assertEqual(data, copy)
        cfg['comparable'] = False
        self.assertNotIn('基准', analyze(data, cfg)['gap'])

    def test_checkpoint_same_coordinate_only(self):
        data = rows(dict(step=100, loss=0.3), dict(step=100, phase='save', checkpoint={'path':'file.pt'}),
                    dict(step=110, loss=0.7, checkpoint='wrong.pt'))
        result = analyze(data, dict(metric='loss', target=.5))
        self.assertEqual(result['best']['checkpoint'], 'file.pt')
        self.assertEqual(result['gap'], '距最佳 0.4 · 距目标 0.2')
        self.assertFalse(analyze(rows(dict(epoch=1, loss=2), dict(epoch=2, ckpt='2.pt')), {})['best']['checkpoint'])

    def test_rolling_and_corrected_records(self):
        old = analyze(rows(dict(step=1, loss=.1)), {})
        current = rows(dict(step=9, loss=.8))
        self.assertEqual(analyze(current, {}, previous=old)['best'], old['best'])
        correction = rows(dict(step=1, loss=.9), dict(step=9, loss=.8))
        self.assertEqual(analyze(correction, {}, previous=old)['best']['step'], 9)
        self.assertEqual(analyze(current, dict(scale=100), previous=old)['best']['value'], 80)
        self.assertEqual(analyze(rows(dict(step=9, acc=.05)), {}, previous=old)['best']['value'], .05)

    def test_best_tie_prefers_saved_path(self):
        data = rows(dict(step=0, score=0), dict(step=3, score=0, checkpoint='saved.pt'))
        self.assertFalse(analyze(data, dict(metric='score'))['best'])
        self.assertEqual(analyze(data, dict(metric='score', direction='max'))['best']['step'], 3)
        self.assertEqual(analyze([], {})['anomaly'], '')

    def test_nonfinite_and_recovery(self):
        for key, invalid in [('loss', float('nan')), ('grad_norm', '-inf'), ('custom', 'NaN')]:
            cfg = dict(metric=key, direction='min')
            result = analyze(series(key, [2, invalid]), cfg)
            self.assertIn('非有限值', result['anomaly'])
            self.assertEqual(result['best']['value'], 2)
            self.assertEqual(result['gap'], '')
            self.assertFalse(analyze(series(key, [2, invalid, 3]), cfg)['anomaly'])
        self.assertIn('范数为负', analyze(series('grad_norm', [-1]), {})['anomaly'])
        self.assertFalse(analyze(rows(dict(loss=1, message='nan')), {})['anomaly'])

    def test_spikes_and_constant_series(self):
        for key in ('loss', 'train/loss', 'grad_norm', 'gradNorm'):
            self.assertIn('突增', analyze(series(key, [1, 2, 1, 2, 1, 2, 1, 100]), {})['anomaly'])
            self.assertFalse(analyze(series(key, [1, 2, 100]), {})['anomaly'])
        self.assertIn('不变', analyze(series('train_loss', [.3]*8), {})['anomaly'])
        self.assertIn('为零', analyze(series('gradient_norm', [0]*8), {})['anomaly'])
        for key in ('lr', 'val_loss', 'loss_scale', 'max_grad_norm_limit', 'acc'):
            self.assertFalse(analyze(series(key, [.3]*8), {})['anomaly'])
        self.assertFalse(analyze(rows(*[dict(loss=1)]*8), {})['anomaly'])
        for key in ('best_loss', 'max_grad_norm', 'clip_grad_norm'):
            self.assertFalse(analyze(series(key, [1]*7 + [100]), {})['anomaly'])

    def test_separate_phases_do_not_trigger_spike(self):
        data = rows(*[dict(step=i, phase='train', loss=.01+i/1000) for i in range(9)],
                    dict(step=9, phase='val', loss=2))
        self.assertFalse(analyze(data, {})['anomaly'])

    def test_divergence_requires_five_aligned_pairs_and_no_test(self):
        data = rows(*[dict(epoch=i, train_acc=.5 + i/100, val_acc=.6 - i/100)
                      for i in (1, 4, 9, 12, 20)])
        self.assertIn('过拟合迹象', analyze(data, {})['anomaly'])
        self.assertFalse(analyze(data[:-1], {})['anomaly'])
        self.assertFalse(analyze(data, {'split': 'test'})['anomaly'])
        unpaired = rows(*[dict(epoch=i, train_acc=.6 + i/100, test_acc=.6 - i/100)
                          for i in range(8)])
        self.assertFalse(analyze(unpaired, {})['anomaly'])
        batch = rows(*[dict(epoch=1, step=i, train_acc=.6 + i/100, val_acc=.6 - i/100)
                       for i in range(8)])
        self.assertFalse(analyze(batch, {})['anomaly'])

    def test_stagnation_counts_observed_epochs_not_distance(self):
        cfg = dict(metric='val_acc')
        data = rows(*[dict(epoch=5*i, val_acc=.8 - i/100) for i in range(21)])
        self.assertFalse(analyze(data[:-1], cfg)['anomaly'])
        self.assertIn('20 个记录轮次', analyze(data, cfg)['anomaly'])
        self.assertFalse(analyze(data, dict(cfg, split='test'))['anomaly'])
        self.assertIn('持续上升', analyze(series('loss', [1, 1.1, 1.3, 1.4, 1.6]), {})['anomaly'])
        self.assertFalse(analyze(series('loss', [1, 1.1, 1.3, 1.2, 1.6]), {})['anomaly'])
