"""The viewport's part of several plates (ADR-0027): dimming, framing, the beds and the camera.

Context:
    The real ``Viewport`` constructor needs a GPU surface, so these tests make the object
    bare (as ``test_estimate_box`` does) and give it the scene parts the code under test
    touches. Nothing is rendered.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pygfx as gfx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.plate_layout import PlateLayout
from anticline.ui.theme import TOKENS
from anticline.ui.viewport import (
    CAMERA_FOV_DEG,
    DIMMED_SHARE,
    MAX_COVERED_SHARE,
    PLATE_PREFIX,
    Viewport,
    default_camera_eye,
    dimmed,
    framing_camera,
)

A1 = builtin_machine_configs()["bambu_a1_mini"]


def _vec(*values: float) -> NDArray[np.float64]:
    return np.array(values, dtype=np.float64)


# ------------------------------------------------------------------------ dimmed
def test_dimmed_moves_colours_towards_the_plate_and_keeps_alpha() -> None:
    plate = np.array(gfx.Color(TOKENS.plate).rgba, np.float32)
    colours = np.array([[1.0, 0.0, 0.0, 1.0], [0.2, 0.4, 0.6, 0.5]], np.float32)
    out = dimmed(colours)
    assert out.shape == colours.shape
    assert out.dtype == np.float32
    expected = colours * DIMMED_SHARE + plate * (1.0 - DIMMED_SHARE)
    np.testing.assert_allclose(out[:, :3], expected[:, :3], atol=1e-6)
    np.testing.assert_array_equal(out[:, 3], colours[:, 3])


def test_dimmed_does_not_change_its_input() -> None:
    colours = np.array([[1.0, 0.5, 0.25, 1.0]], np.float32)
    before = colours.copy()
    dimmed(colours)
    np.testing.assert_array_equal(colours, before)


def test_dimmed_leaves_the_plates_own_colour_alone() -> None:
    plate = np.array([gfx.Color(TOKENS.plate).rgba], np.float32)
    np.testing.assert_allclose(dimmed(plate), plate, atol=1e-6)


def test_dimmed_of_nothing_is_nothing() -> None:
    assert dimmed(np.zeros((0, 4), np.float32)).shape == (0, 4)


def test_parts_on_other_plates_stay_partly_visible() -> None:
    assert 0.0 < DIMMED_SHARE < 1.0


# ------------------------------------------------------------------ framing_camera
def _half_view(aspect: float) -> tuple[float, float]:
    half_height = math.tan(math.radians(CAMERA_FOV_DEG) / 2.0)
    return half_height * aspect, half_height


def _ndc(
    eye: NDArray[np.float64],
    target: NDArray[np.float64],
    half_view: tuple[float, float],
    points: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Where points land on screen, (n, 2) in -1..1 across the whole view."""
    ahead = (target - eye) / np.linalg.norm(target - eye)
    right = np.cross(ahead, (0.0, 0.0, 1.0))
    right /= np.linalg.norm(right)
    up = np.cross(right, ahead)
    relative = points - eye
    depth = relative @ ahead
    assert np.all(depth > 0)  # in front of the camera
    return np.stack(
        [(relative @ right) / (depth * half_view[0]), (relative @ up) / (depth * half_view[1])],
        axis=1,
    )


def _corners(low: NDArray[np.float64], high: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.array([[x, y, 0.0] for x in (low[0], high[0]) for y in (low[1], high[1])])


@given(
    x=st.floats(-600.0, 600.0),
    y=st.floats(-600.0, 600.0),
    width=st.floats(10.0, 3000.0),
    depth=st.floats(10.0, 3000.0),
    aspect=st.floats(0.5, 3.0),
    covered=st.floats(0.0, MAX_COVERED_SHARE),
)
def test_all_four_corners_are_inside_the_free_part_of_the_view(
    x: float, y: float, width: float, depth: float, aspect: float, covered: float
) -> None:
    low, high = _vec(x, y), _vec(x + width, y + depth)
    half = _half_view(aspect)
    eye, target = framing_camera(low, high, half, covered)
    ndc = _ndc(eye, target, half, _corners(low, high))
    slack = 1e-9
    assert np.all(ndc[:, 0] >= -1.0 + 2.0 * covered - slack)  # right of the panel
    assert np.all(ndc[:, 0] <= 1.0 + slack)
    assert np.all(np.abs(ndc[:, 1]) <= 1.0 + slack)


def test_all_corners_stay_in_view_with_the_largest_covered_share() -> None:
    """Two stacked beds (180 x 360 mm) in a 2:1 view with the panel hiding 60 %."""
    low, high = _vec(0.0, 0.0), _vec(180.0, 360.0)
    half = _half_view(2.0)
    eye, target = framing_camera(low, high, half, MAX_COVERED_SHARE)
    ndc = _ndc(eye, target, half, _corners(low, high))
    assert np.all(ndc[:, 0] <= 1.0 + 1e-9)
    assert np.all(np.abs(ndc[:, 1]) <= 1.0 + 1e-9)


@pytest.mark.parametrize("aspect", [0.6, 1.0, 16 / 9, 2.5])
@pytest.mark.parametrize("covered", [0.0, 0.2])
def test_the_rectangle_is_framed_as_large_as_fits(aspect: float, covered: float) -> None:
    """Something touches the free part's margin: the view isn't left needlessly far away."""
    low, high = _vec(-50.0, -20.0), _vec(500.0, 300.0)
    half = _half_view(aspect)
    eye, target = framing_camera(low, high, half, covered)
    ndc = _ndc(eye, target, half, _corners(low, high))
    free_x = (ndc[:, 0] - (-1.0 + 2.0 * covered)) / (2.0 - 2.0 * covered)  # 0..1 in the free part
    reach = max(np.max(np.abs(ndc[:, 1])), np.max(np.abs(free_x * 2.0 - 1.0)))
    assert 0.5 < reach <= 1.0 + 1e-9


def test_a_larger_rectangle_is_framed_from_further_away() -> None:
    half = _half_view(16 / 9)
    middle = _vec(100.0, 80.0)
    distances = []
    for size in (100.0, 200.0, 400.0, 800.0):
        eye, target = framing_camera(middle - size / 2, middle + size / 2, half, 0.25)
        distances.append(float(np.linalg.norm(eye - target)))
    assert distances == sorted(distances)
    assert len(set(distances)) == 4
    assert all(d > 0 for d in distances)


def test_the_view_direction_is_the_default_one() -> None:
    eye, target = framing_camera(_vec(0.0, 0.0), _vec(400.0, 300.0), _half_view(2.0), 0.2)
    default_eye = np.array(default_camera_eye((0.0, 0.0, 0.0)))
    want = -default_eye / np.linalg.norm(default_eye)
    got = (target - eye) / np.linalg.norm(target - eye)
    np.testing.assert_allclose(got, want, atol=1e-9)


def test_the_target_lies_on_the_bed_plane_when_nothing_is_covered() -> None:
    _eye, target = framing_camera(_vec(0.0, 0.0), _vec(200.0, 100.0), _half_view(2.0), 0.0)
    np.testing.assert_allclose(target, [100.0, 50.0, 0.0], atol=1e-9)


def test_a_covered_panel_moves_the_picture_to_the_free_part() -> None:
    low, high = _vec(0.0, 0.0), _vec(200.0, 100.0)
    half = _half_view(2.0)
    eye0, target0 = framing_camera(low, high, half, 0.0)
    eye1, target1 = framing_camera(low, high, half, 0.4)
    centre = np.array([100.0, 50.0, 0.0])
    ndc0 = _ndc(eye0, target0, half, centre[None])[0, 0]
    ndc1 = _ndc(eye1, target1, half, centre[None])[0, 0]
    assert ndc0 == pytest.approx(0.0, abs=1e-9)
    assert ndc1 == pytest.approx(0.4, abs=1e-9)  # the middle of the free part (-0.2 .. 1)...


def test_covering_more_than_the_maximum_counts_as_the_maximum() -> None:
    args = (_vec(0.0, 0.0), _vec(300.0, 200.0), _half_view(1.5))
    capped = framing_camera(*args, MAX_COVERED_SHARE)
    over = framing_camera(*args, 0.95)
    np.testing.assert_allclose(over[0], capped[0])
    np.testing.assert_allclose(over[1], capped[1])
    negative = framing_camera(*args, -0.5)
    plain = framing_camera(*args, 0.0)
    np.testing.assert_allclose(negative[0], plain[0])


# ---------------------------------------------------------------------- set_plates
def _bare_viewport(machine: MachineConfig, labels: list[str], active: int = 0) -> Viewport:
    """A Viewport with only the plates' parts: scene group, camera, machine, labels."""
    vp = Viewport.__new__(Viewport)
    vp._t = TOKENS
    vp._machine = machine
    vp._plates = (tuple(labels), active)
    vp._plate_group = gfx.Group()
    vp._camera = gfx.PerspectiveCamera(CAMERA_FOV_DEG, 16 / 9)
    vp._camera.local.position = (90.0, -250.0, 160.0)
    vp._draw_plates()
    return vp


def _bed_positions(vp: Viewport) -> list[tuple[float, float]]:
    return [(b.local.position[0], b.local.position[1]) for b in vp._plate_group.children]


def _camera_position(vp: Viewport) -> NDArray[np.float64]:
    return np.array(vp._camera.local.position, dtype=np.float64)


@pytest.mark.parametrize("count", [1, 2, 4, 5])
@pytest.mark.parametrize("active", [0, 1])
def test_beds_lie_where_the_layout_puts_them_seen_from_the_active_plate(
    count: int, active: int
) -> None:
    active = min(active, count - 1)
    vp = _bare_viewport(A1, [f"P{i}" for i in range(count)], active)
    layout = PlateLayout((A1.build_volume.x_mm, A1.build_volume.y_mm), count)
    got = _bed_positions(vp)
    assert len(got) == count
    for i, (x, y) in enumerate(got):
        assert (x, y) == pytest.approx(layout.offset(i, active), abs=1e-4)
    assert got[active] == pytest.approx((0.0, 0.0), abs=1e-6)


@pytest.mark.parametrize(("old", "new"), [(0, 1), (0, 3), (2, 0), (3, 1)])
def test_changing_the_active_plate_moves_the_camera_so_the_picture_stays(
    old: int, new: int
) -> None:
    """A fixed spot on the bed keeps its position relative to the camera."""
    vp = _bare_viewport(A1, ["a", "b", "c", "d"], old)
    spot = 1  # any plate's front-left corner will do
    before = np.array([*_bed_positions(vp)[spot], 0.0]) - _camera_position(vp)
    rotation = np.array(vp._camera.local.rotation)
    vp.set_plates(["a", "b", "c", "d"], new)
    after = np.array([*_bed_positions(vp)[spot], 0.0]) - _camera_position(vp)
    np.testing.assert_allclose(after, before, atol=1e-4)
    np.testing.assert_allclose(np.array(vp._camera.local.rotation), rotation)
    assert _bed_positions(vp)[new] == pytest.approx((0.0, 0.0), abs=1e-6)


def test_the_same_plates_again_change_nothing() -> None:
    vp = _bare_viewport(A1, ["a", "b"], 1)
    before = _camera_position(vp)
    first_bed = vp._plate_group.children[0]
    vp.set_plates(["a", "b"], 1)
    np.testing.assert_array_equal(_camera_position(vp), before)
    assert vp._plate_group.children[0] is first_bed  # not rebuilt


def test_renaming_a_plate_keeps_the_camera_and_the_beds_in_place() -> None:
    vp = _bare_viewport(A1, ["a", "b"], 0)
    before_camera, before_beds = _camera_position(vp), _bed_positions(vp)
    vp.set_plates(["a", "other"], 0)
    np.testing.assert_array_equal(_camera_position(vp), before_camera)
    assert _bed_positions(vp) == before_beds


def test_adding_a_plate_draws_one_more_bed_and_keeps_the_camera() -> None:
    vp = _bare_viewport(A1, ["a", "b"], 1)
    before = _camera_position(vp)
    vp.set_plates(["a", "b", "c"], 1)
    assert len(vp._plate_group.children) == 3
    np.testing.assert_allclose(_camera_position(vp), before, atol=1e-9)


@pytest.mark.parametrize("new", [0, 1])
def test_removing_the_last_active_plate_still_leaves_a_valid_scene(new: int) -> None:
    vp = _bare_viewport(A1, ["a", "b", "c"], 2)
    vp.set_plates(["a", "b"], new)
    assert len(vp._plate_group.children) == 2
    assert _bed_positions(vp)[new] == pytest.approx((0.0, 0.0), abs=1e-6)
    assert np.all(np.isfinite(_camera_position(vp)))


# ------------------------------------------------------------ the beds are clickable
def _objects(bed: Any) -> list[Any]:
    return list(bed.children)


def test_every_object_of_an_inactive_bed_is_named_for_its_plate_and_pickable() -> None:
    """Grid lines used to swallow the click: each object has to write to the pick buffer."""
    vp = _bare_viewport(A1, ["a", "b", "c"], 1)
    for index, bed in enumerate(vp._plate_group.children):
        if index == 1:
            continue
        objects = _objects(bed)
        assert len(objects) >= 4  # surface, grid, outline, label
        kinds = {type(o).__name__ for o in objects}
        assert {"Mesh", "Grid", "Line", "Text"} <= kinds
        for obj in objects:
            assert obj.name == f"{PLATE_PREFIX}{index}"
            assert obj.material.pick_write is True


def test_the_prefix_is_plate_colon() -> None:
    assert PLATE_PREFIX == "plate:"


def test_the_active_beds_surface_and_grid_do_not_take_clicks() -> None:
    vp = _bare_viewport(A1, ["a", "b"], 0)
    active_bed = _objects(vp._plate_group.children[0])
    surfaces = [o for o in active_bed if isinstance(o, gfx.Mesh)]
    grids = [o for o in active_bed if isinstance(o, gfx.Grid)]
    assert surfaces
    assert grids
    assert not surfaces[0].material.pick_write
    assert not grids[0].material.pick_write
    assert all(not str(o.name or "").startswith(PLATE_PREFIX) for o in active_bed)


def test_a_new_active_plate_swaps_which_bed_is_clickable() -> None:
    vp = _bare_viewport(A1, ["a", "b"], 0)
    vp.set_plates(["a", "b"], 1)
    beds = vp._plate_group.children
    assert all(o.name == f"{PLATE_PREFIX}0" for o in _objects(beds[0]))
    assert all(not str(o.name or "").startswith(PLATE_PREFIX) for o in _objects(beds[1]))


def test_a_one_plate_scene_has_no_clickable_beds() -> None:
    vp = _bare_viewport(A1, ["a"], 0)
    (bed,) = vp._plate_group.children
    assert all(not str(o.name or "").startswith(PLATE_PREFIX) for o in _objects(bed))
