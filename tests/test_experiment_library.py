from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from desktop_pet.experiment_library import ExperimentLibrary, _Differences, _Metadata, _Paper
from desktop_pet.services.experiment_store import ExperimentStore
from desktop_pet.services.training_goals import validate_config


class ExperimentLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.store = ExperimentStore(self.directory)
        self.window = ExperimentLibrary(self.store)
        self.addCleanup(self.window.close)

    def populate(self, count=2):
        for index in range(count):
            name = f'trial-{index}'
            row = dict(run=1, epoch=1, step=None, values={'acc': .84}, fields={'acc': .84}, events=[])
            config = validate_config(dict(name=name, metric='acc', unit='%', scale=100))
            self.store.save(dict(path=name, filename=name, remote='lab', config=config,
                                 records=[row], log={'status': 'done'}))
        self.window.refresh()
        self.window.tree.selectAll()

    def test_selection_and_curves(self):
        w = self.window
        self.assertFalse(w.paper.isEnabled())
        self.populate(5)
        self.assertFalse(w.compare.isEnabled())
        w.search.setText('trial-2')
        self.assertEqual([r['name'] for r in w.selected()], ['trial-2'])
        w.search.clear()
        self.assertEqual(len(w.selected()), 1)
        w.tree.topLevelItem(0).setSelected(True)
        w.compare.click()
        self.assertEqual(set(w.chart.plot.series), {'log', 'log2'})
        self.assertFalse(w.grab().isNull())

    def test_edit_and_confirm_delete(self):
        self.populate(1)
        w = self.window
        editor = _Metadata(w, w.selected()[0])
        editor.params.setPlainText('{"lr":0.01}')
        editor.fields['tags'].setText('对照')
        editor.accept()
        w.refresh()
        w.search.setText('对照')
        self.assertEqual(w.selected()[0]['params'], {'lr': .01})
        with patch.object(QMessageBox, 'question', side_effect=[QMessageBox.No, QMessageBox.Yes]):
            w.remove.click()
            self.assertEqual(len(self.store.list_runs()), 1)
            w.remove.click()
            self.assertEqual(self.store.list_runs(), [])

    def test_configuration_diff_and_split_alert(self):
        self.populate()
        w = self.window
        self.assertTrue(w.diff.isEnabled())
        self.assertIn('未标明', w.note.text())
        a, b = w.selected()
        a['config']['split'] = 'train'
        b['config']['split'] = 'test'
        a['params'] = {'lr': .4, 'enabled': False, 'batch': 16, 'dropout': None}
        b['params'] = {'lr': .3, 'enabled': 0, 'batch': 16}
        w._selection()
        self.assertIn('评测集不同', w.note.text())
        dialog = _Differences(w, [a, b])
        table = dialog.table
        fields = {table.topLevelItem(i).text(0): table.topLevelItem(i)
                  for i in range(table.topLevelItemCount())}
        self.assertTrue(fields['参数 · batch'].isHidden())
        self.assertFalse(fields['参数 · enabled'].isHidden())
        self.assertEqual(fields['参数 · dropout'].text(2), '—')
        self.assertEqual(fields['评测集'].text(1), '训练集')
        self.assertTrue(fields['参数 · lr'].font(2).bold())
        dialog.base.setCurrentIndex(1)
        self.assertFalse(fields['参数 · lr'].font(2).bold())
        self.assertTrue(fields['参数 · lr'].font(1).bold())
        dialog.only_changes.setChecked(False)
        self.assertFalse(fields['参数 · batch'].isHidden())
        dialog.close()

    def test_export_matches_preview(self):
        self.populate()
        paper = _Paper(self.window, self.window.selected())
        paper.aggregate.setChecked(True)
        self.assertIn('种子', paper.note.text())
        for index, ext in enumerate(['md', 'csv', 'tex']):
            paper.format.setCurrentIndex(index)
            path = self.directory / ('results.' + ext)
            with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
                paper.save.click()
            self.assertIn('trial-1', paper.output)
            self.assertEqual(paper.preview.toPlainText(), paper.output.replace('\r\n', '\n'))
            self.assertEqual(paper.table.topLevelItemCount(), len(paper.rows))
            self.assertEqual(path.read_bytes().decode('utf-8-sig'), paper.output)
