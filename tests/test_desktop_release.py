"""User-data isolation, smooth edges and actual resizable native windows."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import tkinter as tk
import unittest

from desktop_pet.paths import migrate_legacy_data
from desktop_pet.storage import Store
from desktop_pet.graphics import rounded_bitmap, Image
from desktop_pet.menu import Card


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
    def test_resizing_reflows_body_and_remembers_size(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.withdraw()
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            card = Card(SimpleNamespace(root=root, store=store), 680, native=True,
                        height=600, settings_key='test')
            try:
                tk.Label(card.body, text='清晰圆角与可缩放内容').pack()
                card.finish(20, 20)
                root.update()
                self.assertFalse(card.overrideredirect())
                card.geometry('820x640')
                root.update()
                self.assertEqual(card.body.winfo_width(), card.winfo_width())
                self.assertEqual(card.body.winfo_height(), card.winfo_height())
                card._save_size()
                self.assertEqual(store.get('window.test.size'), [820, 640])
                card.geometry('1100x700')
                root.update()
                self.assertEqual(card.body.winfo_width(), 1100)
                self.assertEqual(card.body.winfo_x(), 0)
            finally:
                card.destroy()
                root.destroy()
                store.close()
