"""Real plugin backends and native pages share one window and preserve drafts."""
from datetime import datetime
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from desktop_pet.app import App
from desktop_pet.actions import CATEGORIES


class UnifiedHomeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        try:
            self.app = App(self.directory.name, smoke=True)
        except tk.TclError as error:
            self.directory.cleanup()
            self.skipTest(str(error))
        self.app.notify = lambda *args, **kwargs: None
        self.errors = []
        self.app.root.report_callback_exception = lambda *args: self.errors.append(args)

    def tearDown(self):
        self.app.close()
        self.directory.cleanup()
        self.assertEqual(self.errors, [])

    def page(self, key):
        self.app.show_panel(key)
        self.app.root.update()
        return self.app.hub.detail_page

    def test_every_management_entrance_uses_the_same_home_and_has_no_full_page_link(self):
        for key in CATEGORIES:
            self.page(key)
            self.assertIs(self.app.panel, self.app.hub)
            self.assertIs(self.app.tabs[key].winfo_toplevel(), self.app.hub)
        self.assertEqual(set(self.app.hub._category_pages), set(CATEGORIES))
        self.app.show_usage_dashboard()
        self.assertIs(self.app.usage_dashboard.winfo_toplevel(), self.app.hub)
        def texts(parent):
            result = []
            for child in parent.winfo_children():
                if 'text' in child.keys():
                    result.append(str(child.cget('text')))
                result.extend(texts(child))
            return result
        self.assertFalse(any('完整页面' in value for value in texts(self.app.hub)))

    def test_focus_state_is_shared_with_quick_actions(self):
        page = self.page('productivity')
        self.assertGreaterEqual(float(str(page.next_reminder.cget('wraplength'))),
                                page.side_card.body.winfo_width() - 12)
        page.minutes.set(45)
        page.focus()
        self.assertEqual(self.app.store.get('plugin.productivity.timer')['minutes'], 45)
        self.app.invoke_action('productivity.focus')
        self.assertTrue(self.app.store.get('plugin.productivity.timer')['paused'])
        page.focus()
        self.assertFalse(self.app.store.get('plugin.productivity.timer')['paused'])
        page.plugin.stop_focus()
        self.assertIsNone(self.app.store.get('plugin.productivity.timer'))

    def test_reminders_todos_and_unsubmitted_drafts_survive_category_switches(self):
        page = self.page('productivity')
        page.reminder_title.set('喝水')
        page.delay.set(15)
        page.repeat.set(True)
        page.add_reminder()
        self.assertEqual(self.app.store.get('plugin.productivity.reminders')[0]['interval'], 15)
        page.todo_title.set('完成界面检查')
        page.add_todo()
        key = self.app.store.get('plugin.productivity.todos')[0]['id']
        page.todo_tree.selection_set(key)
        page.toggle_todo()
        self.assertTrue(self.app.store.get('plugin.productivity.todos')[0]['done'])
        page.todo_title.set('未提交的草稿')
        self.page('shortcuts')
        self.assertIs(self.page('productivity'), page)
        self.assertEqual(page.todo_title.get(), '未提交的草稿')

    def test_shortcut_registry_and_usage_settings_remain_connected(self):
        page = self.page('shortcuts')
        page.plugin.add_item('测试目录', self.directory.name)
        item = page.plugin.items()[0]
        self.assertIn('shortcuts.item.' + item['id'], self.app.registry.items)
        self.assertEqual(page.tree_view.item(item['id'], 'values')[0], '测试目录')
        self.app.store.add_usage(datetime.now().date().isoformat(), 'chrome', 125)
        self.app.store.set('usage.view', 'all')
        usage = self.page('usage')
        usage.select_tab('manage')
        usage.tree_view.selection_set('chrome')
        with patch('tkinter.simpledialog.askinteger', return_value=30):
            usage.plugin.limit()
        self.assertEqual(self.app.store.get('plugin.usage.limits')['chrome'], 30)
        self.assertIn('30', usage.tree_view.item('chrome', 'values')[-1])

    def test_dialogue_edits_save_to_user_data_without_replacing_defaults(self):
        from desktop_pet.hub_backend import HubBackend
        backend = HubBackend(self.app)
        backend.execute('language.save', {'kind':'events', 'key':'click', 'lines':['一起慢慢做好今天的事情。']})
        saved = Path(self.directory.name) / 'language-zh-CN.json'
        self.assertTrue(saved.exists())
        self.assertIn('一起慢慢', saved.read_text(encoding='utf-8'))

    def test_migrated_png_setting_loads_and_resets_actual_image(self):
        from desktop_pet.hub_backend import HubBackend
        backend = HubBackend(self.app)
        self.app.live2d_mode = False
        image = tk.PhotoImage(master=self.app.root, width=200, height=200)
        image.put('#123456', to=(0, 0, 200, 200))
        path = Path(self.directory.name) / 'skin.png'
        image.write(str(path), format='png')
        backend.execute('settings.skin', {'path': str(path)})
        self.assertEqual(self.app.custom_image.width(), 100)
        self.assertEqual(self.app.store.get('skin_path'), str(path))
        backend.execute('settings.skin', {'path': None})
        self.assertIsNone(self.app.custom_image)
