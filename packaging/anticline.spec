# PyInstaller spec for the coworker build (S25, 2026-12-12).
#
# Build (from the repo root):
#   uv run pyinstaller packaging/anticline.spec --noconfirm --distpath out/dist --workpath out/build
#
# Onedir and windowed, as the S1 packaging check (spikes/viewport/demo.spec, PLAN S1).
# The package's own data (machine configs, presets, G-code templates, UI assets) is
# collected with the package; the dev test models and the Bambu print-head CAD in
# 3d_models/ are not shipped (the app starts with an empty plate when frozen).
# File imports run in a contained worker: the exe re-runs itself with
# --anticline-worker (io.worker_process, allow-listed modules only).
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = os.path.dirname(SPECPATH)  # noqa: F821 - defined by PyInstaller
src = os.path.join(root, "src")

a = Analysis(  # noqa: F821
    [os.path.join(src, "anticline", "__main__.py")],
    pathex=[src],
    datas=collect_data_files("anticline"),
    hiddenimports=collect_submodules("anticline"),
    excludes=["pytest", "hypothesis", "mypy", "ruff"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Anticline",
    console=False,
    upx=False,
    icon=os.path.join(root, "packaging", "anticline.ico"),
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name="Anticline",
)
