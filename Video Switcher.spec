# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [('assets', 'assets')]
binaries = []
hiddenimports = []

hiddenimports += collect_submodules('mss')
hiddenimports += collect_submodules('comtypes', filter=lambda name: '.test' not in name and name != 'comtypes.test')

for pkg in ('av', 'pyvirtualcam', 'dxcam'):
    tmp_ret = collect_all(pkg)
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]

EXCLUDED_BINARIES = (
    'opencv_videoio_ffmpeg',
    'qtuiotouchplugin.dll',
    'qicns.dll',
    'qtga.dll',
    'qtiff.dll',
    'qwebp.dll',
    'qwbmp.dll',
    'qgif.dll',
    'opengl32sw.dll',
)

EXCLUDED_MODULES = [
    'PIL',
    'Pillow',
    'imageio_ffmpeg',
    'comtypes.test',
    'torch',
    'torchvision',
    'torchaudio',
    'spacy',
    'sympy',
    'ctranslate2',
    'faster_whisper',
    'onnxruntime',
    'argostranslate',
    'IPython',
    'jedi',
    'tkinter',
    'unittest',
    'pydoc',
    'doctest',
    'pdb',
    'PySide6.QtPdf',
    'PySide6.QtQml',
    'PySide6.QtQuick',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    noarchive=False,
    optimize=1,
)

a.binaries = [
    b for b in a.binaries
    if not any(ex in b[0].lower() for ex in EXCLUDED_BINARIES)
]
a.datas = [
    d for d in a.datas
    if 'pyside6\\translations' not in d[0].lower()
    and 'pyside6/translations' not in d[0].lower()
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Video Switcher',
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
    icon=['assets\\logo.ico'],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Video Switcher',
)
