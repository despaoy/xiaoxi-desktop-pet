from datetime import datetime, timedelta
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from desktop_pet.storage import Store
from desktop_pet.plugin_api import PluginContext, PluginManager
from desktop_pet.platform_win import ProcessInfo

BASE = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, BASE / 'plugins' / name / 'plugin.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CoreTests(unittest.TestCase):
    def setUp(self):
        test_root = BASE / 'data-tests'
        test_root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=test_root)
        self.store = Store(self.temp.name)
        self.notifications = []
        self.app = SimpleNamespace(store=self.store, actions=[], focused=False, notify=lambda *args:self.notifications.append(args))
        self.productivity = load('productivity').Plugin(PluginContext(self.app, 'productivity'))
        self.shortcuts = load('shortcuts').Plugin(PluginContext(self.app, 'shortcuts'))
        self.app.plugins = SimpleNamespace(plugins={'productivity':self.productivity})
        from desktop_pet.app import App
        from desktop_pet.services import NotificationService, AppState
        self.app.notifications = NotificationService(self.store, AppState(self.store))
        def collect():
            while self.app.notifications.queue:
                self.notifications.append(self.app.notifications.next())
        self.app.next_bubble = collect
        self.app.notify_batch = lambda *args: App.notify_batch(self.app, *args)

    def tearDown(self):
        self.store.close()
        assert Path(self.temp.name).resolve().is_relative_to((BASE/'data-tests').resolve())
        self.temp.cleanup()

    def test_usage_identity_uses_java_title_without_storing_title(self):
        module = load('usage')
        usage = module.Plugin(PluginContext(self.app, 'usage'))
        info = ProcessInfo(12345, 'C:/Java/bin/java.exe', 'java.exe',
                           'Minecraft 1.20.1 - Singleplayer')
        now = datetime.now()
        usage.last_app = None
        usage.last_mono = 100
        usage.last_wall = now - timedelta(seconds=1)
        with patch.object(module.time, 'monotonic', return_value=101), \
             patch.object(module.platform_win, 'unlocked', return_value=True), \
             patch.object(module.platform_win, 'idle_seconds', return_value=0), \
             patch.object(module.platform_win, 'foreground_app_info', return_value=info):
            usage.tick(now)
        with patch.object(module.time, 'monotonic', return_value=102), \
             patch.object(module.platform_win, 'unlocked', return_value=True), \
             patch.object(module.platform_win, 'idle_seconds', return_value=0), \
             patch.object(module.platform_win, 'foreground_app_info', return_value=info):
            usage.tick(now + timedelta(seconds=1))
        day = (now + timedelta(seconds=1)).date().isoformat()
        rows = self.store.usage(day)
        self.assertEqual(rows[0][0], 'minecraft')
        self.assertNotIn('Minecraft 1.20.1', str(self.store.get('plugin.usage.categories', {})))

    def test_usage_aggregates_and_survives_reopen(self):
        self.store.add_usage('2026-10-19', 'editor.exe', 4)
        self.store.add_usage('2026-10-19', 'editor.exe', 3)
        second = Store(self.temp.name)
        self.assertEqual(second.usage('2026-10-19'), [('editor.exe',7)])
        second.close()

    def test_paused_stats_skip_platform_and_history(self):
        module = load('usage')
        usage = module.Plugin(PluginContext(self.app, 'usage'))
        usage.ctx.set('enabled', False)
        usage.ctx.set('limits', {'chrome': 1})
        with patch.object(module.platform_win, 'unlocked') as probe, patch.object(self.store, 'usage_records') as records:
            usage.tick(datetime.now())
            probe.assert_not_called()
            records.assert_not_called()

    def test_limit_once_per_day_survives_restart_and_disable_clears_alias(self):
        module = load('usage')
        ctx = PluginContext(self.app, 'usage')
        ctx.set('limits', {'chrome.exe': 1})
        now = datetime.now()
        self.store.add_usage(now.date().isoformat(), 'chrome', 120)
        with patch.object(module.platform_win, 'unlocked', return_value=True), \
             patch.object(module.platform_win, 'idle_seconds', return_value=0), \
             patch.object(module.platform_win, 'foreground_app_info', return_value=None), \
             patch.object(module.platform_win, 'foreground_app', return_value=None):
            module.Plugin(ctx).tick(now)
            self.assertEqual(len(self.notifications), 1)
            usage = module.Plugin(ctx)
            with patch.object(self.store, 'usage_records') as records:
                usage.tick(now)
                records.assert_not_called()
            usage.set_limit('chrome', 0)
            self.assertFalse(usage._limits_by_id())
            usage.tick(now)
            self.assertEqual(len(self.notifications), 1)
            usage.set_limit('chrome', 2)
            usage.tick(now)
            self.assertEqual(len(self.notifications), 2)
            tomorrow = now + timedelta(days=1)
            self.store.add_usage(tomorrow.date().isoformat(), 'chrome', 123)
            usage.tick(tomorrow)
            self.assertEqual(len(self.notifications), 3)

    def test_limit_batch_retries_without_duplicates_after_disk_error(self):
        module = load('usage')
        ctx = PluginContext(self.app, 'usage')
        ctx.set('limits', {'app:cold-app': 1, 'chrome': 1})
        now = datetime.now()
        for key in ('app:cold-app', 'chrome'):
            self.store.add_usage(now.date().isoformat(), key, 90)
        usage = module.Plugin(ctx)
        with (patch.object(module.platform_win, 'unlocked', return_value=True),
              patch.object(module.platform_win, 'idle_seconds', return_value=0),
              patch.object(module.platform_win, 'foreground_app_info', return_value=None),
              patch.object(module.platform_win, 'foreground_app', return_value=None)):
            with patch.object(self.store, 'write_batch', side_effect=OSError('busy')):
                with self.assertRaises(OSError):
                    usage.tick(now)
            self.assertFalse(usage.alerted)
            self.assertFalse(self.notifications)
            self.assertFalse(self.app.notifications.history)
            usage.tick(now)
            module.Plugin(ctx).tick(now)
        self.assertEqual(len(self.notifications), 2)
        self.assertEqual(len(self.store.get('notification_history')), 2)
        self.assertEqual(ctx.get('limit_alerts')['apps'], ['app:cold-app', 'chrome'])

    def test_midnight_split(self):
        usage = load('usage')
        self.assertEqual(list(usage.split_interval(datetime(2026,10,19,23,59,59),datetime(2026,10,20,0,0,1))), [('2026-10-19',23,1),('2026-10-20',0,1)])

    def test_idle_and_suspend_not_counted(self):
        module = load('usage')
        usage = module.Plugin(PluginContext(self.app,'usage'))
        now = datetime.now()
        usage.last_app = 'editor.exe'
        usage.last_wall = now-timedelta(seconds=1)
        usage.last_mono = 100
        with patch.object(module.time,'monotonic',return_value=101), patch.object(module.platform_win,'unlocked',return_value=True), patch.object(module.platform_win,'idle_seconds',return_value=500):
            usage.tick(now)
        self.assertEqual(self.store.usage(now.date().isoformat()),[])
        usage.last_app = 'editor.exe'
        usage.last_mono = 100
        usage.last_wall = now-timedelta(hours=1)
        with patch.object(module.time,'monotonic',return_value=3700), patch.object(module.platform_win,'unlocked',return_value=True), patch.object(module.platform_win,'idle_seconds',return_value=0), patch.object(module.platform_win,'foreground_app',return_value='editor.exe'):
            usage.tick(now)
        self.assertEqual(self.store.usage(now.date().isoformat()),[])

    def test_hourly_and_chinese_duration(self):
        self.assertIn('已设置',self.productivity.command('每小时提醒我休息'))
        self.productivity.command('半小时后提醒我喝水')
        reminders = self.store.get('plugin.productivity.reminders')
        self.assertEqual(reminders[0]['interval'],60)
        self.assertAlmostEqual((datetime.fromisoformat(reminders[1]['due'])-datetime.now()).total_seconds(),1800,delta=2)

    def test_tomorrow_and_exact_clock_reminders(self):
        for command, hour, minute in [('明天9点提醒我开会', 9, 0),
                                      ('明天 09:15 提醒我喝水', 9, 15),
                                      ('明天14点半提醒我休息', 14, 30)]:
            self.assertIn('已设置', self.productivity.command(command))
            due = datetime.fromisoformat(self.productivity.ctx.get('reminders')[-1]['due'])
            self.assertEqual(due.date(), datetime.now().date() + timedelta(days=1))
            self.assertEqual((due.hour, due.minute, due.second, due.microsecond), (hour, minute, 0, 0))
        with self.assertRaises(ValueError):
            self.productivity.command('今天00:00提醒我已过期')
        with self.assertRaises(ValueError):
            self.productivity.command('明天25点提醒我开会')
        self.assertEqual(len(self.productivity.ctx.get('reminders')), 3)

    def test_missed_reminders_in_time_order_one_invalid_does_not_block_rest(self):
        now = datetime.now()
        rows = [{'id':str(i), 'due':due, 'title':str(i), 'done':False}
                for i, due in enumerate([now.isoformat(), 'bad', (now-timedelta(hours=5)).isoformat()])]
        self.productivity.ctx.set('reminders', rows)
        self.productivity.tick(now)
        self.productivity.tick(now)
        self.assertEqual([message[1] for message in self.notifications[:2]], ['2','0'])
        self.assertEqual(len(self.notifications), 3)
        self.assertTrue(self.productivity.ctx.get('reminders')[1]['paused'])
        self.assertEqual(len(self.store.get('notification_history')), 3)
        self.notifications[0][2][0][1]()
        self.assertEqual(self.productivity.ctx.get('reminders')[-1]['title'], '2')

    def test_failed_due_batch_keeps_schedule_and_history_retryable(self):
        self.productivity.add_reminder('会议', 1)
        now = datetime.now() + timedelta(hours=3)
        with patch.object(self.store, 'write_batch', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.productivity.tick(now)
        self.assertFalse(self.productivity.ctx.get('reminders')[0]['done'])
        self.assertFalse(self.notifications)
        self.assertFalse(self.app.notifications.history)
        self.productivity.tick(now)
        self.assertEqual(len(self.notifications), 1)

    def test_overdue_recurring_reminder_does_not_flood(self):
        self.productivity.add_reminder('水',1,1)
        now = datetime.now()+timedelta(days=2)
        self.productivity.tick(now)
        self.productivity.tick(now)
        self.assertEqual(len(self.notifications),1)
        rows = self.store.get('plugin.productivity.reminders')
        self.assertGreater(datetime.fromisoformat(rows[0]['due']),now)

    def test_one_shot_stays_done_after_restart(self):
        self.productivity.add_reminder('会议',1)
        now = datetime.now()+timedelta(minutes=2)
        self.productivity.tick(now)
        restarted = load('productivity').Plugin(PluginContext(self.app,'productivity'))
        restarted.tick(now)
        self.assertEqual(len(self.notifications),1)

    def test_duplicate_focus_rejected(self):
        self.productivity.start_focus(25)
        with self.assertRaises(ValueError):
            self.productivity.start_focus(25)

    def test_shortcut_creation_does_not_execute(self):
        with patch('desktop_pet.platform_win.open_target') as opener:
            self.shortcuts.command('添加快捷入口 工作文件夹 | C:\\Work')
            self.assertEqual(self.shortcuts.items()[0]['target'],'C:\\Work')
            opener.assert_not_called()

    def test_missing_scene_target_validated_before_launch(self):
        self.shortcuts.add_item('文档','C:\\Docs')
        with patch('desktop_pet.platform_win.open_target') as opener:
            with self.assertRaises(ValueError):
                self.shortcuts.launch({'kind':'场景','target':'文档, 已删除'})
            opener.assert_not_called()

    def test_transient_db_lock_retries_due_reminders_without_disabling_plugin(self):
        import sqlite3
        self.productivity.add_reminder('会议', 1)
        now = datetime.now() + timedelta(minutes=5)
        manager = PluginManager(self.app, BASE / 'plugins')
        manager.plugins['productivity'] = self.productivity
        manager.records.append({'id':'productivity', 'status':'运行中'})
        with patch('desktop_pet.plugin_api.time.monotonic', return_value=100) as clock:
            with patch.object(self.store, 'write_batch', side_effect=sqlite3.OperationalError('database is locked')):
                manager.call('tick', now)
            self.assertIn('重试', manager.records[0]['status'])
            clock.return_value = 103
            manager.call('tick', now)
            self.assertEqual(self.notifications, [])
            clock.return_value = 106
            manager.call('tick', now)
            manager.call('tick', now)
        self.assertEqual(manager.records[0]['status'], '运行中')
        self.assertEqual(len(self.notifications), 1)

    def test_plugin_failure_isolated(self):
        directory = Path(self.temp.name)/'plugins'
        for name, code in [('bad','raise RuntimeError("broken")'),('good','self.called=True')]:
            folder = directory/name
            folder.mkdir(parents=True)
            (folder/'plugin.json').write_text('{"id":"'+name+'","api_version":1}',encoding='utf-8')
            (folder/'plugin.py').write_text('class Plugin:\n def __init__(self,ctx): self.called=False\n def tick(self,now): '+code+'\n',encoding='utf-8')
        manager = PluginManager(self.app,directory)
        manager.load()
        manager.call('tick',datetime.now())
        self.assertNotIn('bad',manager.plugins)
        self.assertTrue(manager.plugins['good'].called)

    def test_disabled_plugin_never_imports(self):
        self.store.set('disabled_plugins',['shortcuts'])
        manager = PluginManager(self.app,BASE/'plugins')
        manager.load()
        self.assertNotIn('shortcuts',manager.plugins)
        self.assertIn('usage',manager.plugins)


class StartupTests(unittest.TestCase):
    def test_registry_denial_cannot_toggle_startup(self):
        from unittest.mock import Mock
        from desktop_pet import platform_win as win
        from desktop_pet.app import App
        reg = Mock()
        app = Mock()
        with (patch.object(win, 'IS_WINDOWS', True), patch.dict('sys.modules', {'winreg': reg}),
              patch('desktop_pet.app.messagebox.showerror') as error):
            reg.OpenKey.side_effect = FileNotFoundError()
            self.assertIs(win.startup_enabled(), False)
            reg.OpenKey.side_effect = PermissionError()
            self.assertIsNone(win.startup_enabled())
            App.handle_tray(app, 'startup')
            app.set_startup_enabled.assert_not_called()
            error.assert_called_once()


class HotkeyTests(unittest.TestCase):
    def test_modifiers_and_independent_registration(self):
        from unittest.mock import Mock
        from desktop_pet import platform_win as win
        with patch.object(win, 'IS_WINDOWS', False):
            key = win.Hotkey(True)
        user = Mock()
        user.RegisterHotKey.side_effect = [False, True, False, True, True]
        key.stop.set()
        with patch.object(win, 'user32', user, create=True):
            key._listen()
        self.assertFalse(key.registered)
        self.assertTrue(key.ready.is_set())
        self.assertEqual(key.favorite_registered, [0, 2, 3])
        self.assertEqual([c.args[2:] for c in user.RegisterHotKey.call_args_list],
                         [(0x4003, n) for n in (80, 49, 50, 51, 52)])
        self.assertEqual([c.args[1] for c in user.UnregisterHotKey.call_args_list],
                         [key.ID + k for k in (1, 3, 4)])

    def test_idle_polls_do_not_read_database_and_failures_do_not_stop_polling(self):
        from unittest.mock import Mock
        from desktop_pet.app import App
        app = Mock()
        app.hotkey.poll.return_value = False
        app.hotkey.poll_favorite.return_value = None
        for _ in range(100):
            App.poll_hotkey(app)
        app.favorite_ids.assert_not_called()
        app.hotkey.poll_favorite.return_value = 1
        app.favorite_ids.side_effect = [OSError('busy'), ['foo', 'bar']]
        with self.assertRaises(OSError):
            App.poll_hotkey(app)
        App.poll_hotkey(app)
        app.invoke_action.assert_called_once_with('bar')
        self.assertEqual(app.root.after.call_count, 102)


if __name__ == '__main__':
    unittest.main()
