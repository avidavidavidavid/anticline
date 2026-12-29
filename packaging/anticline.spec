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
# From PySide6-Addons only the web view for the Printers tab is shipped (ADR-0029).
# PyInstaller has no hook for it, so its plug-in is named here; the check below stops the
# build if it is missing, or if a browser engine or another part of Addons came along.
#
# Libraries are looked up on the PATH, so the build sees only Windows and Python there.
# With the whole PATH, the first copy of a name wins, whoever it belongs to: an app built
# on a PC with Git got Git's OpenSSL and didn't start, and GitHub's build machine put some
# 50 files of a Java installation into the releases (2026-12-29).
import os
import sys

import PySide6
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = os.path.dirname(SPECPATH)  # noqa: F821 - defined by PyInstaller
src = os.path.join(root, "src")

WEB_PLUGIN = "qtwebview_webview2.dll"
WEB_FILES = {"qtwebview.pyd", "qt6webview.dll", WEB_PLUGIN}
# Beginnings of file names, in small letters.
NOT_SHIPPED = (
    "qt6webengine", "qtwebengine", "qtwebview_webengine", "qt6webviewquick", "qt6webchannel",
    "qt6multimedia", "qt63d", "qt6quick3d", "qt6charts", "avcodec", "avformat", "avutil",
    "swscale", "swresample",
)

windows = os.environ.get("SystemRoot", r"C:\Windows")
python_dlls = os.path.join(sys.base_prefix, "DLLs")
os.environ["PATH"] = os.pathsep.join(
    [os.path.join(windows, "System32"), windows, sys.base_prefix, python_dlls]
)

a = Analysis(  # noqa: F821
    [os.path.join(src, "anticline", "__main__.py")],
    pathex=[src],
    binaries=[
        (
            os.path.join(os.path.dirname(PySide6.__file__), "plugins", "webview", WEB_PLUGIN),
            os.path.join("PySide6", "plugins", "webview"),
        )
    ],
    datas=collect_data_files("anticline"),
    hiddenimports=collect_submodules("anticline"),
    excludes=["pytest", "hypothesis", "mypy", "ruff"],
    noarchive=False,
)
# Qt's OpenSSL plug-in isn't used, and asks for files that not every Python has.
a.binaries = [b for b in a.binaries if os.path.basename(b[0]).lower() != "qopensslbackend.dll"]
for part in ("libcrypto-", "libssl-"):
    if not any(name.lower().startswith(part) for name, _source, _kind in a.binaries):
        raise SystemExit(f"Python's own {part}*.dll is missing: the app wouldn't start")
# Nothing from other programs, however it got here. Real paths: uv's Python has two names.
def real(path):
    return os.path.normcase(os.path.realpath(path))


own_places = tuple(
    real(place) + os.sep for place in (root, sys.prefix, sys.base_prefix, windows)
)
if strangers := sorted({b[1] for b in a.binaries if not real(b[1]).startswith(own_places)}):
    raise SystemExit(f"these come from other programs on this PC: {strangers}")
names = {os.path.basename(entry[0]).lower() for entry in [*a.binaries, *a.datas]}
if missing := WEB_FILES - names:
    raise SystemExit(f"the Printers tab's web view is missing: {sorted(missing)}")
if extra := sorted(name for name in names if name.startswith(NOT_SHIPPED)):
    raise SystemExit(f"these must not be shipped: {extra}")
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
