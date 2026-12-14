#!/bin/bash
# 打包 Mac App：packaging/build_mac.sh → dist/boxcount.app、dist/boxcount-<版本>-mac-<架構>.dmg
# 用環境變數 PYTHON 指定 Python（預設 python3，需要 3.11 以上且有 tkinter）。
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
V=build/venv
[ -x $V/bin/python ] || "$PY" -m venv $V
$V/bin/pip install -q --upgrade pip pyinstaller
$V/bin/pip install -q '.[heic,app]'
$V/bin/pip install -q --force-reinstall --no-deps .      # 每次都裝最新的程式碼
$V/bin/python -c "import tkinter" || { echo "這個 Python 沒有 tkinter，App 的小視窗會開不起來"; exit 1; }

$V/bin/python packaging/make_icon.py build/boxcount.icns
BOXCOUNT_ICON="$PWD/build/boxcount.icns" $V/bin/pyinstaller --noconfirm --clean \
  --distpath dist --workpath build/pyinstaller packaging/boxcount.spec

VER=$($V/bin/python -c 'import boxcount; print(boxcount.__version__)')
DMG=dist/boxcount-$VER-mac-$(uname -m).dmg
STAGE=build/dmg
rm -rf $STAGE "$DMG"
mkdir -p $STAGE
cp -R dist/boxcount.app $STAGE/
ln -s /Applications $STAGE/Applications
hdiutil create -quiet -volname boxcount -srcfolder $STAGE -format UDZO "$DMG"
echo "→ dist/boxcount.app"
echo "→ $DMG（$(du -h "$DMG" | cut -f1)）"
