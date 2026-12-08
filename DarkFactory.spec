# Build on Windows with uv run pyinstaller --noconfirm DarkFactory.spec
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = collect_data_files('dark_factory', include_py_files=True)
a = Analysis(['scripts/desktop_entry.py'], pathex=['src'], binaries=[], datas=datas,
             hiddenimports=collect_submodules('acp') + ['keyring.backends.Windows', 'webview.platforms.winforms'],
             excludes=['PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'tkinter'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='DarkFactory', console=False)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name='DarkFactoryCLI', console=True)
coll = COLLECT(exe, cli, a.binaries, a.datas, name='DarkFactory')
