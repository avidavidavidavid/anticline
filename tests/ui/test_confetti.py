"""The first-non-planar-slice confetti: the burst's motion and when the window fires it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.body import BodyKind, Role, body_from_mesh
from anticline.model.project import Plate, Project
from anticline.settings.prefs import load_prefs
from anticline.ui import confetti
from anticline.ui import window as window_module
from anticline.ui.confetti import DURATION_S, PALETTE, ConfettiBurst
from anticline.ui.startup import load_startup

# ------------------------------------------------------------------------ the burst


def test_a_burst_has_one_position_and_colour_per_piece() -> None:
    burst = ConfettiBurst.make(800.0, 600.0, seed=1, count=50)
    assert burst.positions(0.0).shape == (50, 3)
    assert burst.colors(0.0).shape == (50, 4)
    assert burst.positions(0.0).dtype == np.float32


def test_pieces_start_at_the_top_and_fall() -> None:
    burst = ConfettiBurst.make(800.0, 600.0, seed=2)
    start = burst.positions(0.0)
    assert (start[:, 1] >= 600.0).all()  # at or above the top edge (y up)
    # across the width, give or take the flutter (at most 26 px)
    assert (start[:, 0] >= -26.0).all()
    assert (start[:, 0] <= 826.0).all()
    later = burst.positions(DURATION_S * 0.9)
    assert later[:, 1].mean() < start[:, 1].mean() - 300.0


def test_the_same_seed_gives_the_same_burst() -> None:
    a = ConfettiBurst.make(800.0, 600.0, seed=3)
    b = ConfettiBurst.make(800.0, 600.0, seed=3)
    np.testing.assert_array_equal(a.positions(1.0), b.positions(1.0))


def test_pieces_fade_out_and_the_burst_ends() -> None:
    burst = ConfettiBurst.make(800.0, 600.0, seed=4)
    assert burst.colors(0.0)[:, 3].min() == pytest.approx(1.0)
    assert burst.colors(DURATION_S)[:, 3].max() == pytest.approx(0.0)
    assert not burst.done(DURATION_S - 0.01)
    assert burst.done(DURATION_S)


def test_colours_come_from_the_palette() -> None:
    burst = ConfettiBurst.make(800.0, 600.0, seed=5)
    palette = np.asarray(PALETTE, dtype=np.float32)
    for rgb in burst.colors(0.0)[:, :3]:
        assert np.isclose(palette, rgb).all(axis=1).any()


# ------------------------------------------------------------------------ the window


class _FakeViewport:
    """A GPU-free viewport that counts celebrations and ignores every other call."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.celebrations = 0

    def celebrate(self) -> None:
        self.celebrations += 1

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


def _sheet(role: Role) -> Any:
    """A 10 mm square sheet: a part, or a surface with the Anchor role."""
    mesh = TriMesh(
        vertices=np.array([[0, 0, 5], [10, 0, 5], [10, 10, 5], [0, 10, 5]], np.float64),
        faces=np.array([[0, 1, 2], [0, 2, 3]], np.int32),
    )
    kind = BodyKind.SURFACE if role is Role.ANCHOR else BodyKind.SOLID
    return body_from_mesh(f"sheet-{role.value}", "sheet", mesh, kind=kind, role=role)


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    monkeypatch.setattr(window_module, "animations_enabled", lambda: True)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    return w


def _project(*roles: Role) -> Project:
    return Project(plates=(Plate(bodies=tuple(_sheet(r) for r in roles)),))


def test_the_first_slice_with_an_anchor_celebrates_once(win: Any, tmp_path: Path) -> None:
    win._maybe_celebrate(_project(Role.PART, Role.ANCHOR))
    win._maybe_celebrate(_project(Role.PART, Role.ANCHOR))
    assert win.viewport.celebrations == 1
    prefs, _warnings = load_prefs(tmp_path)
    assert prefs.extensions.get(window_module.CELEBRATED_KEY) is True


def test_a_flat_slice_does_not_celebrate(win: Any) -> None:
    win._maybe_celebrate(_project(Role.PART))
    assert win.viewport.celebrations == 0
    assert window_module.CELEBRATED_KEY not in win._prefs.extensions


def test_animations_off_skips_the_burst_but_remembers_it(
    win: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(window_module, "animations_enabled", lambda: False)
    win._maybe_celebrate(_project(Role.PART, Role.ANCHOR))
    assert win.viewport.celebrations == 0
    assert win._prefs.extensions.get(window_module.CELEBRATED_KEY) is True


def test_animations_enabled_answers_a_bool() -> None:
    assert isinstance(confetti.animations_enabled(), bool)
