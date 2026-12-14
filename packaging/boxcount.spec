# PyInstaller 設定：pyinstaller packaging/boxcount.spec（請用 packaging/build_mac.sh）
import os
import sys

from PyInstaller.utils.hooks import collect_data_files

import boxcount

HERE = os.path.dirname(os.path.abspath(SPEC))
ICON = os.environ.get("BOXCOUNT_ICON")

a = Analysis(
    [os.path.join(HERE, "boxcount_app.py")],
    datas=collect_data_files("boxcount"),          # games/*.json、static/*、pokeapi/*、locales/*
    hiddenimports=["pillow_heif"],
    excludes=["matplotlib", "IPython", "pytest", "setuptools", "pip"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="boxcount", console=False,
          icon=ICON if sys.platform == "win32" else None)
coll = COLLECT(exe, a.binaries, a.datas, name="boxcount")
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="boxcount.app",
        icon=ICON,
        bundle_identifier="local.boxcount",
        version=boxcount.__version__,
        info_plist={
            "CFBundleDisplayName": "boxcount",
            "CFBundleShortVersionString": boxcount.__version__,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
