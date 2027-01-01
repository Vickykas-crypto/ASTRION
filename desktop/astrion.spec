# PyInstaller spec; paths are relative to this spec file in desktop/.
from PyInstaller.utils.hooks import collect_submodules
block_cipher = None
hidden = ['app'] + collect_submodules('uvicorn') + collect_submodules('fastapi') + collect_submodules('starlette') + collect_submodules('pydantic')
a = Analysis(['launcher.py'], pathex=['..'], binaries=[], datas=[('../static','static'),('../requirements.txt','.')], hiddenimports=hidden, hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['tkinter.test'], noarchive=False)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [], name='ASTRION', debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=True)
