"""Tests for ``anticline.machine.headshape``: part meshes and boxes for the check (ADR-0023)."""

from __future__ import annotations

import contextlib
import itertools
import math
from collections import Counter
from collections.abc import Sequence

import numpy as np
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray
from scipy.spatial import ConvexHull, QhullError  # type: ignore[import-untyped]

from anticline.machine.clearance import ClearanceCone
from anticline.machine.config import HeadPart
from anticline.machine.configfile import builtin_machine_configs, head_shape
from anticline.machine.headshape import (
    BAND_MM,
    MAX_BOXES,
    HeadBox,
    HeadShapeError,
    head_boxes,
    part_mesh,
    uncovered_boxes,
)
from anticline.sim.collision import gate_cone

EPS = 1e-9
"""Float slack for exact-geometry comparisons, mm."""

Point = tuple[float, float, float]


# ---------------------------------------------------------------- strategies


@st.composite
def clouds(draw: st.DrawFn) -> HeadPart:
    """A random solid: 4-64 points on a 0.25 mm grid, x/y within +-40 mm, z within 0.5-40 mm."""
    n = draw(st.integers(4, 64))
    xy = st.integers(-160, 160).map(lambda i: i * 0.25)
    zs = st.integers(2, 160).map(lambda i: i * 0.25)
    pts = tuple(draw(st.tuples(xy, xy, zs)) for _ in range(n))
    _assume_solid(pts)
    return HeadPart(name="cloud", points_mm=pts)


@st.composite
def frustums(draw: st.DrawFn) -> HeadPart:
    """A chamfered/slanted solid: a small rectangle at the bottom, a bigger offset one on top."""
    unit = st.integers(1, 40).map(lambda i: i * 0.5)
    shift = st.integers(-20, 20).map(lambda i: i * 0.5)
    z0 = draw(st.integers(1, 40).map(lambda i: i * 0.25))
    height = draw(st.integers(1, 80).map(lambda i: i * 0.25))
    w0, d0, w1, d1 = (draw(unit) for _ in range(4))
    cx0, cy0, cx1, cy1 = (draw(shift) for _ in range(4))
    pts: list[Point] = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            pts.append((cx0 + sx * w0 / 2, cy0 + sy * d0 / 2, z0))
            pts.append((cx1 + sx * w1 / 2, cy1 + sy * d1 / 2, z0 + height))
    _assume_solid(tuple(pts))
    return HeadPart(name="frustum", points_mm=tuple(pts))


def _assume_solid(pts: Sequence[Point]) -> None:
    """Discard degenerate draws, judged independently of the code under test."""
    volume = 0.0
    with contextlib.suppress(QhullError, ValueError):  # flat or collinear: volume stays 0
        volume = float(ConvexHull(np.asarray(pts, dtype=np.float64)).volume)
    assume(volume > 1.0)


shapes = st.one_of(clouds(), frustums())


def _block(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> HeadPart:
    pts = tuple((x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1))
    return HeadPart(name="block", points_mm=pts)


def _signed_volume(vertices: NDArray[np.float64], faces: NDArray[np.int32]) -> float:
    a, b, c = vertices[faces[:, 0]], vertices[faces[:, 1]], vertices[faces[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def _hull_volume(part: HeadPart) -> float:
    return float(ConvexHull(np.asarray(part.points_mm, dtype=np.float64)).volume)


def _solid_samples(part: HeadPart, seed: int, count: int = 40) -> NDArray[np.float64]:
    """Points inside the part: its corners, midpoints of corner pairs and random mixes."""
    pts = np.asarray(part.points_mm, dtype=np.float64)
    rng = np.random.default_rng(seed)
    n = len(pts)
    out = [pts]
    i, j = rng.integers(0, n, size=(2, count))
    out.append((pts[i] + pts[j]) / 2.0)
    for alpha in (0.2, 1.0):
        w = rng.dirichlet(np.full(n, alpha), size=count)
        out.append(w @ pts)
    return np.vstack(out)


def _covered(boxes: Sequence[HeadBox], name: str, p: NDArray[np.float64]) -> bool:
    """Some box of ``name`` covers (x, y) with its underside at or below z."""
    return any(
        b.name == name
        and b.x0_mm - EPS <= p[0] <= b.x1_mm + EPS
        and b.y0_mm - EPS <= p[1] <= b.y1_mm + EPS
        and b.bottom_mm <= p[2] + EPS
        for b in boxes
    )


# ---------------------------------------------------------------- part_mesh


@settings(max_examples=40, deadline=None)
@given(part=shapes)
def test_part_mesh_is_closed_with_consistently_directed_edges(part: HeadPart) -> None:
    """Every edge of the mesh is shared by exactly two triangles, running opposite ways."""
    _, faces = part_mesh(part)
    directed = Counter(
        (int(a), int(b))
        for tri in faces
        for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0]))
    )
    for (a, b), n in directed.items():
        assert n == 1
        assert directed[(b, a)] == 1


@settings(max_examples=40, deadline=None)
@given(part=shapes)
def test_part_mesh_faces_point_outward_and_enclose_the_hull(part: HeadPart) -> None:
    """The signed volume is positive and equals the convex hull's volume."""
    vertices, faces = part_mesh(part)
    assert _signed_volume(vertices, faces) == pytest.approx(_hull_volume(part), rel=1e-6, abs=1e-6)
    assert _signed_volume(vertices, faces) > 0.0


@settings(max_examples=40, deadline=None)
@given(part=shapes)
def test_part_mesh_dtypes_and_indices(part: HeadPart) -> None:
    """Vertices are float64 (n, 3), faces int32 (m, 3), indices valid and all vertices used."""
    vertices, faces = part_mesh(part)
    assert vertices.dtype == np.float64
    assert faces.dtype == np.int32
    assert vertices.shape == (len(vertices), 3)
    assert faces.shape == (len(faces), 3)
    assert faces.min() >= 0
    assert faces.max() < len(vertices)
    assert set(faces.ravel().tolist()) == set(range(len(vertices)))


@settings(max_examples=40, deadline=None)
@given(part=shapes)
def test_part_mesh_vertices_come_from_the_points_and_stay_inside_their_bounds(
    part: HeadPart,
) -> None:
    """Every mesh vertex is one of the part's points."""
    vertices, _ = part_mesh(part)
    pts = {tuple(p) for p in part.points_mm}
    assert all(tuple(float(c) for c in v) in pts for v in vertices)


@settings(max_examples=30, deadline=None)
@given(part=shapes, seed=st.integers(0, 2**32 - 1))
def test_part_mesh_ignores_inner_points(part: HeadPart, seed: int) -> None:
    """Adding points strictly inside the hull doesn't change the solid."""
    pts = np.asarray(part.points_mm, dtype=np.float64)
    rng = np.random.default_rng(seed)
    w = rng.dirichlet(np.full(len(pts), 3.0), size=5)  # mixes of all corners: interior
    inner = w @ pts
    with_inner = HeadPart(
        name=part.name,
        points_mm=(*part.points_mm, *((float(p[0]), float(p[1]), float(p[2])) for p in inner)),
    )
    if len(with_inner.points_mm) > 64:
        with_inner = HeadPart(name=part.name, points_mm=with_inner.points_mm[:64])
        assume(set(with_inner.points_mm) >= {tuple(p) for p in part.points_mm})
    v0, f0 = part_mesh(part)
    v1, f1 = part_mesh(with_inner)
    assert _signed_volume(v1, f1) == pytest.approx(_signed_volume(v0, f0), rel=1e-6, abs=1e-6)
    assert {tuple(v) for v in v1.tolist()} == {tuple(v) for v in v0.tolist()}


def test_part_mesh_of_a_unit_cube_has_the_right_volume() -> None:
    """A 2 x 3 x 4 mm block has volume 24 mm3 and eight vertices."""
    vertices, faces = part_mesh(_block(0, 2, 0, 3, 1, 5))
    assert len(vertices) == 8
    assert _signed_volume(vertices, faces) == pytest.approx(24.0, abs=1e-9)


def test_part_mesh_flat_points_raise() -> None:
    """Points all in one horizontal plane make no solid."""
    pts = ((0.0, 0.0, 2.0), (5.0, 0.0, 2.0), (5.0, 5.0, 2.0), (0.0, 5.0, 2.0))
    with pytest.raises(HeadShapeError, match="flat_part"):
        part_mesh(HeadPart(name="flat_part", points_mm=pts))


def test_part_mesh_slanted_plane_raises() -> None:
    """Points in one slanted plane make no solid either."""
    pts = tuple(
        (x, y, 1.0 + 0.5 * x + 0.25 * y) for x, y in ((0, 0), (4, 0), (4, 4), (0, 4), (2, 2))
    )
    with pytest.raises(HeadShapeError):
        part_mesh(HeadPart(name="slanted", points_mm=pts))


def test_part_mesh_collinear_points_raise() -> None:
    """Points on one line make no solid."""
    pts = tuple((float(i), 2.0 * i, 1.0 + i) for i in range(5))
    with pytest.raises(HeadShapeError):
        part_mesh(HeadPart(name="line", points_mm=pts))


def test_part_mesh_duplicate_points_raise() -> None:
    """Four copies of one point make no solid."""
    with pytest.raises(HeadShapeError):
        part_mesh(HeadPart(name="dup", points_mm=((1.0, 1.0, 1.0),) * 4))


def test_part_mesh_sliver_below_the_volume_floor_raises() -> None:
    """A nearly flat slab (volume well below the floor) is refused as flat."""
    pts = tuple((x, y, 1.0 + z) for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1e-6))
    with pytest.raises(HeadShapeError):
        part_mesh(HeadPart(name="sliver", points_mm=pts))


# ---------------------------------------------------------------- head_boxes


def test_head_boxes_of_an_empty_shape_is_empty() -> None:
    """No parts, no boxes."""
    assert head_boxes(()) == ()


@settings(max_examples=40, deadline=None)
@given(
    x0=st.integers(-100, 50).map(float),
    w=st.integers(1, 50).map(float),
    y0=st.integers(-100, 50).map(float),
    d=st.integers(1, 50).map(float),
    z0=st.integers(1, 100).map(lambda i: i * 0.25),
    h=st.integers(1, 200).map(lambda i: i * 0.25),
)
def test_an_upright_block_is_one_box(
    x0: float, w: float, y0: float, d: float, z0: float, h: float
) -> None:
    """A plain block needs exactly one box: its footprint, its underside."""
    (box,) = head_boxes([_block(x0, x0 + w, y0, y0 + d, z0, z0 + h)])
    assert (box.x0_mm, box.x1_mm, box.y0_mm, box.y1_mm) == pytest.approx(
        (x0, x0 + w, y0, y0 + d), abs=EPS
    )
    assert box.bottom_mm == pytest.approx(z0, abs=EPS)
    assert box.name == "block"


@settings(max_examples=60, deadline=None)
@given(part=shapes, seed=st.integers(0, 2**32 - 1))
def test_head_boxes_are_conservative(part: HeadPart, seed: int) -> None:
    """Under every sampled point of the solid, some box reaches down at least that low."""
    boxes = head_boxes([part])
    for p in _solid_samples(part, seed):
        assert _covered(boxes, part.name, p), p.tolist()


@settings(max_examples=40, deadline=None)
@given(part=shapes)
def test_head_boxes_stay_inside_the_parts_footprint(part: HeadPart) -> None:
    """No box sticks out of the part's XY bounding box."""
    pts = np.asarray(part.points_mm)
    for b in head_boxes([part]):
        assert b.x0_mm <= b.x1_mm
        assert b.y0_mm <= b.y1_mm
        assert b.x0_mm >= pts[:, 0].min() - EPS
        assert b.x1_mm <= pts[:, 0].max() + EPS
        assert b.y0_mm >= pts[:, 1].min() - EPS
        assert b.y1_mm <= pts[:, 1].max() + EPS


@settings(max_examples=40, deadline=None)
@given(part=shapes)
def test_head_boxes_lowest_box_starts_at_the_lowest_point(part: HeadPart) -> None:
    """The first box's underside is the part's lowest point; later ones are no lower."""
    boxes = head_boxes([part])
    assert boxes
    low = min(p[2] for p in part.points_mm)
    high = max(p[2] for p in part.points_mm)
    assert boxes[0].bottom_mm == pytest.approx(low, abs=EPS)
    bottoms = [b.bottom_mm for b in boxes]
    assert bottoms == sorted(bottoms)
    assert all(low - EPS <= v <= high + EPS for v in bottoms)
    assert all(b.name == part.name for b in boxes)


@settings(max_examples=40, deadline=None)
@given(part=shapes)
def test_head_boxes_steps_are_at_most_the_band_height(part: HeadPart) -> None:
    """For a single part, consecutive boxes start no more than ``BAND_MM`` apart."""
    bottoms = [b.bottom_mm for b in head_boxes([part])]
    assert all(b - a <= BAND_MM + EPS for a, b in itertools.pairwise(bottoms))


def test_head_boxes_chamfered_underside_makes_a_staircase() -> None:
    """A slab whose underside slopes 10 mm over 10 mm of height gives several, growing boxes."""
    part = HeadPart(
        name="duct",
        points_mm=(
            (0.0, 0.0, 10.0),
            (0.0, 10.0, 10.0),
            (10.0, 0.0, 10.0),
            (10.0, 10.0, 10.0),
            (0.0, 0.0, 2.0),
            (0.0, 10.0, 2.0),
            (-10.0, 0.0, 12.0),
            (-10.0, 10.0, 12.0),
        ),
    )
    boxes = head_boxes([part])
    assert len(boxes) > 1
    assert boxes[0].bottom_mm == pytest.approx(2.0, abs=EPS)
    widths = [b.x1_mm - b.x0_mm for b in boxes]
    assert widths == sorted(widths)
    assert widths[-1] > widths[0]


def test_head_boxes_total_stays_within_max_boxes_for_a_full_hostile_head() -> None:
    """32 parts of 64 points spread over 0.01-500 mm of height still give <= MAX_BOXES."""
    rng = np.random.default_rng(1234)
    parts = []
    for i in range(32):
        xy = rng.uniform(-200.0, 200.0, size=(64, 2))
        z = np.exp(rng.uniform(math.log(0.01), math.log(500.0), size=64))
        z[0], z[1] = 0.01, 500.0
        pts = tuple((float(a), float(b), float(c)) for (a, b), c in zip(xy, z, strict=True))
        parts.append(HeadPart(name=f"p{i}", points_mm=pts))
    boxes = head_boxes(parts)
    assert 0 < len(boxes) <= MAX_BOXES
    # Every part still has boxes, and the invariant holds under the coarser steps.
    assert {b.name for b in boxes} == {p.name for p in parts}
    for part in parts[:6]:
        for p in _solid_samples(part, 5, count=15):
            assert _covered(boxes, part.name, p)


@settings(max_examples=25, deadline=None)
@given(
    count=st.integers(1, 32),
    height=st.integers(5, 400).map(float),
    seed=st.integers(0, 2**32 - 1),
)
def test_head_boxes_total_is_bounded_for_any_number_of_tall_tapered_parts(
    count: int, height: float, seed: int
) -> None:
    """Tall frustums that grow with height (so no early stop) keep to ``MAX_BOXES`` in total."""
    rng = np.random.default_rng(seed)
    parts = []
    for i in range(count):
        z0 = float(rng.uniform(0.5, 5.0))
        r0, r1 = float(rng.uniform(0.5, 3.0)), float(rng.uniform(10.0, 60.0))
        pts = tuple(
            (sx * r, sy * r, z)
            for r, z in ((r0, z0), (r1, z0 + height))
            for sx in (-1.0, 1.0)
            for sy in (-1.0, 1.0)
        )
        parts.append(HeadPart(name=f"p{i}", points_mm=pts))
    boxes = head_boxes(parts)
    assert len(boxes) <= MAX_BOXES
    for part in parts[:3]:
        for p in _solid_samples(part, seed, count=10):
            assert _covered(boxes, part.name, p)


def test_head_boxes_come_in_part_order() -> None:
    """Boxes of the first part come before those of the second."""
    a = _block(0, 5, 0, 5, 3, 6)
    b = HeadPart(name="second", points_mm=_block(10, 15, 0, 5, 1, 4).points_mm)
    names = [x.name for x in head_boxes([a, b])]
    assert names == ["block", "second"]


def test_head_boxes_raises_for_a_flat_part() -> None:
    """A part that isn't a solid is refused."""
    flat = HeadPart(
        name="flat", points_mm=((0.0, 0.0, 1.0), (1.0, 0.0, 1.0), (1.0, 1.0, 1.0), (0.0, 1.0, 1.0))
    )
    with pytest.raises(HeadShapeError):
        head_boxes([flat])


# ---------------------------------------------------------------- uncovered_boxes


CONE = ClearanceCone(
    relief_angle_deg=10.0, margin_deg=0.5, start_radius_mm=0.0, height_to_rod_mm=20
)


def _sq(bottom: float, half: float = 10.0, name: str = "b") -> HeadBox:
    return HeadBox(name, -half, half, -half, half, bottom)


def test_uncovered_drops_a_box_wholly_above_the_cone_and_keeps_one_below_it() -> None:
    """At the far corner (14.1 mm) the cone is 2.5 mm high: 5 mm is above it, 1 mm below."""
    far = _sq(1.0).far_radius_mm
    assert float(CONE.height_at(far, 0.0)) == pytest.approx(2.494, abs=1e-3)
    high, low = _sq(5.0, name="high"), _sq(1.0, name="low")
    assert uncovered_boxes([high, low], CONE) == (low,)


def test_uncovered_drops_boxes_at_or_above_the_gantry_height() -> None:
    """The cone is capped at the gantry; a box at or over that height is left to that check."""
    wide = [_sq(20.0, half=1000.0), _sq(25.0, half=1000.0), _sq(19.0, half=1000.0, name="under")]
    assert uncovered_boxes(wide, CONE) == (wide[2],)


def test_uncovered_of_nothing_is_nothing() -> None:
    """No boxes in, no boxes out."""
    assert uncovered_boxes([], CONE) == ()


@settings(max_examples=60, deadline=None)
@given(
    rects=st.lists(
        st.tuples(
            st.integers(-60, 0).map(float),
            st.integers(1, 60).map(float),
            st.integers(-60, 0).map(float),
            st.integers(1, 60).map(float),
            st.integers(1, 400).map(lambda i: i * 0.1),
        ),
        max_size=12,
    )
)
def test_uncovered_keeps_exactly_the_boxes_below_the_cone_at_their_far_corner(
    rects: list[tuple[float, float, float, float, float]],
) -> None:
    """Kept boxes are in order, are lower than the cone's height at their far corner."""
    boxes = [
        HeadBox(f"b{i}", x0, x0 + w, y0, y0 + d, z) for i, (x0, w, y0, d, z) in enumerate(rects)
    ]
    kept = uncovered_boxes(boxes, CONE)
    assert [b for b in boxes if b in kept] == list(kept)
    for b in boxes:
        cone_h = float(CONE.height_at(b.far_radius_mm, 0.0))
        if b in kept:
            assert b.bottom_mm < cone_h + 1e-6
        else:
            assert b.bottom_mm >= cone_h - 1e-6


def test_far_radius_is_the_farthest_corner_distance() -> None:
    """``far_radius_mm`` is the distance to the farthest corner."""
    box = HeadBox("x", -3.0, 4.0, -12.0, 5.0, 1.0)
    assert box.far_radius_mm == pytest.approx(math.hypot(4.0, 12.0), abs=EPS)


# ---------------------------------------------------------------- built-in heads


@pytest.mark.parametrize("machine_id", ["bambu_p1s", "bambu_h2d"])
def test_builtin_head_parts_make_solids(machine_id: str) -> None:
    """Every part of a built-in head meshes, and the mesh is closed, outward and above z = 0."""
    for part in head_shape(builtin_machine_configs()[machine_id]):
        vertices, faces = part_mesh(part)
        assert _signed_volume(vertices, faces) > 0.0
        assert vertices[:, 2].min() > 0.0


def test_p1s_with_its_gate_cone_leaves_only_the_right_fan_duct() -> None:
    """On the P1S the cone covers every part except the right fan duct (ADR-0023)."""
    p1s = builtin_machine_configs()["bambu_p1s"]
    cone = gate_cone(p1s)
    assert cone is not None
    boxes = head_boxes(head_shape(p1s))
    assert {b.name for b in boxes} == {p.name for p in head_shape(p1s)}
    kept = uncovered_boxes(boxes, cone)
    assert kept
    assert {b.name for b in kept} == {"right_fan_duct"}
    assert len(boxes) <= MAX_BOXES
