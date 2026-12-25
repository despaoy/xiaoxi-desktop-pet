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
    from PIL import Image
    from desktop_pet.companion import Dialogue
    from desktop_pet.services.motion import CLIPS
    assets = root / 'assets'
    Dialogue(assets / 'language/zh-CN.json')
    from xml.etree import ElementTree
    for name in ('check.svg', 'expand.svg'):
        if ElementTree.parse(assets / 'ui' / name).getroot().tag != '{http://www.w3.org/2000/svg}svg':
            raise ValueError(f'Invalid vector icon: {name}')
    for name in ('app-icon.ico', 'app-icon.png', 'menu-portrait-lavender.png'):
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
        from PySide6 import QtCore
        # Preflight loads native libraries now, before replacing an existing install.
        for name in ('PIL.ImageTk', 'pystray', 'PySide6.QtGui', 'PySide6.QtWidgets',
                     'PySide6.QtNetwork', 'PySide6.QtWebChannel', 'PySide6.QtWebEngineCore',
                     'PySide6.QtWebEngineWidgets', 'desktop_pet.qt_hub.window'):
            import_module(name)
        root = Path(__file__).resolve().parent.parent
        checked_plugins = []
        for key, source in plugin_manifests(root).items():
            load_plugin_class(key, source)
            checked_plugins.append(key)
        animations = check_assets(root)
        result = {'ok': True, 'qt': QtCore.__version__, 'appearance': 'idle-clean.webp', 'plugins': checked_plugins,
                  'animations': animations}
    except Exception:
        result = {'ok': False, 'error': traceback.format_exc()}
    Path(destination).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result['ok']
