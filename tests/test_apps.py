import tempfile
import unittest
from pathlib import Path

from desktop_pet import apps
from desktop_pet.platform_win import ProcessInfo
from desktop_pet.storage import Store


class AppIdentityTests(unittest.TestCase):
    def test_aliases_resolve_to_product_names(self):
        self.assertEqual(apps.resolve_key('chrome.exe').display, 'Google Chrome')
        self.assertEqual(apps.resolve_key('msedge.exe').display, 'Microsoft Edge')
        self.assertEqual(apps.resolve_key('Hades2.exe').display, 'Hades II')
        self.assertEqual(apps.resolve_key('steamwebhelper.exe').id, 'steam')
        self.assertEqual(apps.resolve_key('TRAE_CN-Setup-x64.tmp').id, 'trae-installer')

    def test_cold_dynamic_keys_keep_identity_and_allow_later_metadata(self):
        from unittest.mock import patch
        with patch.dict(apps.ENTRIES), patch.dict(apps.ALIASES):
            for key in ('app:rare-application', 'raw:rare_process.exe'):
                cold = apps.resolve_key(key, {key: '娱乐'})
                self.assertEqual(cold.id, key)
                self.assertEqual(cold.category, 'fun')
                self.assertNotIn(':', cold.display)
                self.assertEqual(apps.resolve_key('raw:' + key).id, key)
                self.assertNotIn(key, apps.ENTRIES)
            with patch.object(apps, 'metadata', return_value={'ProductName': 'Rare Application'}):
                live = apps.resolve_info(ProcessInfo(23, 'C:/apps/rare.exe', 'rare.exe', 'private'))
            self.assertEqual(live.id, 'app:rare-application')
            self.assertEqual(apps.resolve_key(live.id).display, 'Rare Application')

    def test_installer_and_shell_are_hidden(self):
        self.assertTrue(apps.resolve_key('TRAE_CN-Setup-x64.tmp').hidden)
        self.assertTrue(apps.resolve_key('PickerHost.exe').hidden)
        self.assertTrue(apps.resolve_key('ShellExperienceHost.exe').hidden)

    def test_java_title_is_used_only_transiently(self):
        info = ProcessInfo(10, 'C:/Java/bin/java.exe', 'java.exe',
                           'Minecraft 1.20.1 - Singleplayer')
        entry = apps.resolve_info(info)
        self.assertEqual(entry.id, 'minecraft')
        self.assertEqual(entry.display, 'Minecraft')
        unknown = apps.resolve_info(
            ProcessInfo(11, 'C:/Java/bin/java.exe', 'java.exe', 'Some Build Tool'))
        self.assertEqual(unknown.id, 'java')

    def test_self_process_is_excluded(self):
        info = ProcessInfo(99, 'C:/app/pythonw.exe', 'pythonw.exe', '小汐')
        entry = apps.resolve_info(info, self_pids={99})
        self.assertTrue(entry.self_process)
        self.assertTrue(entry.hidden)


class UsageGroupingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / 'data-tests')
        self.store = Store(self.temp.name)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_range_groups_each_day_and_resolves_keys_once_without_stale_overrides(self):
        from unittest.mock import patch
        days = ['2026-12-11', '2026-12-12', '2026-12-13']
        for day in days[::2]:
            for key in ('chrome', 'chrome.exe', 'PickerHost.exe', 'app:novel-editor'):
                self.store.add_usage(day, key, 10)
        queries = []
        self.store.db.set_trace_callback(queries.append)
        with patch.object(apps, 'resolve_key', wraps=apps.resolve_key) as resolve:
            results = self.store.usage_days(days)
        self.store.db.set_trace_callback(None)
        self.assertEqual(len([q for q in queries if 'FROM usage' in q]), 1)
        self.assertEqual(resolve.call_count, 4)
        self.assertEqual(list(results), days)
        self.assertEqual(results[days[1]], [])
        self.assertEqual(results[days[0]], results[days[2]])
        self.assertEqual([(r.id, r.seconds, r.variants) for r in results[days[0]]],
                         [('chrome', 20, 2), ('app:novel-editor', 10, 1)])
        self.store.set('plugin.usage.categories', {'app:novel-editor': '娱乐'})
        self.assertEqual(self.store.usage_days(days)[days[0]][1].category, 'fun')

    def test_failed_grouping_does_not_report_unfiltered_total(self):
        from unittest.mock import patch
        self.store.add_usage('2026-12-12', 'PickerHost.exe', 120)
        with patch.object(apps, 'resolve_key', side_effect=ValueError('invalid category')):
            with self.assertRaises(ValueError):
                self.store.usage_total('2026-12-12')

    def test_measured_hours_skip_old_totals_and_hidden_apps(self):
        day = '2026-10-19'
        self.store.add_usage(day, 'chrome', 400)
        self.assertEqual(self.store.usage_hours([day]), {})
        for key in ('chrome', 'PickerHost.exe'):
            self.store.add_usage_intervals(key, [(day, 9, 2), (day, 10, 1)], hourly=True)
        hours = self.store.usage_hours([day])[day]
        self.assertEqual(hours[9:11], [2, 1])
        self.assertEqual(sum(hours), 3)

    def test_interrupted_midnight_write_leaves_neither_half_committed(self):
        def intervals():
            yield '2026-12-11', 0.5
            raise OSError('interrupted')
        with self.assertRaises(OSError):
            self.store.add_usage_intervals('chrome', intervals())
        self.assertFalse(self.store.db.in_transaction)
        self.assertEqual(self.store.usage('2026-12-11'), [])

    def test_variants_and_canonical_rows_are_merged(self):
        day = '2026-10-22'
        self.store.add_usage(day, 'chrome.exe', 30)
        self.store.add_usage(day, 'chrome_proxy.exe', 20)
        self.store.add_usage(day, 'chrome', 10)
        rows = self.store.usage_records(day)
        chrome = next(row for row in rows if row.id == 'chrome')
        self.assertEqual(chrome.seconds, 60)
        self.assertEqual(chrome.variants, 3)
        self.assertEqual(chrome.display, 'Google Chrome')

    def test_hidden_rows_are_excluded_from_total(self):
        day = '2026-10-22'
        self.store.add_usage(day, 'chrome.exe', 60)
        self.store.add_usage(day, 'TRAE_CN-Setup-x64.tmp', 120)
        self.store.add_usage(day, 'PickerHost.exe', 60)
        visible = self.store.usage_records(day)
        self.assertEqual([row.id for row in visible], ['chrome'])
        self.assertEqual(self.store.usage_total(day), 60)
        all_rows = self.store.usage_records(day, include_hidden=True)
        self.assertEqual(len(all_rows), 3)

    def test_category_override_uses_stable_app_id(self):
        day = '2026-10-22'
        self.store.set('plugin.usage.categories', {'chrome': '娱乐'})
        self.store.add_usage(day, 'chrome.exe', 60)
        row = self.store.usage_records(day)[0]
        self.assertEqual(row.category, 'fun')
        self.assertEqual(row.label, '娱乐与游戏')


if __name__ == '__main__':
    unittest.main()
