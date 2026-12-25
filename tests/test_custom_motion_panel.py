"""Real cards with an isolated local imported motion and fake command transport."""
from unittest import TestCase
from unittest.mock import Mock, patch
import time

from test_qt_hub import QApplication
from desktop_pet.qt_hub.custom_panel import CustomPanel, QMessageBox
from desktop_pet.services.motion import CLIPS


class LibraryTests(TestCase):
    def test_preview_filter_and_delete(self):
        app = QApplication.instance() or QApplication([])
        owner = Mock()
        owner.is_pending.return_value = False
        panel = CustomPanel(owner)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        key = 'custom_' + 'a'*32
        item = {'id': key, 'name': '挥手', 'ms': 3000}
        state = {'custom': {'items': [item]}, 'rules': {
            'available': True, 'bindings': {'return': key}, 'pool': [key]}}
        panel.resize(810, 450)
        panel.show()
        panel.update_snapshot(state)
        self.assertEqual(set(panel.cards), {*CLIPS, key})
        card = panel.cards[key]
        self.assertEqual(card.refs, ['离开后返回', '待机动作池'])
        panel.filter.setCurrentIndex(3)
        self.assertTrue(panel.cards['wave'].isHidden())
        self.assertFalse(card.isHidden())
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.No) as ask:
            card.remove.click()
            self.assertIn('离开后返回', ask.call_args.args[2])
            owner.dispatch.assert_not_called()
            ask.return_value = QMessageBox.Yes
            card.remove.click()
            owner.dispatch.assert_called_once_with('custom.delete', {'id': key}, card.remove)
        panel.filter.setCurrentIndex(1)
        nod = panel.cards['nod']
        deadline = time.monotonic() + 10
        while not hasattr(nod, 'image') and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.02)
        self.assertFalse(nod.image.isNull())
        panel.update_snapshot(state)
        self.assertIs(nod, panel.cards['nod'])
        nod.start()
        self.assertTrue(nod.movie.isValid())
        panel.hide()
        self.assertIsNone(nod.movie)
