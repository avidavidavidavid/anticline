"""Tests for anticline.model.transform (ADR-0004 conventions)."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.transform import Transform, euler_deg, rotation_matrix

angle = st.floats(min_value=-360.0, max_value=360.0, allow_nan=False, allow_infinity=False)
coord = st.floats(min_value=-500.0, max_value=500.0, allow_nan=False, allow_infinity=False)
scale_f = st.floats(min_value=0.1, max_value=10.0, allow_nan=False, allow_infinity=False)
vec3 = st.tuples(coord, coord, coord)


def _v(*xs: float) -> NDArray[np.float64]:
    return np.array(xs, dtype=np.float64)


# --------------------------------------------------------------- rotation_matrix
@given(angle, angle, angle)
def test_rotation_matrix_is_proper(a: float, b: float, c: float) -> None:
    r = rotation_matrix(a, b, c)
    assert r.shape == (3, 3)
    assert r.dtype == np.float64
    assert r @ r.T == pytest.approx(np.eye(3), abs=1e-12)
    assert np.linalg.det(r) == pytest.approx(1.0, abs=1e-12)


def test_rotation_matrix_zero_is_identity() -> None:
    assert rotation_matrix(0, 0, 0) == pytest.approx(np.eye(3), abs=1e-15)


def test_rz_90_maps_x_to_y() -> None:
    assert rotation_matrix(0, 0, 90) @ _v(1, 0, 0) == pytest.approx((0, 1, 0), abs=1e-12)


def test_rx_90_maps_y_to_z() -> None:
    assert rotation_matrix(90, 0, 0) @ _v(0, 1, 0) == pytest.approx((0, 0, 1), abs=1e-12)


def test_ry_90_maps_z_to_x() -> None:
    assert rotation_matrix(0, 90, 0) @ _v(0, 0, 1) == pytest.approx((1, 0, 0), abs=1e-12)


def test_rotation_order_is_x_then_y_then_z() -> None:
    # +Y --Rx90--> +Z --Ry90--> +X (Rz 0 leaves it). A different order would give +Y or -Z.
    assert rotation_matrix(90, 90, 0) @ _v(0, 1, 0) == pytest.approx((1, 0, 0), abs=1e-12)
    # +X --Ry90--> -Z --Rz90--> -Z, whereas Rz first would give +Y then Ry leaves +Y.
    assert rotation_matrix(0, 90, 90) @ _v(1, 0, 0) == pytest.approx((0, 0, -1), abs=1e-12)
    # +X --Rx90--> +X --Rz90--> +Y
    assert rotation_matrix(90, 0, 90) @ _v(1, 0, 0) == pytest.approx((0, 1, 0), abs=1e-12)


@given(angle, angle, angle)
def test_rotation_matrix_equals_composition_of_single_axes(a: float, b: float, c: float) -> None:
    expected = rotation_matrix(0, 0, c) @ rotation_matrix(0, b, 0) @ rotation_matrix(a, 0, 0)
    assert rotation_matrix(a, b, c) == pytest.approx(expected, abs=1e-12)


# -------------------------------------------------------------------- euler_deg
@given(angle, angle, angle)
def test_euler_round_trip(a: float, b: float, c: float) -> None:
    r = rotation_matrix(a, b, c)
    assert rotation_matrix(*euler_deg(r)) == pytest.approx(r, abs=1e-7)


@pytest.mark.parametrize("ry", [90.0, -90.0, 89.999999, -89.999999, 89.9999999999, 90.0000001])
@given(rx=angle, rz=angle)
def test_euler_round_trip_near_gimbal_lock(ry: float, rx: float, rz: float) -> None:
    r = rotation_matrix(rx, ry, rz)
    assert rotation_matrix(*euler_deg(r)) == pytest.approx(r, abs=1e-7)


@given(angle, angle, angle)
def test_euler_ranges(a: float, b: float, c: float) -> None:
    rx, ry, rz = euler_deg(rotation_matrix(a, b, c))
    assert -180.0 <= rx <= 180.0
    assert -90.0 <= ry <= 90.0
    assert -180.0 <= rz <= 180.0


def test_euler_range_is_half_open_for_tiny_offsets() -> None:
    # Rx = 1e-12 deg with Ry = 91 deg has Ry outside [-90, 90]: the equivalent
    # decomposition has Rx near 180 and Rz near 180 (float noise decides the sign).
    rx, _ry, rz = euler_deg(rotation_matrix(1e-12, 91.0, 1e-12))
    assert -180.0 < rx <= 180.0
    assert -180.0 < rz <= 180.0


def test_euler_known_values() -> None:
    assert euler_deg(rotation_matrix(30, 20, 10)) == pytest.approx((30, 20, 10), abs=1e-9)
    assert euler_deg(np.eye(3)) == pytest.approx((0, 0, 0), abs=1e-12)
    assert euler_deg(rotation_matrix(0, 0, 90)) == pytest.approx((0, 0, 90), abs=1e-9)


def test_euler_gimbal_lock_sets_rz_to_zero() -> None:
    rx, ry, rz = euler_deg(rotation_matrix(20, 90, 30))
    assert ry == pytest.approx(90.0, abs=1e-6)
    assert rz == 0.0
    assert rx != 0.0


# ---------------------------------------------------------------- Transform: checks
def test_identity() -> None:
    t = Transform.identity()
    assert t.matrix == pytest.approx(np.eye(4))
    assert t.translation == (0.0, 0.0, 0.0)
    assert t.scale == pytest.approx((1, 1, 1))
    assert t.rotation_deg == pytest.approx((0, 0, 0))


def test_rejects_wrong_shape() -> None:
    with pytest.raises(ValueError, match="4x4"):
        Transform(np.eye(3))
    with pytest.raises(ValueError, match="4x4"):
        Transform(np.zeros((4, 3)))


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_rejects_non_finite(bad: float) -> None:
    m = np.eye(4)
    m[0, 3] = bad
    with pytest.raises(ValueError, match="4x4"):
        Transform(m)


def test_rejects_bad_last_row() -> None:
    m = np.eye(4)
    m[3] = (0.0, 0.0, 0.1, 1.0)
    with pytest.raises(ValueError, match="last row"):
        Transform(m)
    m = np.eye(4)
    m[3, 3] = 2.0
    with pytest.raises(ValueError, match="last row"):
        Transform(m)


def test_rejects_mirror() -> None:
    with pytest.raises(ValueError, match="determinant"):
        Transform(np.diag([-1.0, 1.0, 1.0, 1.0]))


def test_rejects_zero_determinant() -> None:
    with pytest.raises(ValueError, match="determinant"):
        Transform(np.diag([1.0, 1.0, 0.0, 1.0]))


@pytest.mark.parametrize("scale", [(0.0, 1, 1), (1, -1.0, 1), (1, 1, -0.5), (0, 0, 0)])
def test_from_parts_rejects_non_positive_scale(scale: tuple[float, float, float]) -> None:
    with pytest.raises(ValueError, match="scale factors"):
        Transform.from_parts(scale=scale)


def test_matrix_is_read_only_float64() -> None:
    t = Transform.from_parts((1, 2, 3), (10, 20, 30), (1, 2, 3))
    assert t.matrix.dtype == np.float64
    assert t.matrix.shape == (4, 4)
    assert not t.matrix.flags.writeable
    with pytest.raises(ValueError, match="read-only"):
        t.matrix[0, 0] = 5.0


def test_matrix_is_copied_from_input() -> None:
    m = np.eye(4)
    t = Transform(m)
    m[0, 3] = 99.0
    assert t.translation == (0.0, 0.0, 0.0)


# ------------------------------------------------------------- from_parts / reads
def test_from_parts_is_t_r_s() -> None:
    t = Transform.from_parts((1, 2, 3), (0, 0, 90), (2, 3, 4))
    # Scale first (own frame), then rotate, then translate.
    assert t.apply(np.array([[1.0, 0.0, 0.0]]))[0] == pytest.approx((1, 4, 3), abs=1e-12)
    assert t.apply(np.array([[0.0, 1.0, 0.0]]))[0] == pytest.approx((-2, 2, 3), abs=1e-12)
    assert t.apply(np.array([[0.0, 0.0, 1.0]]))[0] == pytest.approx((1, 2, 7), abs=1e-12)


@given(
    vec3,
    st.tuples(
        st.floats(-179.0, 179.0),
        st.floats(-89.0, 89.0),
        st.floats(-179.0, 179.0),
    ),
    st.tuples(scale_f, scale_f, scale_f),
)
def test_parts_round_trip(
    tr: tuple[float, float, float],
    rot: tuple[float, float, float],
    sc: tuple[float, float, float],
) -> None:
    t = Transform.from_parts(tr, rot, sc)
    assert t.translation == pytest.approx(tr, abs=1e-9)
    assert t.scale == pytest.approx(sc, rel=1e-9)
    assert t.rotation_deg == pytest.approx(rot, abs=1e-6)
    assert t.rotation @ t.rotation.T == pytest.approx(np.eye(3), abs=1e-9)


# ------------------------------------------------------------------- apply
def test_apply_identity_and_empty() -> None:
    pts = np.array([[1.0, 2.0, 3.0], [-4.0, 5.0, 6.0]])
    assert Transform.identity().apply(pts) == pytest.approx(pts)
    empty = np.zeros((0, 3))
    assert Transform.from_parts((1, 2, 3)).apply(empty).shape == (0, 3)


def test_apply_translation() -> None:
    pts = np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])
    out = Transform.from_parts((10, 20, 30)).apply(pts)
    assert out == pytest.approx(np.array([[10, 20, 30], [11, 21, 31]]))


@given(
    st.lists(vec3, min_size=1, max_size=20),
    vec3,
    st.tuples(st.floats(-179.0, 179.0), st.floats(-89.0, 89.0), st.floats(-179.0, 179.0)),
    st.tuples(scale_f, scale_f, scale_f),
)
def test_apply_matches_matrix_product(
    pts: list[tuple[float, float, float]],
    tr: tuple[float, float, float],
    rot: tuple[float, float, float],
    sc: tuple[float, float, float],
) -> None:
    t = Transform.from_parts(tr, rot, sc)
    p = np.array(pts, dtype=np.float64)
    homogeneous = np.hstack([p, np.ones((len(p), 1))])
    expected = (t.matrix @ homogeneous.T).T[:, :3]
    assert t.apply(p) == pytest.approx(expected, abs=1e-6)


def test_apply_direction_ignores_translation_and_scale_and_normalizes() -> None:
    t = Transform.from_parts((5, 6, 7), (0, 0, 90), (2, 3, 4))
    out = t.apply_direction(np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 5.0]]))
    assert out == pytest.approx(np.array([[0, 1, 0], [0, 0, 1]]), abs=1e-12)
    assert np.linalg.norm(out, axis=1) == pytest.approx(1.0)


@given(
    st.lists(
        st.tuples(coord, coord, coord).filter(lambda v: sum(x * x for x in v) > 1.0),
        min_size=1,
        max_size=10,
    ),
    st.tuples(st.floats(-179.0, 179.0), st.floats(-89.0, 89.0), st.floats(-179.0, 179.0)),
)
def test_apply_direction_returns_unit_vectors(
    vs: list[tuple[float, float, float]], rot: tuple[float, float, float]
) -> None:
    out = Transform.from_parts(rotation_deg=rot, scale=(1, 2, 3)).apply_direction(
        np.array(vs, dtype=np.float64)
    )
    assert out.shape == (len(vs), 3)
    assert np.linalg.norm(out, axis=1) == pytest.approx(1.0, abs=1e-9)


# ------------------------------------------------------------------- then
def test_then_order_first_self_then_other() -> None:
    move = Transform.from_parts((10, 0, 0))
    turn = Transform.from_parts(rotation_deg=(0, 0, 90))
    p = np.array([[1.0, 0.0, 0.0]])
    # move first: (11,0,0) then rotate about origin -> (0,11,0)
    assert move.then(turn).apply(p)[0] == pytest.approx((0, 11, 0), abs=1e-12)
    # turn first: (0,1,0) then move -> (10,1,0)
    assert turn.then(move).apply(p)[0] == pytest.approx((10, 1, 0), abs=1e-12)


@given(vec3, vec3, st.floats(-179.0, 179.0), st.floats(-179.0, 179.0))
def test_then_equals_sequential_apply(
    t1: tuple[float, float, float], t2: tuple[float, float, float], r1: float, r2: float
) -> None:
    a = Transform.from_parts(t1, (r1, 10, 0), (1, 2, 1))
    b = Transform.from_parts(t2, (0, 20, r2))
    p = np.array([[1.0, -2.0, 3.0], [0.5, 0.5, 0.5]])
    assert a.then(b).apply(p) == pytest.approx(b.apply(a.apply(p)), abs=1e-6)


# --------------------------------------------------------------- with_* / translated
@pytest.fixture
def sample() -> Transform:
    return Transform.from_parts((1, 2, 3), (10, 20, 30), (1.5, 2.0, 2.5))


def test_with_translation_keeps_rotation_and_scale(sample: Transform) -> None:
    t = sample.with_translation((7, 8, 9))
    assert t.translation == pytest.approx((7, 8, 9))
    assert t.rotation_deg == pytest.approx((10, 20, 30), abs=1e-6)
    assert t.scale == pytest.approx((1.5, 2.0, 2.5))


def test_with_rotation_keeps_translation_and_scale(sample: Transform) -> None:
    t = sample.with_rotation_deg((40, 50, 60))
    assert t.translation == pytest.approx((1, 2, 3))
    assert t.rotation_deg == pytest.approx((40, 50, 60), abs=1e-6)
    assert t.scale == pytest.approx((1.5, 2.0, 2.5))


def test_with_scale_keeps_translation_and_rotation(sample: Transform) -> None:
    t = sample.with_scale((3, 3, 3))
    assert t.translation == pytest.approx((1, 2, 3))
    assert t.rotation_deg == pytest.approx((10, 20, 30), abs=1e-6)
    assert t.scale == pytest.approx((3, 3, 3))


def test_with_scale_rejects_non_positive(sample: Transform) -> None:
    with pytest.raises(ValueError, match="scale factors"):
        sample.with_scale((1, 0, 1))


def test_with_returns_new_object_and_leaves_original(sample: Transform) -> None:
    before = np.array(sample.matrix)
    other = sample.with_translation((0, 0, 0))
    assert other is not sample
    assert sample.matrix == pytest.approx(before)


def test_translated_moves_in_bed_frame(sample: Transform) -> None:
    t = sample.translated((1, -2, 0.5))
    assert t.translation == pytest.approx((2, 0, 3.5))
    assert t.matrix[:3, :3] == pytest.approx(sample.matrix[:3, :3])
