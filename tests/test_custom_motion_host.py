import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop_pet.services.custom_motion import CustomMotion
from desktop_pet.storage import Store
from desktop_pet.webp_host import WebPHost


class CustomHostTests(unittest.TestCase):
    def test_real_render(self):
        self.app = QApplication.instance() or QApplication([])
        events = []

        def wait_for(expected):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                QTest.qWait(20)
                for item in events:
                    if item['event'] == 'error':
                        self.fail(item)
                    if item.get('action', item['event']) == expected:
                        return item
            self.fail(f'Missing {expected}: {events}')

        with TemporaryDirectory() as folder:
            store = Store(folder)
            host = WebPHost((10, 10), on_event=events.append)
            motion = CustomMotion(SimpleNamespace(store=store, renderer=host))
            try:
                self.assertTrue(wait_for('ready')['hwnd'])
                self.assertTrue(host.ready)
                source = Path(__file__).resolve().parents[1] / 'assets/character/actions/nod.webp'
                motion.execute('custom.import', {'path': str(source)})
                motion.job.result(timeout=15)
                motion.tick(0)
                key, = motion.clips()
                host.state(clip=key)
                self.assertEqual(wait_for(key)['event'], 'action_started')
                motion.execute('custom.delete', {'id': key})
                host.state(clip='nod')
                self.assertEqual(wait_for('nod')['event'], 'action_started')
            finally:
                motion.close()
                host.close()
                store.db.close()
