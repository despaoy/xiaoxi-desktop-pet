"""Exercise locally inferred SDK templates against the shipped single-file tracker."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from desktop_pet.services.training_ai import infer_mapping, recording_patch
from sdk import xiaoxi

SOURCE = """for epoch in range(10):
    print(train_loss, val_acc, test_acc)
"""


class LocalConnectorTests(TestCase):
    def test_generated_sdk_writes_coordinates_and_phase(self):
        mapping = infer_mapping(SOURCE)
        self.assertEqual(json.loads(mapping)['metrics'], {'val_acc': 'val_acc'})
        snippet, _ = recording_patch(mapping, SOURCE, sdk=True)
        with TemporaryDirectory() as tmp, patch.dict('sys.modules', xiaoxi=xiaoxi):
            file = Path(tmp) / 'xiaoxi.jsonl'
            # Only execute the fixed template built from this test fixture.
            exec(snippet.replace('"xiaoxi.jsonl"', repr(str(file))), dict(epoch=4, val_acc=.9))
            row, final = map(json.loads, file.read_text('utf8').splitlines())
            self.assertEqual((row['phase'], row['epoch'], row['val_acc']), ('val', 5, .9))
            self.assertEqual(final['status'], 'done')
            self.assertEqual(row['run_id'], final['run_id'])

    def test_scope_and_unusable_code(self):
        mapping = json.loads(infer_mapping("print(global_step, val_scores['acc'], best_acc)"))
        self.assertEqual(mapping['step'], 'global_step')
        self.assertEqual(mapping['phase'], 'val')
        self.assertEqual(mapping['metrics'], {'acc': "val_scores['acc']"})
        for source in ('print(loss)', 'epoch = 1\ndef check(): print(loss)', 'for epoch in',
                       'print(epoch, best_acc)', 'secret = "pwd"\nprint(epoch, acc)'):
            with self.assertRaises(ValueError):
                infer_mapping(source)

    def test_draft_check_and_offline_preview(self):
        import test_training_settings as ui
        from desktop_pet.qt_hub.training_assistant import Assistant
        ui.TrainingSettingsTests.setUpClass()
        case = ui.TrainingSettingsTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        editor = case.editor()
        editor.metric_field.setCurrentText('val_acc')
        editor.check.click()
        msg = case.actions('research.preview')[-1]['payload']
        self.assertEqual(msg['config']['metric'], 'val_acc')
        case.job.update(log=dict(stale=True, age=610), trial=dict(token=msg['token'], summary='sample OK'))
        case.snapshot([case.job])
        self.assertIn('10 分钟', editor.health.text())
        self.assertIn('sample OK', editor.health.text())
        editor.metric_field.setCurrentText('rmse')
        self.assertNotIn('sample OK', editor.health.text())
        self.assertFalse(case.actions('research.configure'))
        wizard = Assistant(parent=editor)
        wizard.open()
        wizard.code.setPlainText(SOURCE)
        with patch('http.client.HTTPSConnection') as network:
            wizard.local.click()
            self.assertIn('Tracker(', wizard.preview.toPlainText())
            network.assert_not_called()
        wizard.reject()
