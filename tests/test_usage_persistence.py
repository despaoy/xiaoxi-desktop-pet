"""Persistence transitions use private databases and no real desktop windows."""
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from desktop_pet.app import App
from desktop_pet.core.plugin_api import PluginContext
from desktop_pet.core.storage import Store
from desktop_pet.hub_backend import HubBackend


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.addCleanup(self.store.close)
        self.store.db.execute('PRAGMA busy_timeout=1')
        self.reader = sqlite3.connect(self.store.directory / 'companion.sqlite3')
        self.addCleanup(self.reader.close)
        self.app = Mock(store=self.store, closing=False, instance_listeners=[],
                        smoke=False, workbench=None, pet_x=17, pet_y=33)
        self.plugin = Mock(ctx=PluginContext(self.app, 'usage'), last_app='chrome')
        self.app.plugins.plugins = {'usage': self.plugin}
        self.store.add_usage_intervals('chrome', [('2026-01-01', 9, 7)], hourly=True, defer=True)

    def test_pause_persists_pending_and_is_retryable(self):
        hub = HubBackend(self.app)
        self.reader.execute('BEGIN IMMEDIATE')
        with self.assertRaises(sqlite3.OperationalError):
            hub.execute('usage.enabled', {'enabled': False})
        self.assertTrue(self.plugin.ctx.get('enabled', True))
        self.assertEqual(self.plugin.last_app, 'chrome')
        self.reader.rollback()
        hub.execute('usage.enabled', {'enabled': False})
        self.assertFalse(self.plugin.ctx.get('enabled'))
        self.assertIsNone(self.plugin.last_app)
        self.assertEqual(self.reader.execute('SELECT sum(seconds) FROM usage').fetchone()[0], 7)

    @patch('desktop_pet.app.QMessageBox.warning')
    def test_locked_close_then_retry(self, warning):
        self.reader.execute('BEGIN IMMEDIATE')
        with self.assertLogs(level='ERROR'):
            App.close(self.app)
        warning.assert_called_once()
        self.assertFalse(self.app.closing)
        self.app.tray.close.assert_not_called()
        self.app.scheduler.close.assert_not_called()
        self.app.qt.quit.assert_not_called()
        self.reader.rollback()
        App.close(self.app)
        self.app.qt.quit.assert_called_once()
        self.assertEqual(self.reader.execute('SELECT sum(seconds) FROM usage').fetchone()[0], 7)
        self.assertEqual(self.reader.execute("SELECT value FROM settings WHERE key='pet_position'").fetchone()[0],
                         '[17, 33]')

    @patch('desktop_pet.app.QMessageBox.warning')
    def test_os_quit_never_opens_dialog_or_reenters_quit(self, warning):
        self.reader.execute('BEGIN IMMEDIATE')
        with self.assertLogs(level='ERROR'):
            App.close(self.app, quitting=True)
        warning.assert_not_called()
        self.app.qt.quit.assert_not_called()
        self.app.root.deleteLater.assert_called_once()
