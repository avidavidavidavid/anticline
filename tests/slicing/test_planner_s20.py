"""Tests for the S20 planner changes: polygon index, island ordering, sparse direction."""

from __future__ import annotations

import functools
import itertools

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.body import Body
from anticline.model.project import Plate
from anticline.slicing.geometry import Region
from anticline.slicing.planner import SliceResult, _box, _PolygonIndex, slice_plate
from anticline.toolpath.ir import Feature, Toolpath

from .test_planner_infill import Layers, box, roof_plate, settings_with

F64 = NDArray[np.float64]


def _square(x0: float, y0: float, size: float) -> F64:
    """A counter-clockwise square outline (4, 2), mm."""
    return np.array([[x0, y0], [x0 + size, y0], [x0 + size, y0 + size], [x0, y0 + size]])


# --------------------------------------------------------- _box


def test_box_of_one_polygon() -> None:
    lo, hi = _box([_square(1.0, 2.0, 3.0)])
    assert lo.tolist() == [1.0, 2.0]
    assert hi.tolist() == [4.0, 5.0]


def test_box_spans_all_polygons() -> None:
    lo, hi = _box([_square(0.0, 0.0, 1.0), _square(10.0, -5.0, 2.0)])
    assert lo.tolist() == [0.0, -5.0]
    assert hi.tolist() == [12.0, 1.0]


# --------------------------------------------------------- _PolygonIndex


def test_index_of_empty_region_is_empty() -> None:
    index = _PolygonIndex.of(Region.empty())
    assert index.polygons == []
    near = index.near(np.array([-1e3, -1e3]), np.array([1e3, 1e3]))
    assert near.is_empty


def test_index_near_keeps_overlapping_and_drops_far_polygons() -> None:
    region = Region.from_polygons([_square(0, 0, 4), _square(50, 0, 4)])
    index = _PolygonIndex.of(region)
    near = index.near(np.array([1.0, 1.0]), np.array([2.0, 2.0]))
    assert near.area == pytest.approx(16.0, abs=1e-6)
    assert len(near.polygons()) == 1


def test_index_near_with_box_touching_polygon_edge_keeps_it() -> None:
    index = _PolygonIndex.of(Region.from_polygons([_square(0, 0, 4)]))
    near = index.near(np.array([4.0, 0.0]), np.array([6.0, 2.0]))
    assert near.area == pytest.approx(16.0, abs=1e-6)


def test_index_keeps_a_hole_with_its_outline() -> None:
    ring = Region.from_polygons([_square(0, 0, 10), _square(3, 3, 4)[::-1].copy()])
    assert ring.area == pytest.approx(84.0, abs=1e-6)
    near = _PolygonIndex.of(ring).near(np.array([4.0, 4.0]), np.array([5.0, 5.0]))
    assert near.area == pytest.approx(84.0, abs=1e-6)


@st.composite
def _grid_squares(draw: st.DrawFn) -> list[F64]:
    """Disjoint squares, one at most per 10 mm cell, 2+ mm apart."""
    cells = draw(st.sets(st.tuples(st.integers(0, 5), st.integers(0, 5)), min_size=1, max_size=15))
    out = []
    for cx, cy in sorted(cells):
        size = draw(st.floats(2.0, 8.0))
        out.append(_square(cx * 10.0, cy * 10.0, size))
    return out


@settings(max_examples=60, deadline=None)
@given(
    squares=_grid_squares(),
    corner=st.tuples(st.floats(-5.0, 65.0), st.floats(-5.0, 65.0)),
    extent=st.tuples(st.floats(0.0, 30.0), st.floats(0.0, 30.0)),
)
def test_index_near_never_misses_an_overlapping_polygon(
    squares: list[F64], corner: tuple[float, float], extent: tuple[float, float]
) -> None:
    """Every polygon whose box overlaps the query box is in ``near`` (key property)."""
    lo = np.array(corner)
    hi = lo + np.array(extent)
    index = _PolygonIndex.of(Region.from_polygons(squares))
    kept = index.near(lo, hi)
    expected = 0.0
    for sq in squares:
        sq_lo, sq_hi = sq.min(axis=0), sq.max(axis=0)
        if np.all(sq_lo <= hi) and np.all(sq_hi >= lo):
            expected += float((sq_hi - sq_lo).prod())
    # Boxes that merely come within the 1e-6 tolerance may add polygons, never remove.
    assert kept.area >= expected - 1e-6
    assert kept.area <= sum(float((s.max(axis=0) - s.min(axis=0)).prod()) for s in squares) + 1e-6


# --------------------------------------------------------- island ordering


def _length_by_feature(path: Toolpath) -> dict[int, float]:
    """Extruded length (mm, 3D) per feature."""
    out: dict[int, float] = {}
    step = np.linalg.norm(np.diff(path.pos, axis=0), axis=1)
    for feature in np.unique(path.feature[1:][path.extruding]):
        keep = path.extruding & (path.feature[1:] == feature)
        out[int(feature)] = float(step[keep].sum())
    return out


def _island_bodies() -> list[Body]:
    """Six 10 x 10 x 2 mm boxes on a 3 x 2 grid, 20 mm apart (scattered order)."""
    spots = [(100, 100), (60, 60), (80, 100), (60, 100), (100, 60), (80, 60)]
    return [box(x, y, 10, 10, 2, f"b{i}") for i, (x, y) in enumerate(spots)]


@functools.cache
def _plate_result(density: float, pattern: str) -> SliceResult:
    s = settings_with(
        sparse_infill_density_pct=density,
        sparse_infill_pattern=pattern,
        top_shell_layers=2,
        bottom_shell_layers=2,
    )
    return slice_plate(Plate(bodies=tuple(_island_bodies())), s)


@functools.cache
def _alone_result(index: int, density: float, pattern: str) -> SliceResult:
    s = settings_with(
        sparse_infill_density_pct=density,
        sparse_infill_pattern=pattern,
        top_shell_layers=2,
        bottom_shell_layers=2,
    )
    return slice_plate(Plate(bodies=(_island_bodies()[index],)), s)


@pytest.mark.parametrize(("density", "pattern"), [(100.0, "rectilinear"), (15.0, "rectilinear")])
def test_many_islands_equal_the_sum_of_each_island_alone(density: float, pattern: str) -> None:
    """Every island gets its walls and fill exactly once, as if sliced alone."""
    together = _length_by_feature(_plate_result(density, pattern).toolpath)
    summed: dict[int, float] = {}
    for i in range(6):
        for feature, length in _length_by_feature(
            _alone_result(i, density, pattern).toolpath
        ).items():
            summed[feature] = summed.get(feature, 0.0) + length
    assert set(together) == set(summed)
    for feature, length in summed.items():
        assert together[feature] == pytest.approx(length, rel=0.02, abs=1e-3), Feature(feature)


def test_many_islands_deposit_the_sum_of_the_volumes() -> None:
    together = _plate_result(15.0, "rectilinear").toolpath.deposited_volume()
    alone = sum(_alone_result(i, 15.0, "rectilinear").toolpath.deposited_volume() for i in range(6))
    assert together == pytest.approx(alone, rel=0.02)


def test_each_island_is_printed_in_one_visit_per_layer() -> None:
    """On a layer, the extruded points of one island are contiguous (no returning)."""
    layers = Layers(_plate_result(15.0, "rectilinear").toolpath)
    for label in layers.labels:
        rows = layers.rows(label)
        cell = (np.floor(rows[:, 0] / 20.0) * 100 + np.floor(rows[:, 1] / 20.0)).astype(int)
        change = np.flatnonzero(np.diff(cell) != 0)
        # 6 islands -> at most 5 changes of island along the layer's extrusion order.
        assert len(change) <= 5


# --------------------------------------------------------- sparse direction turns 90 degrees


def _orientation(path: Toolpath, label: int) -> tuple[float, int]:
    """(doubled-angle vector direction as angle, segment count) of a layer's sparse lines."""
    ends = path.extruding & (path.feature[1:] == int(Feature.SPARSE_INFILL))
    ends &= path.layer[1:] == label
    start, end = path.pos[:-1][ends], path.pos[1:][ends]
    d = (end - start)[:, :2]
    length = np.linalg.norm(d, axis=1)
    use = length > 1e-3
    theta = np.arctan2(d[use, 1], d[use, 0])
    vec = (length[use, None] * np.stack([np.cos(2 * theta), np.sin(2 * theta)], axis=1)).sum(axis=0)
    return float(np.arctan2(vec[1], vec[0])), int(use.sum())


@pytest.mark.slow
@pytest.mark.parametrize("direction", ["alternate", "contour", "gradient"])
def test_rectilinear_sparse_turns_90_degrees_on_curved_layers(
    direction: str, dev_bodies: tuple[Body, Body]
) -> None:
    s = settings_with(
        sparse_infill_density_pct=15.0,
        sparse_infill_pattern="rectilinear",
        skin_direction=direction,
    )
    path = slice_plate(roof_plate(dev_bodies[1]), s).toolpath
    layers = Layers(path)
    curved = [
        k
        for k in layers.labels
        if len(rows := layers.rows(k, Feature.SPARSE_INFILL)) > 0 and np.ptp(rows[:, 2]) > 0.05
    ]
    assert len(curved) >= 3
    checked = 0
    for a, b in itertools.pairwise(curved):
        if b != a + 1:
            continue
        (oa, na), (ob, nb) = _orientation(path, a), _orientation(path, b)
        if na < 2 or nb < 2:
            continue
        # Doubled angles differ by pi when the lines are perpendicular.
        turn = abs((oa - ob + np.pi) % (2 * np.pi) - np.pi)
        assert turn == pytest.approx(np.pi, abs=0.3), (direction, a, b)
        checked += 1
    assert checked >= 2
