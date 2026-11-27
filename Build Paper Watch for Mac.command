#!/bin/bash
# Builds "Paper Watch.app" and a disk image (PaperWatch-<version>-mac.dmg) to share.
# Double-click this file in Finder (first time: right-click → Open), or run:  bash "Build Paper Watch for Mac.command"
cd "$(dirname "$0")" || exit 1
echo ""
echo "  Building Paper Watch for Mac — this takes 3-5 minutes the first time."
echo ""

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "  Python 3.10 or newer is needed once, to build the app."
  echo "  Install it from https://www.python.org/downloads/macos/ (or: brew install python), then run this again."
  read -r -p "  Press Return to close." _; exit 1
fi
echo "  Using $($PY --version) at $(command -v $PY)"

if pgrep -f "Paper Watch.app/Contents/MacOS/PaperWatch" >/dev/null; then
  echo "  Paper Watch is running. Quit it from its menu-bar icon first, then run this again."
  read -r -p "  Press Return to close." _; exit 1
fi

[ -d .buildenv-mac ] || "$PY" -m venv .buildenv-mac || { echo "  Could not create the build environment."; read -r -p "  Press Return to close." _; exit 1; }
echo "  Installing components ..."
.buildenv-mac/bin/python -m pip install -q --upgrade pip >/dev/null 2>&1
.buildenv-mac/bin/python -m pip install -q -r requirements.txt -r requirements-desktop.txt pyinstaller || {
  echo "  Installing components failed — check the internet connection and run this again."
  read -r -p "  Press Return to close." _; exit 1; }

echo "  Building ..."
rm -rf "dist-mac/Paper Watch.app"
.buildenv-mac/bin/python -m PyInstaller --noconfirm --clean --log-level WARN --distpath dist-mac --workpath .build-mac paperwatch.spec || {
  echo "  The build failed — the messages above say why."
  read -r -p "  Press Return to close." _; exit 1; }

VER=$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' app.py)
ARCH=$(uname -m)
DMG="PaperWatch-${VER}-mac-${ARCH}.dmg"
echo "  Making the disk image ..."
rm -rf .dmg-staging "$DMG"; mkdir .dmg-staging
cp -R "dist-mac/Paper Watch.app" .dmg-staging/
ln -s /Applications .dmg-staging/Applications
hdiutil create -quiet -volname "Paper Watch" -srcfolder .dmg-staging -ov -format UDZO "$DMG" && rm -rf .dmg-staging

echo ""
echo "  Done."
echo "    App:         $(pwd)/dist-mac/Paper Watch.app"
echo "    To share:    $(pwd)/$DMG   (for Macs with the same chip: $ARCH)"
echo ""
echo "  Opening the disk image: drag Paper Watch into Applications, then open it from there."
open "$DMG" 2>/dev/null || open dist-mac
