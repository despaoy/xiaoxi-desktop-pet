# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

root = Path(SPECPATH).resolve()
# Pay the cost of decoding the built-in animations once, at build time.
sys.path.insert(0, str(root))
from desktop_pet.services.custom_motion import preview_bytes
from desktop_pet.services.motion import CLIPS
previews = root / 'build' / 'motion-previews.zip'
previews.parent.mkdir(exist_ok=True)
with TemporaryDirectory(dir=previews.parent) as staging:
    pending = Path(staging) / previews.name
    with ZipFile(pending, 'w') as archive:
        for key in CLIPS:
            movie, cover, *metadata = preview_bytes(root / 'assets/character/actions' / (key + '.webp'))
            archive.writestr(key + '.webp', movie)
            archive.writestr(key + '.png', cover)
            archive.writestr(key + '.json', json.dumps(metadata))
    pending.replace(previews)

datas = [
    (str(previews), 'assets/ui'),
    (str(root / 'assets/character/actions'), 'assets/character/actions'),
    *((str(root / 'assets/ui' / name), 'assets/ui') for name in (
        'app-icon.ico', 'app-icon.png', 'menu-portrait-lavender.png', 'check.svg', 'expand.svg'
    )),
    (str(root / 'assets' / 'language'), 'assets/language'),
    *((str(file), file.parent.relative_to(root).as_posix())
      for file in sorted((root / 'plugins').rglob('*'))
      if file.is_file() and '__pycache__' not in file.parts and file.suffix.lower() not in ('.pyc', '.pyo')),
    (str(root / 'THIRD_PARTY_NOTICES.md'), '.'),
    (str(root / 'assets/character/idle-clean.webp'), 'assets/character'),

]
hiddenimports = [
    # Plugins are shipped as source data; their imports are invisible to Analysis.
    'desktop_pet.storage', 'desktop_pet.actions', 'desktop_pet.action_usage', 'desktop_pet.plugin_api',
    'uuid', 'desktop_pet.apps', 'desktop_pet.usage_views', 'desktop_pet.ui',
    'desktop_pet.shortcut_links', 'desktop_pet.reminders', 'desktop_pet.platform_win',
    'desktop_pet.qt_hub.window', 'PySide6.QtSvg',
]

a = Analysis(
    ['run.py'],
    pathex=[str(root), str(root / '.runtime-live2d'), str(root / '.runtime')],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'cv2', 'numpy', 'matplotlib', 'tkinter', '_tkinter', 'PIL.ImageTk', 'pystray',
        'PySide6.QtWebChannel', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
        'PySide6.QtWebEngineQuick',
        'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuickWidgets',
        'PySide6.QtQuick3D', 'PySide6.QtQuickControls2',
        'PySide6.QtPositioning', 'PySide6.QtOpenGL', 'PySide6.QtOpenGLWidgets',
    ],
    noarchive=False,
    optimize=0,
)
# Qt on Windows imports the system ICU API (unversioned symbols). A development
# PATH may contain Poppler's unrelated ICU build with version-suffixed exports.
# Let Windows resolve its own ICU instead of packaging that incompatible DLL.
a.binaries = [entry for entry in a.binaries
              if not (Path(entry[0]).name.lower() == 'icuuc.dll'
                      or (Path(entry[0]).name.lower().startswith('icudt')
                          and Path(entry[0]).suffix.lower() == '.dll'))]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='XiaoXi',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(root / 'assets' / 'ui' / 'app-icon.ico'),
    version=str(root / 'version-info.txt'),
    manifest=str(root / 'app.manifest'),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='XiaoXi',
)
