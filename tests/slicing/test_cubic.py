"""Tests for ``anticline.slicing.cubic``: cubic infill cut at a layer's own height.

The geometry is worked out here again from the module's description, not taken from it: a
cube on its corner has face normals ``n_k = (sqrt(2/3) u_k, 1/sqrt(3))`` with horizontal ``u_k``
120 degrees apart, the planes are ``n_k . p = m s``, and a density rho needs the spacing
``d = 3 w / rho`` between the lines of one family, with ``d = sqrt(3/2) s``.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.slicing.cubic import CELL_SHARE, DRIFT, FAMILIES, cubic_paths
from anticline.slicing.geometry import Region

F64 = NDArray[np.float64]
Height = Callable[[F64], F64]
WIDTH = 0.42


def rect(x0: float, y0: float, w: float, h: float) -> F64:
    """A counter-clockwise rectangle outline (4, 2)."""
    return np.array([[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]], dtype=np.float64)


def _region(w: float = 80.0, h: float = 70.0) -> Region:
    return Region.from_polygons([rect(0.0, 0.0, w, h)])


def _flat(z: float) -> Height:
    return lambda xy: np.full(len(xy), z, dtype=np.float64)


def _tilted(xy: F64) -> F64:
    out: F64 = 1.0 + 0.1 * xy[:, 0] + 0.05 * xy[:, 1]
    return out


def _wavy(xy: F64) -> F64:
    out: F64 = 2.0 + 0.5 * np.sin(xy[:, 0] / 5.0) * np.cos(xy[:, 1] / 7.0)
    return out


def _length(paths: list[F64]) -> float:
    return float(sum(np.linalg.norm(np.diff(p, axis=0), axis=1).sum() for p in paths))


def _points(paths: list[F64]) -> F64:
    return np.concatenate(paths)


def _spacing(density: float, width: float = WIDTH) -> float:
    return 3.0 * width / density


def _normals(angle: float) -> list[F64]:
    """The three face normals of the cubes, from the description."""
    out = []
    for k in range(3):
        a = angle + 2.0 * math.pi * k / 3.0
        u = np.array([-math.sin(a), math.cos(a)])
        out.append(
            np.array([math.sqrt(2.0 / 3.0) * u[0], math.sqrt(2.0 / 3.0) * u[1], 1 / math.sqrt(3.0)])
        )
    return out


def plane_gap(points: F64, z: F64, angle: float, density: float) -> float:
    """Largest distance, mm, of a point from the nearest of the three plane families."""
    s = _spacing(density) / math.sqrt(1.5)
    p3 = np.column_stack([points, z])
    gaps = []
    for n in _normals(angle):
        value = (p3 @ n) / s
        gaps.append(np.abs(value - np.rint(value)) * s)
    return float(np.min(gaps, axis=0).max())


def _z_at(height: float | Height, points: F64) -> F64:
    return np.full(len(points), height) if not callable(height) else height(points)


def _lines(
    region: Region | None = None,
    *,
    density: float = 0.15,
    angle: float = 0.3,
    height: float | Height = 1.0,
) -> list[F64]:
    return cubic_paths(
        region or _region(), width_mm=WIDTH, density=density, angle_rad=angle, height=height
    )


# ------------------------------------------------------------------- nothing to draw
@pytest.mark.parametrize("density", [0.0, -0.2])
@pytest.mark.parametrize("height", [1.0, _flat(1.0)])
def test_no_lines_without_density(density: float, height: float | Height) -> None:
    assert _lines(density=density, height=height) == []


@pytest.mark.parametrize("height", [1.0, _flat(1.0)])
def test_no_lines_in_an_empty_region(height: float | Height) -> None:
    assert _lines(Region.empty(), height=height) == []


def test_a_density_above_one_counts_as_one() -> None:
    region = _region(30.0, 30.0)
    big, one = _lines(region, density=3.0), _lines(region, density=1.0)
    assert len(big) == len(one)
    assert _length(big) == pytest.approx(_length(one), rel=1e-12)


# ---------------------------------------------------------------- how much is drawn
@settings(deadline=None)
@given(
    density=st.floats(0.05, 0.6),
    width=st.floats(60.0, 100.0),
    depth=st.floats(60.0, 100.0),
    angle=st.floats(0.0, math.pi),
)
def test_the_deposited_share_is_the_density_on_average_over_heights(
    density: float, width: float, depth: float, angle: float
) -> None:
    region = _region(width, depth)
    d = _spacing(density)
    # Heights that move the lines through a whole period, in equal steps.
    heights = [k * d / DRIFT / 48.0 for k in range(48)]
    shares = [
        _length(_lines(region, density=density, angle=angle, height=z)) * WIDTH / region.area
        for z in heights
    ]
    assert sum(shares) / len(shares) == pytest.approx(density, rel=0.05)


# --------------------------------------------------------------------- the planes
def test_the_normals_of_the_cube_faces_are_at_right_angles() -> None:
    n = _normals(0.7)
    for i in range(3):
        assert np.linalg.norm(n[i]) == pytest.approx(1.0, abs=1e-12)
        for j in range(i + 1, 3):
            assert float(n[i] @ n[j]) == pytest.approx(0.0, abs=1e-12)


def test_the_drift_is_the_lean_of_the_planes() -> None:
    n = _normals(0.0)[0]
    lean = math.atan2(math.hypot(n[0], n[1]), n[2])  # from the vertical, of the normal
    assert math.tan(math.pi / 2 - lean) == pytest.approx(DRIFT, rel=1e-12)  # d(u.p)/dz
    assert FAMILIES == 3


@pytest.mark.parametrize("angle", [0.0, 0.3, math.pi / 2, 2.0])
@pytest.mark.parametrize("density", [0.1, 0.15, 0.4])
@pytest.mark.parametrize("z", [0.0, 0.2, 3.7, 12.34])
def test_every_flat_point_lies_on_a_plane(angle: float, density: float, z: float) -> None:
    pts = _points(_lines(density=density, angle=angle, height=z))
    assert plane_gap(pts, np.full(len(pts), z), angle, density) < 1e-9


@pytest.mark.parametrize("height", [_tilted, _wavy], ids=["tilted", "wavy"])
@pytest.mark.parametrize("density", [0.12, 0.3])
def test_every_curved_point_lies_on_a_plane_at_its_own_height(
    height: Height, density: float
) -> None:
    region = _region(40.0, 40.0)
    pts = _points(_lines(region, density=density, angle=0.4, height=height))
    assert plane_gap(pts, height(pts), 0.4, density) < 2e-3


def test_a_curved_layer_really_bends_the_lines() -> None:
    region = _region(40.0, 40.0)
    curved = _lines(region, height=_wavy)
    flat = _lines(region, height=2.0)
    assert any(len(p) > 2 for p in curved)
    assert all(len(p) == 2 for p in flat)


def test_the_three_families_run_60_degrees_apart_and_the_first_along_the_angle() -> None:
    angle = 0.3
    lines = _lines(angle=angle)
    delta = np.array([p[-1] - p[0] for p in lines])
    found = np.mod(np.arctan2(delta[:, 1], delta[:, 0]), math.pi)
    wanted = np.sort(np.mod([angle + k * math.pi / 3.0 for k in range(3)], math.pi))
    for direction in found:
        assert np.abs(np.angle(np.exp(2j * (direction - wanted)))).min() < 1e-9
    for target in wanted:
        assert np.abs(np.angle(np.exp(2j * (found - target)))).min() < 1e-9  # all three occur


def test_a_flat_layer_as_a_number_or_as_a_constant_function_is_the_same() -> None:
    region = _region(50.0, 50.0)
    number = _lines(region, height=1.7)
    function = _lines(region, height=_flat(1.7))
    assert _length(function) == pytest.approx(_length(number), rel=0.03)
    pts = _points(function)
    assert plane_gap(pts, np.full(len(pts), 1.7), 0.3, 0.15) < 2e-3


# ------------------------------------------------------------------ layer to layer
def _family_offsets(paths: list[F64], angle: float) -> F64:
    """Across-positions of the first family's lines (u . p), sorted."""
    u = np.array([-math.sin(angle), math.cos(angle)])
    found = []
    for p in paths:
        delta = p[-1] - p[0]
        if abs(math.sin(math.atan2(delta[1], delta[0]) - angle)) < 1e-6:
            found.append(float(p[0] @ u))
    return np.unique(np.round(found, 7))


@pytest.mark.parametrize("dz", [0.1, 0.2, 0.28])
def test_lines_move_sideways_by_dz_over_root_two_between_layers(dz: float) -> None:
    angle, density = 0.5, 0.15
    d = _spacing(density)
    before = _family_offsets(_lines(angle=angle, density=density, height=2.0), angle)
    after = _family_offsets(_lines(angle=angle, density=density, height=2.0 + dz), angle)
    expected = -dz * DRIFT
    for position in before:
        shift = (position + expected - after + d / 2.0) % d - d / 2.0  # modulo the spacing
        assert np.abs(shift).min() < 1e-6
    assert abs(expected) == pytest.approx(dz / math.sqrt(2.0), rel=1e-9)


def test_the_move_is_less_than_a_line_width_at_a_layer_height_of_028() -> None:
    assert 0.28 * DRIFT < WIDTH
    assert pytest.approx(0.28 / math.sqrt(2.0), rel=1e-12) == 0.28 * DRIFT


def test_the_lines_come_back_after_one_period_of_height() -> None:
    d = _spacing(0.15)
    a = _points(_lines(height=1.0))
    b = _points(_lines(height=1.0 + d / DRIFT))
    assert a.shape == b.shape
    assert np.allclose(a, b, atol=1e-6)


def test_neighbouring_layers_do_not_draw_the_same_lines() -> None:
    a, b = _points(_lines(height=1.0)), _points(_lines(height=1.28))
    assert a.shape != b.shape or not np.allclose(a, b, atol=0.05)


# ------------------------------------------------------------------- a region with a hole
HOLE = (20.0, 20.0, 15.0, 15.0)  # x, y, width, height


def _holed() -> Region:
    return Region.from_polygons([rect(0.0, 0.0, 60.0, 60.0), rect(*HOLE)])


def test_flat_lines_stay_out_of_the_hole_exactly() -> None:
    region = _holed()
    paths = _lines(region, height=1.0)
    assert len(paths) > 0
    t = np.linspace(0.02, 0.98, 25)
    for p in paths:
        samples = p[0] + t[:, None] * (p[-1] - p[0])
        assert region.contains(samples).all()


def test_curved_lines_stay_out_of_the_hole_within_half_a_cell() -> None:
    region = _holed()
    tol = 0.5 * CELL_SHARE * WIDTH + 1e-6
    pts = _points(_lines(region, height=_wavy))
    x0, y0, w, h = HOLE
    in_hole = (
        (pts[:, 0] > x0 + tol)
        & (pts[:, 0] < x0 + w - tol)
        & (pts[:, 1] > y0 + tol)
        & (pts[:, 1] < y0 + h - tol)
    )
    assert not in_hole.any()
    assert pts[:, 0].min() >= -tol
    assert pts[:, 1].min() >= -tol
    assert pts[:, 0].max() <= 60.0 + tol
    assert pts[:, 1].max() <= 60.0 + tol


def test_the_lines_do_cross_the_region_around_the_hole() -> None:
    pts = _points(_lines(_holed(), height=1.0))
    x0, y0, w, h = HOLE
    around = (np.abs(pts[:, 0] - (x0 + w / 2)) > w) | (np.abs(pts[:, 1] - (y0 + h / 2)) > h)
    assert around.any()


# ------------------------------------------------------------------------- bad heights
def test_a_height_that_is_nan_outside_the_region_still_gives_finite_points() -> None:
    region = _region(30.0, 30.0)

    def height(xy: F64) -> F64:
        z = np.full(len(xy), 1.0)
        z[(xy[:, 0] > 30.0) | (xy[:, 1] > 30.0)] = np.nan
        return z

    paths = _lines(region, height=height)
    assert paths
    assert np.isfinite(_points(paths)).all()


def test_a_height_that_is_nan_everywhere_does_not_crash() -> None:
    def height(xy: F64) -> F64:
        return np.full(len(xy), np.nan)

    paths = _lines(_region(20.0, 20.0), height=height)
    assert all(np.isfinite(p).all() for p in paths)
