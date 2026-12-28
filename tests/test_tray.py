from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget

from desktop_pet.tray import Tray


class TrayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.app = SimpleNamespace(root=QWidget(), resource=Path, pet_hidden=False,
                                   pet_occluded=False, handle_tray=Mock())
        self.addCleanup(self.app.root.deleteLater)
        with patch.object(QSystemTrayIcon, 'show'):
            self.tray = Tray(self.app)
        self.addCleanup(self.tray.close)

    def test_menu_tracks_visibility_and_readable_startup_state(self):
        self.assertIn('隐藏', self.tray.toggle_action.text())
        self.app.pet_occluded = True
        with patch('desktop_pet.tray.platform_win.startup_enabled', return_value=None):
            self.tray.menu.aboutToShow.emit()
        self.assertFalse(self.tray.startup.isEnabled())
        self.assertIn('显示', self.tray.toggle_action.text())
        self.assertIn('显示', self.tray.icon.toolTip())
        with patch('desktop_pet.tray.platform_win.startup_enabled', return_value=True):
            self.tray.menu.aboutToShow.emit()
        self.assertTrue(self.tray.startup.isChecked())
        self.assertTrue(self.tray.startup.isEnabled())

    def test_menu_dispatches_immediately(self):
        for action in self.tray.menu.actions():
            if not action.isSeparator():
                action.trigger()
        self.assertEqual(self.app.handle_tray.call_args_list,
                         [call(name) for name in ('toggle', 'recall', 'hub', 'startup', 'exit')])

    def test_context_click_does_not_toggle_and_double_click_toggles_once(self):
        self.tray.icon.activated.emit(QSystemTrayIcon.Context)
        self.app.handle_tray.assert_not_called()
        with patch('desktop_pet.tray.time.monotonic', side_effect=[1, 1.1, 2]):
            self.tray.icon.activated.emit(QSystemTrayIcon.Trigger)
            self.tray.icon.activated.emit(QSystemTrayIcon.DoubleClick)
            self.app.handle_tray.assert_called_once_with('toggle')
            self.tray.icon.activated.emit(QSystemTrayIcon.Trigger)
        self.assertEqual(self.app.handle_tray.call_count, 2)
