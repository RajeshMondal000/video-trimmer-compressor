# Build with: python build.py
from pathlib import Path

icon = "assets/icon.ico" if Path("assets/icon.ico").is_file() else None
a = Analysis(["start_desktop.py"], datas=[("resources", "resources")], hiddenimports=["mpv"],
             excludes=["flask", "tkinter", "pytest"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="VideoTrimmerCompressor",
          console=False, upx=False, icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, name="VideoTrimmerCompressor", upx=False)
