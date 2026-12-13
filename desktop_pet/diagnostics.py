"""Frozen-runtime preflight used before an update replaces the working app."""
import json
from pathlib import Path
import traceback
import importlib.util


BUILTIN_PLUGINS = frozenset({'companion', 'productivity', 'shortcuts', 'usage'})


def plugin_manifests(root):
    from desktop_pet.plugin_api import API_VERSION
    manifests = {}
    for manifest in sorted((root / 'plugins').glob('*/plugin.json')):
        info = json.loads(manifest.read_text(encoding='utf-8'))
        key = info['id']
        if not isinstance(key, str) or not key.strip() or key in manifests:
            raise ValueError(f'Invalid or duplicate plugin id: {key}')
        if info.get('api_version') != API_VERSION:
            raise ValueError(f'Incompatible plugin API: {key}')
        source = (manifest.parent / info.get('entry', 'plugin.py')).resolve()
        if not source.is_relative_to(manifest.parent.resolve()):
            raise ValueError('Plugin entry outside its directory')
        if not source.is_file():
            raise FileNotFoundError(source)
        manifests[key] = source
    missing = BUILTIN_PLUGINS.difference(manifests)
    if missing:
        raise ValueError('Missing built-in plugins: ' + ', '.join(sorted(missing)))
    return manifests


def check_assets(root):
    from PIL import Image
    from desktop_pet.companion import Dialogue
    from desktop_pet.services.motion import CLIPS
    assets = root / 'assets'
    Dialogue(assets / 'language/zh-CN.json')
    for name in ('app-icon.ico', 'app-icon.png', 'menu-avatar.png', 'menu-portrait-lavender.png'):
        with Image.open(assets / 'ui' / name) as image:
            image.load()
    character = assets / 'character'
    if not (character / 'idle.html').read_text(encoding='utf-8').strip():
        raise ValueError('Empty WebP player')
    size = None
    report = {}
    for name in ('idle', *CLIPS):
        path = character / ('idle-clean.webp' if name == 'idle' else f'actions/{name}.webp')
        with Image.open(path) as clip:
            if clip.format != 'WEBP' or clip.n_frames < 2 or 'A' not in clip.getbands():
                raise ValueError(f'Invalid transparent animation: {path.name}')
            if size is None:
                size = clip.size
            if size != clip.size:
                raise ValueError(f'Animation canvas mismatch: {path.name}')
            duration = 0
            for index in range(clip.n_frames):
                clip.seek(index)
                clip.load()
                duration += clip.info['duration']
            if duration <= 0 or (name in CLIPS and duration != CLIPS[name][1]):
                raise ValueError(f'Animation duration mismatch: {name} ({duration} ms)')
            report[name] = {'frames': clip.n_frames, 'ms': duration}
    return report


def check_runtime(destination):
    try:
        from PIL import Image, ImageTk
        import pystray
        from PySide6 import QtCore, QtGui, QtWidgets, QtNetwork, QtWebChannel
        from PySide6 import QtWebEngineCore, QtWebEngineWidgets
        root = Path(__file__).resolve().parent.parent
        checked_plugins = []
        for key, source in plugin_manifests(root).items():
            spec = importlib.util.spec_from_file_location('preflight_' + key, source)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if not callable(getattr(module, 'Plugin', None)):
                raise ValueError(f'Missing plugin class: {key}')
            checked_plugins.append(key)
        animations = check_assets(root)
        result = {'ok': True, 'qt': QtCore.__version__, 'appearance': 'idle-clean.webp', 'plugins': checked_plugins,
                  'animations': animations}
    except Exception:
        result = {'ok': False, 'error': traceback.format_exc()}
    Path(destination).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result['ok']
