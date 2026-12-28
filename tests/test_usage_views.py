import os
import subprocess
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch
import tempfile
from desktop_pet import apps, platform_win
from desktop_pet.usage_views import resolve_screen_entries, screen_records
from desktop_pet.storage import Store
from desktop_pet.hub_backend import HubBackend


class UsageViewsTests(unittest.TestCase):
    def test_dashboard_switch_preserves_all_history_and_uses_current_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            try:
                day = datetime.now().date().isoformat()
                store.add_usage(day, 'chrome', 125)
                store.add_usage(day, 'steam', 600)
                view = HubBackend(SimpleNamespace(store=store, plugins=SimpleNamespace(plugins={})))
                self.assertEqual({r['id'] for r in view._usage()['records']}, {'chrome', 'steam'})
                store.set('usage.view', 'screen')
                with patch('desktop_pet.hub_backend.current_screen_entries', return_value=[apps.ENTRIES['chrome'], apps.ENTRIES['wechat']]):
                    self.assertEqual([(r['id'], r['seconds']) for r in view._usage()['records']], [('chrome', 125), ('wechat', 0)])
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
        # The suite may already use an offscreen QApplication. Exercise a real
        # Windows HWND in a separate Qt process without changing its platform.
        probe = """
import os
from PySide6.QtWidgets import QApplication, QWidget
from desktop_pet.platform_win import visible_app_infos

qt = QApplication([])
window = QWidget()
window.setWindowTitle('Usage visibility regression')
window.setGeometry(20, 20, 320, 240)
for show in (window.show, window.showMinimized):
    show()
    qt.processEvents()
    print(any(info.pid == os.getpid() and info.title == window.windowTitle()
              for info in visible_app_infos()))
window.close()
"""
        result = subprocess.run([sys.executable, '-c', probe],
                                env=dict(os.environ, QT_QPA_PLATFORM='windows',
                                         PYTHONPATH=os.pathsep.join(sys.path)),
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ['True', 'False'])
