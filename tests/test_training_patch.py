"""A patch is a local Python template, never a model-provided program."""
import ast
import json
import os
import unittest
from unittest.mock import patch

from desktop_pet.services.training_ai import generate, prompt, recording_patch

CODE = """for epoch in range(args.epochs):
    scores = validate()
    print(scores["acc"], global_step, loss.item())
    torch.save(model, ckpt_path)
"""
FIELDS = dict(phase='val', epoch='epoch + 1', total_epochs='args.epochs', step='global_step',
              metrics={'val_acc': "scores['acc']", 'loss': 'loss'}, checkpoint='ckpt_path',
              note='验证结束后插入')
REPLY = json.dumps(FIELDS)


class PatchTests(unittest.TestCase):
    def test_template(self):
        snippet, note = recording_patch(REPLY, CODE)
        ast.parse(snippet)
        self.assertEqual(note, FIELDS['note'])
        self.assertIn("'epoch': int(epoch + 1)", snippet)
        self.assertIn("'checkpoint': str(ckpt_path)", snippet)
        self.assertIn("float(scores['acc'])", snippet)
        self.assertIn('allow_nan=False', snippet)
        self.assertIn('"xiaoxi.jsonl", "a"', snippet)
        self.assertNotIn('torch.save', snippet)

    def test_rejects_unverified_references_and_executable_output(self):
        for override in [dict(script='anything'), dict(epoch='unknown'), dict(step='global'),
                         dict(step='global_step + 99'), dict(metrics={'epoch':'loss'}),
                         dict(checkpoint='args.__dict__'), dict(metrics={'loss':'loss.item()'}),
                         dict(metrics={'loss':'loss\nprint(1)'}), dict(checkpoint='token'),
                         dict(note='x\ny'), dict(phase='foo')]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                recording_patch(json.dumps(FIELDS | override), CODE + '\nargs.__dict__\ntoken')
        with self.assertRaisesRegex(ValueError, '缺少步数'):
            recording_patch('{"note":"缺少步数"}', CODE)

    @patch('http.client.HTTPSConnection')
    def test_api_and_web_match(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({'choices':[{'message':{'content':REPLY}}]})
        self.assertEqual(generate(CODE, 'test-key', patch=True), REPLY)
        content = json.loads(conn.request.call_args.args[2])['messages'][0]['content']
        self.assertEqual(content, prompt(CODE, patch=True))
        self.assertIn('metrics', content)
        self.assertNotIn('test-key', content)
        with self.assertRaises(ValueError):
            prompt("password='bad'", patch=True)

    def test_dialog(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from PySide6.QtWidgets import QApplication, QWidget
        except ModuleNotFoundError as exc:
            self.skipTest(str(exc))
        from desktop_pet.qt_hub.training_assistant import Assistant
        qt = QApplication.instance() or QApplication([])
        self.qt = qt
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        wizard = Assistant(parent=parent)
        wizard.open()
        self.addCleanup(wizard.reject)
        wizard.code.setPlainText(CODE)
        wizard.output.setPlainText(REPLY)
        wizard.test.click()
        qt.processEvents()
        self.assertFalse(wizard.preview.isHidden())
        self.assertTrue(wizard.preview.isReadOnly())
        with patch('desktop_pet.qt_hub.training_assistant.QApplication') as app:
            wizard.use.click()
            app.clipboard.return_value.setText.assert_called_once_with(recording_patch(REPLY, CODE)[0])
        wizard.test.click()
        self.assertTrue(wizard.preview.isHidden())
        self.assertFalse(wizard.use.isEnabled())
        self.assertEqual(wizard.output.toPlainText(), REPLY)
        wizard.code.clear()
        self.assertFalse(wizard.output.toPlainText())
