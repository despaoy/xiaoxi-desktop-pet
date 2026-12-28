import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_qt_hub
from desktop_pet.services.motion import MotionSchedule
from desktop_pet.services.workbench import Workbench


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        t = self.case = test_qt_hub.HubIntegrationTests()
        t.setUpClass()
        t.setUp()
        self.addCleanup(t.tearDown)
        self.plugin = SimpleNamespace(motion=MotionSchedule(), play=Mock())
        t.app.plugins.plugins['companion'] = self.plugin
        self.board = t.app.workbench = Workbench(t.app)
        self.addCleanup(self.board.close)
        t.window.apply_snapshot(t.backend.snapshot())
        self.page = t.window.page_widgets['workbench']

    def test_gesture_slots_are_opt_in_and_independent(self):
        rules = self.board.rules
        for key in ('pet_tap', 'pet_drop', 'pet_flick'):
            self.assertEqual(rules.bindings[key], '')
        rules.execute('rules.bind', {'event':'pet_drop', 'clip':'nod'})
        self.assertEqual(self.plugin.motion.events['pet_drop'], 'nod')
        self.assertEqual(self.plugin.motion.events['pet_flick'], '')
        rules.execute('rules.bind', {'event':'pet_drop', 'clip':''})
        self.assertEqual(self.plugin.motion.events['pet_drop'], '')

    def test_pages_and_persistence(self):
        t = self.case
        t.window.resize(680, 460)
        t.window.show()
        t.window.select_page('workbench')
        for i, key in enumerate(self.page.panels):
            self.page.tabs.button(i).click()
            t.qt.processEvents()
            self.assertTrue(self.page.panels[key].isVisible())
            self.assertEqual(t.window.scrolls['workbench'].horizontalScrollBar().maximum(), 0)
        from PySide6.QtWidgets import QLineEdit
        self.page.select(0)
        t.qt.processEvents()
        for field in self.page.panels['presence'].times.values():
            line = field.findChild(QLineEdit)
            self.assertGreater(line.width(), line.fontMetrics().horizontalAdvance('23:00'))
        self.page.select(2)
        panel = self.page.panels['rules']
        panel.boxes['wave'].click()
        t.flush()
        self.assertIn('wave', self.plugin.motion.weights)
        panel.event_combo.setCurrentIndex(panel.event_combo.findData('codex_done'))
        panel.bind(panel.action.findData('think'))
        t.flush()
        panel.preview.click()
        t.flush()
        self.plugin.play.assert_called_once_with('think')
        self.assertEqual(t.store.get('pet.motion_rules')['bindings']['codex_done'], 'think')

    def test_overview_routes_and_resets_filters(self):
        snapshot = self.case.backend.snapshot()
        codex = snapshot['codex']
        codex.update(enabled=True, counts={'waiting': 2})
        self.page.update_snapshot(snapshot)
        self.page.overview['codex'].click()
        self.assertEqual(self.page.key, 'codex')
        self.assertEqual(self.page.panels['codex'].filter.currentData(), 'waiting')
        codex.update(counts={})
        self.page.overview['codex'].click()
        self.assertEqual(self.page.panels['codex'].filter.currentData(), '')
        self.page.overview['research'].click()
        self.assertEqual(self.page.key, 'research')
        self.page.overview['report'].click()
        self.assertEqual(self.page.key, 'report')

    def test_research_condition_and_diagnostics(self):
        call = self.case.backend.execute
        event = 'research_done'
        call('rules.condition', dict(event=event, condition='work'))
        with self.assertRaises(ValueError):
            call('rules.condition', dict(event=event, condition='unknown'))
        motion = self.plugin.motion
        state = dict(visible=True, preferences={}, focused=False, dnd=False,
                     editing=False, notificationBusy=False, activity='neutral')
        self.assertIsNone(motion.decide(state, 0, True, event))
        self.assertIn('不匹配', motion.history[0][2])
        state['activity'] = 'work'
        self.assertEqual(motion.event_reason(event, state, 0, True), '')
        self.assertEqual(len(motion.history), 1)
        self.assertEqual(motion.decide(state, 0, True, event), 'wave')
        self.assertIn('冷却', motion.event_reason(event, state, 0, True))
        self.assertEqual(self.board.snapshot()['rules']['history'][0][1], event)

    def test_hidden_status_only_records_history(self):
        from desktop_pet.app import App
        from desktop_pet.services.notifications import NotificationService
        app = self.case.app
        app.notifications = NotificationService(app.store, SimpleNamespace(dnd=False))
        for app.pet_hidden, app.pet_occluded in ((True, False), (False, True)):
            App.notify(app, 'Codex', '已完成')
            App.notify(app, '训练监视', '已完成')
        self.assertEqual(len(app.notifications.history), 4)
        self.assertFalse(app.notifications.queue)

    def test_remove_and_validate(self):
        call = self.case.backend.execute
        key = 'custom_' + 'b'*32
        with patch.object(self.case.app.custom, 'clips', return_value={key: ('测试', 2500)}):
            call('rules.pool', dict(clip=key, enabled=True))
            call('rules.bind', dict(event='return', clip=key))
            self.assertEqual(self.plugin.motion.seconds[key], 2.5)
            self.assertIn(key, self.plugin.motion.weights)
        self.board.rules.sync()
        self.assertEqual(self.plugin.motion.events['return'], '')
        self.assertNotIn(key, self.plugin.motion.weights)
        with self.assertRaises(ValueError):
            call('rules.bind', dict(event='return', clip=key))
        with self.assertRaises(ValueError):
            call('rules.delay', dict(seconds=True))

    def test_suppression_and_one_transition(self):
        motion = self.plugin.motion
        state = dict(visible=True, preferences={}, focused=False, dnd=False,
                     editing=False, notificationBusy=False, ambient_quiet=True)
        self.case.backend.execute('rules.bind', dict(clip='think', event='night'))
        self.assertIsNone(motion.decide(state, 0, True, 'codex_done'))
        self.assertEqual(motion.decide(state, 0, True, 'night'), 'think')
        self.assertIsNone(motion.decide(state, 0, True))
        state['visible'] = False
        self.assertEqual(motion.decide(state, 0, True), 'idle')
        self.assertIsNone(motion.decide(state, 0, True, 'return'))
        self.assertTrue(motion.external_presence)
