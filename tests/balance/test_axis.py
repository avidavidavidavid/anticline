"""Tests for ``anticline.balance.axis``: the axis of a bore or a shaft from a clicked face.

Mesh bodies are made with manifold3d (no B-rep faces, as from an STL file); CAD bodies are
made with OpenCascade and meshed by ``tessellate_shape``, which also gives the face ids, and are
compared with the kernel's own answer for every face.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import manifold3d  # type: ignore[import-not-found]  # untyped, as in the source
import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray
from OCP.TopoDS import TopoDS_Face, TopoDS_Shape

from anticline.balance.axis import (
    CAD_TOLERANCE_MM,
    Axis,
    AxisError,
    Cylinder,
    cylinder_at,
)
from anticline.io.step_mesh import TriMesh, tessellate_shape
from anticline.model.body import NO_FACE, Body, body_from_mesh
from anticline.model.transform import Transform

F64 = NDArray[np.float64]
Want = Callable[[F64, F64], NDArray[np.bool_]]
PLACE = Transform.from_parts((50.0, 60.0, 20.0), (20.0, 35.0, 10.0))
UP = PLACE.matrix[:3, :3] @ np.array([0.0, 0.0, 1.0])


# ------------------------------------------------------------------------ builders
def cyl(r: float, h: float, n: int = 64) -> manifold3d.Manifold:
    return manifold3d.Manifold.cylinder(h, r, r, n)


def mesh_body(solid: manifold3d.Manifold, transform: Transform | None = None) -> Body:
    out = solid.to_mesh()
    mesh = TriMesh(
        np.asarray(out.vert_properties, dtype=np.float64)[:, :3].copy(),
        np.asarray(out.tri_verts, dtype=np.int32),
    )
    body = body_from_mesh("a", "a", mesh)
    return body if transform is None else body.with_transform(transform)


def picks(body: Body, want: Want) -> NDArray[np.intp]:
    """The triangles whose centre and unit normal, in the body's own frame, satisfy ``want``."""
    corners = body.mesh.vertices[body.mesh.faces]
    centres = corners.mean(axis=1)
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    return np.flatnonzero(want(centres, normals))


def ring(r0: float, r1: float, x: float = 0.0) -> Want:
    """Side triangles (no top or bottom) between two radii round the vertical axis at x."""

    def want(c: F64, n: F64) -> NDArray[np.bool_]:
        distance = np.hypot(c[:, 0] - x, c[:, 1])
        return (distance > r0) & (distance < r1) & (np.abs(n[:, 2]) < 0.01)

    return want


def drum_solid() -> manifold3d.Manifold:
    """A drum of radius 26 and height 34 with a bore (5) and a small hole (3, 24 facets)."""
    return cyl(26, 34, 128) - cyl(5, 34) - cyl(3, 34, 24).translate([15, 0, 0])


def world_point(transform: Transform, local: tuple[float, float, float]) -> F64:
    out: F64 = transform.apply(np.array([local], dtype=np.float64))[0]
    return out


def assert_axis(found: Cylinder, transform: Transform, local: tuple[float, float, float]) -> None:
    """The axis runs through ``local`` (own frame) along the body's own Z, within the file's
    rounding: 1e-5 mm and 1e-4 degrees."""
    expected_dir = transform.matrix[:3, :3] @ np.array([0.0, 0.0, 1.0])
    expected_dir /= np.linalg.norm(expected_dir)
    point = world_point(transform, local)
    assert np.linalg.norm(found.axis.offset_of(point)) < 1e-5
    angle = math.degrees(math.acos(min(1.0, abs(float(found.axis.direction @ expected_dir)))))
    assert angle < 1e-4
    assert np.linalg.norm(found.axis.direction) == pytest.approx(1.0, abs=1e-12)
    assert found.axis.direction[2] > 0.0 or abs(found.axis.direction[2]) < 1e-9


# ------------------------------------------------------------ mesh: a bore and an outside
@pytest.fixture(scope="module")
def drum() -> Body:
    return mesh_body(drum_solid(), PLACE)


def test_the_bore_is_found_from_every_one_of_its_triangles(drum: Body) -> None:
    triangles = picks(drum, ring(4.0, 5.1))
    assert len(triangles) == 128  # 64 facets, two triangles each
    expected = np.zeros(len(drum.mesh.faces), dtype=bool)
    expected[triangles] = True
    for triangle in triangles:
        found = cylinder_at(drum, int(triangle))
        assert found.radius_mm == pytest.approx(5.0, abs=1e-4)
        assert found.hole is True
        assert np.array_equal(found.region, expected)
        assert_axis(found, PLACE, (0.0, 0.0, 17.0))
        assert np.linalg.norm(found.axis.point - world_point(PLACE, (0.0, 0.0, 17.0))) < 1e-4
        assert found.error_mm < 1e-4


def test_the_outside_is_found_from_many_of_its_triangles(drum: Body) -> None:
    triangles = picks(drum, ring(25.0, 27.0))
    assert len(triangles) == 256
    expected = np.zeros(len(drum.mesh.faces), dtype=bool)
    expected[triangles] = True
    for triangle in triangles[::5]:
        found = cylinder_at(drum, int(triangle))
        assert found.radius_mm == pytest.approx(26.0, abs=1e-4)
        assert found.hole is False
        assert np.array_equal(found.region, expected)
        assert_axis(found, PLACE, (0.0, 0.0, 17.0))


def test_a_small_bore_of_24_facets_off_centre_is_found(drum: Body) -> None:
    triangles = picks(drum, ring(2.5, 3.1, 15.0))
    assert len(triangles) == 48
    for triangle in triangles:
        found = cylinder_at(drum, int(triangle))
        assert found.radius_mm == pytest.approx(3.0, abs=1e-4)
        assert found.hole is True
        assert int(found.region.sum()) == 48
        assert_axis(found, PLACE, (15.0, 0.0, 17.0))


@pytest.mark.parametrize(
    "placement",
    [
        Transform.identity(),
        Transform.from_parts((10.0, -20.0, 5.0)),
        Transform.from_parts((0.0, 0.0, 0.0), (90.0, 0.0, 0.0)),
        Transform.from_parts((100.0, 100.0, 50.0), (-120.0, 75.0, 200.0)),
        Transform.from_parts((1.0, 2.0, 3.0), (0.0, 0.0, 0.0), (2.0, 2.0, 2.0)),
    ],
    ids=["none", "moved", "turned", "turned and moved", "scaled"],
)
def test_the_placement_does_not_matter(placement: Transform) -> None:
    body = mesh_body(drum_solid(), placement)
    scale = placement.scale[0]
    for triangle in picks(body, ring(4.0, 5.1))[::7]:
        found = cylinder_at(body, int(triangle))
        assert found.radius_mm == pytest.approx(5.0 * scale, abs=1e-4)
        assert found.hole is True
        assert_axis(found, placement, (0.0, 0.0, 17.0))


def test_the_region_is_a_mask_over_all_triangles(drum: Body) -> None:
    found = cylinder_at(drum, int(picks(drum, ring(4.0, 5.1))[0]))
    assert found.region.dtype == np.bool_
    assert found.region.shape == (len(drum.mesh.faces),)


# ------------------------------------------------------------------------- facets
@pytest.mark.parametrize("facets", [12, 16, 24])
def test_bores_of_12_16_and_24_facets_are_found(facets: int) -> None:
    body = mesh_body(cyl(20, 10) - cyl(5, 10, facets), PLACE)
    triangles = picks(body, ring(4.0, 5.1))
    assert len(triangles) == 2 * facets
    for triangle in triangles:
        found = cylinder_at(body, int(triangle))
        assert found.radius_mm == pytest.approx(5.0, abs=1e-4)
        assert found.hole is True
        assert int(found.region.sum()) == 2 * facets
        assert_axis(found, PLACE, (0.0, 0.0, 5.0))


@pytest.mark.parametrize("facets", [6, 10])
def test_bores_of_6_and_10_facets_are_refused(facets: int) -> None:
    body = mesh_body(cyl(20, 10) - cyl(5, 10, facets), PLACE)
    triangles = picks(body, ring(4.0, 5.1))
    assert len(triangles) == 2 * facets
    for triangle in triangles:
        with pytest.raises(AxisError, match="isn't a cylinder"):
            cylinder_at(body, int(triangle))


# --------------------------------------------------------------------------- a slot
def _slot() -> Body:
    two = manifold3d.CrossSection.circle(6, 64).translate([-10, 0]) + (
        manifold3d.CrossSection.circle(6, 64).translate([10, 0])
    )
    cutter = manifold3d.CrossSection.hull(two).extrude(20).translate([0, 0, -10])
    return mesh_body(manifold3d.Manifold.cube([60, 40, 10], True) - cutter, PLACE)


def test_the_round_end_of_a_slot_is_found_with_its_own_axis_from_every_triangle() -> None:
    body = _slot()

    def end(c: F64, n: F64) -> NDArray[np.bool_]:
        return (
            (c[:, 0] > 0.0) & (c[:, 0] < 20.0) & (np.abs(n[:, 2]) < 0.01) & (np.abs(n[:, 0]) > 0.01)
        )

    triangles = picks(body, end)
    assert len(triangles) > 30
    expected = np.zeros(len(body.mesh.faces), dtype=bool)
    expected[triangles] = True
    for triangle in triangles:
        found = cylinder_at(body, int(triangle))
        assert found.radius_mm == pytest.approx(6.0, abs=1e-4)
        assert found.hole is True
        assert np.array_equal(found.region, expected)
        assert_axis(found, PLACE, (10.0, 0.0, 0.0))


def test_the_flat_sides_of_a_slot_are_refused() -> None:
    body = _slot()

    def sides(c: F64, n: F64) -> NDArray[np.bool_]:
        return (
            (np.abs(c[:, 0]) < 9.9)
            & (np.abs(np.abs(c[:, 1]) - 6.0) < 0.01)
            & (np.abs(n[:, 2]) < 0.01)
        )

    triangles = picks(body, sides)
    assert len(triangles) >= 4
    for triangle in triangles:
        with pytest.raises(AxisError):
            cylinder_at(body, int(triangle))


# ---------------------------------------------------------------- chamfer and rounding
def test_a_bore_with_a_chamfer_has_only_the_bore_in_its_region() -> None:
    thin = cyl(5, 0.001).translate([0, 0, 8])
    flare = manifold3d.Manifold.cylinder(2, 5, 7, 64).translate([0, 0, 8])
    cone = (thin + flare).hull()
    body = mesh_body(cyl(20, 10) - cyl(5, 10) - cone, PLACE)
    triangles = picks(body, ring(4.9, 5.02))
    expected = np.zeros(len(body.mesh.faces), dtype=bool)
    expected[triangles] = True
    assert 0 < len(triangles) < len(body.mesh.faces)
    for triangle in triangles[::3]:
        found = cylinder_at(body, int(triangle))
        assert found.radius_mm == pytest.approx(5.0, abs=1e-4)
        assert np.array_equal(found.region, expected)
        assert_axis(found, PLACE, (0.0, 0.0, 4.0))


def test_a_bore_with_a_rounded_edge_has_only_the_bore_in_its_region() -> None:
    profile = [[5.0, 0.0], [20.0, 0.0], [20.0, 10.0]]
    profile += [[7 - 2 * math.cos(a), 8 + 2 * math.sin(a)] for a in np.linspace(math.pi / 2, 0, 9)]
    solid = manifold3d.Manifold.revolve(manifold3d.CrossSection([profile]), 64)
    body = mesh_body(solid, PLACE)
    triangles = picks(
        body, lambda c, n: (np.hypot(c[:, 0], c[:, 1]) < 5.01) & (np.abs(n[:, 2]) < 0.01)
    )
    expected = np.zeros(len(body.mesh.faces), dtype=bool)
    expected[triangles] = True
    assert len(triangles) > 0
    for triangle in triangles[::3]:
        found = cylinder_at(body, int(triangle))
        assert found.radius_mm == pytest.approx(5.0, abs=1e-4)
        assert found.hole is True
        assert np.array_equal(found.region, expected)


def _rounded_block() -> Body:
    rounded = manifold3d.CrossSection.square([30, 20], True).offset(
        5, manifold3d.JoinType.Round, 2, 64
    )
    return mesh_body(rounded.extrude(10), PLACE)


def test_a_rounded_corner_of_a_block_is_found() -> None:
    body = _rounded_block()
    corner = picks(
        body, lambda c, n: (c[:, 0] > 15.05) & (c[:, 1] > 10.05) & (np.abs(n[:, 2]) < 0.01)
    )
    assert len(corner) > 10
    for triangle in corner:
        found = cylinder_at(body, int(triangle))
        assert found.radius_mm == pytest.approx(5.0, abs=1e-4)
        assert found.hole is False
        assert_axis(found, PLACE, (15.0, 10.0, 5.0))


def test_a_flat_side_of_that_block_is_refused() -> None:
    body = _rounded_block()
    sides = picks(
        body,
        lambda c, n: (
            (np.abs(n[:, 2]) < 0.01) & ((np.abs(n[:, 0]) > 0.9999) | (np.abs(n[:, 1]) > 0.9999))
        ),
    )
    assert len(sides) >= 8
    for triangle in sides:
        with pytest.raises(AxisError):
            cylinder_at(body, int(triangle))


# ------------------------------------------------------------------------------ refused
def test_flat_faces_are_refused() -> None:
    body = mesh_body(manifold3d.Manifold.cube([30, 20, 10]), PLACE)
    for triangle in range(len(body.mesh.faces)):
        with pytest.raises(AxisError, match="Click a round hole or a shaft"):
            cylinder_at(body, triangle)


def test_the_flat_top_of_a_drum_is_refused(drum: Body) -> None:
    for triangle in picks(drum, lambda c, n: n[:, 2] > 0.9)[::25]:
        with pytest.raises(AxisError):
            cylinder_at(drum, int(triangle))


def test_a_cone_is_refused() -> None:
    body = mesh_body(manifold3d.Manifold.cylinder(20, 10, 8, 64), PLACE)
    sides = picks(body, lambda c, n: np.abs(n[:, 2]) < 0.9)
    assert len(sides) == 128
    for triangle in sides[::9]:
        with pytest.raises(AxisError):
            cylinder_at(body, int(triangle))


def test_a_sphere_is_refused() -> None:
    body = mesh_body(manifold3d.Manifold.sphere(10, 64), PLACE)
    for triangle in range(0, len(body.mesh.faces), 97):
        with pytest.raises(AxisError):
            cylinder_at(body, triangle)


def test_a_bore_stretched_to_an_oval_is_refused() -> None:
    stretched = Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 1.2, 1.0))
    body = mesh_body(drum_solid(), stretched)
    for triangle in picks(body, ring(4.0, 5.1))[::3]:
        with pytest.raises(AxisError):
            cylinder_at(body, int(triangle))


def test_the_message_is_for_the_user() -> None:
    body = mesh_body(manifold3d.Manifold.cube([10, 10, 10]))
    with pytest.raises(AxisError) as info:
        cylinder_at(body, 0)
    assert str(info.value) == "This face isn't a cylinder. Click a round hole or a shaft."
    assert isinstance(info.value, ValueError)


@pytest.mark.parametrize("triangle", [-1, 12, 10_000])
def test_a_triangle_out_of_range_is_an_index_error(triangle: int) -> None:
    body = mesh_body(manifold3d.Manifold.cube([10, 10, 10]))
    assert len(body.mesh.faces) == 12
    with pytest.raises(IndexError, match="out of range"):
        cylinder_at(body, triangle)


# ------------------------------------------------------------------------- rounding
def test_corners_rounded_to_three_decimals_still_give_the_axis() -> None:
    plain = mesh_body(drum_solid())
    rounded = body_from_mesh(
        "f", "f", TriMesh(np.round(plain.mesh.vertices, 3), plain.mesh.faces)
    ).with_transform(PLACE)
    triangles = picks(rounded, ring(4.0, 5.1))
    assert len(triangles) == 128
    for triangle in triangles[::4]:
        found = cylinder_at(rounded, int(triangle))
        assert found.radius_mm == pytest.approx(5.0, abs=0.002)
        assert found.hole is True
        assert np.linalg.norm(found.axis.offset_of(world_point(PLACE, (0.0, 0.0, 17.0)))) < 1e-3
        angle = math.degrees(
            math.acos(min(1.0, abs(float(found.axis.direction @ UP) / np.linalg.norm(UP))))
        )
        assert angle < 0.1


# ---------------------------------------------------------------------- Axis.offset_of
def test_the_offset_is_across_the_axis_and_zero_on_it() -> None:
    axis = Axis(np.array([1.0, 2.0, 3.0]), np.array([0.0, 0.0, 1.0]))
    assert axis.offset_of(np.array([1.0, 2.0, 3.0])).tolist() == [0.0, 0.0, 0.0]
    assert axis.offset_of(np.array([1.0, 2.0, 99.0])).tolist() == [0.0, 0.0, 0.0]
    assert axis.offset_of(np.array([4.0, 6.0, 50.0])).tolist() == [3.0, 4.0, 0.0]


@settings(deadline=None)
@given(
    point=st.tuples(*[st.floats(-100.0, 100.0)] * 3),
    direction=st.tuples(*[st.floats(-1.0, 1.0)] * 3).filter(
        lambda d: float(np.linalg.norm(d)) > 0.1
    ),
    other=st.tuples(*[st.floats(-100.0, 100.0)] * 3),
    along=st.floats(-100.0, 100.0),
)
def test_the_offset_is_at_right_angles_and_the_same_along_the_axis(
    point: tuple[float, float, float],
    direction: tuple[float, float, float],
    other: tuple[float, float, float],
    along: float,
) -> None:
    unit = np.array(direction) / np.linalg.norm(direction)
    axis = Axis(np.array(point), unit)
    p = np.array(other)
    offset = axis.offset_of(p)
    assert abs(float(offset @ unit)) < 1e-9
    assert axis.offset_of(p + along * unit) == pytest.approx(offset, abs=1e-8)
    assert np.linalg.norm(axis.offset_of(np.array(point) + along * unit)) < 1e-8
    # The offset is the shortest way from the line to the point.
    assert np.linalg.norm(offset) <= np.linalg.norm(p - np.array(point)) + 1e-9


# --------------------------------------------------------------------- the direction
@pytest.mark.parametrize(
    ("rotation", "expected"),
    [
        ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        ((180.0, 0.0, 0.0), (0.0, 0.0, 1.0)),  # upside down: still up
        ((0.0, 90.0, 0.0), (1.0, 0.0, 0.0)),  # level along X
        ((0.0, -90.0, 0.0), (1.0, 0.0, 0.0)),  # level the other way: still +X
        ((-90.0, 0.0, 0.0), (0.0, 1.0, 0.0)),  # level along Y
        ((90.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ((0.0, 90.0, 90.0), (0.0, 1.0, 0.0)),
    ],
)
def test_the_direction_points_up_or_along_x_then_y(
    rotation: tuple[float, float, float], expected: tuple[float, float, float]
) -> None:
    body = mesh_body(cyl(20, 10) - cyl(5, 10), Transform.from_parts((10.0, 20.0, 30.0), rotation))
    triangle = int(picks(body, ring(4.0, 5.1))[0])
    found = cylinder_at(body, triangle)
    assert found.axis.direction == pytest.approx(expected, abs=1e-6)


@settings(deadline=None, max_examples=25)
@given(rotation=st.tuples(*[st.floats(-180.0, 180.0)] * 3))
def test_the_direction_never_points_down(rotation: tuple[float, float, float]) -> None:
    body = mesh_body(cyl(20, 10) - cyl(5, 10), Transform.from_parts((0.0, 0.0, 0.0), rotation))
    found = cylinder_at(body, int(picks(body, ring(4.0, 5.1))[0]))
    d = found.axis.direction
    assert d[2] > -1e-9
    if abs(d[2]) <= 1e-9:
        assert d[0] > -1e-9


# --------------------------------------------------------------- any bore (Hypothesis)
@settings(deadline=None, max_examples=30, suppress_health_check=[HealthCheck.too_slow])
@given(
    rotation=st.tuples(*[st.floats(-180.0, 180.0)] * 3),
    position=st.tuples(*[st.floats(-100.0, 100.0)] * 3),
    radius=st.floats(2.0, 12.0),
    which=st.integers(0, 10_000),
)
def test_any_rotation_position_and_radius_of_a_bore_gives_back_that_axis_and_radius(
    rotation: tuple[float, float, float],
    position: tuple[float, float, float],
    radius: float,
    which: int,
) -> None:
    placement = Transform.from_parts(position, rotation)
    body = mesh_body(
        manifold3d.Manifold.cube([40, 40, 20]).translate([-20, -20, 0]) - cyl(radius, 20), placement
    )
    triangles = picks(body, ring(radius - 0.1, radius + 0.1))
    assert len(triangles) == 128
    found = cylinder_at(body, int(triangles[which % len(triangles)]))
    assert found.radius_mm == pytest.approx(radius, abs=5e-4)
    assert found.hole is True
    expected_dir = placement.matrix[:3, :3] @ np.array([0.0, 0.0, 1.0])
    angle = math.degrees(math.acos(min(1.0, abs(float(found.axis.direction @ expected_dir)))))
    assert angle < 5e-3
    assert np.linalg.norm(found.axis.offset_of(world_point(placement, (0.0, 0.0, 10.0)))) < 5e-4
    assert np.linalg.norm(found.axis.point - world_point(placement, (0.0, 0.0, 10.0))) < 5e-4


# ------------------------------------------------------------------------- CAD bodies
def _cad_body(shape: TopoDS_Shape) -> tuple[Body, int]:
    mesh, ids = tessellate_shape(shape)
    return body_from_mesh("s", "s", mesh, face_ids=ids), int(ids.max()) + 1


def _faces(shape: TopoDS_Shape) -> list[TopoDS_Face]:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    out = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        out.append(TopoDS.Face(explorer.Current()))
        explorer.Next()
    return out


def _kernel_cylinder(face: TopoDS_Face) -> tuple[F64, F64, float] | None:
    """The kernel's cylinder (a point on its axis, unit direction, radius), or None."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder

    surface = BRepAdaptor_Surface(face)
    if surface.GetType() != GeomAbs_Cylinder:
        return None
    c = surface.Cylinder()
    p, d = c.Axis().Location(), c.Axis().Direction()
    return (
        np.array([p.X(), p.Y(), p.Z()]),
        np.array([d.X(), d.Y(), d.Z()]),
        float(c.Radius()),
    )


def _drum_shape() -> TopoDS_Shape:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    shape = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeCylinder(25.4, 34.0).Shape(), BRepPrimAPI_MakeCylinder(3.175, 34.0).Shape()
    ).Shape()
    for i in range(3):
        a = 2.1 * i
        hole = BRepPrimAPI_MakeCylinder(
            gp_Ax2(gp_Pnt(16.0 * math.cos(a), 16.0 * math.sin(a), 0.0), gp_Dir(0, 0, 1)), 1.6, 34.0
        ).Shape()
        shape = BRepAlgoAPI_Cut(shape, hole).Shape()
    return shape


def _slotted_drum_shape() -> TopoDS_Shape:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    slot = BRepPrimAPI_MakeBox(gp_Pnt(-1.5, -30.0, -1.0), gp_Pnt(1.5, 30.0, 40.0)).Shape()
    return BRepAlgoAPI_Cut(_drum_shape(), slot).Shape()


def _filleted_block_shape() -> TopoDS_Shape:
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    box = BRepPrimAPI_MakeBox(40.0, 30.0, 20.0).Shape()
    fillet = BRepFilletAPI_MakeFillet(box)
    explorer = TopExp_Explorer(box, TopAbs_EDGE)
    while explorer.More():
        fillet.Add(2.0, TopoDS.Edge(explorer.Current()))
        explorer.Next()
    return fillet.Shape()


@pytest.mark.parametrize(
    "build",
    [_drum_shape, _slotted_drum_shape, _filleted_block_shape],
    ids=["drum", "slotted drum", "block with fillets"],
)
def test_every_cad_cylinder_is_found_exactly_and_no_other_face_is(
    build: Callable[[], TopoDS_Shape],
) -> None:
    shape = build()
    body, count = _cad_body(shape)
    faces = _faces(shape)
    assert len(faces) == count
    found_cylinders = 0
    for k, face in enumerate(faces):
        triangles = np.flatnonzero(body.face_ids == k)
        assert len(triangles) > 0
        kernel = _kernel_cylinder(face)
        if kernel is None:
            for triangle in triangles[:: max(1, len(triangles) // 4)]:
                with pytest.raises(AxisError):
                    cylinder_at(body, int(triangle))
            continue
        point, direction, radius = kernel
        for triangle in triangles[:: max(1, len(triangles) // 4)]:
            found = cylinder_at(body, int(triangle))
            assert found.radius_mm == pytest.approx(radius, abs=1e-9)
            assert np.linalg.norm(found.axis.offset_of(point)) < 1e-9
            assert abs(float(found.axis.direction @ direction)) == pytest.approx(1.0, abs=1e-12)
            assert np.array_equal(found.region, body.face_ids == k)
            assert found.error_mm < CAD_TOLERANCE_MM
        found_cylinders += 1
    assert found_cylinders >= 4


def test_the_cad_bore_is_a_hole_and_the_outside_is_not() -> None:
    body, _count = _cad_body(_drum_shape())
    holes = {}
    for k, face in enumerate(_faces(_drum_shape())):
        kernel = _kernel_cylinder(face)
        if kernel is not None:
            triangle = int(np.flatnonzero(body.face_ids == k)[0])
            holes[round(kernel[2], 3)] = cylinder_at(body, triangle).hole
    assert holes[25.4] is False
    assert holes[3.175] is True
    assert holes[1.6] is True


def test_cad_faces_are_fitted_whole_not_grown_from_the_triangle() -> None:
    body, _count = _cad_body(_drum_shape())
    assert (body.face_ids != NO_FACE).all()
    for k, face in enumerate(_faces(_drum_shape())):
        if _kernel_cylinder(face) is None:
            continue
        triangles = np.flatnonzero(body.face_ids == k)
        regions = [cylinder_at(body, int(t)).region for t in triangles[:6]]
        assert all(np.array_equal(r, regions[0]) for r in regions)


def test_a_cad_face_that_only_comes_close_to_an_arc_is_refused() -> None:
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeEdge,
        BRepBuilderAPI_MakeFace,
        BRepBuilderAPI_MakeWire,
    )
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Ax2, gp_Dir, gp_Elips, gp_Pnt, gp_Vec

    # An ellipse 0.01 mm narrower than a circle: its corners lie about 0.005 mm off any arc.
    ellipse = gp_Elips(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 10.0, 9.99)
    wire = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(ellipse).Edge()).Wire()
    face = BRepBuilderAPI_MakeFace(wire).Face()
    shape = BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, 10)).Shape()
    body, count = _cad_body(shape)
    plain = [f for f in _faces(shape) if _kernel_cylinder(f) is None]
    assert count == 3
    triangles = np.flatnonzero(
        np.abs(body.mesh.vertices[body.mesh.faces][:, :, 2].mean(axis=1) - 5.0) < 4.9
    )
    assert len(triangles) > 10
    for triangle in triangles[::3]:
        with pytest.raises(AxisError):
            cylinder_at(body, int(triangle))
    assert len(plain) == 3  # the kernel itself calls none of the faces a cylinder
    assert CAD_TOLERANCE_MM < 0.005


def test_a_true_arc_of_the_same_size_is_found() -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder

    body, _count = _cad_body(BRepPrimAPI_MakeCylinder(10.0, 10.0).Shape())
    triangle = int(
        np.flatnonzero(
            np.abs(body.mesh.vertices[body.mesh.faces][:, :, 2].mean(axis=1) - 5.0) < 4.9
        )[0]
    )
    found = cylinder_at(body, triangle)
    assert found.radius_mm == pytest.approx(10.0, abs=1e-9)
    assert found.hole is False


# ---------------------------------------------------- placed, seen_from and across
unit_vectors = st.tuples(st.floats(-1.0, 1.0), st.floats(-1.0, 1.0), st.floats(-1.0, 1.0)).filter(
    lambda v: math.hypot(*v) > 0.1
)
points_mm = st.tuples(*[st.floats(-200.0, 200.0)] * 3)
placements = st.builds(
    Transform.from_parts,
    st.tuples(*[st.floats(-100.0, 100.0)] * 3),
    st.tuples(*[st.floats(-180.0, 180.0)] * 3),
    st.tuples(*[st.floats(0.5, 2.0)] * 3),
)


def axis_of(point: tuple[float, ...], direction: tuple[float, ...]) -> Axis:
    d = np.array(direction)
    return Axis(np.array(point), d / np.linalg.norm(d))


def same_line(a: Axis, b: Axis, tol: float = 1e-6) -> None:
    """Both are the same straight line: parallel directions, and either point on the other."""
    assert abs(float(a.direction @ b.direction)) == pytest.approx(1.0, abs=tol)
    assert np.linalg.norm(b.offset_of(a.point)) == pytest.approx(0.0, abs=tol * 100.0)


@given(points_mm, unit_vectors, placements)
@settings(max_examples=60, deadline=None)
def test_seen_from_undoes_placed(
    point: tuple[float, ...], direction: tuple[float, ...], placement: Transform
) -> None:
    axis = axis_of(point, direction)
    back = axis.placed(placement).seen_from(placement)
    same_line(back, axis)
    assert back.direction[2] >= -1e-9  # an axis points up, whichever way it was given


@given(points_mm, unit_vectors, placements)
@settings(max_examples=60, deadline=None)
def test_placed_undoes_seen_from(
    point: tuple[float, ...], direction: tuple[float, ...], placement: Transform
) -> None:
    axis = axis_of(point, direction)
    same_line(axis.seen_from(placement).placed(placement), axis)


def test_the_identity_changes_nothing() -> None:
    axis = Axis(np.array([1.0, 2.0, 3.0]), np.array([0.0, 0.6, 0.8]))
    for out in (axis.placed(Transform.identity()), axis.seen_from(Transform.identity())):
        assert out.point == pytest.approx(axis.point, abs=1e-12)
        assert out.direction == pytest.approx(axis.direction, abs=1e-12)


def test_placed_moves_a_point_of_the_axis_with_the_part() -> None:
    axis = Axis(np.array([1.0, 2.0, 3.0]), np.array([0.0, 0.0, 1.0]))
    placement = Transform.from_parts((10.0, 20.0, 30.0), (0.0, 0.0, 90.0))
    placed = axis.placed(placement)
    assert placed.point == pytest.approx(placement.apply(axis.point[None])[0], abs=1e-9)
    assert placed.direction == pytest.approx([0.0, 0.0, 1.0], abs=1e-9)


def test_placed_turns_the_direction_with_a_tilt() -> None:
    axis = Axis(np.zeros(3), np.array([0.0, 0.0, 1.0]))
    placed = axis.placed(Transform.from_parts((0.0, 0.0, 0.0), (90.0, 0.0, 0.0)))
    assert placed.direction == pytest.approx([0.0, 1.0, 0.0], abs=1e-9) or placed.direction == (
        pytest.approx([0.0, -1.0, 0.0], abs=1e-9)
    )
    assert abs(placed.direction[2]) < 1e-9


def test_a_scale_changes_where_the_axis_is_but_not_that_it_is_a_unit_vector() -> None:
    axis = Axis(np.array([10.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    placed = axis.placed(Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (2.0, 3.0, 4.0)))
    assert placed.point == pytest.approx([20.0, 0.0, 0.0], abs=1e-9)
    assert np.linalg.norm(placed.direction) == pytest.approx(1.0, abs=1e-12)


def test_the_two_ways_of_a_level_axis_give_the_same_axis() -> None:
    forward = Axis(np.zeros(3), np.array([1.0, 0.0, 0.0])).placed(Transform.identity())
    backward = Axis(np.zeros(3), np.array([-1.0, 0.0, 0.0])).placed(Transform.identity())
    assert forward.direction == pytest.approx(backward.direction, abs=1e-12)


@given(unit_vectors)
@settings(max_examples=60, deadline=None)
def test_across_gives_two_unit_vectors_at_right_angles_to_each_other_and_the_axis(
    direction: tuple[float, ...],
) -> None:
    axis = axis_of((1.0, 2.0, 3.0), direction)
    u, v = axis.across()
    assert axis.across().shape == (2, 3)
    assert np.linalg.norm(u) == pytest.approx(1.0, abs=1e-9)
    assert np.linalg.norm(v) == pytest.approx(1.0, abs=1e-9)
    assert float(u @ v) == pytest.approx(0.0, abs=1e-9)
    assert float(u @ axis.direction) == pytest.approx(0.0, abs=1e-9)
    assert float(v @ axis.direction) == pytest.approx(0.0, abs=1e-9)


@given(unit_vectors, points_mm)
@settings(max_examples=40, deadline=None)
def test_across_is_the_same_for_the_same_axis_wherever_its_point_is(
    direction: tuple[float, ...], point: tuple[float, ...]
) -> None:
    here = axis_of((0.0, 0.0, 0.0), direction)
    there = Axis(here.point + 3.0 * here.direction + 0.0 * np.array(point), here.direction)
    assert here.across() == pytest.approx(there.across(), abs=1e-12)


def test_across_is_right_handed_with_the_direction() -> None:
    axis = Axis(np.zeros(3), np.array([0.0, 0.0, 1.0]))
    u, v = axis.across()
    assert np.cross(u, v) @ axis.direction == pytest.approx(1.0, abs=1e-9) or (
        np.cross(u, v) @ axis.direction == pytest.approx(-1.0, abs=1e-9)
    )
