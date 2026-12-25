"""Headless regressions for renderer policy and Python-to-renderer state."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from desktop_pet.app import App
from desktop_pet.companion import Dialogue
from plugins.companion.plugin import Plugin

BASE = Path(__file__).resolve().parent.parent


class BehaviorTests(unittest.TestCase):
    def test_hide_never_opens_home_and_close_never_unhides(self):
        app = App.__new__(App)
        app.pet_hidden = False
        app.leave = Mock()
        app.show_hub = Mock()
        app.root = Mock()
        app.click_job = 'queued'
        app.renderer = Mock()
        app.qt_hub_host = Mock(closed=False)
        app.hotkey = None
        app.toggle_pet_visibility()
        app.root.after_cancel.assert_called_once_with('queued')
        self.assertTrue(app.pet_hidden)
        app.renderer.state.assert_called_once_with(visible=False)
        app.close_hub()
        self.assertTrue(app.pet_hidden)
        app.handle_tray('recall')
        app.renderer.state.assert_called_with(recall=True)
        self.assertFalse(app.pet_hidden)
        app.show_hub.assert_not_called()

    def test_second_launch_and_explicit_home_are_independent(self):
        import queue
        app = App.__new__(App)
        app.root = Mock()
        app.show_requests = queue.Queue()
        app.set_pet_hidden = Mock()
        app.show_hub = Mock()
        app.show_requests.put('show')
        app.poll_show_requests()
        app.set_pet_hidden.assert_called_once_with(False)
        app.show_hub.assert_not_called()
        app.show_requests.put('home')
        app.poll_show_requests()
        app.show_hub.assert_called_once()

    def test_click_toggle_double_click_and_second_press_drag(self):
        app = App.__new__(App)
        app.root, app.store = Mock(), Mock()
        app.store.get.side_effect = lambda key, default: default
        app.invoke_action = Mock()
        app.qt_hub_host = host = Mock(visible=True, minimized=False, closed=False)
        app.pet_click()
        app.pet_press()
        app.pet_click()
        app.invoke_action.assert_called_once_with('companion.wave')
        host.hide.assert_not_called()
        app.pet_click()
        app.pet_press()
        app.cancel_pet_click()
        self.assertFalse(app.second_press)
        self.assertIsNone(app.click_job)
        app.single_pet_click()
        host.hide.assert_called_once()
        host.minimized = True
        app.single_pet_click()
        host.show.assert_called_once_with()

    def test_wheel_round_trip_and_bounds(self):
        app = App.__new__(App)
        app.root, app.store, app.renderer = Mock(), Mock(), Mock()
        app.leave = Mock()
        app.renderer_mode = True
        app.renderer_scale = .8
        app.pet_x, app.pet_y = -900, 210
        app.pet_width, app.pet_height = app.renderer_size(.8)
        for direction in ('grow','shrink') * 3:
            app.pet_shortcut(direction)
        self.assertEqual((app.pet_x,app.pet_y,app.renderer_scale),(-900,210,.8))
        app.renderer_scale = 1.25
        app.pet_shortcut('grow')
        self.assertEqual(app.renderer.resize.call_count,6)

    def test_hidden_renderer_ignores_late_mouse_input(self):
        app = App.__new__(App)
        app.pet_hidden = True
        app.renderer = Mock(ready=True)
        app.renderer.events.return_value = [{'event': k} for k in ('menu', 'hover', 'click', 'press', 'workbench', 'nod', 'grow')]
        app.root = Mock()
        app.menu, app.hover, app.pet_click = Mock(), Mock(), Mock()
        app.poll_renderer()
        for handler in (app.menu, app.hover, app.pet_click):
            handler.assert_not_called()

    @unittest.skipUnless(__import__('sys').platform == 'win32', 'Windows tray')
    def test_tray_double_click_toggles_once(self):
        from desktop_pet.tray import Tray
        from unittest.mock import patch
        tray = Tray.__new__(Tray)
        tray.last_toggle = float('-inf')
        tray.actions = Mock()
        with patch('desktop_pet.tray.time.monotonic', side_effect=[1, 1.1, 2]):
            tray.toggle(None, None)
            tray.toggle(None, None)
            tray.actions.put.assert_called_once_with('toggle')
            tray.toggle(None, None)
            self.assertEqual(tray.actions.put.call_count, 2)

    def test_login_uses_character_only(self):
        from desktop_pet.platform_win import startup_command
        self.assertNotIn('--background', startup_command())
        self.assertNotIn('--home', startup_command())
        self.assertIn('--background', startup_command(True))


    def test_background_first_action_starts_once_and_queues_clip(self):
        app = App.__new__(App)
        app.background = app.pet_hidden = app.renderer_mode = True
        app.renderer = None
        app.leave = Mock()
        app.cancel_pet_click = Mock()
        host = SimpleNamespace(ready=False, state=Mock())
        app.start_renderer = Mock(side_effect=lambda: setattr(app, 'renderer', host))
        ctx = SimpleNamespace(app=app, add_action=Mock())
        plugin = Plugin(ctx)
        self.assertTrue(ctx.add_action.call_args.kwargs['enabled']())
        app.set_pet_hidden(True)
        app.start_renderer.assert_not_called()
        plugin.play('wave')
        self.assertEqual(host.pending_clip, 'wave')
        self.assertFalse(app.background)
        app.set_pet_hidden(False)
        app.start_renderer.assert_called_once()
        app.set_pet_hidden(True)
        self.assertIsNone(host.pending_clip)


    @unittest.skipUnless(shutil.which('node'), 'Node.js is needed for pure renderer tests')
    def test_javascript_behavior_suite(self):
        result = subprocess.run(['node', '--test', str(BASE/'tests/js/webp-player.test.js')],
                                cwd=BASE, capture_output=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def app(self):
        app = App.__new__(App)
        data = {'dnd': True, 'companion.speech': False, 'pet.behavior': {'actions': False}}
        app.store = SimpleNamespace(get=lambda k, default=None: data.get(k, default))
        app.root = SimpleNamespace(focus_get=lambda: SimpleNamespace(winfo_class=lambda: 'TEntry'))
        app.state = SimpleNamespace(focused=False)
        app.pet_hidden = True
        app.renderer_scale = .8
        app.bubble = object()
        app.queue = []
        app.dialogue = SimpleNamespace(data={'actions': {'greeting': ['你好呀。']}})
        return app

    def test_context_includes_quiet_flags_but_no_input_text(self):
        app = self.app()
        state = app.renderer_context()
        self.assertTrue(state['editing'])
        self.assertTrue(state['dnd'])
        self.assertTrue(state['notificationBusy'])
        self.assertFalse(state['speechEnabled'])
        self.assertFalse(state['visible'])
        self.assertEqual(state['actionLines']['greeting'], ['你好呀。'])
        self.assertEqual(set(state), {'focused', 'preferences', 'scale', 'visible', 'dnd',
                                    'speechEnabled', 'notificationBusy', 'editing', 'actionLines'})
        app.root = SimpleNamespace(focus_get=lambda: None)
        app.bubble = None
        self.assertFalse(app.renderer_context()['editing'])
        self.assertFalse(app.renderer_context()['notificationBusy'])
        app.queue.append(('到时间了', '测试', None))
        self.assertTrue(app.renderer_context()['notificationBusy'])

    def test_explicit_actions_forward_current_preferences_before_playing(self):
        app = self.app()
        app.renderer = SimpleNamespace(ready=True, state=Mock())
        plugin = Plugin(SimpleNamespace(app=app, add_action=Mock()))
        app.set_pet_hidden = Mock()
        plugin.show_idle()
        app.set_pet_hidden.assert_called_once_with(False)
        actions = {call.kwargs['action_id']: call.args[1] for call in plugin.ctx.add_action.call_args_list}
        for name in ('idle', 'nod', 'wave', 'think'):
            actions['companion.' + name]()
            app.renderer.state.assert_called_with(clip=name)
        app.renderer.ready = False
        actions['companion.wave']()
        self.assertEqual(app.renderer.pending_clip, 'wave')

    def test_old_language_packs_remain_valid_and_action_lines_validate(self):
        data = json.loads((BASE/'assets/language/zh-CN.json').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'language.json'
            old = {k: v for k, v in data.items() if k != 'actions'}
            path.write_text(json.dumps(old), encoding='utf-8')
            self.assertIsNotNone(Dialogue(path).choose('greeting'))
            for invalid in [[], {'look': []}, {'look': '文字不是列表'}, {'look': ['x'*41]}]:
                data['actions'] = invalid
                path.write_text(json.dumps(data), encoding='utf-8')
                with self.assertRaises(ValueError):
                    Dialogue(path)

    def test_desktop_uses_idle_animation(self):
        page = (BASE/'assets/character/idle.html').read_text(encoding='utf8')
        spec = (BASE/'XiaoXi.spec').read_text(encoding='utf8')
        self.assertIn('idle-clean.webp', page)
        self.assertIn('idle-clean.webp', spec)
        self.assertNotIn('xiaoxi-aaba', spec)


if __name__ == '__main__':
    unittest.main()
