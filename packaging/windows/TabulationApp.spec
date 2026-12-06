# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — one-dir console build of the Tabulation App binary.

Built by scripts/build-windows-binary.sh (CI: windows-latest, Python 3.12).
The same spec is smoke-built on Linux to validate entry.py before a release tag;
only the final executable differs per platform. One-dir (exe + _internal/) is
deliberate over one-file: faster cold start, no temp-dir extraction of ~100 MB,
and user data stays next to the exe (see entry.py::_app_dir).
"""

import os

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# SPECPATH is packaging/windows/ — walk up to the repo root so the spec works
# no matter where it's invoked from.
ROOT = os.path.dirname(os.path.dirname(SPECPATH))

# Shipped read-only inside _internal/ — settings.py finds them via BUNDLE_DIR.
app_datas = [
    (os.path.join(ROOT, "tabapp", "templates"), os.path.join("tabapp", "templates")),
    (os.path.join(ROOT, "tabapp", "static"), os.path.join("tabapp", "static")),  # css+js+Inter fonts
    (os.path.join(ROOT, "VERSION"), "."),  # app_version template tag reads this
]

hiddenimports = collect_submodules("tabapp") + [
    # Migrations + templatetags are imported dynamically by Django — covered by
    # collect_submodules above; these are string-referenced modules the static
    # analyser cannot see:
    "config.settings",
    "config.urls",
    "config.asgi",
    "channels.layers",          # CHANNEL_LAYERS BACKEND string
    "whitenoise.middleware",    # MIDDLEWARE entry
]

# django.contrib.admin (and friends) load their templates/static from package
# data paths, not from our tree — collect them out of the installed Django.
django_datas = collect_data_files("django", includes=["**/templates/**", "**/static/**"])

a = Analysis(
    [os.path.join(ROOT, "packaging", "windows", "entry.py")],
    pathex=[ROOT],
    binaries=[],
    datas=app_datas + django_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "test"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TabulationApp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # staff see startup logs; Ctrl+C stops the server
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="TabulationApp",
)