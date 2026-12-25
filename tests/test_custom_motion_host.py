import os
from pathlib import Path
import time
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from desktop_pet.services.custom_motion import CustomMotion
from desktop_pet.storage import Store
from desktop_pet.webp_host import WebPHost


@unittest.skipUnless(os.environ.get('XIAOXI_MOTION_SMOKE') == '1', 'optional Qt WebEngine smoke test')
class CustomHostTests(unittest.TestCase):
    def test_real_render(self):
        with patch.dict(os.environ, QT_QPA_PLATFORM='offscreen', QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu'):
            with TemporaryDirectory() as folder:
                store = Store(folder)
                host = WebPHost((10, 10))
                motion = CustomMotion(SimpleNamespace(store=store, renderer=host))
                try:
                    source = Path(__file__).resolve().parents[1] / 'assets/character/actions/nod.webp'
                    motion.execute('custom.import', {'path': str(source)})
                    motion.job.result(timeout=15)
                    motion.tick(0)
                    key, = motion.clips()
                    deadline = time.monotonic() + 25
                    while time.monotonic() < deadline:
                        for item in host.events():
                            if item['event'] == 'ready':
                                host.ready = True
                                motion.sync_renderer()
                                host.state(clip=key)
                            if item['event'] == 'error':
                                self.fail(item)
                            if item['event'] == 'action_started':
                                self.assertEqual(item['action'], key)
                                motion.execute('custom.delete', {'id': key})
                                host.state(clip='nod')
                                return self.check_builtin(host)
                        time.sleep(0.04)
                    self.fail('custom clip did not start')
                finally:
                    motion.close()
                    host.close()
                    store.db.close()

    def check_builtin(self, host):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            for item in host.events():
                if item['event'] == 'error':
                    self.fail(item)
                if item['event'] == 'action_started':
                    self.assertEqual(item['action'], 'nod')
                    return
            time.sleep(0.04)
        self.fail('built-in clip did not start')
