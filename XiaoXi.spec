# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH).resolve()
datas = [
    (str(root / 'assets/character/actions'), 'assets/character/actions'),
    (str(root / 'assets' / 'ui'), 'assets/ui'),
    (str(root / 'assets' / 'language'), 'assets/language'),
    (str(root / 'plugins'), 'plugins'),
    (str(root / 'assets/character/idle.html'), 'assets/character'),
    (str(root / 'assets/character/idle-clean.webp'), 'assets/character'),

]
hiddenimports = [
    # Plugins are shipped as source data; their imports are invisible to Analysis.
    'tkinter.filedialog',
    'desktop_pet.qt_hub', 'desktop_pet.qt_hub_host', 'desktop_pet.hub_backend',
    'uuid',
    'pystray', 'pystray._win32',
    'PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets',
    'PySide6.QtNetwork', 'PySide6.QtWebChannel',
    'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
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
        'cv2', 'numpy', 'matplotlib',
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
