"""User-data isolation, smooth edges and actual native menu layout."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import tkinter as tk
import unittest

from desktop_pet.paths import migrate_legacy_data
from desktop_pet.storage import Store
from desktop_pet.graphics import rounded_bitmap, Image
from desktop_pet.menu import Card, LIGHT


class RuntimeChecks(unittest.TestCase):
    def test_frozen_startup_anchors_children_but_preserves_data_path(self):
        from desktop_pet import app
        from unittest.mock import patch
        expected = Path('relative-data').resolve()
        with (patch.object(app.sys, 'frozen', True, create=True),
              patch.object(app.os, 'chdir') as change):
            self.assertEqual(app.prepare_runtime_directory('relative-data'), expected)
            change.assert_called_once_with(app.APP_HOME)


    def test_missing_plugins_or_duplicate_id_cannot_pass_preflight(self):
        from desktop_pet.diagnostics import plugin_manifests
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, 'Missing built-in plugins'):
                plugin_manifests(root)
            for key in ('usage', 'duplicate'):
                folder = root / 'plugins' / key
                folder.mkdir(parents=True)
                (folder / 'plugin.py').touch()
                (folder / 'plugin.json').write_text(json.dumps({'id': 'usage', 'api_version': 1}))
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                plugin_manifests(root)

    def test_installed_animations_match_declared_timing(self):
        from unittest.mock import patch
        from desktop_pet.diagnostics import check_assets
        from desktop_pet.services.motion import CLIPS
        root = Path(__file__).resolve().parents[1]
        report = check_assets(root)
        self.assertEqual(set(report), {'idle', *CLIPS})
        with patch.dict(CLIPS, {'nod': ('test', 1)}):
            with self.assertRaisesRegex(ValueError, 'duration mismatch'):
                check_assets(root)


class MonitorGeometryTests(unittest.TestCase):
    def test_drag_clamps_inside_secondary_work_area(self):
        from desktop_pet.windowing import clamp_to_work_area
        area = (-1920, -100, 0, 940)
        self.assertEqual(clamp_to_work_area(-1234, 50, 180, 250, area), (-1234, 50))
        self.assertEqual(clamp_to_work_area(-20, 880, 180, 250, area), (-180, 690))
        self.assertEqual(clamp_to_work_area(-2200, -500, 180, 250, area), (-1920, -100))

    def test_bubbles_stay_on_the_same_monitor_above_or_below(self):
        from desktop_pet.windowing import bubble_position
        area = (-1440, -80, 0, 780)
        self.assertEqual(bubble_position((-1400, -75, -1220, 185), area, 320, 165), (-1440, 188, True))
        self.assertEqual(bubble_position((-180, 520, 0, 780), area, 320, 165), (-320, 352, False))


class UpdaterLayoutTests(unittest.TestCase):
    def test_update_script_is_only_used_in_the_repository_build_layout(self):
        from desktop_pet.paths import repository_updater
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            updater = project/'update-desktop.ps1'
            updater.touch()
            self.assertIsNone(repository_updater(project/'Downloads'/'XiaoXi'))
            home = project/'dist'/'XiaoXi'
            self.assertIsNone(repository_updater(home))
            (project/'.git').mkdir()
            (project/'XiaoXi.spec').touch()
            self.assertEqual(repository_updater(home), updater.resolve())
            self.assertIsNone(repository_updater(project/'desktop'/'XiaoXi'))


class DataMigrationTests(unittest.TestCase):
    def test_backup_open_legacy_database_and_keep_original(self):
        with tempfile.TemporaryDirectory() as folder:
            old_path, new_path = Path(folder) / '旧版数据', Path(folder) / 'user-data'
            old = Store(old_path)
            try:
                old.set('sentinel', '保留我的提醒和统计')
                self.assertEqual(migrate_legacy_data(new_path, [old_path]), old_path)
                new = Store(new_path)
                self.assertEqual(new.get('sentinel'), old.get('sentinel'))
                new.close()
                self.assertTrue((old_path / 'companion.sqlite3').exists())
            finally:
                old.close()

    def test_update_does_not_replace_existing_user_records(self):
        with tempfile.TemporaryDirectory() as folder:
            old_path, new_path = Path(folder) / 'old', Path(folder) / 'new'
            for path, value in [(old_path, 'old'), (new_path, 'new')]:
                store = Store(path)
                store.set('sentinel', value)
                store.close()
            self.assertIsNone(migrate_legacy_data(new_path, [old_path]))
            store = Store(new_path)
            self.assertEqual(store.get('sentinel'), 'new')
            store.close()


class EdgeTests(unittest.TestCase):
    @unittest.skipIf(Image is None, 'Pillow needed for antialiasing')
    def test_round_edges_have_partial_alpha_and_solid_centres(self):
        image = rounded_bitmap(180, 48, 12, '#4F7668')
        alpha = image.getchannel('A')
        self.assertEqual(alpha.getpixel((90, 24)), 255)
        self.assertEqual(alpha.getpixel((0, 0)), 0)
        self.assertGreater(len({value for value in alpha.tobytes() if 0 < value < 255}), 8)


class NativeWindowTests(unittest.TestCase):
    def test_popup_sizes_body_and_keeps_it_inside_the_work_area(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        self.addCleanup(root.destroy)
        for width, inset in ((260, 10), (390, 15), (520, 20)):
            with self.subTest(width=width):
                card = Card(SimpleNamespace(root=root), width, inset=inset, radius=12, palette=LIGHT)
                try:
                    tk.Label(card.body, text='清晰圆角与可缩放内容').pack()
                    card.placement_area = (30, 50, 630, 380)
                    height = card.finish(620, 370, focus=False)
                    root.update()
                    self.assertTrue(card.overrideredirect())
                    self.assertEqual(card.body.winfo_width(), width - 2 * inset)
                    self.assertEqual(card.body.winfo_height(), height - 2 * inset)
                    self.assertEqual(card.body.winfo_x(), inset)
                    self.assertLessEqual(card.winfo_rootx() + width, 630)
                    self.assertLessEqual(card.winfo_rooty() + height, 380)
                finally:
                    card.destroy()
