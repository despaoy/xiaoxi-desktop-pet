import unittest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from desktop_pet.menu import draw_menu_icon


class DrawIconTests(unittest.TestCase):
    def test_actions_have_distinct_symbols(self):
        from desktop_pet.menu_style import shortcut_presentation
        for name in ('nod', 'wave', 'think'):
            self.assertEqual(shortcut_presentation('companion.' + name, '')[1], name)

    def test_vector_icons_use_primitives_inside_the_requested_bounds(self):
        names = ('wave', 'think', 'nod', 'home', 'heart', 'clock', 'folder', 'speaker', 'moon', 'eye', 'eye_off', 'power', 'chart', 'settings', 'bell',
                 'check', 'sparkle', 'unknown')
        for name in names:
            for size in (12, 20, 32):
                with self.subTest(icon=name, size=size):
                    canvas = QImage(80, 100, QImage.Format_ARGB32)
                    canvas.fill(Qt.transparent)
                    with QPainter(canvas) as painter:
                        draw_menu_icon(painter, 30, 50, name, size=size, color='#123456')
                    painted = [(x, y) for x in range(80) for y in range(100) if canvas.pixelColor(x, y).alpha()]
                    self.assertTrue(painted)
                    self.assertTrue(all(29 <= x <= 30 + size and 49 <= y <= 50 + size for x, y in painted))
                    self.assertTrue(any(canvas.pixelColor(x, y).name() == '#123456' for x, y in painted))
