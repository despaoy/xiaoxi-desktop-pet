"""Exercise multi-source snapshots and local-only controls without SSH."""
import os
from unittest import TestCase, SkipTest
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication
    from desktop_pet.qt_hub.research_panel import ResearchPanel, gpu_text
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith(('PySide6', 'shiboken6')):
        raise SkipTest('PySide6 unavailable') from exc
    raise


class ServerOverviewTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = Mock()
        self.owner.is_pending.return_value = False
        self.panel = ResearchPanel(self.owner)
        self.gpu = {'devices': [{'index': 'user', 'used': '512'}]}
        self.jobs = [dict(id=str(i), remote=host, filename='a.log', log=dict(gpu=self.gpu))
                     for i, host in enumerate(('Lab', 'lab', 'other', ''))]
        self.refresh()

    def refresh(self, **kwargs):
        self.panel.update_snapshot({'research': dict(jobs=self.jobs, **kwargs)})

    def tearDown(self):
        self.panel.deleteLater()
        self.qt.processEvents()

    def test_group_memory_and_actions(self):
        rows = self.panel.servers.rows
        self.assertEqual(set(rows), {'lab', 'other'})
        header, name, pause, status = rows['lab']
        self.assertIn('2 项', name.text())
        self.assertIn('512 MiB', status.text())
        self.assertIn('512 MiB', gpu_text(self.gpu))
        self.assertLess(self.panel.minimumSizeHint().width(), 450)
        header.layout().itemAt(1).widget().click()
        self.assertTrue(self.panel.remote.isChecked())
        self.assertEqual(self.panel.alias.text(), 'Lab')
        self.owner.dispatch.assert_not_called()
        pause.click()
        self.owner.dispatch.assert_called_once_with('research.pause', {'alias': 'lab', 'paused': True}, pause)
        for job in self.jobs[:2]:
            job.update(paused=True, log=dict(gpu=self.gpu, eta=15))
        self.refresh()
        self.assertIn('暂停', status.text())
        self.assertNotIn('剩余', self.panel.cards[0].status.text())
        pause.click()
        self.owner.dispatch.assert_called_with('research.pause', {'alias': 'lab', 'paused': False}, pause)
        self.jobs = []
        self.refresh()
        self.assertFalse(rows)
        self.assertTrue(self.panel.servers.isHidden())

    def test_no_stale_gpu_or_other_users(self):
        self.jobs[0]['log']['error'] = 'SSH'
        self.jobs[1]['log']['gpu'] = {'devices': [{'index': '0', 'used': '8312'}]}
        self.refresh()
        status = self.panel.servers.rows['lab'][-1].text()
        self.assertIn('失败', status)
        self.assertNotIn('MiB', status)

    def test_archive_commands(self):
        self.assertFalse(self.panel.archive.isChecked())
        self.panel.archive.click()
        self.owner.dispatch.assert_called_once_with('research.archive', {'enabled': True}, self.panel.archive)
        self.refresh(archive_enabled=True, archive_error='存储空间不足')
        self.assertIn('存储', self.panel.archive_error.text())
        self.panel.library.click()
        self.owner.dispatch.assert_called_with('research.library', {}, self.panel.library)

    def test_advanced_controls_remain_live_while_collapsed(self):
        self.refresh(receiving=True, templates=['baseline'], ingress_error='监听错误')
        panel = self.panel
        self.assertTrue(panel.advanced.isHidden())
        self.assertIn('接收中', panel.more.text())
        self.assertFalse(panel.archive_error.isHidden())
        panel.more.click()
        self.assertFalse(panel.advanced.isHidden())
        self.assertTrue(panel.listen.isChecked())
        self.assertFalse(panel.copy_token.isHidden())
        panel.more.click()
        panel.template.setCurrentIndex(1)
        self.refresh(receiving=True, templates=['baseline', 'other'])
        self.assertEqual(panel.template.currentData(), 'baseline')
        self.owner.dispatch.assert_not_called()
