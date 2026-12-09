# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — one-dir console build of launcher.py (the all-in-one entry).

Companion to TabulationApp.spec (which builds packaging/windows/entry.py): this
one compiles the *launcher* itself, so a single exe can install / update / serve /
status / close / firewall on any Windows box — no venv, no Python needed at
runtime. Built with:

    pyinstaller --noconfirm packaging/windows/TabulationLauncher.spec
    (or: bash scripts/build-windows-binary.sh launcher)

Frozen-mode contract (see the header of launcher.py): user data (.env,
db.sqlite3, staticfiles/, media/) lives next to the exe via TABULATION_APP_DIR;
the read-only code tree (templates/static/VERSION) is found through
TABULATION_BUNDLE_DIR = sys._MEIPASS — the same split settings.py honours. One-dir
(exe + _internal/) for fast cold start and writable user data beside the exe.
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
    (os.path.join(ROOT, "VERSION"), "."),  # app_version template tag + banner read this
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
    # Frozen serve() imports these inside a function — harmless to list twice;
    # guarantees they're bundled even if analysis ever misses a function body.
    "daphne.server",
    "asgiref.compatibility",
]

# django.contrib.admin (and friends) load their templates/static from package
# data paths, not from our tree — collect them out of the installed Django.
django_datas = collect_data_files("django", includes=["**/templates/**", "**/static/**"])

a = Analysis(
    [os.path.join(ROOT, "launcher.py")],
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
    name="TabulationLauncher",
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
    name="TabulationLauncher",
)