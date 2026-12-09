#!/usr/bin/env bash
# Build a one-dir PyInstaller binary and zip it for GitHub Release upload.
#
#   bash scripts/build-windows-binary.sh            # app  → TabulationApp.exe (entry.py)
#   bash scripts/build-windows-binary.sh launcher   # launch → TabulationLauncher.exe (launcher.py)
#
# Runs anywhere PyInstaller works: CI builds the real thing on windows-latest
# (a Windows exe cannot be cross-built from Linux); the identical specs are
# smoke-built on Linux to validate the entry points before tagging.
# Output: dist/binary/<Name>-<VERSION>-<TABULATION_BUILD_TAG>.zip
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-python3}"
# Resolve a repo-relative PYTHON (e.g. .venv/bin/python) to absolute, because the zip
# step runs from dist/ and would otherwise lose it.
[[ $PY == */* ]] && PY="$PWD/$PY"
"$PY" -m PyInstaller --version >/dev/null 2>&1 \
  || { echo "ERROR: pyinstaller not found; pip install pyinstaller"; exit 1; }

TARGET="${1:-app}"
case "$TARGET" in
  app)      SPEC="packaging/windows/TabulationApp.spec";       NAME="TabulationApp" ;;
  launcher) SPEC="packaging/windows/TabulationLauncher.spec"; NAME="TabulationLauncher" ;;
  *) echo "ERROR: unknown target '$TARGET' (use: app | launcher)" >&2; exit 1 ;;
esac

VERSION="$(tr -d '[:space:]' < VERSION)"
TAG="${TABULATION_BUILD_TAG:-windows-x64}"
ZIP="dist/binary/${NAME}-${VERSION}-${TAG}.zip"

"$PY" -m PyInstaller --noconfirm --clean "$SPEC"
# → dist/<NAME>/  (one-dir: executable + _internal/)

mkdir -p dist/binary
rm -f "$ZIP"
# From inside dist/, "../dist/binary/..." resolves back to the repo's dist/binary/.
( cd dist && "$PY" -m zipfile -c "../$ZIP" "$NAME" )

echo "built $(du -h "$ZIP" | cut -f1)  $ZIP"