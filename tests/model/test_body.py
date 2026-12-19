"""Tests for anticline.model.body."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.body import (
    NO_FACE,
    Body,
    BodyKind,
    Role,
    SourceRef,
    body_from_mesh,
)
from anticline.model.transform import Transform


def test_no_face_constant() -> None:
    assert NO_FACE == -1


def test_enums_values() -> None:
    assert BodyKind.SOLID.value == "solid"
    assert BodyKind.SURFACE.value == "surface"
    assert {r.value for r in Role} == {"part", "anchor", "modifier", "keepout"}


def test_source_ref_defaults() -> None:
    s = SourceRef("a.step")
    assert (s.file, s.body_index, s.up_axis) == ("a.step", 0, "Z")


def test_body_rejects_wrong_face_ids_shape(box_mesh: TriMesh) -> None:
    with pytest.raises(ValueError, match="face_ids"):
        Body("b", "b", BodyKind.SOLID, Role.PART, box_mesh, np.zeros(11, dtype=np.int32))
    with pytest.raises(ValueError, match="face_ids"):
        Body("b", "b", BodyKind.SOLID, Role.PART, box_mesh, np.zeros((12, 1), dtype=np.int32))


def test_body_accepts_matching_face_ids(box_mesh: TriMesh, box_face_ids: NDArray[np.int32]) -> None:
    b = Body("b", "b", BodyKind.SOLID, Role.PART, box_mesh, box_face_ids)
    assert b.visible is True
    assert b.source is None
    assert b.transform.matrix == pytest.approx(np.eye(4))


def test_body_from_mesh_defaults(box_mesh: TriMesh) -> None:
    b = body_from_mesh("id1", "Cube", box_mesh)
    assert (b.id, b.name) == ("id1", "Cube")
    assert b.kind is BodyKind.SOLID
    assert b.role is Role.PART
    assert b.mesh is box_mesh
    assert b.face_ids.shape == (12,)
    assert b.face_ids.dtype == np.int32
    assert np.all(b.face_ids == NO_FACE)
    assert b.transform.matrix == pytest.approx(np.eye(4))
    assert b.source is None
    assert b.visible is True


def test_body_from_mesh_options(box_mesh: TriMesh, box_face_ids: NDArray[np.int32]) -> None:
    src = SourceRef("x.step", 2, "Y")
    b = body_from_mesh(
        "i",
        "n",
        box_mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=box_face_ids,
        source=src,
    )
    assert b.kind is BodyKind.SURFACE
    assert b.role is Role.ANCHOR
    assert b.face_ids is box_face_ids or np.array_equal(b.face_ids, box_face_ids)
    assert b.source == src


def test_body_from_mesh_validates_face_ids(box_mesh: TriMesh) -> None:
    with pytest.raises(ValueError, match="face_ids"):
        body_from_mesh("i", "n", box_mesh, face_ids=np.zeros(3, dtype=np.int32))


def test_world_vertices_use_transform(
    box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]
) -> None:
    b = make_body(box_mesh, "b").with_transform(Transform.from_parts((1, 2, 3), (0, 0, 90)))
    expected = b.transform.apply(box_mesh.vertices)
    assert b.world_vertices().shape == (8, 3)
    assert b.world_vertices() == pytest.approx(expected)
    # (10,0,0) -> Rz90 -> (0,10,0) -> +(1,2,3)
    assert b.world_vertices()[1] == pytest.approx((1, 12, 3), abs=1e-9)


def test_world_bounds_identity(
    box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]
) -> None:
    lo, hi = make_body(box_mesh, "b").world_bounds()
    assert lo == pytest.approx((0, 0, 0))
    assert hi == pytest.approx((10, 20, 30))


def test_world_bounds_follow_transform(
    box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]
) -> None:
    b = make_body(box_mesh, "b").with_transform(
        Transform.from_parts((100, 0, -5), (0, 0, 90), (2, 1, 1))
    )
    lo, hi = b.world_bounds()
    # scale x2 -> 20x20x30, Rz90: x in [-20,0], y in [0,20]; then translate.
    assert lo == pytest.approx((80, 0, -5), abs=1e-9)
    assert hi == pytest.approx((100, 20, 25), abs=1e-9)


def test_with_transform_returns_new_body(
    box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]
) -> None:
    b = make_body(box_mesh, "b")
    t = Transform.from_parts((1, 2, 3))
    moved = b.with_transform(t)
    assert moved is not b
    assert moved.transform.translation == (1.0, 2.0, 3.0)
    assert b.transform.translation == (0.0, 0.0, 0.0)
    assert (moved.id, moved.name, moved.kind, moved.role) == (b.id, b.name, b.kind, b.role)
    assert moved.mesh is b.mesh


def test_body_is_frozen(box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]) -> None:
    b = make_body(box_mesh, "b")
    with pytest.raises(AttributeError):
        b.name = "other"  # type: ignore[misc]
