import json
import os
from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from desktop_pet.services.presence import Presence


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.storage = {}
        self.usage = SimpleNamespace(last_app='chrome')
        self.app = SimpleNamespace(store=SimpleNamespace(get=self.storage.get, set=self.storage.__setitem__),
                                   plugins=SimpleNamespace(plugins={'usage': self.usage, 'companion': object()}),
                                   pet_hidden=False, motion_event=Mock())
        self.clock = 0
        self.service = Presence(self.app, lambda: self.clock)
        self.system = self.enterContext(patch('desktop_pet.services.presence.platform_win'))
        self.system.unlocked.return_value = True

    def tick(self, t, idle=0, hour=10):
        self.clock = t
        self.system.idle_seconds.return_value = idle
        self.service.tick(datetime(2026, 1, 2, hour))

    def test_stable_activity_and_disabled_statistics(self):
        self.usage.last_app = 'chrome'
        self.storage['plugin.usage.categories'] = {'chrome': 'dev'}
        self.tick(0)
        self.tick(6)
        self.app.motion_event.assert_not_called()
        self.tick(9)
        self.app.motion_event.assert_called_once_with('work')
        self.usage.last_app = 'steam'
        self.tick(15)
        self.tick(24)
        self.assertTrue(self.service.quiet)
        self.storage['plugin.usage.enabled'] = False
        with patch('desktop_pet.services.presence.apps.resolve_key') as lookup:
            self.tick(27)
            lookup.assert_not_called()
        self.assertFalse(self.service.quiet)
        self.system.foreground_app_info.assert_not_called()
        self.assertNotIn('steam', json.dumps(self.service.snapshot()))

    def test_night_transition(self):
        self.tick(0, hour=22)
        self.tick(3, hour=23)
        self.tick(6, hour=2)
        self.app.motion_event.assert_called_once_with('night')
        self.assertTrue(self.service.quiet)
        self.tick(9, hour=6)
        self.assertFalse(self.service.quiet)

    def test_return_once_and_never_after_hiding(self):
        self.tick(0, 305)
        self.tick(3, 1)
        self.tick(6, 1)
        self.app.motion_event.assert_called_once_with('return')
        self.tick(600, 520)
        self.app.pet_hidden = True
        self.tick(610)
        self.app.pet_hidden = False
        self.tick(615)
        self.app.motion_event.assert_called_once_with('return')

    def test_settings_round_trip_and_rejection(self):
        for value in [True, -1, '10', 20]:
            with self.assertRaises(ValueError):
                self.service.execute('presence.set', {'key': 'minutes', 'value': value})
        self.service.execute('presence.set', {'key': 'minutes', 'value': 15})
        self.assertEqual(Presence(self.app).options['minutes'], 15)
        self.tick(0, 600)
        self.tick(5)
        self.app.motion_event.assert_not_called()

    def test_custom_schedule(self):
        for key, value in [('start', 615), ('end', 720)]:
            self.service.execute('presence.set', {'key': key, 'value': value})
        self.tick(0)
        self.assertFalse(self.service.quiet)
        self.clock = 3
        self.service.tick(datetime(2026, 1, 2, 10, 15))
        self.assertTrue(self.service.quiet)
        self.assertIn('12:00', self.service.snapshot()['hint'])
        self.tick(6, hour=12)
        self.assertFalse(self.service.quiet)
        self.app.motion_event.assert_called_once_with('night')
        self.service.execute('presence.set', {'key': 'start', 'value': 720})
        self.assertTrue(self.service.quiet)
        self.service.execute('presence.set', {'key': 'daylight', 'value': False})
        self.assertFalse(self.service.quiet)

    def test_app_silence(self):
        from desktop_pet.apps import resolve_key
        app_id = resolve_key('chrome').id
        self.service.execute('presence.set', {'key': 'quiet_apps', 'value': [app_id]})
        self.tick(0, 305)
        self.tick(5)
        self.assertTrue(self.service.quiet)
        self.assertIn('静默', self.service.snapshot()['hint'])
        self.app.motion_event.assert_not_called()
        self.usage.last_app = None
        self.tick(10)
        self.tick(20)
        self.assertFalse(self.service.quiet)
        for key, value in [('start', 1440), ('end', True), ('quiet_apps', [1]), ('quiet_apps', ['a', 'a'])]:
            with self.assertRaises(ValueError):
                self.service.execute('presence.set', {'key': key, 'value': value})

    def test_panel(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        try:
            from PySide6.QtWidgets import QApplication
            from desktop_pet.qt_hub.presence_panel import PresencePanel
        except ModuleNotFoundError:
            self.skipTest('Qt unavailable')
        qt = QApplication.instance() or QApplication([])
        owner = Mock()
        owner.is_pending.return_value = False
        panel = PresencePanel(owner)
        panel.update_snapshot({'presence': self.service.snapshot()})
        owner.dispatch.assert_not_called()
        panel.controls['welcome'].click()
        owner.dispatch.assert_called_once_with('presence.set', {'key': 'welcome', 'value': False},
                                               panel.controls['welcome'])
        owner.reset_mock()
        panel.update_snapshot({'presence': self.service.snapshot(), 'usage': {'records': [{'id': 'test'}]}})
        panel.muted.click()
        owner.dispatch.assert_called_once_with('presence.set', {'key': 'quiet_apps', 'value': ['test']},
                                               panel.muted)
        panel.deleteLater()
        qt.processEvents()
