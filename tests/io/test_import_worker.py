"""Tests for ``anticline.io.import_worker._is_closed`` (S20)."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from anticline.io.import_worker import _is_closed

I32 = NDArray[np.int32]

# Index = x + 2y + 4z; outward counter-clockwise quads: -Z, +Z, -Y, +Y, -X, +X.
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


def cube_faces(offset: int = 0) -> I32:
    """Twelve triangles of a closed cube whose corner indices start at ``offset``."""
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    return np.array(tris, dtype=np.int32) + offset


def tetra_faces() -> I32:
    """Four triangles of a closed tetrahedron."""
    return np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]], dtype=np.int32)


def test_tetrahedron_is_closed() -> None:
    assert _is_closed(tetra_faces())


def test_cube_is_closed() -> None:
    assert _is_closed(cube_faces())


def test_cube_with_a_face_removed_is_open() -> None:
    assert not _is_closed(cube_faces()[:-1])


def test_single_triangle_is_open() -> None:
    assert not _is_closed(np.array([[0, 1, 2]], dtype=np.int32))


def test_empty_faces_are_not_closed() -> None:
    assert not _is_closed(np.zeros((0, 3), dtype=np.int32))


def test_two_separate_cubes_are_closed() -> None:
    assert _is_closed(np.concatenate([cube_faces(), cube_faces(8)]))


def test_cubes_sharing_an_edge_are_closed() -> None:
    """Cube B reuses the two corner vertices of one edge of A: that edge is used 4 times."""
    b = cube_faces(8)
    # A's edge (6, 7) becomes B's edge (8, 9).
    b = np.where(b == 8, 6, np.where(b == 9, 7, b))
    both = np.concatenate([cube_faces(), b])
    assert _is_closed(both)


def test_cubes_touching_at_a_face_are_closed() -> None:
    """B shares all four corners of A's +X face (A's 1, 3, 5, 7 as B's 0, 2, 4, 6)."""
    b = cube_faces(8)
    mapping = {8: 1, 10: 3, 12: 5, 14: 7}
    b = np.vectorize(lambda v: mapping.get(int(v), int(v)))(b).astype(np.int32)
    assert _is_closed(np.concatenate([cube_faces(), b]))


def test_removing_a_face_from_touching_cubes_is_open() -> None:
    b = cube_faces(8)
    b = np.where(b == 8, 6, np.where(b == 9, 7, b))
    assert not _is_closed(np.concatenate([cube_faces(), b])[:-1])
