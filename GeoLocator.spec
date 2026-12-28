# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the portable GeoLocator 1.0.0 Windows executable.

Build (from the project root):
    $env:PYTHONPATH = "$PWD;$PWD/.deps;$PWD/.builddeps"
    python -m PyInstaller --noconfirm --clean GeoLocator.spec

Output: dist/GeoLocator.exe (one-file, no console window).
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve()

datas = []
for folder in ("data", "assets"):
    base = ROOT / folder
    for p in base.rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts:
            datas.append((str(p), str(p.parent.relative_to(ROOT))))

# Rasterio and pyogrio carry GDAL/PROJ data and delvewheel DLL directories that have
# no PyInstaller std hook. Register the DLL dirs under the exact names the wheel patch
# looks for next to their package directories, and include their GDAL/PROJ data.
for pkg, libname in (("rasterio", "rasterio.libs"), ("pyogrio", "pyogrio.libs")):
    try:
        mod = __import__(pkg)
        pkg_dir = Path(mod.__file__).resolve().parent
        datas += collect_data_files(pkg)
        libs = pkg_dir.parent / libname
        if libs.is_dir():
            datas += [(str(f), libname) for f in libs.iterdir() if f.is_file()]
            print(f"[spec] bundled {libname}: {len(list(libs.iterdir()))} files")
    except Exception as exc:  # pragma: no cover - diagnostic for build machines
        print(f"[spec] WARNING could not collect {pkg}: {exc}")

hiddenimports = []
# Cython extensions imported lazily/dynamically by rasterio/pyogrio (e.g. rasterio.sample
# is loaded from rasterio._io at runtime, which static analysis cannot see).
for pkg in ("rasterio", "pyogrio"):
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception as exc:  # pragma: no cover
        print(f"[spec] WARNING could not collect submodules of {pkg}: {exc}")

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT), str(ROOT / ".deps")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "IPython", "matplotlib"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="GeoLocator",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "geolocator.ico"),
    version=str(ROOT / "build_files" / "version_info.txt"),
)
