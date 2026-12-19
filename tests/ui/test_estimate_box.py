"""The print-estimate box: the viewport's visibility rules and the window's wiring."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import numpy as np
import pygfx as gfx
import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.project import Plate
from anticline.post.bambu import PostSettings, PrintEstimate
from anticline.slicing.planner import SliceResult, SliceSettings, slice_plate
from anticline.toolpath.ir import Toolpath
from anticline.ui import window as window_module
from anticline.ui.startup import load_dev_models, load_startup
from anticline.ui.viewport import Viewport


@pytest.fixture(scope="module")
def a1_mini() -> MachineConfig:
    return builtin_machine_configs()["bambu_a1_mini"]


@pytest.fixture(scope="module")
def cube_toolpath() -> Toolpath:
    cube = load_dev_models()[0][0]
    return slice_plate(Plate(bodies=(cube,)), SliceSettings()).toolpath


LINES = ["Estimate", "Print time: about 5 min 0 s", "Filament: 1.0 g (0.30 m)"]


# ------------------------------------------------------------------------ viewport


def _viewport(monkeypatch: pytest.MonkeyPatch) -> Viewport:
    """A Viewport with only the estimate box's parts built.

    The real constructor needs a GPU surface (it aborts the process without one), so the
    object is created bare and given the scene objects the estimate code touches.
    """
    vp = Viewport.__new__(Viewport)
    vp._estimate_lines = ()
    vp._estimate_top_px = 14.0
    vp._preview_on = False
    vp._estimate = gfx.Text(text=" ", font_size=12, anchor="top-right")
    vp._estimate_box = gfx.Mesh(gfx.plane_geometry(1, 1), gfx.MeshBasicMaterial())
    vp._estimate_edge = gfx.Line(
        gfx.Geometry(positions=np.zeros((5, 3), np.float32)), gfx.LineMaterial()
    )
    for part in (vp._estimate, vp._estimate_box, vp._estimate_edge):
        part.visible = False
    # set_preview's other jobs (toolpath group, gizmo, toolhead) are not under test.
    vp._toolpath_group = gfx.Group()
    vp._objects = gfx.Group()
    vp._toolpath_positions = None
    vp._toolhead_enabled = False
    vp._toolhead_group = gfx.Group()
    vp._gizmo = MagicMock()
    vp._handle_ids = ()
    monkeypatch.setattr(vp, "set_handles", lambda *_a, **_k: None, raising=False)
    return vp


def test_new_viewport_has_no_estimate(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    assert vp.estimate_lines == ()
    assert not vp.estimate_visible


def test_lines_without_preview_stay_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    vp.set_estimate(LINES)
    assert vp.estimate_lines == tuple(LINES)
    assert not vp.estimate_visible


def test_lines_with_preview_on_are_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    vp.set_preview(True)
    vp.set_estimate(LINES)
    assert vp.estimate_visible
    assert vp.estimate_lines == tuple(LINES)


def test_preview_on_after_lines_shows_the_box(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    vp.set_estimate(LINES)
    vp.set_preview(True)
    assert vp.estimate_visible


def test_preview_off_hides_and_on_shows_again(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    vp.set_estimate(LINES)
    vp.set_preview(True)
    vp.set_preview(False)
    assert not vp.estimate_visible
    assert vp.estimate_lines == tuple(LINES)  # kept while hidden
    vp.set_preview(True)
    assert vp.estimate_visible


def test_box_and_border_follow_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    vp.set_preview(True)
    vp.set_estimate(LINES)
    assert vp._estimate.visible
    assert vp._estimate_box.visible
    assert vp._estimate_edge.visible
    vp.set_preview(False)
    assert not vp._estimate.visible
    assert not vp._estimate_box.visible
    assert not vp._estimate_edge.visible


@pytest.mark.parametrize("empty", [None, [], ()])
def test_none_or_empty_clears_and_hides(monkeypatch: pytest.MonkeyPatch, empty: Any) -> None:
    vp = _viewport(monkeypatch)
    vp.set_preview(True)
    vp.set_estimate(LINES)
    assert vp._estimate.visible
    vp.set_estimate(empty)
    assert vp.estimate_lines == ()
    assert not vp.estimate_visible
    vp.set_preview(False)
    vp.set_preview(True)
    assert not vp.estimate_visible  # nothing to show


def test_new_lines_replace_old(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    vp.set_preview(True)
    vp.set_estimate(LINES)
    vp.set_estimate(["Estimate", "Print time: about 1 s"])
    assert vp.estimate_lines == ("Estimate", "Print time: about 1 s")
    assert vp.estimate_visible


def test_place_estimate_puts_box_in_the_top_right_corner(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    vp.set_preview(True)
    vp.set_estimate(LINES)
    vp._place_estimate(800.0, 600.0)
    edge = vp._estimate_edge.geometry.positions.data
    xs, ys = edge[:, 0], edge[:, 1]
    assert edge.shape == (5, 3)
    assert np.allclose(edge[0], edge[4])  # closed outline
    assert xs.max() <= 800.0 + 1e-3
    assert ys.max() <= 600.0 + 1e-3
    assert xs.min() >= 0.0
    assert ys.min() >= 0.0
    # Pinned to the right and top, with the margin left free.
    assert xs.max() > 700.0
    assert ys.max() > 500.0
    # The box mesh covers the outline.
    sx, sy, _ = vp._estimate_box.local.scale
    assert sx == pytest.approx(xs.max() - xs.min(), abs=1e-3)
    assert sy == pytest.approx(ys.max() - ys.min(), abs=1e-3)


# -------------------------------------------------------------------------- window


class _FakeViewport:
    """A GPU-free viewport that records the estimate and ignores everything else."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.toolpath: Any = None
        self.estimate: Any = "unset"
        self.estimate_calls: list[Any] = []

    def set_toolpath(self, toolpath: Any, *_args: Any) -> None:
        self.toolpath = toolpath

    def set_estimate(self, lines: Any) -> None:
        self.estimate = None if lines is None else list(lines)
        self.estimate_calls.append(self.estimate)

    @property
    def toolpath_segment_count(self) -> int:
        return 0 if self.toolpath is None else int(self.toolpath.extruding.sum())

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


def _window(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, models: bool
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    win = window_module.MainWindow(load_startup(tmp_path, with_models=models), "test GPU")
    qtbot.addWidget(win)
    return win


def _fake(win: window_module.MainWindow) -> _FakeViewport:
    assert isinstance(win.viewport, _FakeViewport)
    return win.viewport


def test_estimate_lines_formats_a_known_estimate() -> None:
    lines = window_module.estimate_lines(PrintEstimate(3725, 1000, 330.0, 1.24))
    assert lines[0] == "Estimate"
    assert lines[1] == "Print time: about 1 h 2 min"
    assert lines[2] == "Filament: 1.2 g (0.33 m)"
    assert lines[3] == "Volume: 1,000 mm³"


def test_estimate_lines_zero_estimate_does_not_crash() -> None:
    lines = window_module.estimate_lines(PrintEstimate(0.0, 0.0, 0.0, 0.0))
    assert lines[0] == "Estimate"
    assert "Print time: about 0 s" in lines


def test_estimate_lines_non_finite_time_says_unknown() -> None:
    lines = window_module.estimate_lines(PrintEstimate(float("nan"), 1.0, 1.0, 1.0))
    assert lines[1] == "Print time: about unknown"


def test_estimate_safely_none_without_settings(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    assert window_module._estimate_safely(cube_toolpath, a1_mini, None) is None


def test_estimate_safely_returns_the_estimate(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    est = window_module._estimate_safely(cube_toolpath, a1_mini, PostSettings())
    assert isinstance(est, PrintEstimate)
    assert est.time_s > 0.0


@pytest.mark.parametrize("exc", [ValueError("bad"), TypeError("bad"), ZeroDivisionError("bad")])
def test_estimate_safely_swallows_expected_errors(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    def boom(*_a: Any, **_k: Any) -> PrintEstimate:
        raise exc

    monkeypatch.setattr(window_module, "estimate_print", boom)
    machine = builtin_machine_configs()["bambu_a1_mini"]
    assert window_module._estimate_safely(Toolpath.empty(), machine, PostSettings()) is None


@pytest.mark.gui
def test_slice_fills_the_estimate_box_and_an_edit_clears_it(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _window(qtbot, tmp_path, monkeypatch, models=True)
    fake = _fake(win)
    win.slice_now()
    qtbot.waitUntil(lambda: win._slice is not None, timeout=60_000)
    qtbot.waitUntil(lambda: win._job is None, timeout=10_000)

    lines = fake.estimate
    assert isinstance(lines, list)
    assert lines[0] == "Estimate"
    assert any(line.startswith("Print time: about") for line in lines)
    assert any(line.startswith("Filament:") for line in lines)
    assert any(line.startswith("Volume:") and "mm³" in line for line in lines)

    win._drop_slice()
    assert fake.estimate is None
    assert win._slice is None


@pytest.mark.gui
def test_a_failed_estimate_still_shows_the_slice_without_a_box(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> PrintEstimate:
        raise ValueError("no estimate today")

    monkeypatch.setattr(window_module, "estimate_print", boom)
    win = _window(qtbot, tmp_path, monkeypatch, models=True)
    fake = _fake(win)
    win.slice_now()
    qtbot.waitUntil(lambda: win._slice is not None, timeout=60_000)
    qtbot.waitUntil(lambda: win._job is None, timeout=10_000)
    assert fake.toolpath is not None
    assert fake.estimate is None


def test_support_lines_warn_about_skipped_and_blocked_supports() -> None:
    """The Preview card states what the support step could not do (ADR-0015/0019)."""
    empty = Toolpath.empty()
    clean = SliceResult(empty, 1, 0.0)
    assert window_module.support_lines(clean) == []
    skipped = SliceResult(empty, 1, 0.0, support_skipped_curved=True)
    assert window_module.support_lines(skipped) == [window_module.SUPPORT_SKIPPED_LINE]
    blocked = SliceResult(empty, 1, 0.0, support_blocked_mm2=12.4)
    (line,) = window_module.support_lines(blocked)
    assert "12 mm" in line
    sliver = SliceResult(empty, 1, 0.0, support_blocked_mm2=0.1)
    assert window_module.support_lines(sliver) == []


# ------------------------------------------------------------- handle release


def test_handle_release_reports_the_drag_at_once() -> None:
    """Releasing a handle commits the move, not the next click (owner bug, 2026-12-12).

    pygfx's gizmo captures the pointer on a handle press, so the release goes to the
    gizmo only; the viewport listens there.
    """
    vp = Viewport.__new__(Viewport)
    vp._gizmo = gfx.TransformGizmo(None)
    vp._gizmo_group = ()
    obj = gfx.WorldObject()
    vp._gizmo_body = "part"
    vp._body_objects = {"part": obj}
    vp._body_matrices = {"part": np.eye(4)}
    reported: list[tuple[str, np.ndarray]] = []
    vp.on_transformed = lambda body_id, matrix: reported.append((body_id, matrix))
    vp._watch_gizmo_release()
    moved = np.eye(4)
    moved[:3, 3] = (12.0, -3.0, 0.0)
    obj.local.matrix = moved  # what a handle drag does to the part

    vp._gizmo.handle_event(gfx.PointerEvent("pointer_up", x=0, y=0, button=1))

    assert len(reported) == 1
    assert reported[0][0] == "part"
    assert np.allclose(reported[0][1], moved)
    # A second release with nothing moved reports nothing new.
    vp._gizmo.handle_event(gfx.PointerEvent("pointer_up", x=0, y=0, button=1))
    assert len(reported) == 1


def test_group_drag_is_reported_once() -> None:
    """A group drag reported on release is not reported again on the next click."""
    vp = Viewport.__new__(Viewport)
    vp._gizmo = gfx.TransformGizmo(None)
    vp._pivot = gfx.WorldObject()
    vp._pivot_start = np.eye(4)
    vp._gizmo_group = ("a", "b")
    vp._group_start = {"a": np.eye(4), "b": np.eye(4)}
    vp._body_matrices = {"a": np.eye(4), "b": np.eye(4)}
    calls: list[dict[str, np.ndarray]] = []
    vp.on_group_transformed = calls.append
    moved = np.eye(4)
    moved[:3, 3] = (5.0, 0.0, 0.0)
    vp._pivot.local.matrix = moved
    vp._report_handle_drag()
    vp._report_handle_drag()  # the next click elsewhere
    assert len(calls) == 1
    assert np.allclose(calls[0]["a"], moved)


def test_estimate_top_moves_the_box_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """The window can push the box below the floating Preview bar (it hid "Estimate")."""
    vp = _viewport(monkeypatch)
    vp.set_preview(True)
    vp.set_estimate(LINES)
    vp._place_estimate(800.0, 600.0)
    default_top = vp._estimate.local.position[1]
    vp.set_estimate_top(70.0)
    vp._place_estimate(800.0, 600.0)
    assert vp._estimate.local.position[1] == pytest.approx(default_top - (70.0 - 14.0))


def test_estimate_top_never_goes_above_the_margin(monkeypatch: pytest.MonkeyPatch) -> None:
    vp = _viewport(monkeypatch)
    vp.set_estimate_top(0.0)
    assert vp._estimate_top_px == pytest.approx(14.0)
