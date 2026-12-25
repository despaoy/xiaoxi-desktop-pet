import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from desktop_pet.services.custom_motion import CustomMotion, inspect_webp, verified_bytes
from desktop_pet.storage import Store


class CustomMotionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / '回眸.webp'
        self.app = Mock(store=Store(tmp.name))
        self.addCleanup(self.app.store.db.close)
        self.motion = CustomMotion(self.app)
        self.addCleanup(self.motion.close)

    def fixture(self, size=(72, 96), background=(0, 0, 0, 0), duration=120, frames=2):
        images = []
        for i in range(frames):
            image = Image.new('RGBA', size, background)
            image.paste('red', (i, i, i+10, i+10))
            images.append(image)
        images[0].save(self.path, save_all=True, append_images=images[1:],
                       duration=duration, lossless=True)

    def import_clip(self):
        self.motion.execute('custom.import', {'path': str(self.path)})
        self.assertTrue(self.motion.snapshot()['busy'])
        self.motion.job.result(timeout=5)
        self.motion.tick(0)
        self.assertFalse(self.motion.snapshot()['busy'])

    def test_import_preview_persistence_and_delete(self):
        self.fixture()
        self.import_clip()
        key, = self.motion.clips()
        self.assertEqual(self.motion.clips()[key], ('回眸', 240))
        snap = json.dumps(self.motion.snapshot())
        self.assertNotIn('sha256', snap)
        self.assertNotIn('path', snap)
        item = self.app.renderer.state.call_args.kwargs['custom_clips'][key]
        self.assertEqual(verified_bytes(item), self.path.read_bytes())
        self.import_clip()
        self.assertEqual(len(self.motion.clips()), 1)
        self.assertIn('已经导入', self.motion.status)
        restarted = CustomMotion(self.app)
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.clips(), self.motion.clips())
        restarted.execute('custom.play', {'id': key})
        self.app.play_custom.assert_called_once_with(key)
        Path(item['path']).write_bytes(b'changed')
        with self.assertRaises(ValueError):
            verified_bytes(item)
        restarted.execute('custom.delete', {'id': key})
        self.app.renderer.state.assert_called_with(custom_clips={})
        self.assertFalse(Path(item['path']).exists())
        self.assertTrue(self.path.exists())
        with self.assertRaises(ValueError):
            restarted.execute('custom.play', {'id': key})

    def test_invalid_index_cannot_break_startup(self):
        for index in (42, None, ['bad'], [{'id': '../path'}]):
            self.app.store.set('motion.custom', index)
            library = CustomMotion(self.app)
            self.addCleanup(library.close)
            self.assertFalse(library.clips())
            self.assertTrue(library.status)

    def test_reject_invalid_animations(self):
        for options in [dict(frames=1), dict(background='blue'), dict(duration=50),
                        dict(duration=7900), dict(size=(128,64))]:
            with self.subTest(**options):
                self.fixture(**options)
                with self.assertRaises(ValueError):
                    inspect_webp(self.path)
        with patch('desktop_pet.services.custom_motion.MAX_BYTES', 1):
            with self.assertRaises(ValueError):
                inspect_webp(self.path)

    def test_invalid_paths_and_failed_persistence(self):
        with self.assertRaises(ValueError):
            self.motion.execute('custom.import', {'path':'../outside.webp'})
        with self.assertRaises(ValueError):
            self.motion.execute('custom.delete', {'id':'../outside'})
        self.fixture()
        with patch.object(self.app.store, 'set', side_effect=OSError):
            self.import_clip()
        self.assertFalse(self.motion.clips())
        self.assertFalse(list(self.motion.folder.glob('*.webp')))
        self.assertIn('导入失败', self.motion.status)

    def test_hover_copy_timing_and_integrity(self):
        from io import BytesIO
        from desktop_pet.services.custom_motion import preview_bytes
        self.fixture(size=(320, 400), frames=8, duration=33)
        self.import_clip()
        item, = self.motion.snapshot()['items']
        data, cover, width, height, frames = preview_bytes(self.path, item['fingerprint'])
        self.assertEqual((width, height, frames), (320, 400, 8))
        with Image.open(BytesIO(cover)) as poster:
            self.assertLessEqual(poster.height, 208)
        with Image.open(BytesIO(data)) as clip:
            total = 0
            for i in range(clip.n_frames):
                clip.seek(i)
                clip.load()
                total += clip.info['duration']
            self.assertEqual(total, 264)
        with self.assertRaises(ValueError):
            preview_bytes(self.path, 'incorrect')
