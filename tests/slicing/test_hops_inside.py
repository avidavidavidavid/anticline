"""Tests for ``paths.hops_inside``: which straight hops stay inside a region."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.slicing import paths
from anticline.slicing.geometry import Region
from anticline.slicing.paths import HOP_CHUNK, HOP_SLACK_MM, hops_inside

F64 = NDArray[np.float64]


def rect(x0: float, y0: float, w: float, h: float) -> F64:
    """A counter-clockwise rectangle outline (4, 2)."""
    return np.array([[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]], dtype=np.float64)


BLOCK = Region.from_polygons([rect(0, 0, 40, 40)])
RING = Region.from_polygons([rect(0, 0, 40, 40), rect(10, 10, 20, 20)])
ELL = Region.from_polygons(
    [np.array([[0, 0], [40, 0], [40, 10], [10, 10], [10, 40], [0, 40]], dtype=np.float64)]
)
ISLANDS = Region.from_polygons([rect(0, 0, 10, 10), rect(20, 0, 10, 10)])


def hop(region: Region, a: tuple[float, float], b: tuple[float, float]) -> bool:
    out = hops_inside(region, np.array([a], dtype=np.float64), np.array([b], dtype=np.float64))
    assert out.shape == (1,)
    return bool(out[0])


# ------------------------------------------------------------------------- shapes
def test_a_hop_inside_a_convex_block_stays_inside() -> None:
    assert hop(BLOCK, (5.0, 5.0), (35.0, 35.0))
    assert hop(BLOCK, (1.0, 20.0), (39.0, 20.0))


def test_a_hop_out_of_the_block_does_not() -> None:
    assert not hop(BLOCK, (20.0, 20.0), (60.0, 20.0))
    assert not hop(BLOCK, (20.0, 20.0), (20.0, -5.0))


def test_a_hop_that_starts_outside_is_refused_even_if_it_ends_inside() -> None:
    assert not hop(BLOCK, (-5.0, 20.0), (20.0, 20.0))
    assert not hop(BLOCK, (50.0, 50.0), (20.0, 20.0))


def test_a_hop_across_the_hole_of_a_ring_is_refused_and_one_beside_it_is_fine() -> None:
    assert not hop(RING, (5.0, 20.0), (35.0, 20.0))
    assert not hop(RING, (20.0, 5.0), (20.0, 35.0))
    assert hop(RING, (5.0, 5.0), (5.0, 35.0))  # up the left band
    assert hop(RING, (5.0, 5.0), (35.0, 5.0))  # along the bottom band
    assert hop(RING, (2.0, 2.0), (8.0, 38.0))


def test_a_hop_that_ends_in_the_hole_is_refused() -> None:
    assert not hop(RING, (5.0, 20.0), (20.0, 20.0))


def test_a_hop_across_the_notch_of_an_l_is_refused() -> None:
    assert not hop(ELL, (5.0, 35.0), (35.0, 5.0))
    assert hop(ELL, (5.0, 5.0), (5.0, 35.0))
    assert hop(ELL, (5.0, 5.0), (35.0, 5.0))
    assert not hop(ELL, (5.0, 20.0), (35.0, 5.0))  # cuts the corner of the notch


def test_a_hop_from_one_island_to_another_is_refused() -> None:
    assert not hop(ISLANDS, (5.0, 5.0), (25.0, 5.0))
    assert hop(ISLANDS, (2.0, 2.0), (8.0, 8.0))
    assert hop(ISLANDS, (22.0, 2.0), (28.0, 8.0))


# ------------------------------------------------------------------------ the edges
def test_a_hop_along_the_edge_exactly_is_allowed() -> None:
    assert hop(BLOCK, (0.0, 0.0), (40.0, 0.0))
    assert hop(BLOCK, (0.0, 0.0), (0.0, 40.0))
    assert hop(RING, (10.0, 10.0), (10.0, 30.0))  # along the hole's edge


def test_a_hop_just_outside_the_edge_is_allowed_within_the_slack_only() -> None:
    inside = HOP_SLACK_MM * 0.5
    outside = HOP_SLACK_MM * 2.0
    assert hop(BLOCK, (0.0, -inside), (40.0, -inside))
    assert not hop(BLOCK, (0.0, -outside), (40.0, -outside))
    # Into the hole by less than the slack is still the wall's edge; by more it is not.
    assert hop(RING, (5.0, 20.0), (10.0 + inside, 20.0))
    assert not hop(RING, (5.0, 20.0), (10.0 + outside, 20.0))


def test_a_hop_that_only_touches_a_corner_is_allowed() -> None:
    # x + y = 20 touches the hole's corner (10, 10) and nothing else of it.
    assert hop(RING, (0.0, 20.0), (20.0, 0.0))
    # The notch's inner corner (10, 10), touched from the side of the legs.
    assert hop(ELL, (0.0, 20.0), (20.0, 0.0))


def test_a_zero_length_hop_inside_is_inside() -> None:
    assert hop(BLOCK, (10.0, 10.0), (10.0, 10.0))
    assert not hop(RING, (20.0, 20.0), (20.0, 20.0))


# -------------------------------------------------------------------------- nothing
def test_an_empty_region_refuses_every_hop() -> None:
    starts = np.array([[1.0, 1.0], [2.0, 2.0]])
    out = hops_inside(Region.empty(), starts, starts + 1.0)
    assert out.shape == (2,)
    assert out.dtype == np.bool_
    assert not out.any()


def test_no_hops_gives_an_empty_answer() -> None:
    out = hops_inside(BLOCK, np.zeros((0, 2)), np.zeros((0, 2)))
    assert out.shape == (0,)
    assert out.dtype == np.bool_
    assert hops_inside(Region.empty(), np.zeros((0, 2)), np.zeros((0, 2))).shape == (0,)


def test_the_answer_is_one_flag_per_hop_in_order() -> None:
    starts = np.array([[5.0, 20.0], [5.0, 5.0], [50.0, 50.0], [20.0, 5.0]])
    ends = np.array([[35.0, 20.0], [5.0, 35.0], [20.0, 20.0], [20.0, 35.0]])
    assert hops_inside(RING, starts, ends).tolist() == [False, True, False, False]


# ----------------------------------------------------------------------- many hops
def _random_hops(n: int, seed: int) -> tuple[F64, F64]:
    rng = np.random.default_rng(seed)
    return rng.uniform(-3.0, 43.0, size=(n, 2)), rng.uniform(-3.0, 43.0, size=(n, 2))


def test_more_hops_than_a_chunk_give_the_same_as_a_small_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    starts, ends = _random_hops(HOP_CHUNK * 2 + 37, 3)
    whole = hops_inside(RING, starts, ends)
    assert whole.any()
    assert not whole.all()
    monkeypatch.setattr(paths, "HOP_CHUNK", 7)
    assert np.array_equal(hops_inside(RING, starts, ends), whole)
    monkeypatch.setattr(paths, "HOP_CHUNK", 1)
    assert np.array_equal(hops_inside(RING, starts, ends), whole)


def test_many_hops_at_once_equal_the_hops_one_by_one() -> None:
    starts, ends = _random_hops(HOP_CHUNK + 40, 5)
    together = hops_inside(ELL, starts, ends)
    alone = [hop(ELL, tuple(a), tuple(b)) for a, b in zip(starts[:60], ends[:60], strict=True)]
    assert together[:60].tolist() == alone


# --------------------------------------------------------------------------- brute force
def _distance_to_outlines(points: F64, region: Region) -> float:
    """Smallest distance of any of the points to any outline edge of the region, mm."""
    best = np.inf
    for outline in region.polygons():
        a, b = outline, np.roll(outline, -1, axis=0)
        ab = b - a
        t = np.clip(
            ((points[:, None, :] - a[None]) * ab[None]).sum(axis=2)
            / np.maximum((ab * ab).sum(axis=1), 1e-300)[None],
            0.0,
            1.0,
        )
        nearest = a[None] + t[:, :, None] * ab[None]
        best = min(best, float(np.linalg.norm(points[:, None, :] - nearest, axis=2).min()))
    return best


def _brute(region: Region, a: F64, b: F64) -> tuple[bool, float]:
    """All sampled points of the hop inside the grown region, and how near the edge it got."""
    grown = region.offset(HOP_SLACK_MM)
    t = np.linspace(0.0, 1.0, 1500)[:, None]
    points = a[None] + t * (b - a)[None]
    return bool(grown.contains(points).all()), _distance_to_outlines(points, grown)


def _vertex_distance(region: Region, a: F64, b: F64) -> float:
    """How near the hop passes to any outline corner of the grown region."""
    corners = np.concatenate(region.offset(HOP_SLACK_MM).polygons())
    ab = b - a
    length2 = max(float(ab @ ab), 1e-300)
    t = np.clip(((corners - a) @ ab) / length2, 0.0, 1.0)
    return float(np.linalg.norm(corners - (a[None] + t[:, None] * ab[None]), axis=1).min())


coordinate = st.floats(-3.0, 43.0)


@settings(deadline=None, max_examples=150, suppress_health_check=[HealthCheck.too_slow])
@given(
    which=st.sampled_from(["block", "ring", "ell", "islands"]),
    a=st.tuples(coordinate, coordinate),
    b=st.tuples(coordinate, coordinate),
)
def test_hops_inside_agrees_with_sampling_the_hop(
    which: str, a: tuple[float, float], b: tuple[float, float]
) -> None:
    region = {"block": BLOCK, "ring": RING, "ell": ELL, "islands": ISLANDS}[which]
    start, end = np.array(a), np.array(b)
    expected, nearest = _brute(region, start, end)
    assume(nearest > 1e-6)  # a hop that grazes an edge could go either way
    assume(_vertex_distance(region, start, end) > 0.05)  # so could one that shaves a corner
    assert hop(region, a, b) is expected
