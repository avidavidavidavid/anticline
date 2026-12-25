"""Realistic print heads (``anticline.ui.head_look``, ADR-0024) and how they are drawn."""

from __future__ import annotations

import io
from importlib import resources
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import msgspec
import numpy as np
import pygfx as gfx
import pytest
from numpy.typing import NDArray
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs, head_shape
from anticline.ui import window as window_module
from anticline.ui.head_look import HEAD_LOOKS, HeadLook, head_look, load_head_look
from anticline.ui.startup import load_startup
from anticline.ui.viewport import Viewport

IDS = sorted(HEAD_LOOKS)


def _machine(machine_id: str) -> MachineConfig:
    return builtin_machine_configs()[machine_id]


def _copy(source: str, *, based_on: str | None, keep_shape: bool = False) -> MachineConfig:
    """A user's copy of ``source``: its own id, ``based_on``, and (by default) no parts."""
    original = _machine(source)
    shape = original.toolheads[0].shape if keep_shape else ()
    head = msgspec.structs.replace(original.toolheads[0], shape=shape)
    return msgspec.structs.replace(original, id="my_copy", based_on=based_on, toolheads=(head,))


# ---------------------------------------------------------------- 1. file contents


@pytest.mark.parametrize("machine_id", IDS)
def test_arrays_have_the_documented_dtypes_and_shapes(machine_id: str) -> None:
    look = load_head_look(machine_id)
    n = len(look.vertices)
    assert n > 0
    assert look.vertices.dtype == np.float32
    assert look.normals.dtype == np.float32
    assert look.colors.dtype == np.float32
    assert look.solid.dtype == np.int32
    assert look.glass.dtype == np.int32
    assert look.vertices.shape == look.normals.shape == look.colors.shape == (n, 3)
    assert look.solid.ndim == 2
    assert look.solid.shape[1] == 3
    assert len(look.solid) > 0
    assert look.glass.ndim == 2
    assert look.glass.shape[1] == 3


@pytest.mark.parametrize("machine_id", IDS)
def test_indices_are_in_range_and_every_vertex_is_used(machine_id: str) -> None:
    look = load_head_look(machine_id)
    faces = np.concatenate([look.solid, look.glass])
    assert faces.min() >= 0
    assert faces.max() < len(look.vertices)
    assert np.unique(faces).size == len(look.vertices)


@pytest.mark.parametrize("machine_id", IDS)
def test_normals_are_unit_colours_in_range_and_nothing_is_nan(machine_id: str) -> None:
    look = load_head_look(machine_id)
    for array in (look.vertices, look.normals, look.colors):
        assert np.isfinite(array).all()
    lengths = np.linalg.norm(look.normals, axis=1)
    assert lengths == pytest.approx(1.0, abs=0.02)
    assert look.colors.min() >= 0.0
    assert look.colors.max() <= 1.0


@pytest.mark.parametrize("machine_id", IDS)
def test_the_packaged_file_reads_without_pickle(machine_id: str) -> None:
    raw = (resources.files("anticline.ui") / "assets" / "heads" / f"{machine_id}.npz").read_bytes()
    with np.load(io.BytesIO(raw), allow_pickle=False) as data:
        assert {"vertices", "normals", "colors", "faces", "glass"} <= set(data.files)
        for name in data.files:
            assert data[name].dtype != object


# ------------------------------------------------------ 2. ids match the machines


def test_every_head_look_is_a_builtin_with_a_head_shape() -> None:
    builtins = builtin_machine_configs()
    assert HEAD_LOOKS
    for machine_id in HEAD_LOOKS:
        assert machine_id in builtins
        assert len(head_shape(builtins[machine_id])) > 0


def test_every_builtin_with_a_head_shape_has_a_look() -> None:
    measured = {i for i, m in builtin_machine_configs().items() if head_shape(m)}
    assert measured == set(HEAD_LOOKS)


def test_no_packaged_head_file_is_an_orphan() -> None:
    folder = resources.files("anticline.ui") / "assets" / "heads"
    names = {Path(str(f.name)).stem for f in folder.iterdir() if f.name.endswith(".npz")}
    assert names == set(HEAD_LOOKS)


# ------------------------------------------------------------- 3. nozzle at origin


@pytest.mark.parametrize("machine_id", IDS)
def test_the_nozzle_tip_is_at_the_origin(machine_id: str) -> None:
    look = load_head_look(machine_id)
    z = look.vertices[:, 2]
    assert z.min() == pytest.approx(0.0, abs=0.01)
    tip = look.vertices[z < z.min() + 0.01]
    assert tip[:, :2].mean(axis=0) == pytest.approx([0.0, 0.0], abs=0.05)
    radius = np.hypot(tip[:, 0], tip[:, 1]).max()
    start = _machine(machine_id).toolheads[0].clearance.cone_start_radius_mm
    assert start is not None
    assert radius == pytest.approx(start, abs=0.05)


# ----------------------------------- 4. drawn never reaches lower than checked

PHIS = np.radians(np.arange(0, 360, 5))
NOZZLE_RADIUS_MM = 3.2
NOZZLE_TOP_MM = 6.0


def _steepest_clear_angles(points: NDArray[np.float64]) -> NDArray[np.float64]:
    """Per uphill direction, the steepest plane through the tip that clears ``points`` (deg).

    A point with d > 0 (uphill of the tip) at height z limits the plane's slope to
    atan2(z, d); points with d <= 0 never limit it.
    """
    out = np.full(len(PHIS), 90.0)
    for i, phi in enumerate(PHIS):
        d = points[:, 0] * np.cos(phi) + points[:, 1] * np.sin(phi)
        ahead = d > 0
        if ahead.any():
            out[i] = np.degrees(np.arctan2(points[ahead, 2], d[ahead]).min())
    return out


def _checked_and_drawn(machine_id: str) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    machine = _machine(machine_id)
    corners = np.array(
        [p for part in head_shape(machine) for p in part.points_mm], dtype=np.float64
    )
    vertices = load_head_look(machine_id).vertices.astype(np.float64)
    away = np.hypot(vertices[:, 0], vertices[:, 1]) > NOZZLE_RADIUS_MM
    drawn = vertices[away | (vertices[:, 2] >= NOZZLE_TOP_MM)]
    return _steepest_clear_angles(corners), _steepest_clear_angles(drawn)


@pytest.mark.parametrize("machine_id", IDS)
def test_drawn_never_reaches_lower_than_checked(machine_id: str) -> None:
    """What is drawn must not contradict the collision check (ADR-0024)."""
    checked, drawn = _checked_and_drawn(machine_id)
    worst = (checked - drawn).max()
    assert (drawn >= checked - 0.15).all(), f"drawn is lower than checked by {worst:.2f} deg"


@pytest.mark.parametrize("machine_id", IDS)
def test_drawn_stays_true_to_the_measurements(machine_id: str) -> None:
    """The drawing isn't wildly more generous than the measured solids."""
    checked, drawn = _checked_and_drawn(machine_id)
    gap = (drawn - checked).max()
    assert (drawn <= checked + 3.0).all(), f"drawn is {gap:.2f} deg above checked"


# ------------------------------------------------------------- 5. head_look lookup


@pytest.mark.parametrize("machine_id", IDS)
def test_builtins_give_their_look(machine_id: str) -> None:
    look = head_look(_machine(machine_id))
    assert isinstance(look, HeadLook)
    expected = load_head_look(machine_id)
    assert np.array_equal(look.vertices, expected.vertices)
    assert np.array_equal(look.solid, expected.solid)


@pytest.mark.parametrize("machine_id", IDS)
def test_a_copy_without_parts_of_its_own_gives_the_same_look(machine_id: str) -> None:
    look = head_look(_copy(machine_id, based_on=machine_id))
    assert look is not None
    expected = load_head_look(machine_id)
    assert np.array_equal(look.vertices, expected.vertices)
    assert np.array_equal(look.glass, expected.glass)


def test_a_copy_with_different_parts_gives_none() -> None:
    copy = _copy("bambu_p1s", based_on="bambu_p1s", keep_shape=True)
    part = copy.toolheads[0].shape[0]
    moved = msgspec.structs.replace(
        part, points_mm=tuple((x + 1.0, y, z) for x, y, z in part.points_mm)
    )
    head = msgspec.structs.replace(copy.toolheads[0], shape=(moved, *copy.toolheads[0].shape[1:]))
    assert head_look(msgspec.structs.replace(copy, toolheads=(head,))) is None


def test_a_copy_with_the_built_ins_own_parts_still_gives_the_look() -> None:
    assert head_look(_copy("bambu_h2d", based_on="bambu_h2d", keep_shape=True)) is not None


@pytest.mark.parametrize("machine_id", ["bambu_a1_mini", "qidi_plus4"])
def test_machines_without_a_model_give_none(machine_id: str) -> None:
    machines = builtin_machine_configs()
    if machine_id not in machines:
        pytest.skip(f"no built-in {machine_id}")
    assert head_look(machines[machine_id]) is None


def test_a_copy_of_an_unknown_base_gives_none() -> None:
    assert head_look(_copy("bambu_p1s", based_on="no_such_printer")) is None


def test_a_scratch_config_without_a_base_gives_none() -> None:
    assert head_look(_copy("bambu_p1s", based_on=None)) is None


# ---------------------------------------------------------------------- 6. glass


def test_the_h2d_has_glass_triangles() -> None:
    look = load_head_look("bambu_h2d")
    assert len(look.glass) > 0


def test_the_p1s_has_no_glass() -> None:
    assert len(load_head_look("bambu_p1s").glass) == 0


def test_an_unknown_machine_raises_file_not_found() -> None:
    with pytest.raises(FileNotFoundError):
        load_head_look("nope")


# ------------------------------------------------------------------ 7. viewport


def _viewport() -> Viewport:
    """A Viewport with only the toolhead group (the real constructor needs a GPU)."""
    vp = Viewport.__new__(Viewport)
    vp._toolhead_group = gfx.Group()
    vp._toolhead_enabled = False
    vp._preview_on = False
    vp._toolpath_positions = None
    return vp


def _children(vp: Viewport) -> list[Any]:
    return list(vp._toolhead_group.children)


CONE = (
    np.array([[0, 0, 0], [1, 0, 1], [0, 1, 1]], np.float32),
    np.array([[0, 1, 2]], np.int32),
)
PLAIN = [
    TriMesh(
        np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float64), np.array([[0, 1, 2]], np.int32)
    )
]


def test_a_look_makes_a_depth_only_mesh_drawn_before_the_coloured_one() -> None:
    vp = _viewport()
    vp.set_toolhead(load_head_look("bambu_p1s"), None)
    meshes = _children(vp)
    assert len(meshes) == 2  # the P1S has no glass
    depth, colour = sorted(meshes, key=lambda m: m.render_order)
    assert depth.render_order < colour.render_order
    assert depth.material.opacity == 0.0
    assert depth.material.depth_write
    assert not colour.material.depth_write
    assert colour.material.opacity > 0.0


def test_a_look_with_glass_adds_a_glass_mesh_drawn_last() -> None:
    vp = _viewport()
    look = load_head_look("bambu_h2d")
    vp.set_toolhead(look, None)
    meshes = sorted(_children(vp), key=lambda m: m.render_order)
    assert len(meshes) == 3
    glass = meshes[-1]
    assert not glass.material.depth_write
    assert len(glass.geometry.indices.data) == len(look.glass)
    assert len(meshes[0].geometry.indices.data) == len(look.solid)


def test_plain_meshes_still_give_one_mesh_per_entry() -> None:
    vp = _viewport()
    vp.set_toolhead([*PLAIN, *PLAIN, *PLAIN], None)
    assert len(_children(vp)) == 3


def test_the_cone_is_added_after_the_head() -> None:
    vp = _viewport()
    vp.set_toolhead(load_head_look("bambu_p1s"), CONE)
    assert len(_children(vp)) == 3
    vp.set_toolhead(PLAIN, CONE)
    assert len(_children(vp)) == 2


def test_switching_between_look_and_plain_leaves_nothing_behind() -> None:
    vp = _viewport()
    vp.set_toolhead(load_head_look("bambu_h2d"), CONE)
    vp.set_toolhead(PLAIN, None)
    assert len(_children(vp)) == 1
    vp.set_toolhead(load_head_look("bambu_p1s"), None)
    assert len(_children(vp)) == 2
    vp.set_toolhead([], None)
    assert _children(vp) == []


# -------------------------------------------------------------------- 8. window


class _RecordingViewport:
    """Stands in for the GPU viewport; records ``set_toolhead`` calls, ignores the rest."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.toolhead_calls: list[tuple[Any, ...]] = []
        self.toolpath_segment_count = 0

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return MagicMock()

    def set_toolhead(self, *args: Any) -> None:
        self.toolhead_calls.append(args)


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _RecordingViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    return w


def _last_model(w: window_module.MainWindow) -> Any:
    assert isinstance(w.viewport, _RecordingViewport)
    assert w.viewport.toolhead_calls, "set_toolhead was not called"
    return w.viewport.toolhead_calls[-1][0]


@pytest.mark.gui
@pytest.mark.parametrize("key", ["p1s", "h2d"])
def test_the_window_hands_a_head_look_to_the_viewport(
    win: window_module.MainWindow, key: str
) -> None:
    win._toolhead_loaded = True
    win._toolhead_model = []
    index = win.machine_combo.findData(key)
    if index < 0:
        pytest.skip(f"no {key} in the machine list")
    win.machine_combo.setCurrentIndex(index)
    assert isinstance(_last_model(win), HeadLook)


@pytest.mark.gui
def test_the_window_hands_plain_meshes_for_the_a1_mini(win: window_module.MainWindow) -> None:
    win._toolhead_loaded = True
    win._toolhead_model = list(PLAIN)
    win.machine_combo.setCurrentIndex(win.machine_combo.findData("p1s"))
    win.machine_combo.setCurrentIndex(win.machine_combo.findData("a1_mini"))
    model = _last_model(win)
    assert not isinstance(model, HeadLook)
    assert list(model) == PLAIN
