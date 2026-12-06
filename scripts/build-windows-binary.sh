#!/usr/bin/env bash
# Build the one-dir PyInstaller binary and zip it for GitHub Release upload.
#
#   bash scripts/build-windows-binary.sh
#
# Runs anywhere PyInstaller works: CI builds the real thing on windows-latest
# (a Windows exe cannot be cross-built from Linux); the identical spec is
# smoke-built on Linux to validate packaging/windows/entry.py before tagging.
# Output: dist/binary/TabulationApp-<VERSION>-<TABULATION_BUILD_TAG>.zip
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-python3}"
# Resolve a repo-relative PYTHON (e.g. .venv/bin/python) to absolute — the zip
# step runs from dist/ and would otherwise lose it.
[[ $PY == */* ]] && PY="$PWD/$PY"
"$PY" -m PyInstaller --version >/dev/null 2>&1 \
  || { echo "ERROR: pyinstaller not found — pip install pyinstaller"; exit 1; }

VERSION="$(tr -d '[:space:]' < VERSION)"
TAG="${TABULATION_BUILD_TAG:-windows-x64}"
ZIP="dist/binary/TabulationApp-${VERSION}-${TAG}.zip"

"$PY" -m PyInstaller --noconfirm --clean packaging/windows/TabulationApp.spec
# → dist/TabulationApp/  (one-dir: executable + _internal/)

mkdir -p dist/binary
rm -f "$ZIP"
# From inside dist/, "../dist/binary/..." resolves back to the repo's dist/binary/.
( cd dist && "$PY" -m zipfile -c "../$ZIP" TabulationApp )

echo "built $(du -h "$ZIP" | cut -f1)  $ZIP"