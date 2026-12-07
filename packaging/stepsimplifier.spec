# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for STEP Simplifier (Windows / macOS Intel / macOS Apple Silicon / Linux)
#   pyinstaller packaging/stepsimplifier.spec --noconfirm
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules

block_cipher = None
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas, binaries, hiddenimports = [], [], []

# Open CASCADE bindings: the extension module + every bundled OCCT shared library.
d, b, h = collect_all("OCP")
datas += d
binaries += b
hiddenimports += h
# OCP links against a few VTK shared libraries shipped in vtkmodules (TKIVtk):
# PyInstaller's dependency analysis picks up exactly the ones that are needed.
# Set STEPSIMP_ALL_VTK=1 to force the whole VTK library set if a platform misses one.
if os.environ.get("STEPSIMP_ALL_VTK"):
    binaries += collect_dynamic_libs("vtkmodules")
hiddenimports += collect_submodules("stepsimplifier")
hiddenimports += ["numpy"]

icon_file = None
if sys.platform == "win32" and os.path.exists(os.path.join(ROOT, "packaging", "icon.ico")):
    icon_file = os.path.join(ROOT, "packaging", "icon.ico")
elif sys.platform == "darwin" and os.path.exists(os.path.join(ROOT, "packaging", "icon.icns")):
    icon_file = os.path.join(ROOT, "packaging", "icon.icns")

a = Analysis(
    [os.path.join(ROOT, "packaging", "launcher.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PyQt5", "PyQt6", "PySide2", "IPython", "pytest"],
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="STEPSimplifier",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=icon_file,
    target_arch=os.environ.get("TARGET_ARCH") or None,
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="STEPSimplifier")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="STEP Simplifier.app",
        icon=icon_file,
        bundle_identifier="com.roanyromano.stepsimplifier",
        info_plist={
            "CFBundleName": "STEP Simplifier",
            "CFBundleDisplayName": "STEP Simplifier",
            "CFBundleShortVersionString": "1.1.0",
            "NSHumanReadableCopyright": "© 2026 Roany Romano",
            "NSHighResolutionCapable": True,
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "STEP model",
                "CFBundleTypeExtensions": ["step", "stp", "iges", "igs", "brep", "ssproj"],
                "CFBundleTypeRole": "Editor",
            }],
        },
    )
