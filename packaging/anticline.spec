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
#
# OpenSSL must be the one Python was built with (the update check needs it). A Qt plug-in
# asks for the same file names, and PyInstaller then takes the first copy on the PATH:
# Git's, with which the app doesn't even start (2026-12-29).
import os
import sys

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
own_dlls = os.path.join(sys.base_prefix, "DLLs")
for i, (name, _source, kind) in enumerate(a.binaries):
    if os.path.basename(name).lower().startswith(("libcrypto-", "libssl-")):
        own = os.path.join(own_dlls, os.path.basename(name))
        if not os.path.isfile(own):
            raise SystemExit(f"Python has no {name} of its own")
        a.binaries[i] = (os.path.basename(name), own, kind)
# Nothing from other programs on the PATH, whatever its name.
own_places = tuple(
    os.path.normcase(os.path.abspath(place)) + os.sep
    for place in (root, sys.prefix, sys.base_prefix, os.environ.get("SystemRoot", r"C:\Windows"))
)
if strangers := sorted(
    {src for _n, src, _k in a.binaries if not os.path.normcase(src).startswith(own_places)}
):
    raise SystemExit(f"these come from other programs on this PC: {strangers}")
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
