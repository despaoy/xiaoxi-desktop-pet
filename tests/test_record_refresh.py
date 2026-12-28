"""Refresh a real log repeatedly; format detection must survive rolling windows."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from desktop_pet.services.log_source import sample
from desktop_pet.services.research import _TERMINAL
from desktop_pet.services.training_records import decode


class RecordRefreshTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'metrics.log'
        self.previous = {}
        self.history = []

    def read(self, text, mode='a', fmt='auto'):
        with self.path.open(mode, encoding='utf8', newline='') as out:
            out.write(text)
        current = sample(self.path, previous=self.previous)
        self.assertNotIn('error', current)
        self.history, start = decode(current, dict(format=fmt, pattern=''), self.path,
                                     self.previous, self.history, _TERMINAL)
        current['window_run'] = start
        self.previous = current
        return self.history

    def test_last_text_line_has_metrics_and_status(self):
        rows = self.read('Epoch 1/100 loss=0.5\nEpoch 2/100 loss=0.4 Training finished\n')
        self.assertEqual(self.previous['terminal'], 'done')
        self.assertEqual(rows[-1]['epoch'], 2)
        self.assertEqual(rows[-1]['values']['loss'], .4)

    def test_json_status_splits_in_batch_and_incrementally(self):
        end = '{"epoch":1,"acc":0.9,"status":"done"}\n'
        start = '{"epoch":2,"acc":0.45}\n'
        for fmt in ('auto', 'jsonl'):
            for incremental in (True, False):
                with self.subTest(fmt=fmt, incremental=incremental):
                    self.history, self.previous = [], {}
                    if incremental:
                        self.read(end, 'w', fmt)
                        rows = self.read(end + start, 'a', fmt)
                    else:
                        rows = self.read(end + end + start, 'w', fmt)
                    self.assertEqual([r['run'] for r in rows], [1, 2])

    def test_auto_tables_keep_irregular_coordinates(self):
        for sep in (',', '\t', ';'):
            with self.subTest(separator=sep):
                self.read(f'epoch{sep}acc{sep}note\n1{sep}0.9{sep}first\n', 'w')
                rows = self.read(f'100{sep}0.91{sep}training failed in previous experiment\n')
                current = [r for r in rows if r['run'] == rows[-1]['run']]
                self.assertEqual([(r['epoch'], r['values']['acc']) for r in current],
                                 [(1, .9), (100, .91)])
                self.assertIsNone(self.previous['terminal'])

    def test_table_header_outside_sample_and_replaced(self):
        data = '4,0.3\n' * 12000
        first = self.read('epoch,loss\n' + data, 'w')[-1]
        self.assertGreater(self.previous['offset'], 0)
        self.assertEqual(first['values']['loss'], .3)
        new = self.read('epoch,score\n' + data + '5,0.8\n', 'w')[-1]
        self.assertGreater(new['run'], first['run'])
        self.assertNotIn('loss', new['fields'])
        self.assertEqual(new['values']['score'], .8)
        self.assertEqual(self.read('6,0.9\n')[-1]['values']['score'], .9)

    def test_clear_then_switch_to_console(self):
        self.read('step,acc\n22,0.7\n')
        self.assertEqual(self.read('', 'w'), [])
        row, = self.read('Epoch: [1/10] iter 3/8 loss=0.43\n')
        self.assertEqual((row['epoch'], row['step']), (1, 3))
        self.assertEqual(row['fields']['total_epochs'], 10)
        self.assertEqual(row['fields']['total_steps'], 8)
        self.assertNotIn('acc', row['values'])

    def test_text_terminal_survives_empty_lines_until_new_progress(self):
        self.read('Epoch 2/8 loss=0.5\n[INFO] Training finished\n')
        self.assertEqual(self.previous['terminal'], 'done')
        self.read('\n')
        self.assertEqual(self.previous['terminal'], 'done')
        old, new = self.read('Epoch 4/8 loss=0.41\n')
        self.assertGreater(new['run'], old['run'])
        self.assertIsNone(self.previous['terminal'])
        self.read('RuntimeError: CUDA out of memory\n')
        self.assertEqual(self.previous['terminal'], 'failed')

    def test_quoted_terminal_or_half_json_is_not_progress(self):
        self.read('{"epoch":1,"note":"training failed","loss":0.5}\n')
        self.assertIsNone(self.previous['terminal'])
        row, = self.read('{"epoch":5,"loss":0.1')
        self.assertEqual(row['epoch'], 1)
        self.assertEqual([r['epoch'] for r in self.read('}\n')], [1, 5])

    def test_manual_csv_in_log_file(self):
        self.read('version,quality\nabc,0.25\n', fmt='csv')
        first, second = self.read('def,0.82\n', fmt='csv')
        self.assertEqual([r['values']['quality'] for r in (first, second)], [.25, .82])
