"""Frozen-runtime preflight used before an update replaces the working app."""
import json
from pathlib import Path
import traceback
import importlib.util


def check_runtime(destination):
    try:
        from PIL import Image, ImageTk
        import pystray
        from PySide6 import QtCore, QtGui, QtWidgets, QtNetwork, QtWebChannel
        from PySide6 import QtWebEngineCore, QtWebEngineWidgets
        root = Path(__file__).resolve().parent.parent
        checked_plugins = []
        for manifest in sorted((root/'plugins').glob('*/plugin.json')):
            info = json.loads(manifest.read_text(encoding='utf-8'))
            source = (manifest.parent/info.get('entry', 'plugin.py')).resolve()
            if not source.is_relative_to(manifest.parent.resolve()):
                raise ValueError('Plugin entry outside its directory')
            spec = importlib.util.spec_from_file_location('preflight_' + info['id'], source)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            checked_plugins.append(info['id'])
        from desktop_pet.services.motion import CLIPS
        for name in ('idle.html','idle-clean.webp', *(f'actions/{key}.webp' for key in CLIPS)):
            if not (root/'assets/character'/name).is_file():
                raise FileNotFoundError(name)
            if name.endswith('.webp'):
                with Image.open(root / 'assets/character' / name) as clip:
                    if clip.format != 'WEBP' or clip.n_frames < 2 or 'A' not in clip.getbands():
                        raise ValueError(f'Invalid transparent animation: {name}')
                    clip.load()
        result = {'ok': True, 'qt': QtCore.__version__, 'appearance': 'idle-clean.webp', 'plugins': checked_plugins}
    except Exception:
        result = {'ok': False, 'error': traceback.format_exc()}
    Path(destination).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result['ok']
