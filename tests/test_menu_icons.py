import unittest
from unittest.mock import Mock
from desktop_pet import ui


class DrawIconTests(unittest.TestCase):
    def test_vector_icons_use_primitives_inside_the_requested_bounds(self):
        names = ('home', 'heart', 'clock', 'bolt', 'chart', 'settings', 'bell',
                 'check', 'circle', 'chevron', 'sparkle', 'unknown')
        for name in names:
            for size in (12, 20, 32):
                with self.subTest(icon=name, size=size):
                    canvas = Mock()
                    ui.draw_icon(canvas, 30, 50, name, size=size, color='#123456')
                    self.assertTrue(canvas.method_calls)
                    for call in canvas.method_calls:
                        method, coordinates, options = call
                        self.assertIn(method, ('create_line', 'create_oval'))
                        self.assertEqual(len(coordinates) % 2, 0)
                        self.assertEqual(options.get('fill', options.get('outline')), '#123456')
                        for x, y in zip(coordinates[::2], coordinates[1::2]):
                            self.assertGreaterEqual(x, 30)
                            self.assertLessEqual(x, 30 + size)
                            self.assertGreaterEqual(y, 50)
                            self.assertLessEqual(y, 50 + size)
