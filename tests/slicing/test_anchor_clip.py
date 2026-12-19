"""Tests for anticline.slicing.anchor_clip: which part of a free anchor lies inside parts (S13)."""

from __future__ import annotations

import functools
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.io.importer import import_file
from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.slicing.anchor_clip import (
    MAX_SPLITS,
    SAMPLE_SPACING_MM,
    AnchorCoverage,
    _area_samples,
    _sub_centroids,
    anchor_coverage,
    coverage_card_line,
    points_in_region,
)
from anticline.slicing.geometry import Region

MODELS = Path(__file__).resolve().parents[2] / "3d_models"
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


@functools.cache
def _collision() -> Body:
    """The 20 x 20 mm 20 deg V surface, a free anchor at the origin."""
    imported = import_file(MODELS / "collision_surface_test.STEP").bodies[0]
    return body_from_mesh(
        "anchor",
        "collision",
        imported.mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=imported.face_ids,
    )


def _box(size: tuple[float, float, float], body_id: str = "box") -> Body:
    """A closed box part with its lowest corner at the origin."""
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * np.array(size), faces=np.array(tris, dtype=np.int32))
    return body_from_mesh(body_id, body_id, mesh)


def _cube() -> Body:
    """A 10 mm cube centred at (60, 90), resting on the bed (like the dev cube)."""
    return set_position(_box((10.0, 10.0, 10.0), "cube"), 60.0, 90.0, 0.0)


# ---------------------------------------------------------------- sampling


@pytest.mark.parametrize("n", [1, 2, 3, 7, 16])
def test_sub_centroids_shape_and_barycentric_range(n: int) -> None:
    """n splits give n^2 rows, each summing to 1 with all weights in [0, 1]."""
    bary = _sub_centroids(n)
    assert bary.shape == (n * n, 3)
    np.testing.assert_allclose(bary.sum(axis=1), 1.0, atol=1e-12)
    assert bary.min() >= 0.0
    assert bary.max() <= 1.0


@pytest.mark.parametrize("n", [1, 4, 9])
def test_sub_centroids_are_distinct_and_average_to_the_centroid(n: int) -> None:
    """The n^2 sub-triangles are equal, so their centroids are distinct and average to 1/3."""
    bary = _sub_centroids(n)
    assert len(np.unique(np.round(bary, 9), axis=0)) == n * n
    np.testing.assert_allclose(bary.mean(axis=0), 1.0 / 3.0, atol=1e-12)


def _tri(
    a: tuple[float, float, float], b: tuple[float, float, float], c: tuple[float, float, float]
) -> NDArray[np.float64]:
    return np.array([a, b, c], np.float64)


def test_area_samples_weights_sum_to_each_triangle_area() -> None:
    """Per triangle, the sample weights add up to its area; points lie inside it."""
    tris = np.stack(
        [
            _tri((0, 0, 0), (10, 0, 0), (0, 10, 0)),  # 10 splits
            _tri((0, 0, 1), (0.3, 0, 1), (0, 0.3, 1.2)),  # tiny: 1 split
            _tri((5, 5, 5), (205, 5, 5), (5, 105, 9)),  # huge: capped at MAX_SPLITS
        ]
    )
    areas = np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1) / 2
    points, owner, weight = _area_samples(tris, areas)
    assert points.shape == (len(owner), 3)
    for t in range(3):
        sel = owner == t
        assert weight[sel].sum() == pytest.approx(areas[t], rel=1e-9)
        # Barycentric check: solve p = a + s(b-a) + t(c-a) in least squares; s,t >= 0, s+t <= 1.
        a, b, c = tris[t]
        basis = np.column_stack([b - a, c - a])
        coef, *_ = np.linalg.lstsq(basis, (points[sel] - a).T, rcond=None)
        assert coef.min() >= -1e-9
        assert coef.sum(axis=0).max() <= 1.0 + 1e-9
        np.testing.assert_allclose(basis @ coef, (points[sel] - a).T, atol=1e-8)
    assert (owner == 1).sum() == 1
    assert (owner == 2).sum() == MAX_SPLITS**2
    assert (owner == 0).sum() == int(np.ceil(10 * 2**0.5 / SAMPLE_SPACING_MM)) ** 2


@given(verts=st.lists(st.tuples(*[st.floats(-50, 50)] * 3), min_size=3, max_size=3))
def test_area_samples_property(verts: list[tuple[float, float, float]]) -> None:
    """For any triangle, weights sum to its area and points stay inside its bounding box."""
    tri = np.array([verts], np.float64)
    areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    points, owner, weight = _area_samples(tri, areas)
    assert np.all(owner == 0)
    assert weight.sum() == pytest.approx(float(areas[0]), rel=1e-9, abs=1e-9)
    assert points.min() >= tri.min() - 1e-9
    assert points.max() <= tri.max() + 1e-9


# ---------------------------------------------------------------- points_in_region


def _square(lo: float, hi: float, ccw: bool = True) -> NDArray[np.float64]:
    pts = np.array([[lo, lo], [hi, lo], [hi, hi], [lo, hi]], np.float64)
    return pts if ccw else pts[::-1]


def test_points_in_a_square() -> None:
    """Points inside the square are in; points outside are out."""
    region = Region.from_polygons([_square(0, 10)])
    pts = np.array([[5, 5], [1, 9], [-1, 5], [11, 5], [5, 11], [5, -0.5]], np.float64)
    np.testing.assert_array_equal(
        points_in_region(pts, region), [True, True, False, False, False, False]
    )


def test_point_in_a_hole_is_outside() -> None:
    """A square with a hole: the ring is inside, the hole is not."""
    region = Region.from_polygons([_square(0, 10), _square(4, 6, ccw=False)])
    pts = np.array([[5, 5], [2, 2], [8, 5], [4.5, 5.5]], np.float64)
    np.testing.assert_array_equal(points_in_region(pts, region), [False, True, True, False])


def test_points_in_an_empty_input_and_empty_region() -> None:
    """No points give an empty result; an empty region contains nothing."""
    region = Region.from_polygons([_square(0, 10)])
    assert points_in_region(np.empty((0, 2)), region).shape == (0,)
    assert not points_in_region(np.array([[1.0, 1.0]]), Region.empty()).any()


def test_points_in_two_separate_squares() -> None:
    """A region of two islands contains points of both and not the gap."""
    region = Region.from_polygons([_square(0, 10), _square(20, 30)])
    pts = np.array([[5, 5], [25, 25], [15, 15]], np.float64)
    np.testing.assert_array_equal(points_in_region(pts, region), [True, True, False])


# ---------------------------------------------------------------- anchor_coverage


def test_collision_surface_over_the_cube_is_about_a_quarter_inside() -> None:
    """A 20 x 20 surface on a 10 x 10 cube footprint: about 25% inside; the cube is touched."""
    anchor = set_position(_collision(), 60.0, 90.0, 4.0)
    cov = anchor_coverage(anchor, [_cube()])
    assert 0.2 < cov.share < 0.3
    assert cov.part_ids == ("cube",)
    assert cov.inside.shape == (len(anchor.mesh.faces),)
    assert cov.inside.any()
    assert cov.total_area_mm2 > 400.0  # 20 x 20 plus the slope's area factor
    assert cov.inside_area_mm2 <= cov.total_area_mm2


def test_surface_away_from_every_part_is_ignored() -> None:
    """The surface at the origin is far from the cube: nothing inside."""
    cov = anchor_coverage(_collision(), [_cube()])
    assert cov.share == 0.0
    assert cov.part_ids == ()
    assert not cov.inside.any()


def test_surface_fully_inside_a_big_part_is_covered() -> None:
    """A surface within a large block's footprint and height is about 100% inside."""
    big = set_position(_box((100.0, 100.0, 20.0), "big"), 50.0, 50.0, 0.0)
    anchor = set_position(_collision(), 50.0, 50.0, 5.0)
    cov = anchor_coverage(anchor, [big])
    assert cov.share == pytest.approx(1.0, abs=1e-6)
    assert cov.part_ids == ("big",)
    assert cov.inside.all()


def test_non_closed_part_is_skipped_without_error() -> None:
    """A surface body passed as a 'part' is skipped; the closed part still counts."""
    sheet = set_position(_collision(), 60.0, 90.0, 4.0)
    anchor = set_position(_collision(), 60.0, 90.0, 4.0)
    cov = anchor_coverage(anchor, [sheet])
    assert cov.share == 0.0
    assert cov.part_ids == ()
    both = anchor_coverage(anchor, [sheet, _cube()])
    assert both.part_ids == ("cube",)
    assert 0.2 < both.share < 0.3


def test_no_parts_means_no_coverage() -> None:
    """An empty parts list leaves the whole anchor outside."""
    cov = anchor_coverage(_collision(), [])
    assert cov.share == 0.0
    assert cov.part_ids == ()


@pytest.mark.parametrize("z", [20.0, -30.0])
def test_height_outside_the_part_counts_as_outside(z: float) -> None:
    """Over the cube's footprint but above or below its height range: outside."""
    anchor = set_position(_collision(), 60.0, 90.0, z)
    cov = anchor_coverage(anchor, [_cube()])
    assert cov.share == 0.0
    assert cov.part_ids == ()


def test_parts_are_listed_in_plate_order() -> None:
    """A surface through two parts lists both ids in the order given."""
    a = _box((40.0, 40.0, 20.0), "a")  # footprint x 0..40
    b = set_position(_box((40.0, 40.0, 20.0), "b"), 60.0, 20.0, 0.0)  # x 40..80
    anchor = set_position(_collision(), 40.0, 20.0, 5.0)
    assert anchor_coverage(anchor, [a, b]).part_ids == ("a", "b")
    assert anchor_coverage(anchor, [b, a]).part_ids == ("b", "a")


# ---------------------------------------------------------------- card line


def _coverage(share: float, ids: tuple[str, ...]) -> AnchorCoverage:
    return AnchorCoverage(np.zeros(1, dtype=bool), share * 100.0, 100.0, ids)


def test_coverage_card_line_outside_everything() -> None:
    """No parts touched: the 'not inside any part' warning."""
    assert (
        coverage_card_line(_coverage(0.0, ()))
        == "Warning: not inside any part; ignored when slicing"
    )


def test_coverage_card_line_inside_a_part_says_nothing() -> None:
    """Inside a part, fully or partly: no line (surface hanging outside is fine, owner)."""
    assert coverage_card_line(_coverage(1.0, ("a",))) is None
    assert coverage_card_line(_coverage(0.24, ("a",))) is None


def test_share_of_a_zero_area_anchor_is_zero() -> None:
    """A zero total area gives share 0 rather than dividing by zero."""
    assert AnchorCoverage(np.zeros(0, dtype=bool), 0.0, 0.0, ()).share == 0.0
