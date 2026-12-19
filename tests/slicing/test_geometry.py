"""Tests for ``anticline.slicing.geometry``: solids, sections and 2D regions."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from pathlib import Path

import manifold3d  # type: ignore[import-not-found]
import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io.step_mesh import tessellate_step
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import set_position
from anticline.slicing.geometry import GeometryError, Region, Solid

CUBE_VOLUME = 875.0  # 10 mm cube with a 5 mm notch


def square(x0: float, y0: float, size: float, *, ccw: bool = True) -> NDArray[np.float64]:
    """A square outline (4, 2), counter-clockwise unless ``ccw`` is False."""
    pts = np.array([[x0, y0], [x0 + size, y0], [x0 + size, y0 + size], [x0, y0 + size]])
    return pts if ccw else pts[::-1].copy()


def signed_area(points: NDArray[np.float64]) -> float:
    """Shoelace signed area, positive for counter-clockwise."""
    x, y = points[:, 0], points[:, 1]
    return float(0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


# --- Solid -----------------------------------------------------------------------------


def test_cube_volume(dev_bodies: tuple[Body, Body]) -> None:
    """The dev cube (10 mm cube, 5 mm notch) has volume 875 mm³."""
    solid = Solid.from_bodies([dev_bodies[0]])
    assert solid.volume == pytest.approx(CUBE_VOLUME, abs=1e-3)
    assert not solid.is_empty


def test_bounds_match_world_bounds(dev_bodies: tuple[Body, Body]) -> None:
    """Solid bounds equal the body's world bounds (float32 storage, 1e-4 mm)."""
    for body in dev_bodies:
        lo, hi = Solid.from_bodies([body]).bounds()
        wlo, whi = body.world_bounds()
        assert lo == pytest.approx(wlo, abs=1e-4)
        assert hi == pytest.approx(whi, abs=1e-4)


def test_two_bodies_are_unioned(dev_bodies: tuple[Body, Body]) -> None:
    """Disjoint bodies union to the sum of their volumes."""
    cube, roof = dev_bodies
    both = Solid.from_bodies([cube, roof])
    alone = Solid.from_bodies([cube]).volume + Solid.from_bodies([roof]).volume
    assert both.volume == pytest.approx(alone, abs=1e-3)
    lo, hi = both.bounds()
    assert lo[0] == pytest.approx(55.0, abs=1e-4)
    assert hi[0] == pytest.approx(120.0, abs=1e-4)


def test_overlapping_bodies_do_not_double_volume(dev_bodies: tuple[Body, Body]) -> None:
    """A cube overlapping a copy of itself is unioned, not double counted."""
    cube = dev_bodies[0]
    shifted = set_position(cube, 63.0, 90.0)
    union = Solid.from_bodies([cube, shifted]).volume
    assert CUBE_VOLUME < union < 2 * CUBE_VOLUME - 1.0
    # A body repeated exactly adds nothing.
    assert Solid.from_bodies([cube, cube]).volume == pytest.approx(CUBE_VOLUME, abs=1e-3)


def test_open_surface_raises_naming_body(models_dir: Path) -> None:
    """An open surface mesh raises ``GeometryError`` naming the body."""
    mesh = tessellate_step(models_dir / "wave_surface.STEP")
    body = body_from_mesh("b1", "Wavy sheet", mesh)
    with pytest.raises(GeometryError, match="Wavy sheet"):
        Solid.from_bodies([body])


def test_geometry_error_is_value_error() -> None:
    """``GeometryError`` is a ``ValueError`` (the planner relies on it)."""
    assert issubclass(GeometryError, ValueError)


def test_empty_body_list_gives_empty_solid() -> None:
    """No bodies give an empty solid with zero volume."""
    solid = Solid.from_bodies([])
    assert solid.is_empty
    assert solid.volume == 0.0


def test_section_areas_of_cube(dev_bodies: tuple[Body, Body]) -> None:
    """The cube's section is 100 mm² below the notch and 75 mm² above it."""
    solid = Solid.from_bodies([dev_bodies[0]])
    assert solid.section(2.5).area == pytest.approx(100.0, abs=1e-3)
    assert solid.section(7.5).area == pytest.approx(75.0, abs=1e-3)


def test_section_outside_solid_is_empty(dev_bodies: tuple[Body, Body]) -> None:
    """A plane above the solid cuts nothing."""
    solid = Solid.from_bodies([dev_bodies[0]])
    assert solid.section(20.0).is_empty
    assert solid.section(20.0).area == 0.0


def test_section_of_roof_grows_with_height_cut(dev_bodies: tuple[Body, Body]) -> None:
    """A sloped part's section at mid height lies between 0 and the footprint area."""
    solid = Solid.from_bodies([dev_bodies[1]])
    area = solid.section(2.5).area
    assert 0.0 < area <= 100.0 + 1e-6


# --- Region ----------------------------------------------------------------------------


def test_empty_region() -> None:
    """``Region.empty`` has no area and no polygons."""
    region = Region.empty()
    assert region.is_empty
    assert region.area == 0.0
    assert region.polygons() == []
    assert Region.from_polygons([]).is_empty


def test_from_polygons_with_hole_area() -> None:
    """A square with a square hole has area outer minus hole (even-odd)."""
    region = Region.from_polygons([square(0, 0, 20), square(8, 8, 4)])
    assert region.area == pytest.approx(400.0 - 16.0, abs=1e-9)
    assert not region.is_empty


def test_offset_shrinks_square() -> None:
    """Offsetting a 10 mm square by -1 mm gives 8 mm sides (area 64)."""
    region = Region.from_polygons([square(0, 0, 10)])
    assert region.offset(-1.0).area == pytest.approx(64.0, abs=1e-6)
    assert region.offset(1.0).area == pytest.approx(144.0, abs=1e-6)
    assert region.offset(0.0).area == pytest.approx(100.0, abs=1e-6)


def test_large_negative_offset_is_empty() -> None:
    """Shrinking by more than half the width removes the region."""
    region = Region.from_polygons([square(0, 0, 10)])
    assert region.offset(-6.0).is_empty
    assert region.offset(-6.0).area == 0.0


def test_offset_shrinks_hole_region_monotonically() -> None:
    """Successive inward offsets of a region with a hole only lose area."""
    region = Region.from_polygons([square(0, 0, 20), square(8, 8, 4)])
    areas = [region.offset(-d).area for d in (0.0, 0.5, 1.0, 2.0)]
    assert all(b < a for a, b in itertools.pairwise(areas))


def test_simplify_drops_collinear_points() -> None:
    """Simplify removes collinear vertices without changing the area."""
    ring = np.array(
        [[0, 0], [5, 0], [10, 0], [10, 5], [10, 10], [5, 10], [0, 10], [0, 5]], dtype=np.float64
    )
    region = Region.from_polygons([ring])
    simple = region.simplify(0.01)
    assert simple.area == pytest.approx(100.0, abs=1e-6)
    assert len(simple.polygons()[0]) == 4


def test_islands_split_two_squares() -> None:
    """Two separate squares split into two islands of the right areas."""
    region = Region.from_polygons([square(0, 0, 10), square(30, 0, 5)])
    islands = region.islands()
    assert len(islands) == 2
    assert sorted(round(i.area, 6) for i in islands) == [25.0, 100.0]


def test_island_keeps_its_hole() -> None:
    """An island with a hole stays one island and keeps the hole."""
    region = Region.from_polygons([square(0, 0, 20), square(8, 8, 4)])
    islands = region.islands()
    assert len(islands) == 1
    assert islands[0].area == pytest.approx(384.0, abs=1e-9)
    assert len(islands[0].polygons()) == 2


def test_polygon_orientation() -> None:
    """Outer outlines are counter-clockwise, holes clockwise, even from reversed input."""
    region = Region.from_polygons([square(0, 0, 20, ccw=False), square(8, 8, 4, ccw=True)])
    areas = sorted(signed_area(p) for p in region.polygons())
    assert len(areas) == 2
    assert areas[0] == pytest.approx(-16.0, abs=1e-9)  # hole, clockwise
    assert areas[1] == pytest.approx(400.0, abs=1e-9)  # outer, counter-clockwise


def test_polygons_are_float64_pairs() -> None:
    """Polygons are float64 (k, 2) arrays."""
    for poly in Region.from_polygons([square(0, 0, 5)]).polygons():
        assert poly.dtype == np.float64
        assert poly.ndim == 2
        assert poly.shape[1] == 2


# --- trimmed, footprint, section_along (S15, ADR-0010 §5) -------------------------------

F64 = NDArray[np.float64]


def _box(x: float, y: float, z: float, origin: tuple[float, float, float] = (0, 0, 0)) -> Solid:
    """An axis-aligned box of size (x, y, z) with its low corner at ``origin``."""
    return Solid(manifold3d.Manifold.cube((x, y, z)).translate(origin))


def test_trimmed_box_volume_is_area_times_height() -> None:
    """A 10 x 6 box trimmed to 2..7 mm keeps 10 * 6 * 5 mm³."""
    trimmed = _box(10, 6, 10).trimmed(2.0, 7.0)
    assert trimmed.volume == pytest.approx(300.0, abs=1e-6)
    lo, hi = trimmed.bounds()
    assert lo[2] == pytest.approx(2.0, abs=1e-6)
    assert hi[2] == pytest.approx(7.0, abs=1e-6)


def test_trimmed_one_sided_bounds() -> None:
    """Either bound may be None; None means no cut on that side."""
    box = _box(10, 6, 10)
    assert box.trimmed(z_lo=4.0).volume == pytest.approx(360.0, abs=1e-6)
    assert box.trimmed(z_hi=4.0).volume == pytest.approx(240.0, abs=1e-6)
    assert box.trimmed().volume == pytest.approx(600.0, abs=1e-6)


def test_trimmed_above_top_is_empty() -> None:
    """Trimming to a range entirely above the solid leaves nothing."""
    trimmed = _box(10, 6, 10).trimmed(z_lo=11.0)
    assert trimmed.is_empty
    assert trimmed.volume == 0.0


def test_footprint_of_box_is_its_rectangle() -> None:
    """A box's shadow is its rectangle."""
    region = _box(10, 6, 3, (2, 3, 1)).footprint()
    assert region.area == pytest.approx(60.0, abs=1e-6)
    pts = np.concatenate(region.polygons())
    assert pts.min(axis=0) == pytest.approx([2.0, 3.0], abs=1e-6)
    assert pts.max(axis=0) == pytest.approx([12.0, 9.0], abs=1e-6)


def test_footprint_of_overhanging_t_is_union_of_shadows() -> None:
    """A T whose bar overhangs the stem: footprint is bar plus stem's shadow, no double count."""
    stem = _box(4, 4, 10, (8, 0, 0))  # x 8..12, y 0..4, z 0..10
    bar = _box(20, 4, 3, (0, 0, 7))  # x 0..20, overhangs both sides, z 7..10
    foot = Solid(stem.manifold + bar.manifold).footprint()
    assert foot.area == pytest.approx(80.0, abs=1e-6)  # the bar's 20 x 4 covers the stem


def test_footprint_of_disjoint_overhang_adds_areas() -> None:
    """A stem at one end and a bar floating over a different area: shadows union exactly."""
    stem = _box(4, 4, 10, (0, 0, 0))
    floater = _box(6, 5, 2, (10, 0, 6))  # separate piece high above the bed
    foot = Solid(stem.manifold + floater.manifold).footprint()
    assert foot.area == pytest.approx(16.0 + 30.0, abs=1e-6)


def test_section_along_constant_height_equals_section() -> None:
    """A constant cutting height c reproduces ``section(c)``."""
    solid = Solid(
        manifold3d.Manifold.cube((10, 10, 10))
        - manifold3d.Manifold.cube((5, 5, 5)).translate((5, 5, 5))
    )
    for c in (2.5, 7.5):
        region = solid.section_along(lambda xy, c=c: np.full(len(xy), c))  # type: ignore[misc]
        assert region.area == pytest.approx(solid.section(c).area, abs=1e-6)


def test_section_along_tilted_plane_inside_box_is_full_footprint() -> None:
    """A plane that stays inside the box cuts through its whole footprint."""
    box = _box(10, 10, 10)
    region = box.section_along(lambda xy: 1.0 + 0.4 * xy[:, 0] + 0.2 * xy[:, 1])
    assert region.area == pytest.approx(100.0, abs=1e-6)


def test_section_along_nan_height_raises() -> None:
    """A height that is NaN anywhere on the solid raises ``GeometryError``."""
    box = _box(10, 10, 10)

    def holey(xy: F64) -> F64:
        z = np.full(len(xy), 5.0)
        z[xy[:, 0] > 9.0] = np.nan
        return z

    with pytest.raises(GeometryError):
        box.section_along(holey)


# --- The proof test: an independent vertical ray-cast oracle ----------------------------


def _mesh_triangles(solid: Solid) -> F64:
    """The solid's triangles as float64 (m, 3, 3), read from the manifold's mesh."""
    mesh = solid.manifold.to_mesh()
    verts = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    tris = np.asarray(mesh.tri_verts, dtype=np.int64)
    return np.asarray(verts[tris], dtype=np.float64)


def _inside_curved_cut(tri: F64, xy: F64, height: Callable[[F64], F64]) -> NDArray[np.bool_]:
    """True where the point (x, y, height(x, y)) is inside the closed mesh ``tri``.

    Casts each column's vertical line against every triangle (barycentric test in
    XY, z interpolated), then counts crossings below the point's height: odd means
    the point lies in one of the column's inside intervals. Vertical triangles
    project to nothing and are skipped. Written independently of the library.
    """
    h = height(xy)
    inside = np.zeros(len(xy), dtype=bool)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    det = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    ok = np.abs(det) > 1e-12
    a, b, c, det = a[ok], b[ok], c[ok], det[ok]
    for start in range(0, len(xy), 2000):
        p = xy[start : start + 2000]
        dx = p[:, 0:1] - a[None, :, 0]
        dy = p[:, 1:2] - a[None, :, 1]
        u = (dx * (c[None, :, 1] - a[None, :, 1]) - dy * (c[None, :, 0] - a[None, :, 0])) / det
        v = (dy * (b[None, :, 0] - a[None, :, 0]) - dx * (b[None, :, 1] - a[None, :, 1])) / det
        hit = (u > 0) & (v > 0) & (u + v < 1)
        z = (
            a[None, :, 2]
            + u * (b[None, :, 2] - a[None, :, 2])
            + v * (c[None, :, 2] - a[None, :, 2])
        )
        below = hit & (z < h[start : start + 2000, None])
        inside[start : start + 2000] = below.sum(axis=1) % 2 == 1
    return inside


def _distance_to_outline(region: Region, xy: F64) -> F64:
    """Distance from each point (n, 2) to the nearest edge of the region, mm."""
    best = np.full(len(xy), np.inf)
    for poly in region.polygons():
        p0, p1 = poly, np.roll(poly, -1, axis=0)
        seg = p1 - p0
        length2 = np.maximum((seg**2).sum(axis=1), 1e-30)
        rel = xy[:, None, :] - p0[None, :, :]
        t = np.clip((rel * seg[None]).sum(axis=2) / length2[None], 0.0, 1.0)
        near = p0[None] + t[..., None] * seg[None]
        best = np.minimum(best, np.sqrt(((xy[:, None, :] - near) ** 2).sum(axis=2)).min(axis=1))
    return best


def _assert_matches_oracle(
    solid: Solid,
    height: Callable[[F64], F64],
    refine_mm: float | None,
    lo: tuple[float, float],
    hi: tuple[float, float],
    count: int = 3000,
) -> Region:
    """The library's region agrees with the oracle at random columns, except within 0.01 mm."""
    from anticline.slicing.anchor_clip import points_in_region

    region = solid.section_along(height, refine_mm)
    rng = np.random.default_rng(12345)
    xy = rng.uniform(lo, hi, size=(count, 2))
    expected = _inside_curved_cut(_mesh_triangles(solid), xy, height)
    actual = points_in_region(xy, region)
    far = _distance_to_outline(region, xy) > 0.01
    assert expected.any(), "sample must hit the inside"
    assert not expected.all(), "sample must hit the outside"
    assert far.sum() > count // 2
    assert np.array_equal(actual[far], expected[far])
    return region


def test_oracle_box_with_tilted_plane() -> None:
    """Box cut by a plane that leaves the box on one side: exact, no refinement."""
    box = _box(10, 10, 10)

    def plane(xy: F64) -> F64:
        return -2.0 + 1.0 * xy[:, 0] + 0.3 * xy[:, 1]

    region = _assert_matches_oracle(box, plane, None, (-2.0, -2.0), (12.0, 12.0))
    assert 0.0 < region.area < 100.0


def test_oracle_frustum_with_wavy_height() -> None:
    """A sloped-wall frustum cut along 5 + sin(x/2), refined to 0.5 mm."""
    solid = Solid(manifold3d.Manifold.cylinder(10.0, 8.0, 3.0, 64))

    def wave(xy: F64) -> F64:
        return 5.0 + np.sin(xy[:, 0] / 2.0)

    _assert_matches_oracle(solid, wave, 0.5, (-9.0, -9.0), (9.0, 9.0))


def test_oracle_roof_piece(dev_bodies: tuple[Body, Body]) -> None:
    """The dev roof cut along a tilted plane through its slope."""
    solid = Solid.from_bodies([dev_bodies[1]])

    def plane(xy: F64) -> F64:
        return 1.0 + 0.5 * (xy[:, 0] - 110.0) + 0.2 * (xy[:, 1] - 85.0)

    _assert_matches_oracle(solid, plane, None, (108.0, 83.0), (122.0, 97.0))


@pytest.mark.slow
def test_frustum_wave_outline_area_within_half_percent() -> None:
    """Outline accuracy: the region's area is within 0.5% of a fine-grid oracle area."""
    solid = Solid(manifold3d.Manifold.cylinder(10.0, 8.0, 3.0, 64))

    def wave(xy: F64) -> F64:
        return 5.0 + np.sin(xy[:, 0] / 2.0)

    region = solid.section_along(wave, 0.5)
    step = 0.05
    axis = np.arange(-8.5, 8.5, step) + step / 2.0 + 0.00137  # offset: keep off mesh edges
    gx, gy = np.meshgrid(axis, axis + 0.00291)
    grid = np.column_stack([gx.ravel(), gy.ravel()])
    inside = _inside_curved_cut(_mesh_triangles(solid), grid, wave)
    oracle_area = float(inside.sum()) * step * step
    assert oracle_area > 50.0
    assert region.area == pytest.approx(oracle_area, rel=0.005)


# --- pieces and union (S16) ----------------------------------------------------------------


def _cube(x: float) -> Solid:
    return Solid(manifold3d.Manifold.cube((10.0, 10.0, 10.0)).translate((x, 0.0, 0.0)))


def test_two_separate_boxes_are_two_pieces() -> None:
    both = Solid(_cube(0.0).manifold + _cube(30.0).manifold)
    pieces = both.pieces()
    assert len(pieces) == 2
    assert sum(p.volume for p in pieces) == pytest.approx(2000.0, abs=1e-6)
    xs = sorted(float(p.bounds()[0][0]) for p in pieces)
    assert xs == pytest.approx([0.0, 30.0], abs=1e-9)


def test_touching_boxes_are_one_piece() -> None:
    assert len(Solid(_cube(0.0).manifold + _cube(10.0).manifold).pieces()) == 1


def test_empty_solid_has_no_pieces() -> None:
    assert Solid.union([]).pieces() == []


def test_union_of_pieces_has_the_summed_volume() -> None:
    a, b = _cube(0.0), _cube(30.0)
    joined = Solid.union([a, b])
    assert joined.volume == pytest.approx(a.volume + b.volume, abs=1e-6)
    assert len(joined.pieces()) == 2


def test_union_of_pieces_restores_the_solid() -> None:
    both = Solid(_cube(0.0).manifold + _cube(30.0).manifold)
    again = Solid.union(both.pieces())
    assert again.volume == pytest.approx(both.volume, abs=1e-6)
    assert np.allclose(again.bounds()[0], both.bounds()[0])
    assert np.allclose(again.bounds()[1], both.bounds()[1])


def test_union_of_nothing_is_empty() -> None:
    assert Solid.union([]).is_empty


def test_union_of_one_is_that_solid() -> None:
    cube = _cube(0.0)
    assert Solid.union([cube]).volume == pytest.approx(cube.volume, abs=1e-9)


def test_union_of_overlapping_solids_does_not_double_count() -> None:
    joined = Solid.union([_cube(0.0), _cube(5.0)])
    assert joined.volume == pytest.approx(1500.0, abs=1e-6)


def test_region_contains_points_with_a_hole() -> None:
    outer = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]])
    hole = np.array([[4.0, 4.0], [4.0, 6.0], [6.0, 6.0], [6.0, 4.0]])
    region = Region.from_polygons([outer, hole])
    points = np.array([[1.0, 1.0], [5.0, 5.0], [11.0, 1.0], [5.0, 3.5]])
    assert region.contains(points).tolist() == [True, False, False, True]


# --- Solid.minus / triangles / prisms_to_bed (ADR-0019) ------------------------------------


def _box_solid(lo: tuple[float, float, float], size: tuple[float, float, float]) -> Solid:
    """An axis-aligned box solid with its low corner at ``lo`` (mm)."""
    cube = manifold3d.Manifold.cube(size, center=False)
    return Solid(cube.translate(lo))


def test_box_has_twelve_triangles() -> None:
    tris = _box_solid((0, 0, 0), (2, 3, 4)).triangles()
    assert tris.shape == (12, 3, 3)
    assert tris.dtype == np.float64


def test_empty_solid_has_no_triangles() -> None:
    assert Solid(manifold3d.Manifold()).triangles().shape == (0, 3, 3)


def test_triangles_are_outward_wound() -> None:
    """Signed volume from the triangles (divergence theorem) equals the volume."""
    solid = _box_solid((1, 2, 3), (2, 3, 4))
    t = solid.triangles()
    signed = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6.0
    assert signed == pytest.approx(24.0, abs=1e-6)


def test_prisms_of_a_horizontal_triangle_have_area_times_height() -> None:
    tri = np.array([[[0.0, 0.0, 7.0], [4.0, 0.0, 7.0], [0.0, 3.0, 7.0]]])
    assert Solid.prisms_to_bed(tri).volume == pytest.approx(6.0 * 7.0, abs=1e-6)


def test_prisms_of_a_sloped_triangle_use_the_average_height() -> None:
    tri = np.array([[[0.0, 0.0, 2.0], [4.0, 0.0, 6.0], [0.0, 3.0, 4.0]]])
    area = 6.0
    assert Solid.prisms_to_bed(tri).volume == pytest.approx(area * (2 + 6 + 4) / 3.0, abs=1e-6)


def test_prisms_of_no_triangles_is_empty() -> None:
    assert Solid.prisms_to_bed(np.zeros((0, 3, 3))).is_empty


def test_prisms_of_a_box_underside_fill_the_box_column() -> None:
    """The two bottom triangles of a box at z = 5 give the 4 x 3 x 5 column."""
    tris = _box_solid((0, 0, 5), (4, 3, 2)).triangles()
    bottom = tris[tris[:, :, 2].max(axis=1) < 5.0 + 1e-9]
    assert len(bottom) == 2
    assert Solid.prisms_to_bed(bottom).volume == pytest.approx(60.0, abs=1e-6)


def test_minus_removes_the_overlap() -> None:
    a = _box_solid((0, 0, 0), (4, 4, 4))
    b = _box_solid((2, 0, 0), (4, 4, 4))
    overlap = a.intersection(b).volume
    assert overlap == pytest.approx(32.0, abs=1e-6)
    assert a.minus(b).volume == pytest.approx(a.volume - overlap, abs=1e-6)
    assert a.minus(b).intersection(b).volume == pytest.approx(0.0, abs=1e-6)


def test_minus_a_disjoint_solid_changes_nothing() -> None:
    a = _box_solid((0, 0, 0), (1, 1, 1))
    assert a.minus(_box_solid((5, 5, 5), (1, 1, 1))).volume == pytest.approx(1.0, abs=1e-9)
