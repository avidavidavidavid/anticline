"""The viewport's parts for balancing one part: ``set_axis``, ``frame_body``, the camera state.

The real ``Viewport`` needs a GPU surface, so the object is made bare (as in
``test_plates_viewport``) with the scene parts these methods touch. Nothing is rendered.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pygfx as gfx
import pytest
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.transform import Transform
from anticline.ui.theme import TOKENS
from anticline.ui.viewport import (
    BODY_ROOM_MM,
    CAMERA_FOV_DEG,
    MAX_COVERED_SHARE,
    Viewport,
)

F64 = NDArray[np.float64]
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
SIZE_PX = (1280, 720)


class _Canvas:
    def __init__(self, size: tuple[int, int] = SIZE_PX) -> None:
        self.size = size

    def get_logical_size(self) -> tuple[int, int]:
        return self.size


def bare(size: tuple[int, int] = SIZE_PX) -> Viewport:
    vp = Viewport.__new__(Viewport)
    vp._t = TOKENS
    vp._scene = gfx.Scene()
    vp._axis_marks = None
    vp._canvas = _Canvas(size)
    vp._camera = gfx.PerspectiveCamera(CAMERA_FOV_DEG, size[0] / size[1])
    vp._camera.local.position = (90.0, -250.0, 160.0)
    vp._camera.show_pos((90.0, 90.0, 0.0), up=(0.0, 0.0, 1.0))
    return vp


def box(
    sx: float, sy: float, sz: float, at: tuple[float, float, float] = (90.0, 90.0, 0.0)
) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(corners * (sx, sy, sz), np.array(tris, dtype=np.int32))
    return body_from_mesh("b", "b", mesh).with_transform(Transform.from_parts(at))


LINE = np.array([[0.0, 0.0, -10.0], [0.0, 0.0, 40.0]])


# ------------------------------------------------------------------------- set_axis
def test_set_axis_draws_the_line() -> None:
    vp = bare()
    vp.set_axis(LINE)
    assert vp._axis_marks is not None
    assert vp._axis_marks in vp._scene.children
    (line,) = vp._axis_marks.children
    assert isinstance(line, gfx.Line)
    np.testing.assert_allclose(line.geometry.positions.data, LINE.astype(np.float32))


def test_set_axis_with_a_center_adds_the_mark() -> None:
    vp = bare()
    vp.set_axis(LINE, np.array([1.0, 2.0, 3.0]))
    children = list(vp._axis_marks.children)
    assert [type(c) for c in children] == [gfx.Line, gfx.Points]
    np.testing.assert_allclose(children[1].geometry.positions.data, [[1.0, 2.0, 3.0]])


def test_the_axis_and_the_mark_are_drawn_over_the_part() -> None:
    vp = bare()
    vp.set_axis(LINE, np.array([1.0, 2.0, 3.0]))
    line, points = vp._axis_marks.children
    assert line.material.depth_test is False
    assert points.material.depth_test is False


def test_set_axis_with_none_clears_it() -> None:
    vp = bare()
    vp.set_axis(LINE)
    first = vp._axis_marks
    vp.set_axis(None)
    assert vp._axis_marks is None
    assert first not in vp._scene.children
    assert len(vp._scene.children) == 0


def test_clearing_nothing_is_fine() -> None:
    vp = bare()
    vp.set_axis(None)
    vp.set_axis(None, np.zeros(3))
    assert vp._axis_marks is None


def test_a_center_without_a_line_draws_nothing() -> None:
    vp = bare()
    vp.set_axis(None, np.array([1.0, 2.0, 3.0]))
    assert vp._axis_marks is None


def test_a_new_axis_replaces_the_old_one() -> None:
    vp = bare()
    vp.set_axis(LINE)
    first = vp._axis_marks
    vp.set_axis(LINE + 5.0)
    assert vp._axis_marks is not first
    assert first not in vp._scene.children
    assert len(vp._scene.children) == 1


def test_the_axis_is_stored_as_given_and_the_input_is_not_changed() -> None:
    vp = bare()
    line = LINE.copy()
    vp.set_axis(line, np.array([1.0, 2.0, 3.0]))
    np.testing.assert_array_equal(line, LINE)


# ------------------------------------------------------------------------ frame_body
def ndc(vp: Viewport, points: F64) -> F64:
    """Where points land on screen, -1..1 across the whole view, from the camera."""
    camera: Any = vp._camera
    view = np.linalg.inv(np.asarray(camera.world.matrix, dtype=np.float64))
    projection = np.asarray(camera.projection_matrix, dtype=np.float64)
    homogeneous = np.column_stack([points, np.ones(len(points))])
    clip = homogeneous @ (projection @ view).T
    return np.asarray(clip[:, :2] / clip[:, 3:4])


def corners_of(body: Body) -> F64:
    low, high = body.world_bounds()
    return np.array(
        [[x, y, z] for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
    )


@pytest.mark.parametrize("covered", [0.0, 300.0, 600.0])
@pytest.mark.parametrize(
    "size",
    [
        (10.0, 10.0, 10.0),
        (30.0, 30.0, 14.0),
        (80.0, 20.0, 60.0),
        (10.0, 10.0, 100.0),
        (5.0, 5.0, 150.0),
    ],
)
def test_the_part_lies_inside_the_free_part_of_the_picture(
    size: tuple[float, float, float], covered: float
) -> None:
    vp = bare()
    body = box(*size)
    vp.frame_body(body, covered)
    screen = ndc(vp, corners_of(body))
    share = min(covered / SIZE_PX[0], MAX_COVERED_SHARE)
    left = -1.0 + 2.0 * share
    assert screen[:, 0].min() >= left - 1e-6
    assert screen[:, 0].max() <= 1.0 + 1e-6
    assert screen[:, 1].min() >= -1.0 - 1e-6
    assert screen[:, 1].max() <= 1.0 + 1e-6


def test_the_part_is_centered_in_the_free_part() -> None:
    vp = bare()
    body = box(30.0, 30.0, 14.0)
    covered = 400.0
    vp.frame_body(body, covered)
    screen = ndc(vp, corners_of(body))
    middle = 0.5 * (screen[:, 0].min() + screen[:, 0].max())
    free_middle = 0.5 * (-1.0 + 2.0 * covered / SIZE_PX[0] + 1.0)
    assert middle == pytest.approx(free_middle, abs=0.1)


def test_a_small_part_is_looked_at_from_closer_than_a_big_one() -> None:
    small_vp, big_vp = bare(), bare()
    small_vp.frame_body(box(10.0, 10.0, 10.0))
    big_vp.frame_body(box(100.0, 100.0, 10.0))
    middle = np.array([90.0 + 5.0, 90.0 + 5.0, 0.0])
    near = np.linalg.norm(np.array(small_vp._camera.local.position) - middle)
    far = np.linalg.norm(np.array(big_vp._camera.local.position) - middle)
    assert near < far


def test_the_view_keeps_the_default_direction() -> None:
    vp = bare()
    vp.frame_body(box(30.0, 30.0, 14.0))
    eye = np.array(vp._camera.local.position)
    # Looking from the front (-y) and above, as for the whole bed.
    assert eye[1] < 90.0
    assert eye[2] > 0.0


def test_frame_body_follows_the_part_and_not_the_bed() -> None:
    near, far = bare(), bare()
    near.frame_body(box(20.0, 20.0, 10.0, (30.0, 30.0, 0.0)))
    far.frame_body(box(20.0, 20.0, 10.0, (150.0, 150.0, 0.0)))
    a, b = np.array(near._camera.local.position), np.array(far._camera.local.position)
    assert np.linalg.norm(a - b) == pytest.approx(np.linalg.norm([120.0, 120.0, 0.0]), rel=0.05)


def test_a_tall_part_gets_more_room_than_a_flat_one() -> None:
    flat, tall = bare(), bare()
    flat.frame_body(box(20.0, 20.0, 5.0))
    tall.frame_body(box(20.0, 20.0, 100.0))
    d_flat = np.linalg.norm(np.array(flat._camera.local.position) - (90.0, 100.0, 0.0))
    d_tall = np.linalg.norm(np.array(tall._camera.local.position) - (90.0, 100.0, 0.0))
    assert d_tall > d_flat
    assert BODY_ROOM_MM > 0.0


def test_a_part_lifted_above_the_bed_is_still_inside() -> None:
    vp = bare()
    body = box(20.0, 20.0, 10.0, (90.0, 90.0, 30.0))
    vp.frame_body(body)
    screen = ndc(vp, corners_of(body))
    assert np.abs(screen).max() <= 1.0 + 1e-6


# ----------------------------------------------------------------------- the camera
def test_the_camera_state_is_a_dict_of_the_camera() -> None:
    vp = bare()
    state = vp.camera_state
    assert isinstance(state, dict)
    assert state


def test_restoring_the_state_brings_the_old_camera_back() -> None:
    vp = bare()
    vp._camera.local.position = (10.0, -120.0, 70.0)
    vp._camera.show_pos((40.0, 40.0, 0.0), up=(0.0, 0.0, 1.0))
    state = vp.camera_state
    position = np.array(vp._camera.local.position)
    rotation = np.array(vp._camera.local.rotation)
    vp.frame_body(box(10.0, 10.0, 10.0, (150.0, 150.0, 0.0)), 300.0)
    assert not np.allclose(np.array(vp._camera.local.position), position, atol=1e-6)
    vp.restore_camera(state)
    np.testing.assert_allclose(np.array(vp._camera.local.position), position, atol=1e-6)
    np.testing.assert_allclose(np.array(vp._camera.local.rotation), rotation, atol=1e-6)


def test_the_state_taken_is_not_changed_by_moving_the_camera_on() -> None:
    vp = bare()
    state = vp.camera_state
    copy = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in state.items()}
    vp.frame_body(box(10.0, 10.0, 10.0, (150.0, 150.0, 0.0)))
    for key, value in copy.items():
        np.testing.assert_array_equal(np.asarray(state[key]), np.asarray(value))


def test_restoring_twice_is_the_same_as_once() -> None:
    vp = bare()
    state = vp.camera_state
    vp.frame_body(box(10.0, 10.0, 10.0, (150.0, 150.0, 0.0)))
    vp.restore_camera(state)
    once = np.array(vp._camera.local.position)
    vp.restore_camera(state)
    np.testing.assert_allclose(np.array(vp._camera.local.position), once, atol=1e-9)
