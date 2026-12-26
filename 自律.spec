# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

from pathlib import Path

assets = sorted(p for p in (Path(SPECPATH) / 'ui').iterdir()
                if p.is_file() and p.suffix in ('.html', '.css', '.js', '.svg'))
datas = [(str(p), 'ui') for p in assets] + [('umbrella.ico', '.')]
binaries = [('ReplyState.exe', '.'), ('helpers/Domain.exe', 'helpers')]
hiddenimports = ['webview.platforms.edgechromium', 'webview.platforms.winforms', 'win32timezone', 'win32com.client']
tmp_ret = collect_all('pythonnet')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('clr_loader')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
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
    name='自律',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='packaging/version.txt',
    icon=['umbrella.ico'],
)
