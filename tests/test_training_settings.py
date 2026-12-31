"""Training integrations exercise the real Qt draft, including save acknowledgements."""
import os
from unittest import TestCase, SkipTest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QFileDialog
    from desktop_pet.qt_hub.window import HubWindow
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith(('PySide6', 'shiboken6')):
        raise SkipTest('PySide6 unavailable') from exc
    raise


class TrainingSettingsTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.messages = []
        self.hub = HubWindow(self.messages.append)
        self.hub.select_page('workbench')
        self.page = self.hub.page_widgets['workbench']
        self.job = dict(id='log', filename='a.log', config={}, log={}, keys=['Loss', 'val/F1'])
        self.other = dict(id='log2', remote='lab', filename='b.log', log={},
                          config=dict(name='分割', metric='val/F1', unit='%', scale=100),
                          goal=dict(metric='val/F1', value=0, epoch=8, unit='%', summary='距目标 1 个百分点'))
        self.snapshot([self.job, self.other])
        self.page.open_metric('research')
        self.panel = self.page.panels['research']

    def tearDown(self):
        for editor in self.panel._editors[:]:
            editor.reject()
        self.hub.watchdog.stop()
        self.hub.hide()
        self.hub.deleteLater()
        self.qt.processEvents()

    def snapshot(self, jobs):
        self.hub.apply_snapshot({'research': dict(jobs=jobs, desktop=True, formats=['my_parser'])})

    def actions(self, action):
        return [m for m in self.messages if m['action'] == action]

    def editor(self, key='log'):
        self.panel.open_settings(key)
        self.qt.processEvents()
        ed = self.panel._editors[-1]
        self.assertFalse(ed.grab().isNull())
        return ed

    def test_progress_and_details_follow_task(self):
        self.job['log'] = dict(percent=0, metrics={'epoch':'1/500'})
        self.job['analysis'] = dict(anomaly='loss 异常')
        self.snapshot([self.job, self.other])
        card = self.panel.cards[0]
        self.assertEqual(card.progress.value(), 0)
        self.assertFalse(card.progress.isHidden())
        self.assertIn('1 项需关注', self.panel.count.text())
        card.more.click()
        self.assertFalse(card.details.isHidden())
        self.snapshot([self.other])
        self.assertTrue(card.details.isHidden())
        self.assertTrue(card.progress.isHidden())
        self.assertFalse(card.warning.text())

    def test_sources_and_toggle(self):
        self.assertTrue(self.panel.desktop.isChecked())
        self.panel.desktop.click()
        self.assertEqual(self.actions('research.desktop')[-1]['payload'], {'enabled': False})
        self.snapshot([self.job])
        self.assertFalse(self.panel.desktop.isChecked())
        with patch.object(QFileDialog, 'getOpenFileName', return_value=('C:/exp/data.tsv', '')) as picker:
            self.panel.choose.click()
            self.assertIn('events.out.tfevents.', picker.call_args.args[-1])
        self.assertEqual(self.actions('research.watch')[-1]['payload'], {'path': 'C:/exp/data.tsv'})
        self.panel.alias.setText(' lab ')
        self.panel.path.setText(' /opt/a.csv ')
        self.panel.connect_button.click()
        self.assertEqual(self.actions('research.remote')[-1]['payload'], dict(alias='lab', path='/opt/a.csv'))

    def test_job_ownership_sparse_goal_and_pending_draft(self):
        card = self.panel.cards[1]
        self.assertIn('分割', card.file.text())
        self.assertIn('0%', card.goal.text())
        self.assertIn('E8', card.goal.text())
        ed = self.editor('log2')
        self.assertEqual(ed.metric_field.currentText(), 'val/F1')
        ed.target.setText('1.2e-4')
        ed.baseline.setText('0')
        ed.protocol.setText('test')
        ed.comparable.click()
        ed.remember.click()
        ed.alerts.click()
        self.snapshot([self.other])
        self.assertEqual(ed.target.text(), '1.2e-4')
        ed.save_button.click()
        msg = self.actions('research.configure')[-1]
        cfg = msg['payload']['config']
        self.assertEqual(msg['payload']['id'], 'log2')
        self.assertEqual([cfg[k] for k in ('target', 'baseline', 'protocol', 'comparable', 'remember', 'alerts', 'scale')],
                         [.00012, 0, 'test', True, True, False, 100])
        self.assertFalse(ed.save_button.isEnabled())
        self.hub.apply_result(dict(id=msg['id'], ok=True))
        self.assertFalse(self.panel._editors)

    def test_missing_or_invalid_fields_and_failed_save_keep_editor(self):
        ed = self.editor()
        ed.target.setText('NaN')
        ed.save_button.click()
        self.assertIn('有限', ed.error.text())
        ed.target.setText('0')
        ed.save_button.click()
        self.assertIn('主指标', ed.error.text())
        ed.metric_field.setCurrentText('custom_rmse')
        ed.direction.setCurrentIndex(ed.direction.findData('min'))
        ed.total.setText('-1')
        ed.save_button.click()
        self.assertIn('正整数', ed.error.text())
        self.assertFalse(self.actions('research.configure'))
        ed.total.setText('310')
        ed.parser.setCurrentIndex(ed.parser.findData('regex'))
        self.assertTrue(ed.pattern.isVisible())
        ed.pattern.setText('(?P<a>')
        ed.save_button.click()
        msg = self.actions('research.configure')[-1]
        self.assertEqual(msg['payload']['config']['pattern'], '(?P<a>')
        self.hub.apply_result(dict(id=msg['id'], ok=False, error='提取失败'))
        self.assertTrue(ed.isVisible())
        self.assertEqual(ed.error.text(), '提取失败')
        self.assertTrue(ed.save_button.isEnabled())

    def test_parser_plugin_and_manual_key(self):
        ed = self.editor()
        ed.parser.setCurrentIndex(ed.parser.findData('my_parser'))
        ed.metric_field.setCurrentText('unknown@k')
        ed.save_button.click()
        cfg = self.actions('research.configure')[-1]['payload']['config']
        self.assertEqual((cfg['format'], cfg['metric']), ('my_parser', 'unknown@k'))

    def test_late_sample_updates_fields_without_changing_draft(self):
        ed = self.editor()
        ed.metric_field.setCurrentText('draft')
        self.snapshot([dict(self.job, keys=['val/F1', 'PSNR'])])
        self.assertEqual(ed.metric_field.currentText(), 'draft')
        self.assertGreater(ed.metric_field.findText('PSNR'), 0)
        self.assertEqual(ed.metric_field.count(), 4)

    def test_jsonl_job_to_goal_and_persisted_settings(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        import time
        from desktop_pet.core.storage import Store
        from desktop_pet.services.research import Research

        with TemporaryDirectory() as directory:
            path = Path(directory) / 'run.jsonl'
            path.write_text('{"epoch":9,"val/F1":0.85}\n{"epoch":14,"loss":0.7}\n')
            store = Store(directory)
            service = Research(SimpleNamespace(store=store, smoke=True))
            try:
                service.execute('research.watch', {'path': str(path)})
                deadline = time.monotonic() + 3
                while service._pending and time.monotonic() < deadline:
                    time.sleep(.01)
                    service.tick(None)
                self.hub.apply_snapshot({'research': service.snapshot()})
                ed = self.editor()
                self.assertGreater(ed.metric_field.findText('val/F1'), 0)
                ed.metric_field.setCurrentText('val/F1')
                ed.target.setText('84')
                ed.scale.setCurrentIndex(ed.scale.findData(100))
                ed.unit.setText('%')
                ed.remember.click()
                ed.save_button.click()
                msg = self.actions('research.configure')[-1]
                service.execute(msg['action'], msg['payload'])
                self.hub.apply_result(dict(id=msg['id'], ok=True, snapshot={'research': service.snapshot()}))
                self.assertIn('85%', self.panel.cards[0].goal.text())
                self.assertIn('E9', self.panel.cards[0].goal.text())
                self.assertTrue(store.get('research.sources')[0]['config']['remember'])
            finally:
                service.close()
                store.close()

    def test_closed_job_dismisses_unsaved_editor(self):
        self.editor()
        self.snapshot([self.other])
        self.assertFalse(self.panel._editors)
        self.assertFalse(self.actions('research.configure'))

