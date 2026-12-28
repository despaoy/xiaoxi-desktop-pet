import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from desktop_pet.services.research import Research, read_gpu


class ResearchTests(unittest.TestCase):
    def setUp(self):
        app = Mock()
        app.store.get.return_value = False
        self.service = Research(app)
        self.addCleanup(self.service.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'train.log'

    def advance(self):
        svc = self.service
        if not svc._pending:
            svc._next['log'] = 0
            svc.tick(None)
        deadline = time.monotonic() + 3
        while svc._pending and time.monotonic() < deadline:
            time.sleep(.01)
            svc.tick(None)
        self.assertFalse(svc._pending)

    def test_only_explicit_telemetry_and_numeric_summary(self):
        svc = self.service
        svc.tick(None)
        self.assertFalse(svc._pending)
        self.path.write_text('private\nEpoch [1/20] Step: 23/57 loss=1.4e-03\nTraining finished', encoding='utf8')
        svc.execute('research.watch', {'path': str(self.path)})
        self.advance()
        self.assertEqual(svc.jobs['log']['log']['metrics'], dict(epoch='1/20', step='23/57', loss='0.0014'))
        self.assertEqual(svc.jobs['log']['log']['status'], 'done')
        svc.app.notify.assert_not_called()
        self.assertNotIn('private', json.dumps(svc.snapshot()))
        self.assertNotIn(self.path.parent.name, json.dumps(svc.snapshot()))
        with self.path.open('a') as file:
            file.write('\n{"global_step":42, "train_loss":0.41}\n')
        self.advance()
        self.assertIsNone(svc.jobs['log']['log']['status'])
        self.assertEqual(svc.jobs['log']['log']['metrics']['step'], '42')
        with self.path.open('a') as file:
            file.write('RuntimeError: CUDA out of memory')
        self.advance()
        self.advance()
        svc.app.notify.assert_called_once()
        self.assertEqual(svc.jobs['log']['log']['status'], 'failed')
        self.path.write_text('训练完成', encoding='utf8')
        self.advance()
        self.assertEqual(svc.app.notify.call_count, 2)
        self.assertEqual(svc.jobs['log']['log']['metrics'], {})
        svc.execute('research.stop', {})
        self.assertFalse(svc.snapshot()['jobs'])
        svc.app.store.set.assert_not_called()

    def test_local_paths_and_stale_reads(self):
        svc = self.service
        for bad in ['foo.log', str(self.path.with_suffix('.exe')), r'\\remote\share\file.log']:
            with self.assertRaises(ValueError):
                svc.execute('research.watch', {'path':bad})
        svc.execute('research.watch', {'path':str(self.path)})
        self.advance()
        self.assertIn('error', svc.snapshot()['jobs'][0]['log'])
        self.path.write_bytes(b'\0data')
        self.advance()
        self.assertIn('非文本', svc.snapshot()['jobs'][0]['log']['error'])
        svc.execute('research.stop', {})
        self.advance()
        self.assertFalse(svc.jobs)

    def test_gpu_metrics_and_disable(self):
        with patch.object(Path, 'is_file', return_value=True), patch('subprocess.run') as command:
            command.return_value.stdout = '0, GPU, 31, 1435, 8000, 52\n1, GPU2, 40, 1876, 8000, N/A'
            self.assertEqual(len(read_gpu()['devices']), 2)
            self.service.execute('research.gpu', {'enabled':True})
            self.advance()
            self.assertEqual(self.service.gpu['devices'][0]['temp'], '52')
            self.service.execute('research.gpu', {'enabled':False})
            self.assertEqual(self.service.snapshot()['gpu'], {})
        with patch.object(Path, 'is_file', return_value=False):
            self.assertIn('error', read_gpu())


class ResearchPanelTests(unittest.TestCase):
    def test_narrow_panel_and_switch(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from PySide6.QtWidgets import QApplication
            from desktop_pet.qt_hub.research_panel import ResearchPanel
        except ModuleNotFoundError:
            self.skipTest('Qt unavailable')
        app = QApplication.instance() or QApplication([])
        owner = Mock()
        owner.is_pending.return_value = False
        view = ResearchPanel(owner)
        job = dict(id='log', filename='demo.log', log={'metrics': {'epoch': '12', 'loss': '0.005'}})
        view.update_snapshot({'research': {'gpu_enabled': True, 'jobs': [job]}})
        owner.dispatch.assert_not_called()
        self.assertTrue(view.cards[0].stop.isEnabled())
        self.assertIn('0.005', view.cards[0].metrics.text())
        view.enabled.click()
        owner.dispatch.assert_called_once_with('research.gpu', {'enabled': False}, view.enabled)
        self.assertLess(view.minimumSizeHint().width(), 450)
        view.deleteLater()
        app.processEvents()
