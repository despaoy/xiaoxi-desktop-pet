import os
import tkinter as tk
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import tempfile
from desktop_pet import apps, platform_win
from desktop_pet.usage_views import resolve_screen_entries, screen_records
from desktop_pet.storage import Store
from desktop_pet.usage_dashboard import UsageDashboard


class UsageViewsTests(unittest.TestCase):
    def test_dashboard_switch_preserves_all_history_and_uses_current_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            try:
                day = datetime.now().date().isoformat()
                store.add_usage(day, 'chrome', 125)
                store.add_usage(day, 'steam', 600)
                scope = SimpleNamespace(value='all')
                scope.get = lambda: scope.value
                view = SimpleNamespace(app=SimpleNamespace(store=store), scope=scope,
                                       period=SimpleNamespace(get=lambda: '今天'))
                self.assertEqual({r.id for r in UsageDashboard._load(view)[0]}, {'chrome', 'steam'})
                scope.value = 'screen'
                with patch('desktop_pet.usage_dashboard.current_screen_entries', return_value=[apps.ENTRIES['chrome'], apps.ENTRIES['wechat']]):
                    self.assertEqual([(r.id, r.seconds) for r in UsageDashboard._load(view)[0]], [('chrome', 125), ('wechat', 0)])
                self.assertEqual(store.usage_total(day), 725)
            finally:
                store.close()

    def test_aliases_coalesce_and_self_and_system_helpers_are_removed(self):
        infos = [platform_win.ProcessInfo(1, 'C:/apps/chrome.exe', 'chrome.exe', 'Browser'),
                 platform_win.ProcessInfo(2, 'C:/apps/chrome_proxy.exe', 'chrome_proxy.exe', 'Browser 2'),
                 platform_win.ProcessInfo(3, 'C:/apps/XiaoXi.exe', 'XiaoXi.exe', '小汐'),
                 platform_win.ProcessInfo(4, 'C:/Windows/SearchHost.exe', 'SearchHost.exe', 'Search')]
        entries = resolve_screen_entries(infos, {'chrome': '娱乐'}, self_pids={3})
        self.assertEqual([(row.id, row.category) for row in entries], [('chrome', 'fun')])

    def test_open_apps_keep_recorded_seconds_and_new_apps_start_at_zero(self):
        records = [apps.UsageRecord('chrome', 'Google Chrome', 'browse', 125),
                   apps.UsageRecord('steam', 'Steam', 'fun', 600)]
        selected = screen_records(records, [apps.ENTRIES['chrome'], apps.ENTRIES['wechat']])
        self.assertEqual([(row.id, row.seconds) for row in selected], [('chrome', 125), ('wechat', 0)])
        self.assertEqual([(row.id, row.seconds) for row in records], [('chrome', 125), ('steam', 600)])

    @unittest.skipUnless(platform_win.IS_WINDOWS, 'Windows main-window enumeration')
    def test_minimizing_a_real_main_window_removes_it_from_screen_apps(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.title('Usage visibility regression')
        root.geometry('320x240+20+20')
        try:
            root.update()
            self.assertTrue(any(info.pid == os.getpid() for info in platform_win.visible_app_infos()))
            root.iconify()
            root.update()
            self.assertFalse(any(info.pid == os.getpid() for info in platform_win.visible_app_infos()))
        finally:
            root.destroy()
