import json
import unittest

from desktop_pet.services.log_parser import (
    parse_records, parser_names, register_parser, unregister_parser, validate_pattern,
)


def parse(text, **options):
    return parse_records(text.encode('utf-8'), **options)


class TrainingLogParserTests(unittest.TestCase):
    def test_common_progress_formats_and_numeric_precision(self):
        training, evaluation = parse(
            '\x1b[36mTRAIN\x1b[0m Epoch [1/20] Step: 23/57 loss=1.4e-03 lr=1E-4\n'
            'VAL Epoch: [3/20] mIoU: 84.35%, train/loss=-.5 checkpoint="my weights/03.pt"')
        self.assertEqual((training['epoch'], training['step'], training['phase']), (1, 23, 'train'))
        self.assertEqual(training['fields']['total_epochs'], 20)
        self.assertEqual(training['fields']['total_steps'], 57)
        self.assertEqual(training['fields']['lr'], 1e-4)
        self.assertEqual(training['fields']['loss'], .0014)
        self.assertEqual(evaluation['phase'], 'val')
        self.assertEqual(evaluation['fields']['mIoU'], 84.35)
        self.assertEqual(evaluation['fields']['train/loss'], -.5)
        self.assertEqual(evaluation['fields']['checkpoint'], 'my weights/03.pt')
        self.assertNotIn('\x1b', training['raw'])

    def test_console_variants(self):
        a, b, c = parse(
            'train: loss: 0.3 Epoch: [ 4][ 28/320] Acc@1 72.5 Acc@5 81.3\n'
            'Epoch[12/50] Step[30/600] learning rate: 2E-3 batch size=64\n'
            'Epoch: 2 / 3 Step: 1 / 200 训练损失：0.41 tokens_per_sec=320')
        self.assertEqual((a['epoch'], a['step'], a['fields']['loss'], a['fields']['Acc@1']),
                         (4, 28, 0.3, 72.5))
        self.assertEqual((b['epoch'], b['step'], b['fields']['learning rate']), (12, 30, .002))
        self.assertEqual(c['fields']['total_epochs'], 3)
        self.assertEqual(c['fields']['训练损失'], .41)
        self.assertEqual(c['fields']['tokens_per_sec'], 320)

    def test_first_partial_line_and_mixed_json(self):
        records = parse('loss=99\n{"epoch":2,"loss":.}\nepoch=3 val_loss=1\n'
                        '{"global_step":13,"metrics":{"a":1.2,"b":[4,5]}}', truncated=True)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]['epoch'], 3)
        self.assertEqual(records[0]['phase'], 'val')
        self.assertIsNone(records[1]['epoch'])
        self.assertEqual(records[1]['step'], 13)
        self.assertEqual(records[1]['fields']['metrics.b.1'], 5)
        self.assertEqual(records[1]['fields']['metrics.a'], 1.2)

    def test_json_document_and_arrays(self):
        rows = [{'epoch': 1.25, 'global_step': 30, 'run_id': '003', 'notes': 'warmup'},
                {'epoch': 3, 'step': 5, 'iteration': 100, 'run_id': '004', 'validation': True}]
        for obj in [rows, {'log_history': rows}]:
            a, b = parse(json.dumps(obj, indent=2), format='json')
            self.assertIsNone(a['epoch'])  # Don't round partial epochs into misleading groups.
            self.assertEqual((a['step'], a['run']), (30, '003'))
            self.assertEqual((b['epoch'], b['step'], b['run']), (3, 5, '004'))
            self.assertIs(b['fields']['validation'], True)

    def test_logical_rows_do_not_infer_missing_values(self):
        text = '{"epoch":120,"step":12000,"loss":0.2}\n{"epoch":120,"step":12000,"acc":88}\n' \
               '{"epoch":123,"step":12300,"loss":0.17}\n{"val_loss":0.14}\n{"partial":'
        rows = parse(text, format='jsonl')
        self.assertEqual(len(rows), 4)
        self.assertEqual([r['epoch'] for r in rows], [120, 120, 123, None])
        self.assertNotIn('acc', rows[2]['fields'])
        self.assertEqual(rows[0]['raw'], text.splitlines()[0])

    def test_csv_partial_sample_and_multiline(self):
        header = b'\xef\xbb\xbfepoch,step,custom_score,notes\r\n'
        body = b'1,3,1.2,"two, columns"\r\n5,9,1e-2,"two\nlines"\n6,12,'
        complete = parse_records(header + body, format='csv')
        self.assertEqual(complete, parse_records(b'partial\n' + body, truncated=True, header=header))
        self.assertEqual(len(complete), 2)
        self.assertEqual(complete[1]['fields']['notes'], 'two\nlines')
        self.assertEqual(complete[1]['fields']['custom_score'], 0.01)
        self.assertEqual(complete[0]['raw'], '1,3,1.2,"two, columns"')

    def test_tsv_and_semicolon(self):
        for delimiter in [';', '\t']:
            row, = parse('global_step|loss|train/mIoU\n134|0.1|0.87'.replace('|', delimiter))
            self.assertEqual(row['step'], 134)
            self.assertEqual(row['fields']['train/mIoU'], .87)
        last, = parse('epoch\tloss\tacc\n1\t0.1\t', format='tsv')
        self.assertEqual(last['fields']['acc'], '')
        with self.assertRaises(ValueError):
            parse('epoch,loss,loss\n1,2,3', format='csv')

    def test_custom_pattern_named_captures(self):
        pattern = r'round\[(?P<epoch>\d+)\] *Q=(?P<rmse>[\d.]+)(?: *(?P<note>\w+))?'
        validate_pattern(pattern)
        row, = parse('other text\nround[31] Q=0.32', format='regex', pattern=pattern)
        self.assertEqual(row['epoch'], 31)
        self.assertEqual(row['fields']['rmse'], .32)
        self.assertNotIn('note', row['fields'])
        for invalid in ['', 'no capture', '(?P<epoch>', '(?R)', '(*ANY)', 'x' * 513]:
            with self.assertRaises(ValueError):
                validate_pattern(invalid)
        with self.assertRaises(ValueError):
            parse('a' * 2048 + '!', format='regex', pattern=r'^(?P<loss>(a+)+)$')

    def test_plugin_registration_and_sanitization(self):
        register_parser('example', lambda line: {'step': 5, 'custom': .5} if line == 'ok' else None)
        self.addCleanup(unregister_parser, 'example')
        self.assertIn('example', parser_names())
        row, = parse('anything\nok', format='example')
        self.assertEqual(row['fields']['custom'], .5)
        self.assertEqual(row['step'], 5)
        for duplicate in ('example', 'jsonl', 'illegal name'):
            with self.assertRaises(ValueError):
                register_parser(duplicate, lambda line: None)
        unregister_parser('example')
        with self.assertRaises(ValueError):
            parse('anything', format='example')

    def test_redaction_and_safe_serialization(self):
        for text in ('{"epoch":1, "auth":{"api_key":"hide-me"}, "loss":NaN}',
                     'epoch=1 password=hide-me loss=0.1',
                     'epoch,access_token,loss\n1,hide-me,0.1',
                     'epoch=1 url=https://user:hide-me@host.com/path'):
            row, = parse(text)
            self.assertNotIn('hide-me', json.dumps(row, allow_nan=False))
            self.assertEqual(row['epoch'], 1)
        row, = parse('epoch=7 comment=' + 'x' * 6000)
        self.assertLessEqual(len(row['raw']), 4097)
        self.assertLessEqual(len(row['fields']['comment']), 512)
        with self.assertRaises(ValueError):
            parse_records(b'\x00random')
