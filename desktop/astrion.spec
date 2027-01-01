from PyInstaller.utils.hooks import collect_submodules
block_cipher = None
hidden = ['app'] + collect_submodules('uvicorn') + collect_submodules('pydantic')
a = Analysis(['desktop/launcher.py'], pathex=['.'], binaries=[], datas=[('static','static'),('requirements.txt','.')], hiddenimports=hidden, hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['tkinter.test'], noarchive=False)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [], name='ASTRION-Setup', debug=False, bootloader_ignore_signals=False, strip=False, upx=True, console=True)
