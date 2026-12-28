import hashlib
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError:
    raise unittest.SkipTest('Native Qt runtime required')

from desktop_pet.native_frames import AnimationView, ROOT, RETURNS, _frames
from desktop_pet.services.motion import CLIPS


class NativeAssets(unittest.TestCase):
    def test_native_decoder_matches_timing_and_return_boundaries(self):
        for name, duration in [('idle', 8042), *((k, v[1]) for k, v in CLIPS.items())]:
            with self.subTest(name=name):
                delays = []
                for index, image, ms in _frames(name, None):
                    self.assertTrue(image.hasAlphaChannel())
                    self.assertEqual((image.width(), image.height()), (416, 556))
                    self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                    self.assertGreater(ms, 0)
                    delays.append(ms)
                self.assertEqual(sum(delays), duration)
                self.assertEqual(len(delays), 193 if name == 'idle' else RETURNS[name][-1][0])


class NativePlayback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.view = v = AnimationView()
        self.addCleanup(self.close)
        self.started, self.errors, self.ready = [], [], []
        v.started.connect(self.started.append)
        v.failed.connect(self.errors.append)
        v.ready.connect(lambda: self.ready.append(True))
        v.setAttribute(Qt.WA_TranslucentBackground)
        v.resize(182, 249)
        v.show()

    def close(self):
        self.view.shutdown()
        self.assertFalse(self.view._decoder.isRunning())
        self.view.close()
        self.view.deleteLater()
        self.app.processEvents()

    def wait(self, predicate, timeout=5):
        end = time.perf_counter()+timeout
        while not predicate() and time.perf_counter()<end:
            QTest.qWait(10)
            time.sleep(.001)
        self.assertTrue(predicate(), (self.view._name, self.started, self.errors))

    def test_initial_pause_and_resume_and_terminal_shutdown(self):
        v = self.view
        v.suspend(True)
        self.wait(lambda: self.ready)
        self.assertIsNone(v._decoder.task)
        v.play('wave')
        v.suspend(False)
        self.wait(lambda: v._name == 'idle')
        v.play('think')
        self.wait(lambda: self.started)
        v.play('wave')
        v.suspend(True)
        self.assertIsNone(v._decoder.task)
        v.suspend(False)
        QTest.qWait(120)
        self.assertEqual(self.started, ['think'])
        self.assertEqual(self.ready, [True])
        self.assertFalse(self.errors)
        v.shutdown()
        v.play('nod')
        self.assertIsNone(v._decoder.task)

    def test_interrupted_clip_finishes_latest_request_then_idle(self):
        v = self.view
        v.play('think')
        self.wait(lambda: self.started)
        v.play('wave')
        v.play('nod')
        self.assertEqual(self.started, ['think'])
        self.wait(lambda: self.started == ['think', 'nod'])
        self.wait(lambda: v._name == 'idle')
        self.assertFalse(self.errors)
        image = v.grab().toImage()
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        self.assertGreater(image.pixelColor(image.width()//2, image.height()//2).alpha(), 0)

    def test_deleted_and_corrupt_custom_clips_cannot_play(self):
        v = self.view
        self.wait(lambda: self.ready)
        key = 'custom_'+'a'*32
        path = ROOT / 'actions' / 'nod.webp'
        item = dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(), ms=1818)
        v.set_library({key:item})
        v.play(key)
        self.wait(lambda: self.started)
        v.set_library({})
        self.assertEqual(v._name, 'idle')
        v.set_library({key:dict(item, sha256='0'*64)})
        v.play(key)
        self.wait(lambda: self.errors)
        self.assertIn('已更改', self.errors[-1])
        self.assertEqual(self.started, [key])

    def test_touch_tracks_and_disabled_motion(self):
        v = self.view
        self.wait(lambda: self.ready)
        for pose in ('press','lift','tap','land'):
            v.set_touch(pose)
            v._touch.setCurrentTime(v._touch.duration()//2)
            self.assertNotEqual(v._transform, (1,1,0))
            v._touch.setCurrentTime(v._touch.duration())
        self.assertEqual(v._transform, (1,1,0))
        v.set_smooth(False)
        v.set_touch('tap')
        self.assertEqual(v._transform, (1,1,0))

    def test_missing_idle_explicit_error(self):
        with tempfile.TemporaryDirectory() as folder, patch('desktop_pet.native_frames.ROOT',Path(folder)):
            v = AnimationView()
            try:
                v.failed.connect(self.errors.append)
                self.wait(lambda: self.errors)
                self.assertIn('idle', self.errors[-1])
                self.assertIsNone(v._image)
            finally:
                v.shutdown()
                v.deleteLater()
