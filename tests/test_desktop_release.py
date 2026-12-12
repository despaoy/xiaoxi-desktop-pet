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
from desktop_pet.actions import Action, ActionRegistry
from desktop_pet.hub import Hub
from desktop_pet.usage_dashboard import UsageDashboard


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


class ResponsiveContentTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.withdraw()
        self.directory = tempfile.TemporaryDirectory()
        self.store = Store(self.directory.name)
        registry = ActionRegistry()
        for index in range(7):
            registry.add(Action(f'action{index}', 'companion', f'测试互动 {index}', lambda: None))
        noop = lambda *args: None
        self.app = SimpleNamespace(root=self.root, store=self.store, registry=registry,
            pet_hidden=False, plugins=SimpleNamespace(plugins={}), favorite_ids=lambda: [],
            edit_favorites=noop, close_hub=noop, toggle_pet_visibility=noop,
            show_panel=noop, show_usage_dashboard=noop, invoke_action=noop)

    def tearDown(self):
        self.root.destroy()
        self.store.close()
        self.directory.cleanup()

    def resize(self, window, width, height):
        window.geometry(f'{width}x{height}+10+10')
        self.root.update()
        if isinstance(window, Hub):
            window._adapt_layout()
        else:
            window._draw()
        self.root.update_idletasks()

    def test_home_uses_full_width_and_reflows_without_losing_navigation(self):
        view = Hub(self.app)
        self.resize(view, 680, 700)
        first = view.today_modules[0]
        original_height = view.stats[0].winfo_height()
        self.assertEqual(view._today_columns, 1)
        self.resize(view, 1600, 900)
        self.assertEqual(view.body.winfo_width(), 1600)
        self.assertEqual(view._today_columns, 2)
        self.assertIs(view.today_modules[0], first)
        self.assertGreater(view.today_modules[1].winfo_x(), first.winfo_width())
        self.assertGreater(view.today_board.winfo_width(), 1300)
        self.assertGreater(view.stats[0].winfo_height(), original_height)
        view.select('companion')
        self.assertEqual(view.current, 'companion')
        self.assertGreater(len({row.grid_info()['column'] for row in view._category_rows.values()}), 1)
        self.resize(view, 680, 700)
        self.assertEqual({row.grid_info()['column'] for row in view._category_rows.values()}, {0})
        view.select('today')
        self.resize(view, 680, 700)
        self.assertEqual(view.stats[0].winfo_height(), original_height)

    def test_statistics_keep_labels_inside_window_at_both_sizes(self):
        from datetime import datetime
        self.store.set('usage.view', 'all')
        for name, seconds in [('chrome', 1800), ('vscode', 3600), ('steam', 1200), ('wechat', 600)]:
            self.store.add_usage(datetime.now().date().isoformat(), name, seconds)
        view = UsageDashboard(self.app)
        for width, height, wide in [(580, 600, False), (1600, 900, True), (580, 600, False)]:
            with self.subTest(width=width):
                self.resize(view, width, height)
                self.assertEqual(view.wide_layout, wide)
                self.assertEqual(view.body.winfo_width(), width)
                canvas = view.content_canvas
                texts = [item for item in canvas.find_all() if canvas.type(item) == 'text']
                self.assertLess(canvas.bbox(texts[0])[3], canvas.bbox(texts[1])[1])
                for item in canvas.find_all():
                    if canvas.type(item) == 'text':
                        left, _, right, _ = canvas.bbox(item)
                        self.assertGreaterEqual(left, 0, canvas.itemcget(item, 'text'))
                        self.assertLessEqual(right, canvas.winfo_width(), canvas.itemcget(item, 'text'))
