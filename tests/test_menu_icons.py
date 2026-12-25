import unittest
from unittest.mock import Mock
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
                    canvas = Mock()
                    draw_menu_icon(canvas, 30, 50, name, size=size, color='#123456')
                    self.assertTrue(canvas.method_calls)
                    for call in canvas.method_calls:
                        method, coordinates, options = call
                        self.assertIn(method, ('create_line', 'create_oval', 'create_arc'))
                        self.assertEqual(len(coordinates) % 2, 0)
                        self.assertEqual(options.get('fill', options.get('outline')), '#123456')
                        for x, y in zip(coordinates[::2], coordinates[1::2]):
                            self.assertGreaterEqual(x, 30)
                            self.assertLessEqual(x, 30 + size)
                            self.assertGreaterEqual(y, 50)
                            self.assertLessEqual(y, 50 + size)
