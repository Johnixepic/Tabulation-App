#!/usr/bin/env bash
# make-bundle.sh — build a zero-internet install bundle zip.
#
#   bash scripts/make-bundle.sh                # Linux bundle (this machine's Python)
#   bash scripts/make-bundle.sh win64          # Windows x64 bundle (Python 3.12 wheels)
#   bash scripts/make-bundle.sh win64 3.11     # ...targeting Python 3.11 instead
#
# A bundle = a snapshot of the committed code (git HEAD, via git archive) plus
# pre-downloaded wheels in vendor/. Unzip on the target machine and run
# setup.bat / setup.sh — they detect vendor/ and install with --no-index, so
# the venue machine needs no internet at all.
#
# Output: dist/TabulationApp-<VERSION>-<target>.zip
set -euo pipefail
cd "$(dirname "$0")/.."

TARGET="${1:-linux}"
PYVER="${2:-}"
VERSION="$(tr -d '[:space:]' < VERSION)"
[[ -n "$VERSION" ]] || { echo "ERROR: empty VERSION file"; exit 1; }

command -v git >/dev/null || { echo "ERROR: git not found"; exit 1; }
PY=".venv/bin/python"
[[ -x "$PY" ]] || PY="python3"   # fall back to system python for pip download

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

# --- 1. Code snapshot from HEAD (release state, not uncommitted edits) ----------
if [[ -n "$(git status --porcelain | grep -v '^??' || true)" ]]; then
  echo "WARNING: uncommitted tracked changes exist — bundling HEAD ($(git rev-parse --short HEAD)) only."
fi
echo "== Snapshotting code from HEAD =="
git archive HEAD | tar -x -C "$STAGE"

# --- 2. Wheels --------------------------------------------------------------------
mkdir "$STAGE/vendor"
echo "== Downloading wheels ($TARGET${PYVER:+, Python $PYVER}) =="
if [[ "$TARGET" == "win64" ]]; then
  # Cross-platform download: must be binary-only wheels for the target Python.
  PYVER="${PYVER:-3.12}"
  "$PY" -m pip download -r requirements.txt -d "$STAGE/vendor" \
    --platform win_amd64 --only-binary=:all: --python-version "$PYVER" >/dev/null
else
  # Native target: wheels must match the interpreter setup.sh will build the
  # venv from ON THE TARGET (system python3) — not this repo's .venv, whose
  # version may differ. Override with an explicit minor version if needed:
  #   bash scripts/make-bundle.sh linux 3.12
  PYVER="${PYVER:-$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')}"
  "$PY" -m pip download -r requirements.txt -d "$STAGE/vendor" \
    --only-binary=:all: --python-version "$PYVER" >/dev/null
fi
echo "   $(ls "$STAGE/vendor" | wc -l) wheels vendored (Python $PYVER)."

# --- 3. Install note shipped inside the bundle --------------------------------------
cat > "$STAGE/INSTALL-BUNDLE.txt" <<EOF
Tabulation App v$VERSION — offline install bundle ($TARGET)
================================================================

1. Unzip this folder anywhere (e.g. C:\\TabulationApp or ~/tabulation-app).
2. Run the installer — it installs everything from vendor/ with NO internet:
     Windows:    double-click setup.bat
     Linux/macOS: bash setup.sh
   If setup reports a wheel/platform mismatch, the bundle was built for a
   different Python version than the target's — rebuild matching it:
     bash scripts/make-bundle.sh            (Linux, uses local python3)
     bash scripts/make-bundle.sh linux 3.12 (Linux, targeted Python)
     bash scripts/make-bundle.sh win64 3.12 (Windows x64, targeted Python)
3. Start the server: TabulationApp.bat (Windows) / ./TabulationApp.sh
4. Judges connect to http://<this-machine-ip>:2105/

To update later from a git clone, use update.bat / update.sh instead.
EOF

# --- 4. Zip ---------------------------------------------------------------------------
mkdir -p dist
ZIP="dist/TabulationApp-$VERSION-$TARGET.zip"
"$PY" - "$STAGE" "$ZIP" <<'PYEOF'
import sys, zipfile
from pathlib import Path
stage, dest = Path(sys.argv[1]), Path(sys.argv[2])
with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(stage.rglob("*")):
        if p.is_file():
            z.write(p, p.relative_to(stage))
PYEOF

echo
echo "== Bundle ready: $ZIP ($(du -h "$ZIP" | cut -f1)) =="