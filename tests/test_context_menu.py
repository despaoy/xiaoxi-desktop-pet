"""Exercise the real Qt popup, including keyboard, focus and high DPI rendering."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from desktop_pet.actions import Action, ActionRegistry, CATEGORIES
from desktop_pet.action_usage import record_usage
from desktop_pet.menu import DARK, LIGHT, Button, Card, ContextMenu, clamp_position, avoid_rectangles, popup_anchor
from desktop_pet.storage import Store


def render(widget, scale):
    image = QImage(round(widget.width()*scale), round(widget.height()*scale), QImage.Format_ARGB32)
    image.setDevicePixelRatio(scale)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        widget.render(painter, QPoint())
    return image


class GeometryTests(unittest.TestCase):
    def test_live_qt_bounds_override_logical_saved_coordinates(self):
        widget = Mock()
        widget.frameGeometry.return_value = QRect(-1800, 360, 260, 280)
        widget.screen().availableGeometry.return_value = QRect(-1920, 0, 1920, 1040)
        app = SimpleNamespace(renderer=SimpleNamespace(widget=widget), pet_x=0, pet_y=0)
        self.assertEqual(popup_anchor(app), ((-1800, 360, -1540, 640), (-1920, 0, 0, 1040)))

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


class MenuQtTests(unittest.TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        self.root = QWidget()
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
        if self.app.context_popup:
            self.app.context_popup.close()
        self.root.close()
        self.root.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)
        self.store.close()
        self.temp.cleanup()

    def open(self, x=100, y=100):
        menu = ContextMenu(self.app, x, y)
        self.app.context_popup = menu
        self.qt.processEvents()
        return menu

    def test_compact_focus_label_keeps_full_action_name(self):
        title = '开始 39 分钟专注'
        self.app.registry.items['productivity.focus'].label = title
        button = self.open().quick_buttons[0]
        self.assertEqual(button.text(), '专注39分')
        self.assertEqual(button.toolTip(), title)
        self.assertEqual(button.accessibleName(), title)

    def test_arc_defaults_and_vertical_flyout(self):
        self.app.registry.add(Action('companion.wave', 'companion', '挥手打招呼', Mock()))
        menu = self.open()
        self.assertEqual([a.id for a in menu.quick_actions],
                         ['productivity.focus', 'companion.wave', 'companion.idle'])
        for anchor in menu.rows:
            menu.open_submenu(anchor)
            self.qt.processEvents()
            rect = menu.flyout.frameGeometry()
            center = anchor.mapToGlobal(anchor.rect().center())
            self.assertTrue(rect.left() <= center.x() <= rect.right())
            self.assertFalse(rect.contains(center))
        menu.close()
        record_usage(self.store, 'shortcuts.mute')
        self.assertEqual(self.open().quick_actions[0].id, 'shortcuts.mute')

    def test_pointer_crossing_preserves_flyout_until_hover_settles(self):
        self.store.set('pet.smooth', False)
        menu = self.open()
        self.assertEqual(menu.windowOpacity(), 1)
        self.assertEqual(menu.fade.state(), menu.fade.State.Stopped)
        menu.open_submenu(menu.rows[0])
        flyout = menu.flyout
        menu.schedule_submenu(menu.rows[1])
        self.assertIs(menu.flyout, flyout)
        flyout.enterEvent(None)
        self.assertFalse(menu.hover.isActive())
        self.assertIs(menu.active_anchor, menu.rows[0])
        menu.schedule_submenu(menu.rows[1])
        menu.hover.timeout.emit()
        self.assertIs(menu.active_anchor, menu.rows[1])

    def test_replacing_hover_and_cancel(self):
        menu = self.open()
        menu.schedule_submenu(menu.rows[0])
        menu.schedule_submenu(menu.rows[1])
        self.assertIs(menu.pending, menu.rows[1])
        menu.hover.timeout.emit()
        self.assertIs(menu.active_anchor, menu.rows[1])
        menu.close_submenu()
        self.assertIsNone(menu.flyout)
        self.assertIsNone(menu.active_anchor)
        self.assertIsNone(menu.pending)
        self.assertFalse(menu.hover.isActive())

    def test_disabled_row_does_not_execute_or_close(self):
        action = self.app.registry.items['companion.idle']
        action.enabled = lambda: False
        menu = self.open()
        menu.open_submenu(menu.rows[0])
        row = menu.flyout.rows[0]
        self.assertFalse(row.isEnabled())
        row.click()
        action.callback.assert_not_called()
        self.assertIs(self.app.context_popup, menu)

    def test_quick_button_uses_shared_invocation_once(self):
        self.app.invoke_action = Mock()
        menu = self.open()
        menu.quick_buttons[0].click()
        self.app.invoke_action.assert_called_once_with(menu.quick_actions[0].id)
        self.assertIsNone(self.app.context_popup)

    def test_keyboard_category_enters_first_enabled_submenu_row(self):
        self.app.registry.items['companion.idle'].enabled = lambda: False
        menu = self.open()
        QTest.keyClick(menu, Qt.Key_Down)
        self.assertIs(menu.focusWidget(), menu.rows[0])
        QTest.keyClick(menu.rows[0], Qt.Key_Right)
        self.qt.processEvents()
        flyout = menu.flyout
        self.assertIs(flyout.focusWidget(), flyout.rows[1])
        QTest.keyClick(flyout.rows[1], Qt.Key_Up)
        self.assertIs(flyout.focusWidget(), flyout.rows[-1])
        QTest.keyClick(flyout.rows[-1], Qt.Key_Left)
        self.assertIsNone(menu.flyout)
        self.assertFalse(menu.hover.isActive())

    def test_theme_on_open_is_shared_with_flyout_and_hover(self):
        for colors in (LIGHT, DARK):
            with patch('desktop_pet.menu.menu_palette', return_value=colors):
                menu = self.open()
            self.assertEqual(menu.colors, colors)
            menu.open_submenu(menu.rows[0])
            self.assertEqual(menu.flyout.colors, colors)
            self.assertEqual(render(menu.rows[0], 1).pixelColor(6, 10).name(), colors.hover)
            menu.close()

    def test_layout_and_all_submenu_actions_are_reachable(self):
        menu = self.open()
        self.assertEqual(set(menu.category_rows), set(CATEGORIES))
        self.assertEqual(len(menu.quick_buttons), 3)
        menu.open_submenu(menu.rows[0])
        self.assertEqual(len(menu.flyout.rows), len(self.app.registry.category('companion')))
        self.assertEqual(menu.flyout.rows[-1].text(), '其他动作 11')
        texts = [w.text() for kind in (Button, QLabel) for w in menu.flyout.findChildren(kind)]
        self.assertFalse(any('完整页面' in text for text in texts))
        QTest.mouseClick(menu.flyout.rows[-1], Qt.LeftButton)
        self.app.registry.items['companion.extra.11'].callback.assert_called_once()
        self.assertIsNone(self.app.context_popup)

    def test_desktop_click_even_with_stale_focus_and_observer_teardown(self):
        menu = self.open()
        menu.setFocus()
        self.qt.sendEvent(self.qt, QEvent(QEvent.ApplicationDeactivate))
        self.assertIsNone(self.app.context_popup)
        self.assertFalse(menu.isVisible())
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)
        self.qt.sendEvent(self.qt, QEvent(QEvent.ApplicationDeactivate))

    def test_click_in_flyout_does_not_dismiss_but_right_click_does(self):
        menu = self.open()
        menu.open_submenu(menu.rows[0])
        QTest.mouseClick(menu.flyout, Qt.LeftButton, pos=QPoint(6, 6))
        self.assertIs(self.app.context_popup, menu)
        QTest.mouseClick(menu.flyout, Qt.RightButton, pos=QPoint(6, 6))
        self.assertIsNone(self.app.context_popup)

    def test_small_screen_keyboard_scroll_and_reminder_detail(self):
        menu = self.open()
        menu.placement_area = (0, 0, 400, 210)
        menu.open_submenu(menu.rows[0], True)
        self.qt.processEvents()
        flyout = menu.flyout
        self.assertLessEqual(flyout.height(), 210)
        QTest.keyClick(flyout.rows[0], Qt.Key_Up)
        bar = flyout.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), bar.maximum())
        self.store.set('plugin.productivity.reminders', [
            {'title': '旧提醒', 'due': '2026-01-01T08:30', 'done': True},
            {'title': '开会', 'due': '2026-01-01T10:30'},
        ])
        menu.open_submenu(menu.category_rows['productivity'])
        self.assertIn('下次提醒 10:30 · 开会', [w.toolTip() for w in menu.flyout.findChildren(QLabel)])

    def test_focus_leaving_flyout_closes_entire_menu(self):
        menu = self.open()
        menu.open_submenu(menu.rows[0], True)
        self.qt.sendEvent(menu.flyout, QEvent(QEvent.WindowActivate))
        self.assertIs(self.app.context_popup, menu)
        self.qt.sendEvent(self.root, QEvent(QEvent.WindowActivate))
        self.assertIsNone(self.app.context_popup)

    def test_pet_press_preserves_menu_until_renderer_dismiss(self):
        self.app.renderer = Mock(widget=QWidget(), ready=True)
        menu = self.open()
        self.app.renderer.state.assert_called_once_with(menuOpen=True)
        QTest.mousePress(self.app.renderer.widget, Qt.RightButton)
        self.assertIs(self.app.context_popup, menu)
        QTest.mouseRelease(self.app.renderer.widget, Qt.RightButton)
        menu.close()
        self.app.renderer.state.assert_called_with(menuOpen=False)

    def test_actual_text_boxes_and_portrait_at_multiple_scales(self):
        menu = self.open()
        self.assertFalse(menu.avatar.pixmap().isNull())
        self.assertEqual(menu.avatar.width(), 32)
        for scale in (1, 1.25, 1.5, 2):
            self.assertEqual(render(menu, scale).width(), round(menu.width()*scale))
            for button in menu.quick_buttons + menu.rows:
                self.assertNotIn('…', button.text())
                padding = 8 if button.orb else 20  # category icon and gap
                for line in button.text().splitlines():
                    self.assertLessEqual(button.fontMetrics().horizontalAdvance(line) + padding, button.width())

    def test_card_width_and_antialiased_corners(self):
        for width in (260, 390, 520):
            card = Card(self.app, width)
            card.body.addWidget(QLabel('示例'))
            card.finish(10, 10)
            self.assertEqual(card.width(), width)
            for scale in (1, 1.5, 2):
                image = render(card, scale)
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                self.assertEqual(image.pixelColor(image.width()//2, 10).alpha(), 255)
                self.assertTrue(any(0 < image.pixelColor(x, y).alpha() < 255
                                    for x in range(round(12*scale)) for y in range(round(12*scale))))
            card.close()
            self.assertEqual(card.fade.state(), card.fade.State.Stopped)

    def test_ranking_snapshot_stable_until_next_open(self):
        menu = self.open()
        ids = [a.id for a in menu.quick_actions]
        record_usage(self.store, 'usage.today')
        self.assertEqual([a.id for a in menu.quick_actions], ids)
        menu.close()
        menu = self.open()
        self.assertEqual(menu.quick_actions[0].id, 'usage.today')

    def test_bottom_right_bounds_and_repeated_close_escape(self):
        area = self.root.screen().availableGeometry()
        for _ in range(3):
            menu = self.open(area.right(), area.bottom())
            menu.open_submenu(menu.rows[-1])
            self.assertTrue(area.contains(menu.frameGeometry()))
            self.assertTrue(area.contains(menu.flyout.frameGeometry()))
            QTest.keyClick(menu.flyout, Qt.Key_Escape)
            menu.close()
            self.assertIsNone(self.app.context_popup)

    def test_immediate_close_cancels_pending_fade_callbacks(self):
        menu = self.open()
        menu.schedule_submenu(menu.rows[0])
        menu.close()
        self.assertEqual(menu.fade.state(), menu.fade.State.Stopped)
        self.assertFalse(menu.hover.isActive())
        self.qt.processEvents()
        self.assertIsNone(self.app.context_popup)

    def test_keyboard_and_menu_state(self):
        self.app.invoke_action = Mock()
        menu = self.open()
        QTest.keyClick(menu, Qt.Key_2)
        self.app.invoke_action.assert_called_once_with(menu.quick_actions[1].id)
        self.assertIsNone(self.app.context_popup)

    def test_home_callback_closes_then_opens_existing_home(self):
        self.app.show_hub.side_effect = lambda *args: self.assertIsNone(self.app.context_popup)
        QTest.keyClick(self.open(), Qt.Key_H)
        self.app.show_hub.assert_called_once_with()
        QTest.keyClick(self.open(), Qt.Key_W)
        self.app.show_hub.assert_called_with('workbench')
