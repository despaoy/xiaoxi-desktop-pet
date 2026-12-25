"""Menu logic plus real Tk integration (explicitly skipped without a display)."""
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from desktop_pet.actions import Action, ActionRegistry, CATEGORIES
from desktop_pet.action_usage import record_usage
from desktop_pet.menu import DARK, LIGHT, Card, ContextMenu, QuickButton, Row, clamp_position, avoid_rectangles, popup_anchor
from desktop_pet.storage import Store


class GeometryTests(unittest.TestCase):
    def test_live_qt_bounds_override_logical_saved_coordinates(self):
        app = SimpleNamespace(renderer_window_id=123, pet_x=1410, pet_y=605,
                              pet_width=350, pet_height=420)
        physical = ((2115, 907, 2640, 1537), (0, 0, 2880, 1560))
        with patch('desktop_pet.menu.native_window_bounds', return_value=physical) as bounds:
            self.assertEqual(popup_anchor(app), physical)
            bounds.assert_called_once_with(123)

    def test_popup_avoids_pet_at_all_screen_edges(self):
        for left, top in ((0, 0), (980, 0), (0, 500), (980, 500), (500, 300)):
            pet = (left, top, left + 300, top + 400)
            x, y = avoid_rectangles(left + 150, top + 100, 270, 440, 1280, 900, [pet])
            self.assertTrue(x + 270 <= pet[0] or x >= pet[2] or
                            y + 440 <= pet[1] or y >= pet[3], (pet, x, y))
            self.assertTrue(0 <= x <= 1010 and 0 <= y <= 460)

    def test_submenu_avoids_both_pet_and_parent(self):
        obstacles = [(800, 400, 1100, 850), (518, 400, 788, 840)]
        x, y = avoid_rectangles(782, 480, 230, 300, 1280, 900, obstacles)
        for l, t, r, b in obstacles:
            self.assertTrue(x + 230 <= l or x >= r or y + 300 <= t or y >= b)

    def test_edges_and_negative_positions_remain_inside_screen(self):
        for x, y in ((-300, -20), (1279, 899), (1200, 880), (0, 0), (300, 200)):
            px, py = clamp_position(x, y, 230, 340, 1280, 900)
            self.assertGreaterEqual(px, 0)
            self.assertGreaterEqual(py, 0)
            self.assertLessEqual(px + 230, 1280)
            self.assertLessEqual(py + 340, 900)

    def test_normal_position_preserved(self):
        self.assertEqual(clamp_position(100, 200, 230, 340, 1280, 900), (100, 200))

    def test_replacing_pending_hover_cancels_old_job(self):
        menu = object.__new__(ContextMenu)
        menu.submenu_job, menu.flyout, menu.active_anchor = 'old', None, None
        menu.after_cancel, menu.after = Mock(), Mock(return_value='new')
        anchor = Mock()
        menu.schedule_submenu(anchor)
        menu.after_cancel.assert_called_once_with('old')
        self.assertEqual(menu.submenu_job, 'new')

    def test_close_submenu_clears_anchor_and_pending_job(self):
        menu = object.__new__(ContextMenu)
        flyout = Mock()
        menu.submenu_job, menu.flyout, menu.active_anchor = 'pending', flyout, Mock()
        menu.after_cancel = Mock()
        menu.close_submenu()
        self.assertIsNone(menu.flyout)
        self.assertIsNone(menu.active_anchor)
        self.assertIsNone(menu.submenu_job)
        flyout.destroy.assert_called_once_with()

    def test_disabled_row_does_not_execute_or_close(self):
        row = object.__new__(Row)
        row.enabled = False
        row.menu, row.command = Mock(), Mock()
        self.assertIsNone(row._click())
        row.command.assert_not_called()
        row.menu.close.assert_not_called()

    def test_quick_button_uses_shared_invocation_once(self):
        button = object.__new__(QuickButton)
        app = Mock()
        button.menu, button.action = SimpleNamespace(app=app), SimpleNamespace(id='companion.idle')
        self.assertEqual(button._activate(), 'break')
        app.invoke_action.assert_called_once_with('companion.idle')

    def test_card_destroy_cancels_animation_jobs_once(self):
        card = object.__new__(Card)
        card._card_destroyed = False
        card.animation_jobs = ['fade1', 'fade2']
        card.after_cancel = Mock()
        with patch.object(tk.Toplevel, 'destroy') as destroy:
            card.destroy()
            card.destroy()
        self.assertEqual(card.after_cancel.call_count, 2)
        self.assertEqual(card.animation_jobs, [])
        destroy.assert_called_once_with()

    def test_keyboard_category_enters_first_enabled_submenu_row(self):
        row = object.__new__(Row)
        first, disabled = Mock(enabled=True), Mock(enabled=False)
        row.enabled, row.category = True, 'companion'
        row.menu = Mock(flyout=SimpleNamespace(action_rows=[disabled, first]))
        row._click(SimpleNamespace(keysym='Right'))
        first.focus_set.assert_called_once_with()
        disabled.focus_set.assert_not_called()

    def test_focus_inside_flyout_keeps_menu_open(self):
        menu = object.__new__(ContextMenu)
        menu.focus_job = 'pending'
        menu.winfo_exists = lambda: True
        menu.flyout = SimpleNamespace(master=None)
        menu.focus_get = lambda: SimpleNamespace(master=menu.flyout)
        menu.close = Mock()
        menu._check_focus()
        menu.close.assert_not_called()

    def test_focus_outside_menu_closes_it(self):
        menu = object.__new__(ContextMenu)
        menu.focus_job, menu.flyout = 'pending', None
        menu.winfo_exists, menu.focus_get, menu.close = lambda: True, lambda: None, Mock()
        menu._check_focus()
        menu.close.assert_called_once_with()


class MenuTkTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f'Real Tk menu needs a display: {exc}')
        self.root.withdraw()
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)
        self.app = SimpleNamespace(root=self.root, store=self.store,
            registry=ActionRegistry(), pet_hidden=False, focused=False,
            show_hub=Mock(), close=Mock(), toggle_pet_visibility=Mock(), context_popup=None)
        for key, category, label in (
            ('companion.idle', 'companion', '显示桌宠'),
            ('productivity.focus', 'productivity', '开始 25 分钟专注'),
            ('shortcuts.mute', 'shortcuts', '静音 / 恢复'),
            ('usage.today', 'usage', '今日排行')):
            self.app.registry.add(Action(key, category, label, Mock()))
        for index in range(12):
            self.app.registry.add(Action(f'companion.extra.{index}', 'companion', f'其他动作 {index}', Mock()))
        def invoke(key):
            if self.app.context_popup:
                self.app.context_popup.close()
            self.app.registry.invoke(key)
            record_usage(self.store, key)
        self.app.invoke_action = invoke

    def tearDown(self):
        if hasattr(self, 'store'):
            self.store.close()
            self.temp.cleanup()
            self.root.destroy()

    def open(self, x=100, y=100):
        menu = ContextMenu(self.app, x, y)
        self.app.context_popup = menu
        self.root.update()
        return menu

    def test_theme_on_open_is_shared_with_flyout_and_hover(self):
        for palette in (DARK, LIGHT):
            with patch('desktop_pet.menu.menu_palette', return_value=palette):
                menu = self.open()
            self.assertEqual(menu.body.cget('bg'), palette.card)
            self.assertEqual(menu.quick_buttons[0].cget('bg'), palette.card)
            menu.open_submenu(menu.category_rows['companion'])
            self.root.update()
            self.assertEqual(menu.flyout.body.cget('bg'), palette.card)
            row = menu.flyout.action_rows[0]
            row.set_hover(True)
            self.assertEqual(row.cget('bg'), palette.hover)
            row.set_hover(False)
            self.assertEqual(row.cget('bg'), palette.card)
            menu.close()

    def test_layout_and_all_submenu_actions_are_reachable(self):
        menu = self.open()
        self.assertEqual(set(menu.category_rows), set(CATEGORIES))
        self.assertEqual(len(menu.quick_buttons), 3)
        menu.open_submenu(menu.category_rows['companion'])
        self.root.update()
        self.assertEqual(len(menu.flyout.action_rows), len(self.app.registry.category('companion')))
        self.assertEqual(menu.flyout.action_rows[-1].text.cget('text'), '其他动作 11')
        def texts(widget):
            result = []
            if isinstance(widget, (tk.Label, tk.Button)):
                result.append(widget.cget('text'))
            for child in widget.winfo_children():
                result += texts(child)
            return result
        self.assertFalse(any('完整页面' in text for text in texts(menu.flyout)))

    def test_desktop_click_closes_even_with_stale_tk_focus(self):
        menu = self.open()
        observer = menu.pointer_observer
        menu.focus_get = lambda: menu
        observer.events.put((0, 0))
        menu.after_cancel(menu.pointer_job)
        menu._check_pointer()
        self.assertIsNone(self.app.context_popup)
        self.assertTrue(observer.stopped.is_set())
        self.assertFalse(menu.winfo_exists())

    def test_click_in_flyout_does_not_dismiss(self):
        menu = self.open()
        menu.open_submenu(menu.category_rows['companion'])
        self.root.update()
        menu.pointer_observer.events.put((menu.flyout.winfo_rootx() + 20,
                                         menu.flyout.winfo_rooty() + 20))
        menu.after_cancel(menu.pointer_job)
        menu._check_pointer()
        self.assertIs(self.app.context_popup, menu)

    def test_windows_observer_installs_and_stops(self):
        import os
        if os.name != 'nt':
            self.skipTest('Windows hook')
        menu = self.open()
        observer = menu.pointer_observer
        self.assertTrue(observer.ready.wait(2))
        self.assertIsNone(observer.error)
        menu.close()
        observer.thread.join(2)
        self.assertFalse(observer.thread.is_alive())

    def test_actual_text_boxes_and_portrait_at_multiple_tk_scales(self):
        original = self.root.tk.call('tk', 'scaling')
        self.app.registry.items['productivity.focus'].label = '继续休息'
        self.app.registry.items['companion.idle'].label = '显示桌宠'
        try:
            for scale in (1, 1.25, 1.5, 2):
                self.root.tk.call('tk', 'scaling', scale * 96 / 72)
                menu = self.open()
                for button in menu.quick_buttons:
                    text_items = [item for item in button.find_all() if button.type(item) == 'text']
                    self.assertEqual(len(text_items), 1)
                    self.assertEqual(button.itemcget(text_items[0], 'text').replace('\n', ''), button.label)
                    self.assertNotIn('…', button.label)
                    x1, _, x2, _ = button.bbox(text_items[0])
                    self.assertGreaterEqual(x1, 0)
                    self.assertLessEqual(x2, button.winfo_width())
                self.assertIsNotNone(menu.avatar_image)
                self.assertLessEqual(menu.avatar_image.width(), round(46*menu.scale))
                for row in menu.category_rows.values():
                    import tkinter.font as tkfont
                    font = tkfont.Font(font=row.text.cget('font'))
                    self.assertLessEqual(font.measure(row.text.cget('text')), row.text.winfo_width())
                menu.close()
        finally:
            self.root.tk.call('tk', 'scaling', original)

    def test_ranking_snapshot_stable_until_next_open(self):
        menu = self.open()
        ids = [a.id for a in menu.quick_actions]
        for _ in range(10):
            record_usage(self.store, 'usage.today')
        self.assertEqual([a.id for a in menu.quick_actions], ids)
        menu.close()
        menu = self.open()
        self.assertEqual(menu.quick_actions[0].id, 'usage.today')
        menu.quick_buttons[0]._activate()
        self.app.registry.items['usage.today'].callback.assert_called_once_with()
        self.assertIsNone(self.app.context_popup)

    def test_bottom_right_bounds_and_repeated_close_escape(self):
        for _ in range(3):
            menu = self.open(self.root.winfo_screenwidth()-2, self.root.winfo_screenheight()-2)
            self.assertLessEqual(menu.winfo_rootx() + menu.winfo_width(), self.root.winfo_screenwidth())
            self.assertLessEqual(menu.winfo_rooty() + menu.winfo_height(), self.root.winfo_screenheight())
            menu.open_submenu(menu.category_rows['companion'])
            self.root.update()
            self.assertGreaterEqual(menu.flyout.winfo_rootx(), 0)
            self.assertLessEqual(menu.flyout.winfo_rooty()+menu.flyout.winfo_height(), self.root.winfo_screenheight())
            menu.focus_force()
            menu.event_generate('<Escape>')
            self.root.update()
            self.assertIsNone(self.app.context_popup)

    def test_focus_leaving_flyout_closes_entire_menu(self):
        menu = self.open()
        menu.open_submenu(menu.category_rows['companion'])
        menu.flyout.action_rows[0].focus_force()
        self.root.update()
        other = tk.Toplevel(self.root)
        other.focus_force()
        self.root.after(180, self.root.quit)
        self.root.mainloop()
        self.assertIsNone(self.app.context_popup)
        other.destroy()

    def test_immediate_close_cancels_pending_fade_callbacks(self):
        errors = []
        self.root.report_callback_exception = lambda *args: errors.append(args)
        for _ in range(3):
            menu = ContextMenu(self.app, 10, 10)
            self.app.context_popup = menu
            menu.close()
        self.root.after(40, self.root.quit)
        self.root.mainloop()
        self.assertEqual(errors, [])

    def test_keyboard_and_menu_state(self):
        self.app.renderer = Mock(ready=True)
        menu = self.open()
        self.app.renderer.state.assert_called_once_with(menuOpen=True)
        menu.focus_force()
        menu.event_generate('<Down>')
        self.root.update()
        self.assertIs(menu.focus_get(), next(iter(menu.category_rows.values())))
        menu.event_generate('<Key-w>')
        self.root.update()
        self.app.renderer.state.assert_called_with(menuOpen=False)
        self.app.show_hub.assert_called_once_with('workbench')
        self.assertIsNone(self.app.context_popup)

    def test_home_callback_closes_then_opens_existing_home(self):
        menu = self.open()
        menu._open_home()
        self.app.show_hub.assert_called_once_with()
        self.assertIsNone(self.app.context_popup)


if __name__ == '__main__':
    unittest.main()
