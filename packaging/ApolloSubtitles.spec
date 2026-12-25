# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: build ApolloSubtitles.app (GUI) that doubles as a CLI.

Run via packaging/build_app.sh, which supplies the interpreter and paths.
"""

import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
STATIC = os.path.join(ROOT, "apollosubtitles", "ui", "static")
RESOURCES = os.path.join(ROOT, "apollosubtitles", "resources")

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[
        (STATIC, os.path.join("apollosubtitles", "ui", "static")),
        (RESOURCES, os.path.join("apollosubtitles", "resources")),
    ],
    hiddenimports=[
        "webview.platforms.cocoa",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ApolloSubtitles",
    debug=False,
    strip=False,
    upx=False,
    # Console bootloader so stdout/stderr work when invoked as a CLI. On macOS,
    # Finder launches the bundle via LaunchServices with no TTY, so double-click
    # still opens the GUI without a terminal window.
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ApolloSubtitles",
)

app = BUNDLE(
    coll,
    name="ApolloSubtitles.app",
    icon=None,
    bundle_identifier="app.apollosubtitles.ApolloSubtitles",
    info_plist={
        "CFBundleName": "ApolloSubtitles",
        "CFBundleDisplayName": "ApolloSubtitles",
        "CFBundleShortVersionString": "0.6.0",
        "CFBundleVersion": "0.6.0",
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "MIT License",
        "LSApplicationCategoryType": "public.app-category.video",
    },
)
