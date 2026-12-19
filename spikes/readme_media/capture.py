"""Capture README images: real slices of the showcase pieces in the app's Preview.

Usage (from the repo root, on a machine with a GPU and a display):

    uv run python spikes/readme_media/capture.py docs/images

For each shot it puts a test piece on the plate, slices it, colours the toolpath,
moves the camera close, sets the "Show up to" point and grabs the viewport from the
screen (the canvas presents to the screen, ADR-0003, so ``QWidget.grab`` can't see it).
Throwaway tooling: it reaches into private window attributes on purpose.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtWidgets
from rendercanvas.qt import loop

from anticline.model.project import Plate
from anticline.testprints import PLATE_CENTRE, pillar_plate
from anticline.core.paths import user_data_dir
from anticline.ui.startup import load_startup
from anticline.ui.theme import stylesheet
from anticline.ui.window import MainWindow
from anticline.ui.viewport import select_gpu


@dataclass(frozen=True)
class Shot:
    """One image: what to slice and how to frame it."""

    name: str
    plate: Callable[[], Plate]
    color: str  # one of the viewport COLOR_MODES
    show_fraction: float  # how much of the toolpath to show (0..1)
    direction: tuple[float, float, float]  # camera direction from the target
    distance_mm: float
    target_z_mm: float
    frames: int = 0  # > 0: also record an animation sweeping "Show up to"
    sweep_from: float = 0.15  # where the animation's sweep starts (0..1)


SHOTS = (
    Shot("wave-pillar-cut", lambda: pillar_plate("wave_surface"), "height", 0.52,
         (-0.55, -0.75, 0.62), 62.0, 9.0),
    Shot("wave-pillar", lambda: pillar_plate("wave_surface"), "feature", 1.0,
         (-0.55, -0.75, 0.55), 66.0, 10.0),
    Shot("angled-pillar-cut", lambda: pillar_plate("angled_surface"), "height", 0.55,
         (-0.6, -0.7, 0.6), 62.0, 9.0),
    Shot("wave-pillar-build", lambda: pillar_plate("wave_surface"), "height", 1.0,
         (-0.55, -0.75, 0.62), 62.0, 9.0, frames=48),
)
WIDTH_PX = 1400
FRAME_WIDTH_PX = 960
FRAME_MS = 160


def grab(widget: QtWidgets.QWidget, path: Path, width_px: int = WIDTH_PX) -> None:
    """Grab ``widget``'s area from the screen and save it, scaled to ``width_px``."""
    screen = widget.screen()
    top_left = widget.mapToGlobal(QtCore.QPoint(0, 0))
    geo = screen.geometry()  # grabWindow(0, ...) counts from this screen's corner
    pixmap = screen.grabWindow(
        0, top_left.x() - geo.x(), top_left.y() - geo.y(), widget.width(), widget.height()
    )
    pixmap = pixmap.scaledToWidth(width_px, QtCore.Qt.TransformationMode.SmoothTransformation)
    print("saved" if pixmap.save(str(path), "PNG") else "FAILED", path)


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "out/readme_media")
    out.mkdir(parents=True, exist_ok=True)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([sys.argv[0]])
    assert isinstance(app, QtWidgets.QApplication)
    app.setStyleSheet(stylesheet())
    window = MainWindow(load_startup(user_data_dir(), with_models=False), select_gpu(),
                        preload_toolhead=False)
    window.showMaximized()  # as the app does; a fixed size can overflow a scaled screen
    queue = list(SHOTS)
    state: dict[str, object] = {}

    def next_shot() -> None:
        if not queue:
            window.close()
            return
        shot = queue.pop(0)
        state["shot"] = shot
        window.commit(window.project.with_plate(plate_for(shot)))
        QtCore.QTimer.singleShot(800, window.slice_now)
        QtCore.QTimer.singleShot(1500, wait_sliced)

    def plate_for(shot: Shot) -> Plate:
        return shot.plate()

    def wait_sliced() -> None:
        if window._job is not None or window._slice is None:  # noqa: SLF001 - spike
            QtCore.QTimer.singleShot(500, wait_sliced)
            return
        shot = state["shot"]
        assert isinstance(shot, Shot)
        window.set_color_mode(shot.color)
        slider = window.preview_slider
        slider.setValue(int(round(slider.maximum() * shot.show_fraction)))
        frame(shot)
        QtCore.QTimer.singleShot(1500, lambda: shoot(shot))

    def frame(shot: Shot) -> None:
        target = (PLATE_CENTRE[0], PLATE_CENTRE[1], shot.target_z_mm)  # pieces sit here
        d = np.asarray(shot.direction, dtype=float)
        d /= np.linalg.norm(d)
        eye = tuple(float(v) for v in np.asarray(target) + shot.distance_mm * d)
        viewport = window.viewport
        viewport._camera.local.position = eye  # noqa: SLF001 - spike
        viewport._camera.show_pos(target, up=(0.0, 0.0, 1.0))  # noqa: SLF001 - spike

    def shoot(shot: Shot) -> None:
        if shot.frames:
            folder = out / "frames" / shot.name
            folder.mkdir(parents=True, exist_ok=True)
            animate(shot, folder, 0)
            return
        grab(window.viewport.widget, out / f"{shot.name}.png")
        grab(window, out / f"{shot.name}-window.png")
        QtCore.QTimer.singleShot(300, next_shot)

    def animate(shot: Shot, folder: Path, i: int) -> None:
        """Step the "Show up to" slider and grab one frame per step."""
        if i > 0:
            grab(window.viewport.widget, folder / f"{i - 1:03d}.png", FRAME_WIDTH_PX)
        if i == shot.frames:
            QtCore.QTimer.singleShot(300, next_shot)
            return
        slider = window.preview_slider
        f = shot.sweep_from + (1.0 - shot.sweep_from) * i / (shot.frames - 1)
        slider.setValue(int(round(slider.maximum() * f)))
        QtCore.QTimer.singleShot(FRAME_MS, lambda: animate(shot, folder, i + 1))

    QtCore.QTimer.singleShot(1500, next_shot)
    loop.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
