"""Frozen-runtime preflight used before an update replaces the working app."""
import json
from pathlib import Path
import traceback
from importlib import import_module
from desktop_pet.plugin_api import load_plugin_class, plugin_entry


BUILTIN_PLUGINS = frozenset({'companion', 'productivity', 'shortcuts', 'usage'})


def plugin_manifests(root):
    manifests = {}
    for manifest in sorted((root / 'plugins').glob('*/plugin.json')):
        info = json.loads(manifest.read_text(encoding='utf-8'))
        key, source = plugin_entry(manifest, info)
        if key in manifests:
            raise ValueError(f'duplicate plugin id: {key}')
        manifests[key] = source
    missing = BUILTIN_PLUGINS.difference(manifests)
    if missing:
        raise ValueError('Missing built-in plugins: ' + ', '.join(sorted(missing)))
    return manifests


def check_assets(root):
    from PySide6.QtGui import QImageReader
    from desktop_pet.companion import Dialogue
    from desktop_pet.native_frames import _frames
    from desktop_pet.services.motion import CLIPS

    assets = root / 'assets'
    Dialogue(assets / 'language/zh-CN.json')
    for name in ('check.svg', 'expand.svg', 'app-icon.ico', 'app-icon.png', 'menu-portrait-lavender.png'):
        reader = QImageReader(str(assets / 'ui' / name))
        if reader.read().isNull():
            raise ValueError(f'Invalid icon: {name} ({reader.errorString()})')

    size = None
    report = {}
    for name in ('idle', *CLIPS):
        duration = frames = 0
        for index, image, delay in _frames(name, None, root=assets / 'character'):
            if not image.hasAlphaChannel() or delay <= 0:
                raise ValueError(f'Invalid transparent animation: {name} frame {index + 1}')
            if size is None:
                size = image.size()
            if size != image.size():
                raise ValueError(f'Animation canvas mismatch: {name} frame {index + 1}')
            duration += delay
            frames += 1
        if frames < 2 or (name in CLIPS and duration != CLIPS[name][1]):
            raise ValueError(f'Animation duration mismatch: {name} ({duration} ms)')
        report[name] = {'frames': frames, 'ms': duration}
    return report


def check_runtime(destination):
    try:
        from PySide6 import QtCore
        from PySide6.QtWidgets import QApplication
        # Exercise the platform plugin before the existing desktop app exits.
        app = QApplication.instance() or QApplication([])
        for name in ('PIL._webp', 'PySide6.QtSvg', 'desktop_pet.qt_hub.window',
                     'desktop_pet.training_dock', 'desktop_pet.qt_hub.training_settings',
                     'desktop_pet.qt_hub.training_assistant',
                     'desktop_pet.training_compare', 'desktop_pet.services.task_ingress',
                     'desktop_pet.services.tb_reader'):
            import_module(name)
        root = Path(__file__).resolve().parent.parent
        checked_plugins = []
        for key, source in plugin_manifests(root).items():
            load_plugin_class(key, source)
            checked_plugins.append(key)
        animations = check_assets(root)
        # Exercise bundled imports and a fresh database without touching the live profile.
        from tempfile import TemporaryDirectory
        from desktop_pet.app import App
        from desktop_pet.hub_backend import HubBackend
        with TemporaryDirectory() as temp:
            desktop = App(Path(temp), smoke=True)
            try:
                if any(r['status'] != '运行中' for r in desktop.plugins.records):
                    raise RuntimeError(desktop.plugins.records)
                if error := HubBackend(desktop).snapshot()['usage']['error']:
                    raise RuntimeError(error)
                from desktop_pet.services.research import _collect
                probe = Path(temp) / 'check.jsonl'
                probe.write_text('{"epoch":2,"loss":0.5}\n{"epoch":5,"loss":0.2}\n', encoding='utf-8')
                service = desktop.workbench.parts['research']
                key = service._add(str(probe), '', {'metric': 'loss', 'target': 0.3})
                sample = _collect(service.jobs[key])
                if (sample['analysis']['best'].get('epoch') != 5 or not sample['goal']['met']
                        or [r['epoch'] for r in sample['records']] != [2, 5]):
                    raise RuntimeError('训练监控自检失败')
            finally:
                desktop.close()
        result = {'ok': True, 'qt': QtCore.__version__, 'platform': app.platformName(),
                  'appearance': 'idle-clean.webp', 'plugins': checked_plugins,
                  'animations': animations, 'training': True}
    except Exception:
        result = {'ok': False, 'error': traceback.format_exc()}
    Path(destination).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result['ok']
