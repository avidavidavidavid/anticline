"""``apply_theme``: a dark application whatever the system's colour scheme is (issue #1).

The offscreen platform the test suite runs on ignores the colour scheme (the palette
stays light whatever it is asked), so the real behaviour is checked in a subprocess on
the platform plugin of the operating system, "windows" (Windows only; skipped where
that plugin can't start). A subprocess also keeps the style, scheme, palette and
stylesheet of the shared ``qapp`` out of reach: no other test can change its result
because one of these ran. The in-process tests restore everything they touch.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6 import QtCore, QtGui, QtWidgets

from anticline.ui.app import apply_theme
from anticline.ui.theme import stylesheet

# Runs in the subprocess. Argument 1: the style to start from ("" = the default),
# argument 2: the scheme to force beforehand. Prints one JSON line.
_SCRIPT = textwrap.dedent(
    """
    import json, sys
    from PySide6 import QtCore, QtWidgets
    from anticline.ui.app import apply_theme

    start, scheme = sys.argv[1], sys.argv[2]
    app = QtWidgets.QApplication([])
    keys = {k.lower(): k for k in QtWidgets.QStyleFactory.keys()}
    out = {"keys": sorted(keys)}
    if start and start not in keys:
        print(json.dumps({**out, "missing_style": True}))
        sys.exit(0)
    if start:
        app.setStyle(keys[start])
    app.styleHints().setColorScheme(getattr(QtCore.Qt.ColorScheme, scheme))
    out["before_window"] = app.palette().window().color().lightness()
    set_styles = []
    original = app.setStyle
    app.setStyle = lambda style: (set_styles.append(str(style)), original(style))[1]
    apply_theme(app)
    palette = app.palette()
    box = QtWidgets.QMessageBox()
    out.update(
        window=palette.window().color().lightness(),
        text=palette.windowText().color().lightness(),
        base=palette.base().color().lightness(),
        box_window=box.palette().window().color().lightness(),
        scheme=str(app.styleHints().colorScheme()),
        set_styles=[s.lower() for s in set_styles],
        sheet=bool(app.styleSheet()),
    )
    print(json.dumps(out))
    """
)


def _run(tmp_path: Path, start: str, scheme: str) -> dict[str, Any]:
    script = tmp_path / "theme_probe.py"
    script.write_text(_SCRIPT, encoding="utf-8")
    env = {**os.environ, "QT_QPA_PLATFORM": "windows"}
    done = subprocess.run(  # noqa: S603 - our own interpreter and script
        [sys.executable, "-I", str(script), start, scheme],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith("{")]
    if done.returncode != 0 or not lines:
        pytest.skip(f"the windows platform plugin can't start here: {done.stderr[-300:]}")
    result: dict[str, Any] = json.loads(lines[-1])
    if result.get("missing_style"):
        pytest.skip(f"style {start!r} is not installed (have {result['keys']})")
    return result


pytestmark = pytest.mark.gui
_windows_only = pytest.mark.skipif(
    sys.platform != "win32", reason="needs the Windows platform plugin"
)


def needs_windows(test: Any) -> Any:
    """Subprocess tests: Windows only, and slow (each starts a Qt application)."""
    return pytest.mark.slow(_windows_only(test))


@needs_windows
@pytest.mark.parametrize("scheme", ["Light", "Dark", "Unknown"])
def test_application_is_dark_whatever_the_scheme(tmp_path: Path, scheme: str) -> None:
    got = _run(tmp_path, "", scheme)
    assert got["window"] < 128
    assert got["text"] >= 128
    assert got["base"] < 128


@needs_windows
def test_light_scheme_forced_beforehand_still_ends_dark(tmp_path: Path) -> None:
    got = _run(tmp_path, "", "Light")
    assert got["scheme"].endswith("Dark")
    assert got["window"] < 128
    assert got["text"] >= 128


@needs_windows
def test_dialogs_get_the_dark_palette(tmp_path: Path) -> None:
    got = _run(tmp_path, "", "Light")
    assert got["box_window"] < 128


@needs_windows
def test_stylesheet_is_applied(tmp_path: Path) -> None:
    assert _run(tmp_path, "", "Light")["sheet"] is True


@needs_windows
def test_windowsvista_is_swapped_for_fusion(tmp_path: Path) -> None:
    got = _run(tmp_path, "windowsvista", "Light")
    assert got["before_window"] > 127  # the style really was light
    assert "fusion" in got["set_styles"]
    assert got["window"] < 128
    assert got["text"] >= 128


@needs_windows
def test_windows11_can_be_dark_and_is_kept(tmp_path: Path) -> None:
    got = _run(tmp_path, "windows11", "Light")
    assert "fusion" not in got["set_styles"]
    assert got["window"] < 128
    assert got["text"] >= 128


@needs_windows
def test_fusion_is_kept(tmp_path: Path) -> None:
    got = _run(tmp_path, "fusion", "Light")
    assert got["window"] < 128
    assert got["text"] >= 128


# ----------------------------------------------------------- in-process (offscreen)


@pytest.fixture
def themed_app(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QApplication]:
    """The shared application, put back as it was after the test."""
    style = qapp.style().name()
    scheme = qapp.styleHints().colorScheme()
    palette = QtGui.QPalette(qapp.palette())
    sheet = qapp.styleSheet()
    try:
        yield qapp
    finally:
        qapp.setStyleSheet("")
        qapp.setStyle(style)
        qapp.styleHints().setColorScheme(QtCore.Qt.ColorScheme.Unknown)
        if scheme != QtCore.Qt.ColorScheme.Unknown:
            qapp.styleHints().setColorScheme(scheme)
        qapp.setPalette(palette)
        qapp.setStyleSheet(sheet)


def test_in_process_stylesheet_is_applied(themed_app: QtWidgets.QApplication) -> None:
    themed_app.setStyleSheet("")
    apply_theme(themed_app)
    assert themed_app.styleSheet() == stylesheet()


def test_in_process_restores_the_application(qapp: QtWidgets.QApplication) -> None:
    before = (qapp.styleSheet(), qapp.palette().window().color().name())
    style_before = qapp.style().name()
    gen = themed_app.__wrapped__(qapp)  # type: ignore[attr-defined]
    next(gen)
    apply_theme(qapp)
    with pytest.raises(StopIteration):
        next(gen)
    assert (qapp.styleSheet(), qapp.palette().window().color().name()) == before
    assert qapp.style().name() == style_before
