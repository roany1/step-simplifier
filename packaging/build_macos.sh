#!/usr/bin/env bash
# Build "STEP Simplifier.app" for the architecture of the current Mac
# (Apple Silicon -> arm64, Intel -> x86_64). Run it on each kind of Mac or use
# the GitHub Actions workflow, which builds both.
set -euo pipefail
cd "$(dirname "$0")/.."

ARCH=$(uname -m)          # arm64 | x86_64
PY=${PYTHON:-python3.12}

if [ ! -d .venv ]; then
  "$PY" -m venv .venv
fi
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install pyinstaller

TARGET_ARCH="$ARCH" pyinstaller packaging/stepsimplifier.spec --noconfirm --clean

# quick check of the frozen geometry stack
"dist/STEP Simplifier.app/Contents/MacOS/STEPSimplifier" --selftest

# ad-hoc signature (required on Apple Silicon); replace "-" with your Developer ID to distribute
codesign --force --deep --sign - "dist/STEP Simplifier.app" || true

OUT="dist/STEPSimplifier-macos-${ARCH}.dmg"
rm -f "$OUT"
hdiutil create -volname "STEP Simplifier" -srcfolder "dist/STEP Simplifier.app" -ov -format UDZO "$OUT"
echo "Done: $OUT"
