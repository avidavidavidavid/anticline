"""Fixtures for the model tests: small hand-built meshes with known geometry."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh

# Faces of a box with outward counter-clockwise winding, as corner indices where
# index = x + 2*y + 4*z (each bit selects lo/hi). Order: -Z, +Z, -Y, +Y, -X, +X.
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
BOX_FACE_NORMALS = (
    (0.0, 0.0, -1.0),
    (0.0, 0.0, 1.0),
    (0.0, -1.0, 0.0),
    (0.0, 1.0, 0.0),
    (-1.0, 0.0, 0.0),
    (1.0, 0.0, 0.0),
)


def make_box_mesh(sx: float, sy: float, sz: float, origin: tuple[float, float, float]) -> TriMesh:
    """A box of size (sx, sy, sz) with its lowest corner at ``origin``: 8 vertices, 12 triangles.

    Triangles 2i and 2i+1 form face i of ``BOX_FACE_NORMALS``.
    """
    corners = np.array(
        [[(i >> 0) & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], dtype=np.float64
    )
    vertices = corners * np.array([sx, sy, sz]) + np.array(origin)
    tris: list[tuple[int, int, int]] = []
    for a, b, c, d in _QUADS:
        tris.append((a, b, c))
        tris.append((a, c, d))
    return TriMesh(vertices=vertices, faces=np.array(tris, dtype=np.int32))


@pytest.fixture
def box_mesh() -> TriMesh:
    """A 10 x 20 x 30 mm box with its lowest corner at the origin."""
    return make_box_mesh(10.0, 20.0, 30.0, (0.0, 0.0, 0.0))


@pytest.fixture
def centred_cube_mesh() -> TriMesh:
    """A 10 mm cube centred on the origin."""
    return make_box_mesh(10.0, 10.0, 10.0, (-5.0, -5.0, -5.0))


@pytest.fixture
def box_face_ids() -> NDArray[np.int32]:
    """face_ids for the box meshes: two triangles per face, ids 0..5."""
    return np.repeat(np.arange(6, dtype=np.int32), 2)


@pytest.fixture
def make_body() -> Callable[[TriMesh, str], Body]:
    """Factory: a PART body with identity placement and no face ids."""

    def _make(mesh: TriMesh, body_id: str = "b") -> Body:
        return body_from_mesh(body_id, body_id, mesh)

    return _make


@pytest.fixture
def stepped_mesh() -> TriMesh:
    """Three separate quads (2 triangles each), no CAD faces.

    Triangles 0-1: horizontal quad at z=0 (normal +Z), x in 0..1.
    Triangles 2-3: horizontal quad at z=1 (normal +Z, parallel but offset), x in 2..3.
    Triangles 4-5: quad tilted 20 degrees about Y, at z about 0.
    """
    t = np.radians(20.0)
    verts = np.array(
        [
            [0, 0, 0],
            [1, 0, 0],
            [1, 1, 0],
            [0, 1, 0],
            [2, 0, 1],
            [3, 0, 1],
            [3, 1, 1],
            [2, 1, 1],
            [4, 0, 0],
            [4 + np.cos(t), 0, np.sin(t)],
            [4 + np.cos(t), 1, np.sin(t)],
            [4, 1, 0],
        ],
        dtype=np.float64,
    )
    faces = np.array(
        [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7], [8, 9, 10], [8, 10, 11]], dtype=np.int32
    )
    return TriMesh(vertices=verts, faces=faces)
