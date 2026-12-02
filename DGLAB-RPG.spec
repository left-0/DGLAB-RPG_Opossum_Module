# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata

root = Path(SPECPATH)
datas = [(str(root / folder), folder) for folder in ('assets', 'plugin', '负鼠波形')]
datas += [(str(root / 'LICENSE'), '.'), (str(root / 'LICENSES'), 'LICENSES'),
          (str(root / 'THIRD_PARTY_NOTICES.md'), '.')]
for source, target in (
    ('kurea-runtime', 'KureaAudio/runtime'), ('unity-runtime', 'UnityAudio/runtime'),
    ('yaku-runtime', 'YakuAudio/runtime'), ('cocos-runtime', 'HealAudio/runtime'),
    ('heal-audio-runtime', 'HealAudio/audio-runtime'), ('kawagoe-runtime', 'KawagoeAudio/runtime'),
):
    datas.append((str(root / 'vendor' / source), 'plugin/' + target))
datas += copy_metadata('lz4')
binaries, hiddenimports = [], []
for module in ('bleak', 'websockets', 'winrt'):
    more_data, more_bins, more_imports = collect_all(module)
    datas += more_data
    binaries += more_bins
    hiddenimports += more_imports

a = Analysis([str(root / 'controller/app.py')], pathex=[str(root / 'controller')],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             hookspath=[], hooksconfig={}, runtime_hooks=[],
             excludes=['numpy', 'pandas', 'matplotlib', 'scipy'], noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='DGLAB-RPG',
          icon=str(root / 'assets/app.ico'), version=str(root / 'assets/windows-version.txt'),
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, disable_windowed_traceback=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='DGLAB-RPG')
