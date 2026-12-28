from datetime import datetime
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import test_core
from desktop_pet.actions import ActionRegistry
from desktop_pet.hub_backend import HubBackend
from desktop_pet.plugin_api import PluginContext
from desktop_pet.qt_hub_host import QtHubHost


class BackendTests(unittest.TestCase):
    tearDown = test_core.CoreTests.tearDown

    def setUp(self):
        test_core.CoreTests.setUp(self)
        self.app.registry = ActionRegistry()
        self.usage = test_core.load('usage').Plugin(PluginContext(self.app, 'usage'))
        self.app.plugins.plugins.update(shortcuts=self.shortcuts, usage=self.usage)
        self.backend = HubBackend(self.app)

    def test_exit_acknowledged_before_shutdown(self):
        self.app.scheduler = Mock()
        self.app.close = Mock()
        self.assertEqual(self.backend.execute('app.exit', {}), '正在退出')
        self.app.close.assert_not_called()
        self.app.scheduler.call_later.assert_called_once_with(100, self.app.close)

    def test_snapshot_plain_json_and_failed_stats_not_zero(self):
        import json
        self.app.plugins.records = [{'id': 'usage', 'status': 'running'}]
        self.app.favorite_ids = lambda: []
        self.app.pet_hidden = False
        self.app.history = [{'at': '10:00', 'title': 'test', 'body': 'hello'}]
        with patch('desktop_pet.platform_win.startup_enabled', return_value=False):
            data = self.backend.snapshot()
            self.assertEqual(json.loads(json.dumps(data)), data)
            self.assertIn('category_choices', data['usage'])
            with patch.object(self.store, 'usage_days', side_effect=OSError('disk')):
                failed = self.backend.snapshot()
            self.assertIsNone(failed['usage']['total'])
            self.assertIn('disk', failed['usage']['error'])

    def test_motion_preferences_are_independent_and_validated(self):
        self.backend.execute('settings.behavior', {'key':'responses','enabled':False})
        self.backend.execute('settings.frequency', {'value':'low'})
        with self.assertRaises(ValueError):
            self.backend.execute('settings.frequency', {'value':'unknown'})
        self.assertEqual(self.store.get('pet.behavior'), {'responses':False,'frequency':'low'})

    def test_old_timer_commands_cannot_modify_a_replacement_session(self):
        self.backend.execute('timer.start', {'timer_revision': 0, 'minutes': 25})
        old = self.productivity.timer.revision
        self.backend.execute('timer.stop', {'timer_revision': old})
        self.backend.execute('timer.break')
        current = self.productivity.timer.current
        for action in ['timer.pause', 'timer.stop', 'action.invoke']:
            with self.assertRaisesRegex(ValueError, '计时已发生变化'):
                self.backend.execute(action, {'timer_revision': old, 'id':'productivity.stop'})
        self.assertEqual(self.productivity.timer.current, current)

    def test_bad_schedule_can_be_repaired(self):
        self.productivity.ctx.set('reminders', [
            {'id':'bad', 'title':'会议', 'due':'bad-date', 'repeat':'daily', 'done':False}])
        self.productivity.tick(datetime.now())
        self.assertTrue(self.productivity.ctx.get('reminders')[0]['schedule_error'])
        with self.assertRaisesRegex(ValueError, '有效'):
            self.backend.execute('reminder.paused', {'id':'bad', 'paused':False})
        self.backend.execute('reminder.save', {'id':'bad','title':'会议','minutes':30})
        row = self.productivity.ctx.get('reminders')[0]
        self.assertFalse(row['paused'])
        self.assertNotIn('schedule_error', row)

    def test_todo_crud_completion_and_undo(self):
        self.backend.execute('todo.save', {'title': '喝水'})
        row = self.store.get('plugin.productivity.todos')[0]
        self.backend.execute('todo.toggle', {'id': row['id'], 'done': True})
        done = self.store.get('plugin.productivity.todos')[0]
        self.assertTrue(done['completed'])
        self.backend.execute('todo.toggle', {'id': row['id'], 'done': True})
        self.assertEqual(done['completed'], self.store.get('plugin.productivity.todos')[0]['completed'])
        self.backend.execute('todo.toggle', {'id': row['id'], 'done': False})
        self.assertIsNone(self.store.get('plugin.productivity.todos')[0]['completed'])
        self.backend.execute('todo.save', {'id': row['id'], 'title': '伸展'})
        self.backend.execute('todo.delete', {'id': row['id']})
        self.assertEqual(self.store.get('plugin.productivity.todos'), [])

    def test_repeat_snooze_preserves_schedule(self):
        self.backend.execute('reminder.save', {'title': '休息', 'minutes': 1, 'interval': 60})
        row = self.store.get('plugin.productivity.reminders')[0]
        self.backend.execute('reminder.snooze', {'id': row['id']})
        rows = self.store.get('plugin.productivity.reminders')
        self.assertEqual(rows[0], row)
        self.assertEqual(rows[1]['interval'], 0)
        self.assertAlmostEqual((datetime.fromisoformat(rows[1]['due']) - datetime.now()).total_seconds(), 300, delta=2)

    def test_calendar_reminder_pause_and_resume(self):
        self.backend.execute('reminder.save', {'title':'早安','minutes':30,'repeat':'daily'})
        row=self.store.get('plugin.productivity.reminders')[0]
        self.backend.execute('reminder.paused', {'id':row['id'],'paused':True})
        rows=self.store.get('plugin.productivity.reminders');rows[0]['due']='2020-01-01T09:30:00'
        self.store.set('plugin.productivity.reminders',rows)
        self.productivity.tick(datetime.now())
        self.assertEqual(self.store.get('plugin.productivity.reminders')[0]['due'],'2020-01-01T09:30:00')
        self.backend.execute('reminder.paused', {'id':row['id'],'paused':False})
        due=datetime.fromisoformat(self.store.get('plugin.productivity.reminders')[0]['due'])
        self.assertGreater(due,datetime.now());self.assertEqual((due.hour,due.minute),(9,30))

    def test_scene_rename_and_delete_preserve_stable_links(self):
        self.backend.execute('shortcut.save',{'name':'旧名','target':self.temp.name})
        entry=self.shortcuts.items()[0]
        self.backend.execute('shortcut.save',{'name':'工作','kind':'场景','target':'旧名'})
        scene=self.shortcuts.items()[1]
        self.backend.execute('shortcut.save',{'id':entry['id'],'name':'新名','target':self.temp.name})
        scene=self.shortcuts.items()[1]
        self.assertEqual(scene['target'],'新名');self.assertEqual(scene['entry_ids'],[entry['id']])
        with patch('desktop_pet.platform_win.open_target') as opened:
            self.backend.execute('shortcut.launch',{'id':scene['id']})
            opened.assert_called_once_with(self.temp.name)
        self.backend.execute('shortcut.delete',{'id':entry['id']})
        self.assertEqual(self.shortcuts.items()[0]['entry_ids'],[])
        with self.assertRaises(ValueError):self.backend.execute('shortcut.launch',{'id':scene['id']})

    def test_timer_intents_do_not_toggle_twice(self):
        self.backend.execute('timer.start', {'minutes': 25})
        for _ in range(2):
            self.backend.execute('timer.pause')
        self.assertTrue(self.productivity.timer.current['paused'])
        for _ in range(2):
            self.backend.execute('timer.resume')
        self.assertFalse(self.productivity.timer.current['paused'])
        self.backend.execute('timer.stop')
        self.assertIsNone(self.productivity.timer.current)

    def test_shortcut_save_does_not_launch_and_scene_is_validated(self):
        with patch('desktop_pet.platform_win.open_target') as opened:
            self.backend.execute('shortcut.save', {'name': '文档', 'target': self.temp.name})
            with self.assertRaises(ValueError):
                self.backend.execute('shortcut.save', {'name': '工作', 'target': '未知', 'kind': '场景'})
            self.backend.execute('shortcut.save', {'name': '工作', 'target': '文档', 'kind': '场景'})
            opened.assert_not_called()
            self.backend.execute('shortcut.launch', {'id': self.shortcuts.items()[1]['id']})
            opened.assert_called_once()

    def test_usage_category_limit_and_break(self):
        day = datetime.now().date().isoformat()
        self.store.add_usage(day, 'chrome.exe', 12)
        self.backend.execute('usage.category', {'id': 'chrome', 'category': '开发与工作'})
        self.assertEqual(self.store.get('plugin.usage.categories')['chrome'], 'dev')
        self.usage.alerted.add((day, 'chrome'))
        self.backend.execute('usage.limit', {'id': 'chrome', 'minutes': 20})
        self.assertNotIn((day, 'chrome'), self.usage.alerted)
        self.usage.continuous = 50
        self.backend.execute('usage.break', {'minutes': 0})
        self.assertEqual(self.usage.continuous, 0)
        with self.assertRaises(ValueError):
            self.backend.execute('usage.category', {'id': 'chrome', 'category': 'unknown'})

    def test_usage_scope_keeps_history_and_filters_every_summary(self):
        from desktop_pet import apps
        day = datetime.now().date().isoformat()
        self.store.add_usage(day, 'chrome', 120)
        self.store.add_usage(day, 'steam', 600)
        self.backend.execute('usage.scope', {'scope': 'screen'})
        with patch('desktop_pet.hub_backend.current_screen_entries', return_value=[apps.ENTRIES['chrome'], apps.ENTRIES['wechat']]):
            data = self.backend._usage()
        self.assertEqual(data['total'], 120)
        self.assertEqual(data['daily'][0]['seconds'], 120)
        self.assertEqual(sum(r['seconds'] for r in data['categories']), 120)
        self.assertEqual({r['id'] for r in data['records']}, {'chrome', 'wechat'})
        self.backend.execute('usage.scope', {'scope': 'all'})
        self.assertEqual(self.backend._usage()['total'], 720)
        self.assertEqual(self.store.usage_total(day), 720)
        with self.assertRaises(ValueError):
            self.backend.execute('usage.scope', {'scope': 'invalid'})

    def test_retired_panel_route_is_not_available(self):
        with self.assertRaises(ValueError):
            self.backend.execute('legacy.open', {'page': 'settings'})

    def test_retired_skin_commands_do_not_overwrite_user_data(self):
        self.store.set('skin_path', 'existing.png')
        for command in ('settings.skin', 'settings.accent'):
            with self.assertRaises(ValueError):
                self.backend.execute(command, {'path': None, 'color': '#123ABC'})
        self.assertEqual(self.store.get('skin_path'), 'existing.png')

    def _prepare_desktop_settings(self):
        self.app.plugins.records = []
        self.app.pet_hidden = False
        self.app.favorite_ids = lambda: []
        self.app.renderer = SimpleNamespace(ready=True, state=Mock())

    def test_desktop_options_are_allowlisted_and_forward_only_renderer_changes(self):
        self._prepare_desktop_settings()
        keys = ('snap', 'fullscreen', 'smooth', 'passthrough')
        expected = dict.fromkeys(keys, True)
        self.assertEqual(self.backend.snapshot()['settings']['desktop'], expected)
        for key in keys:
            self.app.renderer.state.reset_mock()
            self.backend.execute('settings.desktop', {'key': key, 'enabled': False})
            expected[key] = False
            self.assertEqual(self.backend.snapshot()['settings']['desktop'], expected)
            if key == 'fullscreen':
                self.app.renderer.state.assert_not_called()
            else:
                self.app.renderer.state.assert_called_once_with(**{key: False})
        for key, enabled in [('drag_mode', True), ('snap', 1), ([], True)]:
            with self.assertRaises(ValueError):
                self.backend.execute('settings.desktop', {'key': key, 'enabled': enabled})
        self.assertIsNone(self.store.get('pet.drag_mode'))
        self.assertFalse(self.store.get('pet.snap'))

    def test_drag_preferences_persist_and_reject_unknown_modes(self):
        self._prepare_desktop_settings()
        for mode in ('shift', 'locked', 'free'):
            self.backend.execute('settings.drag_mode', {'mode': mode})
            self.assertEqual(self.backend.snapshot()['settings']['drag_mode'], mode)
            self.app.renderer.state.assert_called_with(dragMode=mode)
        with self.assertRaises(ValueError):
            self.backend.execute('settings.drag_mode', {'mode': 'unknown'})
        self.assertEqual(self.store.get('pet.drag_mode'), 'free')

    def test_validation_no_arbitrary_mutation(self):
        for command, payload in [('store.set', {'key': 'x'}), ('timer.start', {'minutes': float('nan')}), ('timer.start', {'minutes': True}), ('todo.toggle', {'id': 'missing', 'done': True}), ('settings.favorites', {'ids': [{}]}), ('settings.behavior', {'key': '__dict__', 'enabled': True}), ('usage.range', {'days': True})]:
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.backend.execute(command, payload)
        self.assertIsNone(self.store.get('x'))

    def _prepare_resize(self, x, y):
        self.app.renderer_mode = True
        self.app.renderer_scale = .8
        self.app.pet_width, self.app.pet_height = 180, 250
        self.app.pet_x, self.app.pet_y = x, y
        self.app.renderer_size = lambda scale: (200, 300)

    def test_resizing_in_left_display_keeps_the_feet_anchored(self):
        self._prepare_resize(-700, -50)
        self.app.renderer = Mock()
        self.backend.execute('settings.scale', {'scale': 1.0})
        self.assertEqual(self.store.get('pet_position'), [-710, -97])
        self.app.renderer.resize.assert_called_once_with((200, 300), (-710, -97))

    def test_failed_scale_save_preserves_memory(self):
        self._prepare_resize(100, 100)
        with patch.object(self.store, 'write_batch', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.backend.execute('settings.scale', {'scale': 1.0})
        self.assertEqual(self.app.renderer_scale, .8)
        self.assertEqual((self.app.pet_width, self.app.pet_height), (180, 250))

    def test_system_errors_propagate_without_touching_os(self):
        test_core.load('shortcuts').Plugin(PluginContext(self.app, 'shortcuts'))
        with patch('desktop_pet.platform_win.system_action', side_effect=OSError('unsupported')) as action:
            with self.assertRaises(OSError):
                self.backend.execute('action.invoke', {'id': 'shortcuts.lock'})
            action.assert_called_once_with('lock')

    def test_self_pids_include_hub_not_external_apps(self):
        self.app.renderer = SimpleNamespace(widget=Mock())
        self.app.qt_hub_host = SimpleNamespace(process=SimpleNamespace(pid=2222))
        self.assertTrue({os.getpid(), 2222}.issubset(self.usage._self_pids()))
        self.assertNotIn(3333, self.usage._self_pids())


class HostTests(unittest.TestCase):
    def setUp(self):
        self.app = SimpleNamespace(scheduler=Mock(), qt_hub_editing=True)
        self.report_error = Mock()
        self.host = QtHubHost(self.app, self.report_error)
        self.host.backend = Mock()
        self.host.backend.execute.return_value = 'saved'

    def test_request_id_deduplicates_mutation(self):
        message = {'id': 'one', 'action': 'todo.save', 'payload': {'title': 'a'}}
        self.host.handle(message)
        self.host.handle(message)
        self.host.backend.execute.assert_called_once()
        self.assertEqual(self.host.outgoing.get(), self.host.outgoing.get())

    def test_context_editor_request_survives_hub_startup(self):
        self.host.show('focus',editor='reminder')
        self.host.refresh=Mock()
        self.host.handle({'event':'ready'})
        self.assertEqual(self.host.outgoing.get(),{'event':'show','page':'focus','editor':'reminder'})

    def test_errors_are_acknowledged_not_silent(self):
        self.host.backend.execute.side_effect = ValueError('invalid')
        self.host.handle({'id': 'x', 'action': 'bad'})
        response = self.host.outgoing.get()
        self.assertFalse(response['ok'])
        self.assertEqual(response['error'], 'invalid')

    def test_crash_reports_once(self):
        self.host.process = Mock()
        self.host.connection = Mock()
        self.host.connection.poll.return_value = False
        self.host.ready = True
        self.host.process.is_alive.return_value = False
        self.host.visible = True
        self.host.poll()
        self.report_error.assert_called_once()
        self.assertTrue(self.report_error.call_args.args[1])
        self.assertTrue(self.host.closed)
        self.assertFalse(self.app.qt_hub_editing)
        self.host.poll()
        self.report_error.assert_called_once()

    def test_action_errors_keep_sensitive_details_out_of_disk_log(self):
        detail = 'private-filename-and-link'
        self.host.backend.execute.side_effect = ValueError(detail)
        with self.assertLogs(level='ERROR') as log:
            self.host.handle({'id': 'x', 'action': 'bad', 'payload': {'path': detail}})
        self.assertEqual(self.host.outgoing.get()['error'], detail)
        self.assertNotIn(detail, str(log.output))
        self.assertIn('ValueError', str(log.output))

    def test_failed_snapshot_retries_at_most_once_per_second(self):
        self.host.ready = self.host.visible = True
        self.host.backend.snapshot.side_effect = OSError('database unavailable')
        with patch('desktop_pet.qt_hub_host.time.monotonic', side_effect=[0, .08, .99, 1.1]):
            for _ in range(4):
                self.host.refresh()
        self.assertEqual(self.host.backend.snapshot.call_count, 2)
        self.assertEqual(self.host.outgoing.qsize(), 1)
        self.assertFalse(self.host.outgoing.get_nowait()['ok'])
        self.host.backend.snapshot.side_effect = None
        self.host.backend.snapshot.return_value = {'version': 1}
        self.host.refresh(force=True)
        self.assertEqual(self.host.outgoing.get_nowait()['event'], 'snapshot')
        self.assertFalse(self.host.snapshot_failed)
        self.host.backend.snapshot.side_effect = OSError('disk')
        self.host.refresh(force=True)
        self.assertFalse(self.host.outgoing.get_nowait()['ok'])

    def test_minimized_suspends_reads_until_restore_without_losing_window(self):
        self.host.ready = self.host.visible = True
        self.host.app.qt_hub_editing = True
        self.host.handle({'event': 'minimized', 'value': True})
        self.assertTrue(self.host.visible)
        self.assertFalse(self.host.app.qt_hub_editing)
        self.host.refresh(force=True)
        self.host.backend.snapshot.assert_not_called()
        self.host.handle({'event': 'minimized', 'value': False})
        self.host.backend.snapshot.assert_called_once()
        self.host.handle({'event': 'minimized', 'value': True})
        self.host.hide()
        self.host.handle({'event': 'minimized', 'value': False})
        self.host.backend.snapshot.assert_called_once()

    def test_editing_only_acknowledges_without_database_refresh(self):
        self.host.ready = self.host.visible = True
        self.host.backend.execute.return_value = None
        self.host.handle({'action': 'window.editing', 'payload': {'editing': True}, 'id': 'focus'})
        self.assertTrue(self.host.outgoing.get_nowait()['ok'])
        self.host.backend.snapshot.assert_not_called()

    def test_writer_wakes_for_shutdown_and_cancels_pending_poll(self):
        import threading
        self.host.connection = Mock()
        self.host.job = pending = object()
        self.host.writer = threading.Thread(target=self.host._write_loop, daemon=True)
        self.host.writer.start()
        self.host.close()
        self.host.close()
        self.assertFalse(self.host.writer.is_alive())
        self.app.scheduler.cancel.assert_called_once_with(pending)

    def test_hidden_child_slows_polling_and_show_resumes(self):
        self.host.process = Mock()
        self.host.ready = True
        self.host.connection = Mock()
        self.host.connection.poll.return_value = False
        self.host.poll()
        self.app.scheduler.call_later.assert_called_once_with(250, self.host.poll)
        self.host.show()
        self.app.scheduler.cancel.assert_called_once()
        self.app.scheduler.call_later.assert_called_with(40, self.host.poll)

    def test_repeated_show_reuses_child_and_refresh_throttles(self):
        self.host.process = Mock()
        self.assertTrue(self.host.start())
        self.host.ready = self.host.visible = True
        self.host.refresh()
        self.host.refresh()
        self.host.backend.snapshot.assert_called_once()
        self.host.hide()
        self.host.refresh(force=True)
        self.host.backend.snapshot.assert_called_once()
        self.assertFalse(self.app.qt_hub_editing)

    def test_oversized_or_nonfinite_requests_rejected(self):
        for request in [{'id': 'x', 'payload': {'x': 'a'*65537}}, {'id': 'x', 'payload': {'x': float('nan')}}, {'id': None}]:
            with self.assertRaises(ValueError):
                self.host.handle(request)
        self.host.backend.execute.assert_not_called()
