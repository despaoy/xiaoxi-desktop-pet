import json
import unittest

from desktop_pet.services.log_parser import register_parser, unregister_parser
from desktop_pet.services.training_goals import evaluate, validate_config


def record(epoch, **values):
    return {'epoch': epoch, 'step': epoch * 100, 'values': values}


class ConfigTests(unittest.TestCase):
    def test_defaults_and_independence(self):
        config = validate_config({'name': ' Task A '})
        self.assertEqual(config['name'], 'Task A')
        self.assertEqual(config['scale'], 1)
        self.assertTrue(config['alerts'])
        self.assertFalse(config['remember'] or config['comparable'])
        self.assertEqual(validate_config({})['name'], '')

    def test_untrusted_payloads(self):
        for bad in [None, [], {'command': 1}, {'alerts': 1}, {'remember': 'false'}, {'comparable': []},
                    {'name': 'x'*65}, {'source': '\0'}, {'protocol': 3}, {'metric': ['accuracy']},
                    {'unit': 'x'*17}, {'format': 'shell'}, {'direction': 'maximize'}, {'scale': True},
                    {'scale': .01}, {'total': 0}, {'total': True}, {'total': 2**31},
                    {'metric': 'acc', 'target': float('nan')}, {'metric': 'acc', 'baseline': True},
                    {'metric': 'acc', 'baseline': float('inf')}, {'target': 0}, {'baseline': 0},
                    {'metric': 'custom', 'target': 3}, {'format': 'regex', 'pattern': '(.+)'}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_config(bad)

    def test_supported_formats(self):
        register_parser('test-generic', lambda line: {})
        self.addCleanup(unregister_parser, 'test-generic')
        for name in ('auto', 'text', 'json', 'jsonl', 'csv', 'tsv', 'tensorboard', 'test-generic'):
            self.assertEqual(validate_config({'format': name})['format'], name)
        validate_config({'format': 'regex', 'pattern': r'Acc=(?P<accuracy>\d+)'})


class GoalTests(unittest.TestCase):
    def test_sparsity_preserves_real_coordinates_and_prefers_validation(self):
        points = [record(100, train_acc=.88, best_acc=.92),
                  record(110, **{'val/accuracy': .851}),
                  record(125, train_acc=.89, val_loss=.018)]
        result = evaluate(points, validate_config({}))
        self.assertEqual((result['metric'], result['value'], result['epoch'], result['step']),
                         ('val/accuracy', .851, 110, 11000))
        self.assertIsNone(result['met'])
        absent = evaluate(points, validate_config({'metric': 'mIoU', 'target': 80}))
        self.assertIsNone(absent['value'])
        self.assertIsNone(absent['met'])
        self.assertIsNone(absent['epoch'])

    def test_phase_from_event_metadata(self):
        point = record(10, accuracy=.6)
        point['events'] = [dict(phase='val', fields=dict(accuracy=.6))]
        goal = evaluate([point, record(11, acc=.8)], {})
        self.assertEqual(goal['metric'], 'accuracy')

    def test_percentage_points_with_scaled_goal(self):
        cfg = validate_config(dict(metric='mIoU', unit='%', scale=100, baseline=84.2, target=86,
                                   source='B', protocol='A', comparable=True))
        goal = evaluate([record(5, mIoU=.851)], cfg)
        self.assertEqual(goal['value'], 85.1)
        self.assertEqual(goal['summary'], '距目标 0.9 个百分点 · 优于基线 0.9 个百分点')
        self.assertFalse(goal['met'])
        self.assertEqual((goal['source'], goal['protocol']), ('B', 'A'))
        cfg['target'] = 57
        self.assertTrue(evaluate([record(1, mIoU=.57)], cfg)['met'])

    def test_minimize_and_zero_baseline(self):
        cfg = validate_config(dict(metric='eval.RMSE', unit='m', baseline=.38, target=.32, comparable=True))
        goal = evaluate([record(6, **{'eval.RMSE': .347})], cfg)
        self.assertEqual(goal['direction'], 'min')
        self.assertEqual(goal['summary'], '距目标 0.027m · 优于基线 0.033m')
        cfg.update(baseline=0, target=0)
        zero = evaluate([record(7, **{'eval.RMSE': 0})], cfg)
        self.assertTrue(zero['met'])
        self.assertIn('持平', zero['summary'])

    def test_incompatible_protocol_and_custom_metric(self):
        cfg = validate_config(dict(metric='human_rating', baseline=98))
        goal = evaluate([record(42, human_rating=96)], cfg)
        self.assertIn('仅供参考', goal['summary'])
        self.assertEqual(goal['direction'], 'auto')
        cfg.update(direction='max', comparable=True, target=95)
        goal = evaluate([record(42, human_rating=96)], validate_config(cfg))
        self.assertTrue(goal['met'])
        self.assertIn('落后基线 2', goal['summary'])

    def test_no_false_automatic_key_or_nonfinite_output(self):
        self.assertEqual(evaluate([record(3, epoch_id=51, lr=.01, gpu=2)], {})['metric'], '')
        cfg = validate_config(dict(metric='Accuracy', target=90, scale=100))
        for value in (float('nan'), float('inf'), True, '90', 1e308, 10**400):
            result = evaluate([record(1, Accuracy=value)], cfg)
            self.assertIsNone(result['value'])
            self.assertIsNone(result['met'])
            json.dumps(result, allow_nan=False)

    def test_invalid_latest_reading_suspends_comparison(self):
        first = record(1, acc=.82)
        next_point = record(2, loss=.52)
        next_point['fields'] = {'acc': 'NaN'}
        cfg = validate_config(dict(metric='acc', scale=100.0, target=81))
        self.assertTrue(evaluate([first], cfg)['met'])
        self.assertIsNone(evaluate([first, next_point], cfg)['met'])

    def test_validation_loss_before_training_accuracy(self):
        self.assertEqual(evaluate([record(1, train_acc=.9, val_loss=.2)], {})['metric'], 'val_loss')
