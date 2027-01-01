"""Glows follow the visible workspace, including panels created after a theme change."""
import os
from unittest import SkipTest, TestCase

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect
    from desktop_pet.qt_hub.window import HubWindow
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith(('PySide6', 'shiboken6')):
        raise SkipTest('PySide6 unavailable') from exc
    raise


class HubGlowTests(TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        self.window = HubWindow(lambda _: None, preview=True)
        self.window.apply_snapshot({'research': {'jobs': []}})
        self.window.show()

    def tearDown(self):
        self.window.hide()
        self.window.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.DeferredDelete)

    def check_glow(self, button, rgba):
        self.qt.processEvents()
        self.assertTrue(button.isVisible())
        effect = button.graphicsEffect()
        self.assertIsInstance(effect, QGraphicsDropShadowEffect)
        self.assertTrue(effect.isEnabled())
        self.assertEqual(effect.color().getRgb(), rgba)

    def test_theme_mode_lazy_panel_and_enabled_state(self):
        w = self.window
        start = w.page_widgets['home'].countdown.start
        self.check_glow(start, (139, 123, 255, 95))
        w.toggle_theme()
        self.check_glow(start, (122, 104, 240, 85))
        w.switch_mode('research')
        self.check_glow(w.page_widgets['lab'].add, (71, 102, 213, 95))
        bench = w.page_widgets['workbench']
        self.assertIsNone(bench.panels['research'])
        w.select_page('workbench', tool='research')
        add = bench.panels['research'].add
        self.check_glow(add, (71, 102, 213, 95))
        add.setEnabled(False)
        self.assertFalse(add.graphicsEffect().isEnabled())
        w.toggle_theme()
        add.setEnabled(True)
        self.check_glow(add, (79, 123, 255, 105))
        w.switch_mode('daily')
        self.check_glow(start, (139, 123, 255, 95))
