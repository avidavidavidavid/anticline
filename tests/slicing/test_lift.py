"""Tests for ``anticline.slicing.lift``: densify, FlatLift and CurvedLift (S15, ADR-0010 §5-7)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import ArrayLike, NDArray

from anticline.slicing.lift import (
    GAP_SPLIT_SHARE,
    CurvedLift,
    FlatLift,
    OffSurfaceError,
    densify,
)

F64 = NDArray[np.float64]

# ------------------------------------------------------------------ helpers


def _xy(*points: tuple[float, float]) -> F64:
    return np.array(points, dtype=np.float64)


class TiltedSurface:
    """A fake layer surface over a tilted plane (a ``LayerSurface``).

    z = z0 + sx x + sy y; gap = g0 + gx x + gy y; mid = z - gap / 2. Points with
    x > ``x_max`` are off the surface (NaN everywhere), like an uncovered column.
    """

    def __init__(
        self,
        z0: float = 3.0,
        sx: float = 0.1,
        sy: float = 0.05,
        g0: float = 0.12,
        gx: float = 0.004,
        gy: float = 0.0,
        x_max: float = math.inf,
    ) -> None:
        self.z0, self.sx, self.sy = z0, sx, sy
        self.g0, self.gx, self.gy = g0, gx, gy
        self.x_max = x_max

    def _q(self, xy: ArrayLike) -> F64:
        return np.atleast_2d(np.asarray(xy, dtype=np.float64))

    def _mask(self, q: F64) -> F64:
        return np.where(q[:, 0] > self.x_max, np.nan, 0.0)

    def z(self, xy: ArrayLike) -> F64:
        q = self._q(xy)
        out: F64 = self.z0 + self.sx * q[:, 0] + self.sy * q[:, 1] + self._mask(q)
        return out

    def gap(self, xy: ArrayLike) -> F64:
        q = self._q(xy)
        out: F64 = self.g0 + self.gx * q[:, 0] + self.gy * q[:, 1] + self._mask(q)
        return out

    def mid(self, xy: ArrayLike) -> F64:
        out: F64 = self.z(xy) - self.gap(xy) / 2.0
        return out

    def mid_range(self) -> tuple[float, float]:
        return -math.inf, math.inf

    def gap_gradient(self, xy: ArrayLike) -> F64:
        q = self._q(xy)
        out: F64 = np.tile([self.gx, self.gy], (len(q), 1)) + self._mask(q)[:, None]
        return out


def _is_subsequence(small: F64, big: F64) -> bool:
    """True if every row of ``small`` appears in ``big`` in the same order."""
    j = 0
    for row in small:
        while j < len(big) and not np.allclose(big[j], row, atol=1e-12):
            j += 1
        if j == len(big):
            return False
        j += 1
    return True


def _chord_lengths(points: F64) -> F64:
    out: F64 = np.linalg.norm(np.diff(points, axis=0), axis=1)
    return out


# ------------------------------------------------------------------ densify


def test_densify_splits_a_long_segment_into_equal_pieces() -> None:
    """A 10 mm segment with a 3 mm chord is cut into ceil(10/3) = 4 equal pieces."""
    xy = _xy((0, 0), (10, 0))
    out = densify(xy, 3.0, np.array([0.2, 0.2]))
    assert out.shape == (5, 2)
    assert out[:, 0] == pytest.approx([0.0, 2.5, 5.0, 7.5, 10.0], abs=1e-9)
    assert out[:, 1] == pytest.approx(0.0, abs=1e-9)


def test_densify_keeps_original_vertices_in_order() -> None:
    xy = _xy((0, 0), (4, 0), (4, 3), (0, 3), (0, 0))
    out = densify(xy, 1.0, np.full(5, 0.2))
    assert _is_subsequence(xy, out)
    assert out[0] == pytest.approx(xy[0], abs=1e-12)
    assert out[-1] == pytest.approx(xy[-1], abs=1e-12)
    assert len(out) == 1 + 4 + 3 + 4 + 3


def test_densify_short_segments_are_not_split() -> None:
    xy = _xy((0, 0), (0.5, 0), (0.5, 0.5))
    out = densify(xy, 1.0, np.full(3, 0.2))
    assert out == pytest.approx(xy, abs=1e-12)


def test_densify_splits_where_the_gap_changes_by_more_than_3_percent() -> None:
    """A short segment with gap 0.12 -> 0.20 needs ceil(0.08 / (0.03 * 0.12)) = 23 pieces."""
    xy = _xy((0, 0), (1, 0))
    gaps = np.array([0.12, 0.20])
    out = densify(xy, 10.0, gaps)
    assert len(out) - 1 == 23
    t = out[:, 0]
    interpolated = gaps[0] + t * (gaps[1] - gaps[0])
    steps = np.abs(np.diff(interpolated))
    assert np.all(
        steps <= GAP_SPLIT_SHARE * np.minimum(interpolated[:-1], interpolated[1:]) + 1e-12
    )
    assert np.all(steps <= GAP_SPLIT_SHARE * 0.12 + 1e-12)


def test_densify_a_constant_gap_adds_no_split() -> None:
    out = densify(_xy((0, 0), (1, 0)), 10.0, np.array([0.15, 0.15]))
    assert len(out) == 2


def test_densify_custom_gap_share() -> None:
    """A 10% share needs fewer pieces than the default 3%."""
    xy = _xy((0, 0), (1, 0))
    gaps = np.array([0.12, 0.20])
    coarse = densify(xy, 10.0, gaps, gap_share=0.10)
    fine = densify(xy, 10.0, gaps)
    assert len(coarse) < len(fine)
    steps = np.abs(np.diff(gaps[0] + coarse[:, 0] * (gaps[1] - gaps[0])))
    assert np.all(steps <= 0.10 * 0.12 + 1e-12)


@pytest.mark.parametrize("bad_end", [math.nan])
def test_densify_nan_gaps_count_as_no_change(bad_end: float) -> None:
    """NaN at either end of a short segment adds no gap-based split."""
    xy = _xy((0, 0), (1, 0), (2, 0))
    out = densify(xy, 10.0, np.array([0.12, bad_end, 0.20]))
    assert out == pytest.approx(xy, abs=1e-12)
    out = densify(xy, 10.0, np.full(3, math.nan))
    assert out == pytest.approx(xy, abs=1e-12)


def test_densify_nan_gaps_still_split_by_length() -> None:
    out = densify(_xy((0, 0), (5, 0)), 1.0, np.array([math.nan, math.nan]))
    assert len(out) == 6


@pytest.mark.parametrize("count", [0, 1])
def test_densify_fewer_than_two_points_returned_unchanged(count: int) -> None:
    xy = _xy((3.0, 4.0))[:count]
    out = densify(xy, 1.0, np.full(count, 0.2))
    assert out.shape == (count, 2)
    assert out == pytest.approx(xy, abs=0.0)


def test_densify_returns_a_copy_for_fewer_than_two_points() -> None:
    xy = _xy((3.0, 4.0))
    out = densify(xy, 1.0, np.array([0.2]))
    out[0, 0] = 99.0
    assert xy[0, 0] == 3.0


@pytest.mark.parametrize("chord", [0.0, -1.0, math.nan, math.inf, -math.inf])
def test_densify_rejects_a_bad_chord(chord: float) -> None:
    with pytest.raises(ValueError, match="chord"):
        densify(_xy((0, 0), (1, 0)), chord, np.array([0.2, 0.2]))


def test_densify_zero_length_segment_is_kept_whole() -> None:
    xy = _xy((1, 1), (1, 1), (2, 1))
    out = densify(xy, 1.0, np.full(3, 0.2))
    assert _is_subsequence(xy, out)
    assert not np.isnan(out).any()


_coord = st.floats(-50.0, 50.0, allow_nan=False, allow_infinity=False)
_gap = st.one_of(st.floats(0.12, 0.2), st.just(math.nan))


@settings(deadline=None, max_examples=100)
@given(
    points=st.lists(st.tuples(_coord, _coord), min_size=2, max_size=8),
    chord=st.floats(0.05, 5.0),
    data=st.data(),
)
def test_densify_property_vertices_kept_and_pieces_short(
    points: list[tuple[float, float]], chord: float, data: st.DataObject
) -> None:
    """Originals survive in order and no piece exceeds the chord, whatever the gaps."""
    xy = np.array(points, dtype=np.float64)
    gaps = np.array(data.draw(st.lists(_gap, min_size=len(xy), max_size=len(xy))))
    out = densify(xy, chord, gaps)
    assert out.shape[1] == 2
    assert len(out) >= len(xy)
    assert _is_subsequence(xy, out)
    assert np.all(_chord_lengths(out) <= chord + 1e-9)
    assert np.isfinite(out).all()


@settings(deadline=None, max_examples=100)
@given(
    length=st.floats(0.1, 40.0),
    angle=st.floats(0.0, math.tau),
    chord=st.floats(0.05, 5.0),
    g0=st.floats(0.12, 0.2),
    g1=st.floats(0.12, 0.2),
)
def test_densify_property_gap_steps_stay_within_the_share(
    length: float, angle: float, chord: float, g0: float, g1: float
) -> None:
    """On one segment, linearly interpolated gaps change by <= 3% of the smaller per piece."""
    direction = np.array([math.cos(angle), math.sin(angle)])
    xy = np.array([[0.0, 0.0], direction * length])
    out = densify(xy, chord, np.array([g0, g1]))
    t = np.linalg.norm(out, axis=1) / length
    gaps = g0 + t * (g1 - g0)
    steps = np.abs(np.diff(gaps))
    smaller = np.minimum(gaps[:-1], gaps[1:])
    assert np.all(steps <= GAP_SPLIT_SHARE * smaller + 1e-9)
    assert np.all(_chord_lengths(out) <= chord + 1e-9)


# ------------------------------------------------------------------ FlatLift


def test_flat_lift_z_and_heights_are_constant_and_xy_unchanged() -> None:
    xy = _xy((0, 0), (3, 1), (5, 5))
    points, heights = FlatLift(2.8, 0.2)(xy)
    assert points.shape == (3, 3)
    assert points[:, :2] == pytest.approx(xy, abs=0.0)
    assert points[:, 2] == pytest.approx(2.8, abs=1e-12)
    assert heights.shape == (3,)
    assert heights == pytest.approx(0.2, abs=1e-12)


def test_flat_lift_does_not_add_vertices() -> None:
    xy = _xy((0, 0), (100, 0))
    points, heights = FlatLift(0.2, 0.2)(xy)
    assert len(points) == len(heights) == 2


# ------------------------------------------------------------------ CurvedLift


def test_curved_lift_z_and_heights_come_from_the_surface() -> None:
    surface = TiltedSurface()
    xy = _xy((0, 0), (10, 0), (10, 10), (0, 10), (0, 0))
    points, heights = CurvedLift(surface, 1.0)(xy)
    assert points.shape[1] == 3
    assert len(points) == len(heights) >= len(xy)
    assert points[:, 2] == pytest.approx(surface.z(points[:, :2]), abs=1e-9)
    assert heights == pytest.approx(surface.gap(points[:, :2]), abs=1e-9)


def test_curved_lift_xy_lies_on_the_original_polyline_and_keeps_vertices() -> None:
    surface = TiltedSurface()
    xy = _xy((0, 0), (10, 0), (10, 10))
    points, _ = CurvedLift(surface, 1.0)(xy)
    assert _is_subsequence(xy, points[:, :2])
    # Every lifted vertex is on the first leg (y = 0) or the second (x = 10).
    on_leg = (np.abs(points[:, 1]) < 1e-9) | (np.abs(points[:, 0] - 10.0) < 1e-9)
    assert on_leg.all()
    assert np.all(_chord_lengths(points[:, :2]) <= 1.0 + 1e-9)


def test_curved_lift_splits_where_the_gap_changes() -> None:
    """A short run over a steep gap change is cut finer than the chord alone would."""
    surface = TiltedSurface(g0=0.12, gx=0.008)  # 0.12 -> 0.20 over 10 mm
    points, heights = CurvedLift(surface, 100.0)(_xy((0, 0), (10, 0)))
    assert len(points) > 2
    steps = np.abs(np.diff(heights))
    assert np.all(steps <= GAP_SPLIT_SHARE * np.minimum(heights[:-1], heights[1:]) + 1e-9)


def test_curved_lift_flat_surface_matches_a_flat_lift() -> None:
    surface = TiltedSurface(z0=2.0, sx=0.0, sy=0.0, g0=0.2, gx=0.0)
    xy = _xy((0, 0), (0.5, 0.5))
    points, heights = CurvedLift(surface, 1.0)(xy)
    flat_points, flat_heights = FlatLift(2.0, 0.2)(xy)
    assert points == pytest.approx(flat_points, abs=1e-12)
    assert heights == pytest.approx(flat_heights, abs=1e-12)


def test_curved_lift_off_surface_vertex_raises() -> None:
    surface = TiltedSurface(x_max=5.0)
    with pytest.raises(OffSurfaceError):
        CurvedLift(surface, 1.0)(_xy((0, 0), (10, 0)))


def test_curved_lift_vertex_only_off_surface_at_the_end_raises() -> None:
    surface = TiltedSurface(x_max=9.9)
    with pytest.raises(OffSurfaceError):
        CurvedLift(surface, 1.0)(_xy((0, 0), (9, 0), (10, 0)))


def test_off_surface_error_is_a_value_error() -> None:
    assert issubclass(OffSurfaceError, ValueError)


def test_curved_lift_rejects_a_bad_chord() -> None:
    with pytest.raises(ValueError, match="chord"):
        CurvedLift(TiltedSurface(), 0.0)(_xy((0, 0), (1, 0)))


@settings(deadline=None, max_examples=50)
@given(
    points=st.lists(st.tuples(st.floats(0.0, 50.0), st.floats(0.0, 50.0)), min_size=2, max_size=6),
    chord=st.floats(0.1, 5.0),
)
def test_curved_lift_property_on_the_surface_with_short_chords(
    points: list[tuple[float, float]], chord: float
) -> None:
    surface = TiltedSurface()
    xy = np.array(points, dtype=np.float64)
    lifted, heights = CurvedLift(surface, chord)(xy)
    assert lifted[:, 2] == pytest.approx(surface.z(lifted[:, :2]), abs=1e-9)
    assert heights == pytest.approx(surface.gap(lifted[:, :2]), abs=1e-9)
    assert _is_subsequence(xy, lifted[:, :2])
    assert np.all(_chord_lengths(lifted[:, :2]) <= chord + 1e-9)


class BulgeSurface(TiltedSurface):
    """gap = 0.12 + 0.08 sin(pi x / length): equal gaps at x = 0 and x = length, a bulge between."""

    def __init__(self, length: float = 1.0) -> None:
        super().__init__(z0=3.0, sx=0.0, sy=0.0, g0=0.12)
        self.length = length

    def gap(self, xy: ArrayLike) -> F64:
        q = self._q(xy)
        out: F64 = 0.12 + 0.08 * np.sin(math.pi * q[:, 0] / self.length)
        return out


def test_curved_lift_follows_a_bulge_between_equal_end_gaps() -> None:
    """The ends match (0.12 and 0.12), but the gap swells to 0.20 in between (S17 fix).

    After lifting, each step in bead height is within the 3% share, or the 4-pass
    limit was reached; and the bulge itself is followed (max height near 0.20).
    """
    surface = BulgeSurface(1.0)
    points, heights = CurvedLift(surface, 1.0)(_xy((0, 0), (1, 0)))
    assert len(points) == len(heights)
    assert heights == pytest.approx(surface.gap(points[:, :2]), abs=1e-9)
    assert float(heights.max()) > 0.19, "the bulge was missed: the segment was never refined"
    steps = np.abs(np.diff(heights))
    allowed = GAP_SPLIT_SHARE * np.minimum(heights[:-1], heights[1:]) + 1e-9
    worst = float((steps / np.minimum(heights[:-1], heights[1:])).max())
    assert np.all(steps <= allowed), f"largest step {worst:.4f} of the smaller end"


def test_curved_lift_bulge_with_a_midpoint_vertex_is_followed() -> None:
    """Same bulge, but a vertex at the crest lets the first pass see the change."""
    surface = BulgeSurface(1.0)
    points, heights = CurvedLift(surface, 1.0)(_xy((0, 0), (0.5, 0), (1, 0)))
    assert float(heights.max()) > 0.19
    steps = np.abs(np.diff(heights))
    assert np.all(steps <= GAP_SPLIT_SHARE * np.minimum(heights[:-1], heights[1:]) + 1e-9)
    assert _is_subsequence(_xy((0, 0), (0.5, 0), (1, 0)), points[:, :2])


# ------------------------------------------------------------------ many (several paths at once)


def _equal_lifts(got: list[tuple[F64, F64]], want: list[tuple[F64, F64]]) -> None:
    assert len(got) == len(want)
    for (gp, gh), (wp, wh) in zip(got, want, strict=True):
        assert np.array_equal(gp, wp)
        assert np.array_equal(gh, wh)


_path_points = st.tuples(st.floats(0.0, 30.0), st.floats(0.0, 30.0))
_paths = st.lists(
    st.lists(_path_points, min_size=1, max_size=6).map(lambda p: np.array(p, dtype=np.float64)),
    max_size=6,
)


@settings(deadline=None, max_examples=80)
@given(paths=_paths, chord=st.floats(0.2, 5.0))
def test_many_equals_lifting_each_path_alone(paths: list[F64], chord: float) -> None:
    lift = CurvedLift(TiltedSurface(), chord)
    _equal_lifts(lift.many(paths), [lift(p) for p in paths])


@settings(deadline=None, max_examples=40)
@given(paths=_paths, chord=st.floats(0.3, 3.0))
def test_many_equals_lifting_each_path_alone_on_a_bulging_surface(
    paths: list[F64], chord: float
) -> None:
    lift = CurvedLift(BulgeSurface(7.0), chord)
    got = lift.many(paths)
    want = [lift(p) for p in paths]
    assert len(got) == len(want)
    for (gp, gh), (wp, wh) in zip(got, want, strict=True):
        assert gp == pytest.approx(wp, abs=1e-12)
        assert gh == pytest.approx(wh, abs=1e-12)
        assert len(gp) == len(wp)


@settings(deadline=None, max_examples=50)
@given(
    shared=_path_points,
    others=st.lists(_path_points, min_size=2, max_size=4),
    chord=st.floats(0.3, 4.0),
)
def test_many_paths_sharing_end_points(
    shared: tuple[float, float], others: list[tuple[float, float]], chord: float
) -> None:
    # One path ends where the next begins (and a single-point path sits on that point).
    a = np.array([others[0], shared])
    b = np.array([shared, others[1]])
    c = np.array([shared])
    lift = CurvedLift(TiltedSurface(), chord)
    _equal_lifts(lift.many([a, c, b]), [lift(a), lift(c), lift(b)])


def test_many_of_nothing_is_an_empty_list() -> None:
    assert CurvedLift(TiltedSurface(), 1.0).many([]) == []
    assert FlatLift(1.0, 0.2).many([]) == []


def test_many_single_point_paths_are_returned_as_they_are() -> None:
    lift = CurvedLift(TiltedSurface(), 1.0)
    out = lift.many([_xy((1, 2)), _xy((3, 4))])
    assert [len(points) for points, _ in out] == [1, 1]
    assert out[0][0][0, :2].tolist() == [1.0, 2.0]


def test_many_a_bulge_at_the_end_of_one_path_adds_no_points_between_paths() -> None:
    # Path 1 ends at x = 1, path 2 starts at x = 2: the gap swells between those points
    # (gap(1.5) is far from the mean of the end gaps), but they are not one polyline.
    surface = BulgeSurface(1.0)
    first = _xy((0.0, 0.0), (1.0, 0.0))
    second = _xy((2.0, 0.0), (3.0, 0.0))
    lift = CurvedLift(surface, 10.0)
    out = lift.many([first, second])
    for (points, _), path in zip(out, [first, second], strict=True):
        assert points[0, :2].tolist() == path[0].tolist()
        assert points[-1, :2].tolist() == path[-1].tolist()
        assert np.all((points[:, 0] >= path[0, 0]) & (points[:, 0] <= path[-1, 0]))
    _equal_lifts(out, [lift(first), lift(second)])


def test_many_no_segment_joins_one_paths_last_to_the_next_paths_first() -> None:
    # Two distant single-segment paths with a long chord: nothing may be cut between them.
    surface = TiltedSurface()
    paths = [_xy((0, 0), (0.5, 0)), _xy((40, 0), (40.5, 0))]
    out = CurvedLift(surface, 0.4).many(paths)
    for points, _ in out:
        assert np.all(points[:, 0] < 1.0) or np.all(points[:, 0] > 39.0)


@settings(deadline=None, max_examples=60)
@given(paths=_paths, chord=st.floats(0.2, 5.0))
def test_many_property_keeps_vertices_short_pieces_and_exact_heights(
    paths: list[F64], chord: float
) -> None:
    surface = TiltedSurface()
    out = CurvedLift(surface, chord).many(paths)
    assert len(out) == len(paths)
    for path, (points, heights) in zip(paths, out, strict=True):
        assert points.shape[1] == 3
        assert len(points) == len(heights) >= len(path)
        assert _is_subsequence(path, points[:, :2])
        assert np.all(_chord_lengths(points[:, :2]) <= chord + 1e-9)
        assert np.array_equal(heights, surface.gap(points[:, :2]))
        assert np.array_equal(points[:, 2], surface.z(points[:, :2]))


def test_many_raises_when_any_one_path_leaves_the_surface() -> None:
    lift = CurvedLift(TiltedSurface(x_max=5.0), 1.0)
    good = _xy((0, 0), (1, 0))
    bad = _xy((4, 0), (6, 0))
    for paths in ([good, bad], [bad, good], [good, good, _xy((7, 7))], [good, bad, good]):
        with pytest.raises(OffSurfaceError):
            lift.many(paths)


def test_flat_lift_many_equals_each_alone() -> None:
    lift = FlatLift(2.5, 0.2)
    paths = [_xy((0, 0), (1, 1), (2, 0)), _xy((5, 5))]
    _equal_lifts(lift.many(paths), [lift(p) for p in paths])
    assert lift.many(paths)[1][0].tolist() == [[5.0, 5.0, 2.5]]
