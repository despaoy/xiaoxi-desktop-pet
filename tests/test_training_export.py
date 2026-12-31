import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from desktop_pet.training_export import _visible, export_dialog, save_figure


class TrainingExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.panel = dict(title='Accuracy', unit='%', axis='Epoch', extent=(3, 20),
                          series=[('A & B', '#71dfcb', [(1, 0), (3, 73), (10, 80), (20, 79)]),
                                  ('hidden', '#123456', [(1, 5)])])

    def test_zoom_does_not_join_steps_across_epoch_reset(self):
        points = [(4, 1), (8, 2), (12, 3), (1, 4), (9, 5)]
        self.assertEqual(list(_visible(points, 4, 10)),
                         [(4, 1, True), (8, 2, False), (9, 5, True)])

    def test_vector_outputs(self):
        svg = self.root / '训练.svg'
        save_figure(svg, [self.panel, dict(self.panel, title='Loss', unit='')])
        root = ET.parse(svg).getroot()
        self.assertTrue(root.findall('.//{*}path'))
        self.assertFalse(root.findall('.//{*}image'))
        text = ''.join(root.itertext())
        for part in ('Accuracy', 'Loss', '%', 'Epoch', 'A & B'):
            self.assertIn(part, text)
        self.assertNotIn('hidden', text)
        pdf = self.root / '训练.pdf'
        save_figure(pdf, [self.panel])
        data = pdf.read_bytes()
        self.assertTrue(data.startswith(b'%PDF'))
        self.assertIn(b'%%EOF', data)
        self.assertNotIn(b'/Subtype /Image', data)

    def test_png_and_filter(self):
        path = self.root / 'image'
        with patch('desktop_pet.training_export.QFileDialog.getSaveFileName',
                   return_value=(str(path), 'PNG (*.png)')):
            export_dialog(None, [dict(self.panel, extent=(10, 10))])
        png = QImage(str(path.with_suffix('.png')))
        self.assertEqual(png.width(), 2520)
        self.assertEqual(png.dotsPerMeterX(), 11811)

    def test_bad_panel_retains_destination(self):
        path = self.root / 'original.svg'
        path.write_bytes(b'original')
        with self.assertRaises(ValueError):
            save_figure(path, [dict(self.panel, series=[])])
        self.assertEqual(path.read_bytes(), b'original')
