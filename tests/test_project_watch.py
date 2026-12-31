from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication
from desktop_pet.project_dialog import ProjectDialog
from desktop_pet.services.project_watch import ProjectWatch, scan, verified
from desktop_pet.services.training_goals import validate_config


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = {}
        self.svc = Mock(jobs={})
        self.svc.app.store.get.side_effect = self.store.get
        self.svc.app.store.set.side_effect = self.store.__setitem__
        self.projects = self.svc.projects = ProjectWatch(self.svc)

    def test_scan_read_only_bounded(self):
        for name in ('train.py', 'args.json', 'config.yaml', 'events.out.tfevents.1', 'README.txt',
                     'requirements.txt', 'run.jsonl', 'stats.csv'):
            (self.root / name).write_text('raise AssertionError()')
        for inside in ('.git', 'venv', 'a/b/c/d/e'):
            folder = self.root / inside
            folder.mkdir(parents=True)
            (folder / 'private.log').touch()
        result = scan(self.root)
        self.assertTrue(result['partial'])
        self.assertEqual(result['entry'], ['train.py'])
        self.assertCountEqual(result['config'], ['args.json', 'config.yaml'])
        self.assertCountEqual([p.name for p in result['logs']], ['events.out.tfevents.1', 'run.jsonl', 'stats.csv'])
        for invalid in (self.root / '../other', Path('relative'), Path(self.root.anchor)):
            with self.assertRaises(ValueError):
                verified(invalid)
        with patch('desktop_pet.services.project_watch._link', return_value=True):
            with self.assertRaises(ValueError):
                scan(self.root)

    def poll(self):
        self.projects.due = 0
        self.projects.tick()
        deadline = time.monotonic()+3
        while self.projects.pending and time.monotonic() < deadline:
            time.sleep(.01)
            self.projects.tick()
        self.assertIsNone(self.projects.pending)

    def test_opt_in_no_eviction_or_reopen(self):
        (self.root / 'train00.log').touch()
        self.projects.tick()
        self.assertIsNone(self.projects.pending)
        with self.assertRaises(ValueError):
            self.projects.start(scan(self.root), '../*.log', {})
        self.projects.start(scan(self.root), 'train*.log', {'metric':'loss'})
        (self.root / 'train01.log').touch()
        (self.root / 'notes.log').touch()
        self.svc.jobs = {i: {'path':Path(str(i)), 'remote':''} for i in range(4)}
        self.poll()
        self.svc._add.assert_not_called()
        self.svc.jobs.clear()
        self.poll()
        self.poll()
        self.svc._add.assert_called_once_with(str(self.root / 'train01.log'), '', validate_config({'metric':'loss'}))
        self.projects.close()
        self.projects.tick()
        self.assertIsNone(self.projects.pending)

    def test_template_roundtrip(self):
        self.projects.save('分类', dict(metric='acc', remember=True))
        loaded = ProjectWatch(self.svc)
        self.assertEqual(loaded.templates['分类']['metric'], 'acc')
        self.assertFalse(loaded.templates['分类']['remember'])
        loaded.save('分类', None)
        self.assertFalse(ProjectWatch(self.svc).templates)

    def test_dialog_manual_auto_and_template(self):
        qt = QApplication.instance() or QApplication([])
        (self.root / 'train.log').touch()
        self.svc.jobs = {'log':dict(filename='train.log', config=validate_config(dict(
            metric='acc', target=75, unit='%', scale=100, remember=True, split='val')))}
        dialog = ProjectDialog(self.svc)
        self.addCleanup(dialog.close)
        dialog.read(str(self.root))
        deadline = time.monotonic()+3
        while not dialog.scan and time.monotonic() < deadline:
            time.sleep(.01)
            qt.processEvents()
        self.assertTrue(dialog.connect_log.isEnabled())
        dialog.templates.setCurrentIndex(1)
        dialog.name.setText('测试')
        dialog._save()
        self.assertEqual(dialog.name.text(), '测试')
        self.assertEqual(dialog._config()['target'], 75)
        self.assertFalse(dialog.grab().isNull())
        dialog.metric_input.setText('loss')
        self.assertIsNone(dialog._config()['target'])
        dialog.connect_log.click()
        self.svc.execute.assert_called_once_with('research.watch', dict(
            path=str(self.root / 'train.log'), config=validate_config(dict(metric='loss'))))
        dialog.start.click()
        self.assertEqual(self.projects.root, self.root)
        dialog.stop.click()
        self.assertIsNone(self.projects.root)
