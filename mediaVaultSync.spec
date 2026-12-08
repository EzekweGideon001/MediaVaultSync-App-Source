# -*- mode: python ; coding: utf-8 -*-

from glob import glob

from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    ['mediaVaultSync.py'],
    pathex=[],
    binaries=[],
    datas=(
        collect_data_files('qt_material')
        + [('LICENSE.md', '.')]
        + [(path, 'icons') for path in glob('icons/*.svg')]
        + [('icons/main-icon.ico', 'icons')]
    ),
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='mediaVaultSync',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icons\\main-icon.ico'],
)
