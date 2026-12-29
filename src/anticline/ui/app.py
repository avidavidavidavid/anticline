"""Application entry point: ``uv run anticline`` or ``python -m anticline``.

Context:
    Creates the Qt application with the dark theme, picks the GPU, loads configs and
    the start-up models, opens the main window and runs the rendercanvas event loop
    (ADR-0003). ``--smoke SECONDS`` opens the window and quits after that long, for
    automated launch checks.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from PySide6 import QtCore, QtWidgets
from rendercanvas.qt import loop

from anticline import __version__
from anticline.core.debuglog import setup_logging
from anticline.core.paths import local_data_dir, user_data_dir
from anticline.core.session_dir import sweep_stale_sessions
from anticline.ui.assets import app_icon
from anticline.ui.maximized import open_maximized
from anticline.ui.presets_ui import warn
from anticline.ui.startup import load_startup
from anticline.ui.theme import stylesheet
from anticline.ui.viewport import select_gpu
from anticline.ui.web_view import clean_web_data
from anticline.ui.window import MainWindow

log = logging.getLogger(__name__)

UPDATE_CHECK_DELAY_MS: Final = 3000
"""The update check waits until the window is up, so it never slows the start."""


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(
        prog="anticline",
        description="Anticline non-planar slicer: starts the app.",
        epilog="Command line, without the UI: anticline slice --help",
    )
    parser.add_argument("--version", action="version", version=f"Anticline {__version__}")
    parser.add_argument("--no-models", action="store_true", help="start with an empty plate")
    parser.add_argument(
        "--smoke",
        type=float,
        metavar="SECONDS",
        help="quit automatically after SECONDS (launch check)",
    )
    parser.add_argument(
        "project",
        nargs="?",
        type=Path,
        help="a .anticline project to open (how Windows opens a double-clicked project)",
    )
    parser.add_argument(
        "--screenshot",
        type=Path,
        metavar="PNG",
        help="with --smoke: save the window, as shown on screen, just before quitting",
    )
    return parser.parse_args(argv)


def grab_screen_region(window: QtWidgets.QWidget, path: Path) -> bool:
    """Save the window's on-screen pixels (the native viewport included) as a PNG.

    Context:
        ``QWidget.grab`` cannot see the screen-present canvas (ADR-0003), so this reads
        the screen instead. Used by ``--smoke --screenshot`` for launch checks.

    Returns:
        True if the image was written.
    """
    screen = window.screen()
    top_left = window.mapToGlobal(QtCore.QPoint(0, 0))
    pixmap = screen.grabWindow(0, top_left.x(), top_left.y(), window.width(), window.height())
    return pixmap.save(str(path), "PNG")


def apply_theme(app: QtWidgets.QApplication) -> None:
    """Make the whole application dark, whatever Windows is set to.

    Context:
        Anticline is dark only (owner decision), and the stylesheet makes all text
        light. Dialogs, message boxes and text fields take their background from the
        system's colour scheme, though, so on a PC in light mode they showed light text
        on white (issue #1). Asking Qt for the dark scheme gives them, their buttons and
        their title bars dark colours. The Windows 10 style has no dark version and
        stays light whatever it is asked, so a style like that is replaced by Fusion,
        Qt's own.
    """
    app.styleHints().setColorScheme(QtCore.Qt.ColorScheme.Dark)
    if app.palette().window().color().lightness() > 127:  # the style ignored the request
        app.setStyle("Fusion")
    app.setStyleSheet(stylesheet())


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Anticline UI.

    Args:
        argv: Command-line arguments without the program name; defaults to ``sys.argv[1:]``.

    Returns:
        The process exit code.
    """
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # Console at INFO as before, plus the background debug log (owner, 2026-12-06).
    setup_logging(local_data_dir() / "logs")  # not roaming (audit F10)
    log.info("Anticline %s starting", __version__)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([sys.argv[0]])
    if not isinstance(app, QtWidgets.QApplication):
        raise RuntimeError("a QCoreApplication without widgets is already running")
    app.setApplicationName("Anticline")
    apply_theme(app)
    app.setWindowIcon(app_icon())
    gpu = select_gpu()
    swept = sweep_stale_sessions()  # temp folders left by runs that crashed (SEC-020)
    if swept:
        log.info("removed %d leftover session folder(s)", len(swept))
    clean_web_data()  # what the printers' pages saved, if the user had it deleted (ADR-0029)
    startup = load_startup(user_data_dir(), with_models=not args.no_models)
    window = MainWindow(startup, gpu, preload_toolhead=True)
    open_maximized(window)  # owner (2026-12-06): it opened small, in a corner
    for message in startup.warnings:
        log.warning("%s", message)
    if startup.warnings:
        QtCore.QTimer.singleShot(
            0,
            # Plain text: warnings quote file contents such as preset names (SEC-011).
            lambda: warn(window, "Anticline", "\n\n".join(startup.warnings)),
        )
    if args.project is not None:
        project: Path = args.project
        QtCore.QTimer.singleShot(0, lambda: window.open_project_path(project, ask=False))
    if args.smoke is None:  # launch checks stay off the network (ADR-0028)
        QtCore.QTimer.singleShot(UPDATE_CHECK_DELAY_MS, window.updates.at_startup)
    if args.smoke is not None:
        close_ms = int(args.smoke * 1000)
        if args.screenshot is not None:
            shot: Path = args.screenshot
            QtCore.QTimer.singleShot(
                max(close_ms - 300, 0),
                lambda: log.info("screenshot saved: %s", grab_screen_region(window, shot)),
            )
        QtCore.QTimer.singleShot(close_ms, window.close)
    loop.run()
    return 0
