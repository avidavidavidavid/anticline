"""Tests for anticline.model.placement."""

from __future__ import annotations

import functools
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.io.importer import import_file
from anticline.io.step_mesh import TriMesh, tessellate_step
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import (
    centre_at,
    drop_to_plate,
    face_normal_world,
    face_region,
    footprint_centre,
    lay_flat,
    rotation_between,
    set_position,
    set_rotation,
    set_scale,
)
from anticline.model.transform import Transform, rotation_matrix

from .conftest import BOX_FACE_NORMALS, make_box_mesh

MakeBody = Callable[[TriMesh, str], Body]

DOWN = np.array([0.0, 0.0, -1.0])


def _placed(body: Body, rot: tuple[float, float, float], at: tuple[float, float, float]) -> Body:
    return body.with_transform(Transform.from_parts(at, rot))


def _zrange(body: Body) -> tuple[float, float]:
    lo, hi = body.world_bounds()
    return float(lo[2]), float(hi[2])


# ------------------------------------------------------- drop / centre / position
def test_drop_to_plate_from_above_and_below(box_mesh: TriMesh, make_body: MakeBody) -> None:
    for z in (25.0, -7.0, 0.0):
        b = make_body(box_mesh, "b").with_transform(Transform.from_parts((3, 4, z)))
        d = drop_to_plate(b)
        assert _zrange(d)[0] == pytest.approx(0.0, abs=1e-9)
        assert d.world_bounds()[1][2] == pytest.approx(30.0)
        # x/y untouched, input unchanged
        assert d.transform.translation[:2] == (3.0, 4.0)
        assert b.transform.translation[2] == z


def test_drop_to_plate_rotated(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = _placed(make_body(box_mesh, "b"), (37, 11, 80), (0, 0, 50))
    assert _zrange(drop_to_plate(b))[0] == pytest.approx(0.0, abs=1e-9)


def test_footprint_centre(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = make_body(box_mesh, "b")
    assert footprint_centre(b) == pytest.approx((5.0, 10.0))
    moved = b.with_transform(Transform.from_parts((100, -50, 9)))
    assert footprint_centre(moved) == pytest.approx((105.0, -40.0))


def test_centre_at_moves_xy_only(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = _placed(make_body(box_mesh, "b"), (0, 0, 33), (1, 2, 8))
    c = centre_at(b, 90.0, 80.0)
    assert footprint_centre(c) == pytest.approx((90.0, 80.0), abs=1e-9)
    assert _zrange(c) == pytest.approx(_zrange(b), abs=1e-9)
    assert c.transform.rotation_deg == pytest.approx(b.transform.rotation_deg, abs=1e-6)


def test_set_position_without_z_keeps_height(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = make_body(box_mesh, "b").with_transform(Transform.from_parts((0, 0, 4)))
    p = set_position(b, 50.0, 60.0)
    assert footprint_centre(p) == pytest.approx((50.0, 60.0), abs=1e-9)
    assert _zrange(p)[0] == pytest.approx(4.0)


def test_set_position_with_z_sets_lowest_point(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = _placed(make_body(box_mesh, "b"), (20, 30, 40), (0, 0, 4))
    p = set_position(b, 50.0, 60.0, 12.5)
    assert footprint_centre(p) == pytest.approx((50.0, 60.0), abs=1e-9)
    assert _zrange(p)[0] == pytest.approx(12.5, abs=1e-9)
    assert set_position(b, 1.0, 1.0, 0.0).world_bounds()[0][2] == pytest.approx(0.0, abs=1e-9)


# --------------------------------------------------------- set_rotation / set_scale
def test_set_rotation_keeps_centre_and_rests_on_plate(
    box_mesh: TriMesh, make_body: MakeBody
) -> None:
    b = set_position(make_body(box_mesh, "b"), 70.0, 40.0, 0.0)
    r = set_rotation(b, (35.0, 20.0, 50.0))
    assert r.transform.rotation_deg == pytest.approx((35, 20, 50), abs=1e-6)
    assert footprint_centre(r) == pytest.approx((70.0, 40.0), abs=1e-9)
    assert _zrange(r)[0] == pytest.approx(0.0, abs=1e-9)
    assert b.transform.rotation_deg == pytest.approx((0, 0, 0))  # input unchanged


def test_set_rotation_keep_on_plate_false_does_not_drop(
    box_mesh: TriMesh, make_body: MakeBody
) -> None:
    b = set_position(make_body(box_mesh, "b"), 70.0, 40.0, 0.0)
    flipped = set_rotation(b, (180.0, 0.0, 0.0), keep_on_plate=False)
    assert footprint_centre(flipped) == pytest.approx((70.0, 40.0), abs=1e-9)
    assert _zrange(flipped)[0] == pytest.approx(-30.0, abs=1e-9)  # box now hangs below the plate
    dropped = set_rotation(b, (180.0, 0.0, 0.0))
    assert _zrange(dropped)[0] == pytest.approx(0.0, abs=1e-9)


def test_set_rotation_preserves_scale(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = make_body(box_mesh, "b").with_transform(
        Transform.from_parts((0, 0, 0), (0, 0, 0), (2, 1, 3))
    )
    r = set_rotation(b, (0, 0, 30))
    assert r.transform.scale == pytest.approx((2, 1, 3))


@given(
    st.tuples(st.floats(-180.0, 180.0), st.floats(-89.0, 89.0), st.floats(-180.0, 180.0)),
    st.floats(-100.0, 100.0),
    st.floats(-100.0, 100.0),
)
def test_set_rotation_property(rot: tuple[float, float, float], x: float, y: float) -> None:
    b = set_position(body_from_mesh("b", "b", make_box_mesh(10, 20, 30, (0, 0, 0))), x, y, 0.0)
    r = set_rotation(b, rot)
    assert footprint_centre(r) == pytest.approx((x, y), abs=1e-6)
    assert _zrange(r)[0] == pytest.approx(0.0, abs=1e-6)


def test_set_scale_keeps_centre_and_rests_on_plate(
    centred_cube_mesh: TriMesh, make_body: MakeBody
) -> None:
    b = set_position(make_body(centred_cube_mesh, "b"), 30.0, 40.0, 0.0)
    s = set_scale(b, (2.0, 2.0, 3.0))
    lo, hi = s.world_bounds()
    assert (hi - lo) == pytest.approx((20, 20, 30), abs=1e-9)
    assert footprint_centre(s) == pytest.approx((30.0, 40.0), abs=1e-9)
    assert lo[2] == pytest.approx(0.0, abs=1e-9)
    assert s.transform.scale == pytest.approx((2, 2, 3))


def test_set_scale_keep_on_plate_false(centred_cube_mesh: TriMesh, make_body: MakeBody) -> None:
    b = set_position(make_body(centred_cube_mesh, "b"), 30.0, 40.0, 10.0)
    s = set_scale(b, (0.5, 0.5, 0.5), keep_on_plate=False)
    assert footprint_centre(s) == pytest.approx((30.0, 40.0), abs=1e-9)
    assert _zrange(s)[0] > 1.0  # not dropped to the plate
    assert _zrange(set_scale(b, (0.5, 0.5, 0.5)))[0] == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("bad", [(0, 1, 1), (1, -1, 1), (1, 1, 0.0)])
def test_set_scale_rejects_non_positive(
    box_mesh: TriMesh, make_body: MakeBody, bad: tuple[float, float, float]
) -> None:
    with pytest.raises(ValueError, match="scale"):
        set_scale(make_body(box_mesh, "b"), bad)


# ------------------------------------------------------------------ face_region
def test_face_region_uses_face_ids(box_mesh: TriMesh, box_face_ids: NDArray[np.int32]) -> None:
    b = body_from_mesh("b", "b", box_mesh, face_ids=box_face_ids)
    for tri in range(12):
        mask = face_region(b, tri)
        assert mask.dtype == np.bool_
        assert mask.shape == (12,)
        assert np.flatnonzero(mask).tolist() == [tri // 2 * 2, tri // 2 * 2 + 1]


def test_face_region_face_ids_may_group_non_coplanar_triangles(box_mesh: TriMesh) -> None:
    ids = np.array([7] * 12, dtype=np.int32)
    b = body_from_mesh("b", "b", box_mesh, face_ids=ids)
    assert face_region(b, 3).all()


def test_face_region_coplanar_without_ids_box(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = make_body(box_mesh, "b")
    for tri in range(12):
        assert np.flatnonzero(face_region(b, tri)).tolist() == [tri // 2 * 2, tri // 2 * 2 + 1]


def test_face_region_without_ids_matches_with_ids(
    box_mesh: TriMesh, box_face_ids: NDArray[np.int32]
) -> None:
    plain = body_from_mesh("b", "b", box_mesh)
    with_ids = body_from_mesh("b", "b", box_mesh, face_ids=box_face_ids)
    for tri in range(12):
        assert np.array_equal(face_region(plain, tri), face_region(with_ids, tri))


def test_face_region_parallel_but_offset_faces_not_merged(
    stepped_mesh: TriMesh, make_body: MakeBody
) -> None:
    b = make_body(stepped_mesh, "b")
    assert np.flatnonzero(face_region(b, 0)).tolist() == [0, 1]
    assert np.flatnonzero(face_region(b, 3)).tolist() == [2, 3]  # parallel quad at z=1 not merged
    assert np.flatnonzero(face_region(b, 4)).tolist() == [4, 5]  # tilted 20 deg excluded


def test_face_region_mixed_ids_fall_back_per_triangle(stepped_mesh: TriMesh) -> None:
    ids = np.array([5, 5, -1, -1, -1, -1], dtype=np.int32)
    b = body_from_mesh("b", "b", stepped_mesh, face_ids=ids)
    assert np.flatnonzero(face_region(b, 0)).tolist() == [0, 1]  # by id
    assert np.flatnonzero(face_region(b, 2)).tolist() == [2, 3]  # by coplanarity


def test_face_region_index_errors(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = make_body(box_mesh, "b")
    with pytest.raises(IndexError):
        face_region(b, 12)
    with pytest.raises(IndexError):
        face_region(b, -1)


# ------------------------------------------------------------- face_normal_world
def test_face_normal_world_identity_box(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = make_body(box_mesh, "b")
    for face, expected in enumerate(BOX_FACE_NORMALS):
        for tri in (2 * face, 2 * face + 1):
            n = face_normal_world(b, tri)
            assert n.shape == (3,)
            assert n == pytest.approx(expected, abs=1e-12)


def test_face_normal_world_rotated(box_mesh: TriMesh, make_body: MakeBody) -> None:
    b = make_body(box_mesh, "b").with_transform(Transform.from_parts((5, 5, 5), (0, 0, 90)))
    # +X face of the box (triangles 10, 11) now points to +Y
    assert face_normal_world(b, 10) == pytest.approx((0, 1, 0), abs=1e-12)
    assert face_normal_world(b, 0) == pytest.approx((0, 0, -1), abs=1e-12)


def test_face_normal_world_non_uniform_scale_uses_inverse_transpose() -> None:
    # Quad in the plane x + z = 0, outward normal (1, 0, 1)/sqrt2.
    verts = np.array([[0, 0, 0], [1, 0, -1], [1, 1, -1], [0, 1, 0]], dtype=np.float64)
    mesh = TriMesh(verts, np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32))
    sc = (2.0, 1.0, 1.0)
    rot = (0.0, 0.0, 90.0)
    b = body_from_mesh("b", "b", mesh).with_transform(Transform.from_parts((0, 0, 0), rot, sc))
    n = face_normal_world(b, 0)
    # World plane: points p_w = R S p. Normal is R S^-T n = R (1/2, 0, 1) normalized.
    expected = rotation_matrix(*rot) @ np.array([0.5, 0.0, 1.0])
    expected /= np.linalg.norm(expected)
    assert np.linalg.norm(n) == pytest.approx(1.0)
    assert n == pytest.approx(expected, abs=1e-12)
    # And it really is perpendicular to the placed face's edges.
    w = b.world_vertices()
    assert np.dot(n, w[1] - w[0]) == pytest.approx(0.0, abs=1e-12)
    assert np.dot(n, w[3] - w[0]) == pytest.approx(0.0, abs=1e-12)


def test_face_normal_world_index_error(box_mesh: TriMesh, make_body: MakeBody) -> None:
    with pytest.raises(IndexError):
        face_normal_world(make_body(box_mesh, "b"), 99)


def test_face_normal_world_zero_area_raises() -> None:
    verts = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], dtype=np.float64)
    mesh = TriMesh(verts, np.array([[0, 1, 2]], dtype=np.int32))
    with pytest.raises(ValueError, match="no area"):
        face_normal_world(body_from_mesh("b", "b", mesh), 0)


# ------------------------------------------------------------- rotation_between
# Default tol: rotation_between shortcuts to identity/half-turn within 1e-12 of cos = +-1,
# i.e. up to ~1.4e-6 rad of mapping error.
def _check_rotation_maps(a: NDArray[np.float64], b: NDArray[np.float64], tol: float = 5e-6) -> None:
    r = rotation_between(a, b)
    assert r.shape == (3, 3)
    assert r @ r.T == pytest.approx(np.eye(3), abs=tol)
    assert np.linalg.det(r) == pytest.approx(1.0, abs=tol)
    assert r @ a == pytest.approx(b, abs=tol)


unit_vec = (
    st.tuples(st.floats(-1.0, 1.0), st.floats(-1.0, 1.0), st.floats(-1.0, 1.0))
    .filter(lambda v: sum(x * x for x in v) > 1e-3)
    .map(lambda v: np.array(v) / np.linalg.norm(v))
)


@given(unit_vec, unit_vec)
def test_rotation_between_generic(a: NDArray[np.float64], b: NDArray[np.float64]) -> None:
    _check_rotation_maps(a, b)


@given(unit_vec)
def test_rotation_between_identical_is_identity(a: NDArray[np.float64]) -> None:
    assert rotation_between(a, a) == pytest.approx(np.eye(3), abs=1e-9)


@given(unit_vec)
def test_rotation_between_opposite(a: NDArray[np.float64]) -> None:
    _check_rotation_maps(a, -a)


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_rotation_between_opposite_axes(axis: int) -> None:
    a = np.zeros(3)
    a[axis] = 1.0
    _check_rotation_maps(a, -a)
    _check_rotation_maps(-a, a)


@pytest.mark.parametrize("eps", [1e-2, 1e-4, 1e-5])
def test_rotation_between_nearly_opposite(eps: float) -> None:
    a = np.array([0.0, 0.0, 1.0])
    b = np.array([eps, 0.0, -1.0])
    b /= np.linalg.norm(b)
    # Rodrigues loses precision as 1 + a.b -> 0 (about 3e-7 at eps = 1e-5).
    _check_rotation_maps(a, b, 1e-6)


def test_rotation_between_extremely_nearly_opposite_is_close() -> None:
    # Within ~1e-12 of opposite the half-turn branch is used, so the result is only
    # accurate to the offset (1e-7 here); still a proper rotation.
    a = np.array([0.0, 0.0, 1.0])
    b = np.array([1e-7, 0.0, -1.0])
    b /= np.linalg.norm(b)
    r = rotation_between(a, b)
    assert np.linalg.det(r) == pytest.approx(1.0, abs=1e-9)
    assert r @ a == pytest.approx(b, abs=1e-6)


def test_rotation_between_is_smallest_rotation() -> None:
    r = rotation_between(np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]))
    assert r == pytest.approx(rotation_matrix(0, 0, 90), abs=1e-12)


# ---------------------------------------------------------------------- lay_flat
def _assert_laid_flat(result: Body, before: Body, tri: int) -> None:
    # rotation_between returns identity within ~1.4e-6 rad of aligned, hence 1e-6 / 1e-5 mm.
    assert face_normal_world(result, tri) == pytest.approx(DOWN, abs=1e-6)
    assert _zrange(result)[0] == pytest.approx(0.0, abs=1e-9)
    assert footprint_centre(result) == pytest.approx(footprint_centre(before), abs=1e-9)
    # The picked face itself lies in the plate plane.
    face_verts = result.world_vertices()[result.mesh.faces[face_region(result, tri)].ravel()]
    assert face_verts[:, 2] == pytest.approx(0.0, abs=1e-5)


@pytest.mark.parametrize("with_ids", [True, False])
@pytest.mark.parametrize("tri", range(12))
def test_lay_flat_each_box_face(
    box_mesh: TriMesh, box_face_ids: NDArray[np.int32], tri: int, with_ids: bool
) -> None:
    b = body_from_mesh("b", "b", box_mesh, face_ids=box_face_ids if with_ids else None)
    b = _placed(b, (20.0, 30.0, 40.0), (60.0, 70.0, 5.0))
    _assert_laid_flat(lay_flat(b, tri), b, tri)


@given(
    st.tuples(st.floats(-180.0, 180.0), st.floats(-89.0, 89.0), st.floats(-180.0, 180.0)),
    st.integers(0, 11),
)
def test_lay_flat_property(rot: tuple[float, float, float], tri: int) -> None:
    b = _placed(
        body_from_mesh("b", "b", make_box_mesh(10, 20, 30, (0, 0, 0))), rot, (40.0, 50.0, 7.0)
    )
    _assert_laid_flat(lay_flat(b, tri), b, tri)


def test_lay_flat_non_uniform_scale(box_mesh: TriMesh) -> None:
    b = body_from_mesh("b", "b", box_mesh).with_transform(
        Transform.from_parts((10, 10, 10), (25, 35, 45), (1.0, 2.0, 3.0))
    )
    for tri in (0, 3, 6, 9, 11):
        out = lay_flat(b, tri)
        _assert_laid_flat(out, b, tri)
        assert out.transform.scale == pytest.approx((1, 2, 3), abs=1e-9)


def test_lay_flat_already_flat_only_drops(box_mesh: TriMesh) -> None:
    b = body_from_mesh("b", "b", box_mesh).with_transform(Transform.from_parts((0, 0, 9)))
    out = lay_flat(b, 0)  # -Z face
    _assert_laid_flat(out, b, 0)
    assert out.transform.rotation_deg == pytest.approx((0, 0, 0), abs=1e-6)


def test_lay_flat_stl_tilted_quad_uses_coplanar_region(stepped_mesh: TriMesh) -> None:
    b = body_from_mesh("b", "b", stepped_mesh)
    # Tilted quad's normal is (-sin20, 0, cos20) up-ish; after lay-flat it points down.
    out = lay_flat(b, 4)
    assert face_normal_world(out, 4) == pytest.approx(DOWN, abs=1e-9)
    assert _zrange(out)[0] == pytest.approx(0.0, abs=1e-9)


def test_lay_flat_index_error_and_input_unchanged(box_mesh: TriMesh) -> None:
    b = body_from_mesh("b", "b", box_mesh).with_transform(
        Transform.from_parts((1, 2, 3), (4, 5, 6))
    )
    before = np.array(b.transform.matrix)
    with pytest.raises(IndexError):
        lay_flat(b, 12)
    with pytest.raises(IndexError):
        lay_flat(b, -1)
    out = lay_flat(b, 5)
    assert out is not b
    assert b.transform.matrix == pytest.approx(before)
    assert out.mesh is b.mesh


def test_lay_flat_zero_area_raises() -> None:
    verts = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], dtype=np.float64)
    mesh = TriMesh(verts, np.array([[0, 1, 2]], dtype=np.int32))
    with pytest.raises(ValueError, match="no area"):
        lay_flat(body_from_mesh("b", "b", mesh), 0)


# ------------------------------------------------------- S5 exit checks (real CAD)
def _component_face_ids(mesh: TriMesh) -> NDArray[np.int32]:
    """Recover B-rep faces: tessellate_step gives each face its own vertex block, so
    triangles connected through shared vertex indices are exactly one CAD face."""
    parent = list(range(len(mesh.vertices)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, c in mesh.faces.tolist():
        parent[find(b)] = find(a)
        parent[find(c)] = find(a)
    roots = [find(int(f[0])) for f in mesh.faces]
    labels = {r: i for i, r in enumerate(dict.fromkeys(roots))}
    return np.array([labels[r] for r in roots], dtype=np.int32)


def _local_normals(mesh: TriMesh) -> NDArray[np.float64]:
    tri = mesh.vertices[mesh.faces]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    out: NDArray[np.float64] = n / np.linalg.norm(n, axis=1, keepdims=True)
    return out


@pytest.mark.slow
def test_roof_piece_rotate_180_then_lay_flat_on_original_bottom(models_dir: Path) -> None:
    mesh = tessellate_step(models_dir / "Sloped_roof_test_piece.STEP")
    body = body_from_mesh("roof", "roof", mesh, face_ids=_component_face_ids(mesh))
    normals = _local_normals(mesh)
    bottom = int(np.flatnonzero(normals[:, 2] < -0.999)[0])
    roof = np.flatnonzero(normals[:, 2] > 0.99)
    assert roof.size > 0

    flipped = set_rotation(body, (180.0, 0.0, 0.0))
    assert face_normal_world(flipped, bottom)[2] == pytest.approx(1.0, abs=1e-9)  # facing up

    placed = lay_flat(flipped, bottom)
    lo, hi = placed.world_bounds()
    assert lo[2] == pytest.approx(0.0, abs=1e-6)
    assert hi[2] == pytest.approx(5.0, abs=1e-6)
    assert face_normal_world(placed, bottom) == pytest.approx(DOWN, abs=1e-6)
    roof_z = placed.world_vertices()[mesh.faces[roof].ravel()][:, 2]
    assert roof_z.min() == pytest.approx(4.125, abs=1e-3)
    assert roof_z.max() == pytest.approx(5.0, abs=1e-3)


@pytest.mark.slow
def test_orientation_cube_identity_bounds_and_face_regions(models_dir: Path) -> None:
    mesh = tessellate_step(models_dir / "10mm_Orientation_Test_Cube.STEP")
    ids = _component_face_ids(mesh)
    with_ids = body_from_mesh("cube", "cube", mesh, face_ids=ids)
    lo, hi = with_ids.world_bounds()
    assert lo == pytest.approx((-5, -5, 0), abs=1e-3)
    assert hi == pytest.approx((5, 5, 10), abs=1e-3)
    assert np.unique(ids).size == 9  # the model has 9 B-rep faces

    for tri in range(len(mesh.faces)):
        assert np.array_equal(face_region(with_ids, tri), ids == ids[tri])

    # Without ids the coplanar fallback always covers at least the CAD face.
    plain = body_from_mesh("cube", "cube", mesh)
    for tri in range(0, len(mesh.faces), 7):
        assert face_region(plain, tri)[ids == ids[tri]].all()


# ------------------------------------------- S5 exit check: orientation cube
# "The orientation cube's features face the expected directions."
_CUBE_FILE = "10mm_Orientation_Test_Cube.STEP"
_UP = (0.0, 0.0, 1.0)
_PX = (1.0, 0.0, 0.0)
_PY = (0.0, 1.0, 0.0)
_NOTCH_AREA_MM2 = 25.0


@functools.cache
def _import_cube(path: Path, up_axis: Literal["Z", "Y"]) -> Body:
    """Import the cube through the contained worker once per (path, up axis)."""
    imported = import_file(path, up_axis=up_axis)
    assert len(imported.bodies) == 1
    item = imported.bodies[0]
    return body_from_mesh("cube", "cube", item.mesh, face_ids=item.face_ids)


def _notch_triangles(body: Body) -> list[int]:
    """One triangle per B-rep face whose area is 25 mm^2 (the three notch faces)."""
    tri = body.mesh.vertices[body.mesh.faces]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    out: list[int] = []
    for fid in np.unique(body.face_ids):
        mask = body.face_ids == fid
        if float(area[mask].sum()) == pytest.approx(_NOTCH_AREA_MM2, abs=1e-4):
            out.append(int(np.flatnonzero(mask)[0]))
    assert len(out) == 3
    return out


def _notch_by_normal(body: Body, expected: dict[str, tuple[float, float, float]]) -> list[int]:
    """Assert each notch face's world normal matches one expected role; return triangles."""
    tris = _notch_triangles(body)
    found: dict[str, int] = {}
    for t in tris:
        n = face_normal_world(body, t)
        for role, vec in expected.items():
            if np.allclose(n, vec, atol=1e-6):
                assert role not in found
                found[role] = t
    assert set(found) == set(expected)
    return tris


def _notch_offset(body: Body) -> NDArray[np.float64]:
    """Notch bbox centre minus cube bbox centre, in world coordinates (mm)."""
    tris = _notch_triangles(body)
    # whole faces: every triangle sharing a notch face id
    mask = np.isin(body.face_ids, body.face_ids[tris])
    idx = np.unique(body.mesh.faces[mask].ravel())
    w = body.world_vertices()[idx]
    lo, hi = body.world_bounds()
    out: NDArray[np.float64] = (w.min(axis=0) + w.max(axis=0)) / 2 - (lo + hi) / 2
    return out


def _assert_notch_sign(body: Body, sx: float, sy: float) -> None:
    off = _notch_offset(body)
    assert np.sign(off) == pytest.approx((sx, sy, 1.0))
    assert np.abs(off) == pytest.approx((2.5, 2.5, 2.5), abs=1e-3)


def _assert_on_plate(body: Body) -> None:
    lo, hi = body.world_bounds()
    assert lo[2] == pytest.approx(0.0, abs=1e-6)
    assert hi - lo == pytest.approx((10.0, 10.0, 10.0), abs=1e-3)


@pytest.mark.slow
def test_orientation_cube_z_up_notch_faces_plus_x_plus_y_up(models_dir: Path) -> None:
    """Exit-check clause: Z-up import has floor +Z, walls +X/+Y, notch at +X,+Y, upper."""
    body = _import_cube(models_dir / _CUBE_FILE, "Z")
    _notch_by_normal(body, {"floor": _UP, "wall_x": _PX, "wall_y": _PY})
    _assert_notch_sign(body, 1.0, 1.0)
    _assert_on_plate(body)


@pytest.mark.slow
def test_orientation_cube_y_up_import_moves_notch_to_minus_y(models_dir: Path) -> None:
    """Exit-check clause: Y-up import maps (x,y,z)->(x,-z,y); floor -Y, +Y wall up."""
    body = drop_to_plate(_import_cube(models_dir / _CUBE_FILE, "Y"))
    _notch_by_normal(body, {"floor": (0.0, -1.0, 0.0), "wall_x": _PX, "wall_y": _UP})
    _assert_notch_sign(body, 1.0, -1.0)
    _assert_on_plate(body)


@pytest.mark.slow
def test_orientation_cube_rz_90_moves_notch_to_minus_x_plus_y(models_dir: Path) -> None:
    """Exit-check clause: Rz=90 sends +X->+Y, +Y->-X; notch at -X,+Y, upper half."""
    body = set_rotation(_import_cube(models_dir / _CUBE_FILE, "Z"), (0.0, 0.0, 90.0))
    _notch_by_normal(body, {"floor": _UP, "wall_x": _PY, "wall_y": (-1.0, 0.0, 0.0)})
    _assert_notch_sign(body, -1.0, 1.0)
    _assert_on_plate(body)


@pytest.mark.slow
def test_orientation_cube_rx_90_pins_rotation_axis_convention(models_dir: Path) -> None:
    """Exit-check clause: Rx=90 (y->z, z->-y) gives floor -Y, +Y wall up, notch +X,-Y."""
    body = set_rotation(_import_cube(models_dir / _CUBE_FILE, "Z"), (90.0, 0.0, 0.0))
    _notch_by_normal(body, {"floor": (0.0, -1.0, 0.0), "wall_x": _PX, "wall_y": _UP})
    _assert_notch_sign(body, 1.0, -1.0)
    _assert_on_plate(body)
