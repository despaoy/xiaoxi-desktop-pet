import json
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from desktop_pet.services.research import Research
from desktop_pet.services.training_ai import candidate, generate, prompt

CONFIG = '{"format":"jsonl","metric":"val_acc","unit":"%","direction":"max","scale":100,"total":200,"note":"验证集准确率按百分数显示。"}'


class AssistantTests(unittest.TestCase):
    def test_contract(self):
        for snippet in ('', 'token="abc"', 'API_KEY = "example"', 'sk-1234567891234', 'x'*48001):
            with self.assertRaises(ValueError):
                prompt(snippet)
        for text in ['{"note":"仅保存了权重"}', '{"path":"abc"}', '{"metric":"x","scale":3}',
                     '{"metric":"x","remember":true}', '{"metric":"x","pattern":"invalid"}']:
            with self.assertRaises(ValueError):
                candidate(text)
        cfg, note = candidate(chr(96)*3+'json\n'+CONFIG+'\n'+chr(96)*3)
        self.assertEqual(cfg['metric'], 'val_acc')
        self.assertNotIn('note', cfg)

    @patch('http.client.HTTPSConnection')
    def test_request(self, connection):
        conn = connection.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({'choices':[{'message':{'content':CONFIG}}]})
        self.assertEqual(generate('print(val_acc)', 'test-key'), CONFIG)
        self.assertNotIn('test-key', conn.request.call_args.args[2])
        self.assertIn('print(val_acc)', conn.request.call_args.args[2])
        response.status = 401
        with self.assertRaisesRegex(ValueError,'密钥'):
            generate('print(val_acc)', 'test-key')

    def test_trial(self):
        service = Research(SimpleNamespace(store={}, smoke=True))
        path = Path(__file__).resolve().parents[1]/'examples/training/demo.jsonl'
        service.execute('research.watch', {'path':str(path)})

        def wait(key):
            for _ in range(250):
                service.tick(None)
                if key in service.jobs['log']:
                    return
                time.sleep(.01)
            self.fail(key)

        wait('sample')
        cfg, _ = candidate(CONFIG)
        service.execute('research.preview', dict(id='log', token='a'*32, config=cfg))
        wait('trial')
        job = service.snapshot()['jobs'][0]
        self.assertIn('85.1%', job['trial']['summary'])
        self.assertIn('epoch 120 ', job['trial']['summary'])
        self.assertNotEqual(job['config']['metric'], 'val_acc')
        service.close()

    def test_dialog(self):
        import test_training_settings as ui
        ui.TrainingSettingsTests.setUpClass()
        case = ui.TrainingSettingsTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        ed = case.editor()
        ed.ai.click()
        wizard = ed.assistant
        wizard.code.setPlainText('print(private_data)')
        wizard.output.setPlainText(CONFIG)
        wizard.test.click()
        msg = case.actions('research.preview')[-1]
        self.assertNotIn('private_data', str(msg))
        self.assertFalse(wizard.use.isEnabled())
        case.job['trial'] = dict(token=msg['payload']['token'], summary='近期 81 条记录 · epoch 120 · step 12000  val_acc = 85.1%')
        case.snapshot([case.job])
        self.assertTrue(wizard.use.isEnabled())
        case.qt.processEvents()
        wizard.use.click()
        self.assertEqual(ed._config()['scale'], 100)
        self.assertEqual(ed._config()['metric'], 'val_acc')
        self.assertFalse(case.actions('research.configure'))
