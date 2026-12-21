# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for AU2. Build with:
#     pyinstaller packaging/au2.spec --noconfirm
# Produces a self-contained folder at dist/au2/ (an "onedir" build) containing the au2 executable.
import os
import re
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

REPO_ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

with open(os.path.join(REPO_ROOT, "AU2", "__version__.py")) as f:
    VERSION = re.search(r'__version__ = "(.+?)"', f.read()).group(1)

# Plugins are discovered at runtime, so PyInstaller can't see them by static analysis.
hiddenimports = collect_submodules("AU2", filter=lambda name: not name.startswith("AU2.test"))
if sys.platform == "win32":
    # blessed (used by inquirer) loads its Windows terminal definitions dynamically
    hiddenimports += collect_submodules("jinxed")

datas = collect_data_files("AU2", excludes=["**/.DS_Store", "test/**"])  # HTML templates
datas += collect_data_files("pyvis")  # pyvis ships HTML/JS templates for the kill graph
datas += copy_metadata("readchar")  # readchar (used by inquirer) reads its own version at import time

version_info = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )
    numeric = tuple(int(x) for x in re.findall(r"\d+", VERSION)[:3]) + (0,)
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=numeric, prodvers=numeric),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "Cambridge Assassins' Guild"),
                StringStruct("FileDescription", "Auto-Umpire 2"),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", "au2"),
                StringStruct("OriginalFilename", "au2.exe"),
                StringStruct("ProductName", "Auto-Umpire 2"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

icon = None
for candidate in ("au2.ico", "au2.icns"):
    path = os.path.join(SPECPATH, candidate)
    if os.path.exists(path) and (candidate.endswith(".ico") == (sys.platform == "win32")):
        icon = path

a = Analysis(
    [os.path.join(SPECPATH, "au2_launcher.py")],
    pathex=[REPO_ROOT],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "AU2.test"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="au2",
    console=True,  # AU2 is a terminal application
    icon=icon,
    version=version_info,
    upx=False,  # UPX-compressed binaries are a common antivirus false-positive trigger
)

coll = COLLECT(exe, a.binaries, a.datas, name="au2", upx=False)
