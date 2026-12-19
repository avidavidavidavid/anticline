"""Tests for the touching-shells fallback of ``Solid.from_bodies`` (S20)."""

from __future__ import annotations

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.slicing.geometry import Solid

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


def _cube(
    origin: tuple[float, float, float], size: float = 10.0
) -> tuple[NDArray[np.float64], NDArray[np.int32]]:
    """Vertices (8, 3) and outward triangles (12, 3) of a cube."""
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], dtype=np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    return corners * size + np.array(origin), np.array(tris, dtype=np.int32)


def _two_cubes(second: tuple[float, float, float]) -> Body:
    """One body made of a cube at the origin and a second one at ``second``."""
    v1, t1 = _cube((0.0, 0.0, 0.0))
    v2, t2 = _cube(second)
    mesh = TriMesh(np.concatenate([v1, v2]), np.concatenate([t1, t2 + 8]))
    return body_from_mesh("pair", "pair", mesh)


def test_cubes_touching_along_a_face_give_the_sum_of_volumes() -> None:
    solid = Solid.from_bodies([_two_cubes((10.0, 0.0, 0.0))])
    assert solid.volume == pytest.approx(2000.0, abs=1e-3)
    lo, hi = solid.bounds()
    assert lo.tolist() == pytest.approx([0.0, 0.0, 0.0], abs=1e-5)
    assert hi.tolist() == pytest.approx([20.0, 10.0, 10.0], abs=1e-5)


def test_cubes_touching_along_an_edge_give_the_sum_of_volumes() -> None:
    solid = Solid.from_bodies([_two_cubes((10.0, 10.0, 0.0))])
    assert solid.volume == pytest.approx(2000.0, abs=1e-3)


def test_touching_cubes_slice_into_their_cross_sections() -> None:
    solid = Solid.from_bodies([_two_cubes((10.0, 0.0, 0.0))])
    assert solid.section(5.0).area == pytest.approx(200.0, abs=1e-3)


def test_touching_cubes_in_two_bodies_match_the_single_body() -> None:
    v1, t1 = _cube((0.0, 0.0, 0.0))
    v2, t2 = _cube((10.0, 10.0, 0.0))
    bodies = [
        body_from_mesh("a", "a", TriMesh(v1, t1)),
        body_from_mesh("b", "b", TriMesh(v2, t2)),
    ]
    assert Solid.from_bodies(bodies).volume == pytest.approx(2000.0, abs=1e-3)
