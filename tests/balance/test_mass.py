"""Tests for ``anticline.balance.mass``: weight and center of mass of each printed part.

Hand-made toolpaths pin down the formulas; real slices of solid shapes are compared with the
exact centre of the shape; the rest are properties.
"""

from __future__ import annotations

import dataclasses
import functools
import warnings
from collections.abc import Sequence
from pathlib import Path

import manifold3d  # type: ignore[import-not-found]  # untyped, as in the source
import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.balance import mass as mass_module
from anticline.balance.mass import (
    CHUNK,
    NOT_PART,
    Mass,
    move_masses,
    part_masses,
    part_of_moves,
    total_mass,
)
from anticline.io.step_mesh import TriMesh
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Body, body_from_mesh
from anticline.model.project import Plate
from anticline.post.bambu import PostSettings, generate_gcode
from anticline.settings import BUILTIN_CATALOG
from anticline.settings.library import load_preset_library
from anticline.settings.presets import LayerKind
from anticline.settings.session import SettingsSession
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder, bead_area

F64 = NDArray[np.float64]
WIDTH, HEIGHT, FEED = 0.42, 0.2, 50.0
REMOVED = (Feature.SUPPORT, Feature.SUPPORT_INTERFACE, Feature.SUPPORT_WALL, Feature.BRIM)


# ------------------------------------------------------------------------ builders
def path(*lines: Sequence[Sequence[float]], feature: Feature = Feature.OUTER_WALL) -> Toolpath:
    """A toolpath that extrudes each polyline in turn (travelling between them)."""
    builder = ToolpathBuilder()
    for points in lines:
        builder.extrude(points, width=WIDTH, height=HEIGHT, feed=FEED, feature=feature, layer=0)
    return builder.build()


def bead(x: float, y: float, z: float = 0.2, *, feature: Feature = Feature.OUTER_WALL) -> Toolpath:
    """One short bead at (x, y) whose centre lies at z - height / 2."""
    return path([[x - 0.25, y, z], [x + 0.25, y, z]], feature=feature)


def concat(*parts: Toolpath) -> Toolpath:
    return Toolpath.concat(list(parts))


def _mesh(solid: manifold3d.Manifold) -> TriMesh:
    out = solid.to_mesh()
    return TriMesh(
        np.asarray(out.vert_properties, dtype=np.float64)[:, :3],
        np.asarray(out.tri_verts, dtype=np.int32),
    )


def block(x: float, y: float, z: float, sx: float, sy: float, sz: float) -> manifold3d.Manifold:
    return manifold3d.Manifold.cube([sx, sy, sz]).translate([x, y, z])


def body(solid: manifold3d.Manifold, name: str = "part") -> Body:
    return body_from_mesh(name, name, _mesh(solid))


def centroid(solid: manifold3d.Manifold) -> F64:
    """Exact centre of the mesh (signed tetrahedra), mm."""
    mesh = _mesh(solid)
    a, b, c = (mesh.vertices[mesh.faces[:, k]] for k in range(3))
    volumes = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    centres = (a + b + c) / 4.0
    result: F64 = (volumes[:, None] * centres).sum(axis=0) / volumes.sum()
    return result


# ------------------------------------------------------------------------ Mass
def test_weight_is_volume_times_flow_and_density() -> None:
    m = Mass(2000.0, np.zeros(3))
    assert m.weight_g(1.24) == pytest.approx(2.48, abs=1e-12)
    assert m.weight_g(1.24, 0.98) == pytest.approx(2.0 * 1.24 * 0.98, abs=1e-12)
    assert m.weight_g(0.0) == 0.0


@given(
    volume=st.floats(0.0, 1e6),
    density=st.floats(0.5, 3.0),
    flow=st.floats(0.5, 1.5),
    k=st.floats(0.1, 10.0),
)
def test_weight_scales_with_flow_and_volume(
    volume: float, density: float, flow: float, k: float
) -> None:
    m = Mass(volume, np.zeros(3))
    assert m.weight_g(density, flow * k) == pytest.approx(k * m.weight_g(density, flow), rel=1e-9)
    assert Mass(volume * k, np.zeros(3)).weight_g(density, flow) == pytest.approx(
        k * m.weight_g(density, flow), rel=1e-9
    )


# ------------------------------------------------------------------ move_masses
def test_an_even_bead_has_its_centre_halfway_and_half_a_layer_below_the_path() -> None:
    tp = path([[0.0, 0.0, 1.0], [10.0, 0.0, 1.0]])
    volumes, centers = move_masses(tp)
    moving = tp.extruding
    assert volumes[moving] == pytest.approx([10.0 * float(bead_area(WIDTH, HEIGHT))], rel=1e-6)
    assert centers[moving][0] == pytest.approx([5.0, 0.0, 1.0 - HEIGHT / 2.0], abs=1e-6)


def test_volumes_are_the_toolpaths_segment_volumes() -> None:
    tp = path(
        [[0.0, 0.0, 1.0], [10.0, 0.0, 1.0], [10.0, 5.0, 1.0]],
        [[0.0, 20.0, 2.0], [7.0, 20.0, 2.5]],
    )
    volumes, centers = move_masses(tp)
    np.testing.assert_array_equal(volumes, tp.segment_volumes())
    assert centers.shape == (len(tp) - 1, 3)


def _numeric_centre(
    start: F64, end: F64, width: tuple[float, float], height: tuple[float, float]
) -> tuple[float, F64]:
    """Volume and centre of a bead whose cross-section area changes evenly, by integration."""
    t = np.linspace(0.0, 1.0, 200_001)
    # The toolpath keeps widths and heights as float32.
    width = (float(np.float32(width[0])), float(np.float32(width[1])))
    height = (float(np.float32(height[0])), float(np.float32(height[1])))
    a0, a1 = (float(bead_area(w, h)) for w, h in zip(width, height, strict=True))
    area = a0 + (a1 - a0) * t
    h_t = height[0] + (height[1] - height[0]) * t
    line = start[None] + t[:, None] * (end - start)[None]
    line[:, 2] -= h_t / 2.0
    weights = area * float(np.linalg.norm(end - start))
    volume = float(np.trapezoid(weights, t))
    centre = np.array([np.trapezoid(weights * line[:, k], t) for k in range(3)]) / volume
    return volume, centre


@pytest.mark.parametrize(
    ("width", "height"),
    [
        ((0.4, 0.8), (0.2, 0.2)),
        ((0.42, 0.42), (0.1, 0.3)),
        ((0.3, 0.9), (0.28, 0.08)),
    ],
    ids=["width changes", "height changes", "both change"],
)
def test_a_bead_that_changes_has_the_centre_of_its_linear_cross_section(
    width: tuple[float, float], height: tuple[float, float]
) -> None:
    builder = ToolpathBuilder()
    builder.extrude(
        [[0.0, 0.0, 1.0], [10.0, 4.0, 1.0]],
        width=list(width),
        height=list(height),
        feed=FEED,
        feature=Feature.OUTER_WALL,
        layer=0,
    )
    tp = builder.build()
    volumes, centers = move_masses(tp)
    expected_volume, expected_centre = _numeric_centre(
        np.array([0.0, 0.0, 1.0]), np.array([10.0, 4.0, 1.0]), width, height
    )
    assert volumes[tp.extruding][0] == pytest.approx(expected_volume, rel=1e-5)
    assert centers[tp.extruding][0] == pytest.approx(expected_centre, abs=1e-5)
    # The thicker end pulls the centre towards it.
    thicker_at_end = float(bead_area(width[1], height[1])) > float(bead_area(width[0], height[0]))
    assert bool(centers[tp.extruding][0][0] > 5.0) is thicker_at_end


def test_a_sloped_move_has_its_centre_at_the_middle_of_the_slope() -> None:
    tp = path([[0.0, 0.0, 1.0], [10.0, 0.0, 3.0]])
    _volumes, centers = move_masses(tp)
    assert centers[tp.extruding][0] == pytest.approx([5.0, 0.0, 2.0 - HEIGHT / 2.0], abs=1e-6)


def test_travel_has_no_volume_and_a_finite_centre() -> None:
    builder = ToolpathBuilder()
    builder.travel_to([[0.0, 0.0, 5.0], [30.0, 0.0, 5.0]], feed=100.0)
    tp = builder.build()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        volumes, centers = move_masses(tp)
    assert volumes.tolist() == [0.0]
    assert np.isfinite(centers).all()


def test_the_travel_between_two_lines_has_no_volume() -> None:
    tp = path([[0.0, 0.0, 1.0], [5.0, 0.0, 1.0]], [[20.0, 0.0, 1.0], [25.0, 0.0, 1.0]])
    volumes, _centers = move_masses(tp)
    np.testing.assert_array_equal(volumes[~tp.extruding], 0.0)
    assert (volumes[tp.extruding] > 0.0).all()


def test_an_empty_toolpath_has_no_moves() -> None:
    volumes, centers = move_masses(ToolpathBuilder().build())
    assert volumes.shape == (0,)
    assert centers.shape == (0, 3)


# --------------------------------------------------------------------- part_of_moves
def _owners(tp: Toolpath, bodies: Sequence[Body]) -> list[int]:
    """The part of each extruding move, in order."""
    return [int(i) for i in part_of_moves(tp, bodies)[tp.extruding]]


def test_an_empty_toolpath_gives_no_owners() -> None:
    out = part_of_moves(ToolpathBuilder().build(), [body(block(0, 0, 0, 10, 10, 10))])
    assert out.shape == (0,)
    assert out.dtype == np.int32


def test_one_row_gives_no_owners() -> None:
    builder = ToolpathBuilder()
    builder.travel_to([[1.0, 2.0, 3.0]], feed=100.0)
    assert part_of_moves(builder.build(), [body(block(0, 0, 0, 10, 10, 10))]).shape == (0,)


def test_without_bodies_nothing_is_a_part() -> None:
    tp = concat(bead(1, 1), bead(2, 2))
    out = part_of_moves(tp, [])
    assert out.shape == (len(tp) - 1,)
    assert (out == NOT_PART).all()
    assert out.dtype == np.int32


def test_travel_brim_and_support_are_not_part_of_any_part() -> None:
    inside = body(block(0, 0, 0, 20, 20, 10))
    tp = concat(
        bead(5, 5),
        bead(6, 6, feature=Feature.BRIM),
        bead(7, 7, feature=Feature.SUPPORT),
        bead(8, 8, feature=Feature.SUPPORT_INTERFACE),
        bead(9, 9, feature=Feature.SUPPORT_WALL),
        bead(10, 10, feature=Feature.SPARSE_INFILL),
    )
    owner = part_of_moves(tp, [inside])
    assert (owner[tp.feature[1:] == int(Feature.TRAVEL)] == NOT_PART).all()
    assert _owners(tp, [inside]) == [0, NOT_PART, NOT_PART, NOT_PART, NOT_PART, 0]
    for feature in REMOVED:
        assert _owners(bead(5, 5, feature=feature), [inside]) == [NOT_PART]


def test_two_parts_apart_each_get_their_own_lines() -> None:
    a, b = body(block(0, 0, 0, 10, 10, 10), "a"), body(block(30, 0, 0, 10, 10, 10), "b")
    tp = concat(bead(5, 5), bead(35, 5), bead(6, 6), bead(36, 6))
    assert _owners(tp, [a, b]) == [0, 1, 0, 1]
    assert _owners(tp, [b, a]) == [1, 0, 1, 0]


def _ring() -> manifold3d.Manifold:
    return block(0, 0, 0, 40, 40, 10) - block(10, 10, -1, 20, 20, 12)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_block_in_the_hole_of_a_ring_goes_to_the_right_part(order: tuple[int, int]) -> None:
    bodies = [body(_ring(), "ring"), body(block(14, 14, 0, 12, 12, 10), "plug")]
    tp = concat(bead(5, 20), bead(20, 20), bead(35, 20), bead(20, 5))
    owners = _owners(tp, [bodies[i] for i in order])
    ring_at, plug_at = order.index(0), order.index(1)
    assert owners == [ring_at, plug_at, ring_at, ring_at]


def test_a_block_in_the_notch_of_an_l_goes_to_the_right_part() -> None:
    ell = block(0, 0, 0, 40, 10, 10) + block(0, 0, 0, 10, 40, 10)
    plug = block(20, 20, 0, 10, 10, 10)  # inside the L's bounding box, outside the L
    tp = concat(bead(25, 25), bead(5, 30), bead(30, 5))
    assert _owners(tp, [body(ell, "L"), body(plug, "plug")]) == [1, 0, 0]


def test_overlapping_parts_the_first_in_the_list_gets_the_shared_plastic() -> None:
    a, b = body(block(0, 0, 0, 20, 20, 10), "a"), body(block(10, 0, 0, 20, 20, 10), "b")
    tp = concat(bead(5, 10), bead(15, 10), bead(25, 10))
    assert _owners(tp, [a, b]) == [0, 0, 1]
    assert _owners(tp, [b, a]) == [1, 0, 0]  # swapping the order swaps the shared plastic


def test_a_bead_just_outside_every_part_goes_to_the_nearest_box() -> None:
    a, b = body(block(0, 0, 0, 10, 10, 10), "a"), body(block(30, 0, 0, 10, 10, 10), "b")
    tp = concat(bead(12, 5), bead(28, 5), bead(-1, 5), bead(41, 5))
    assert _owners(tp, [a, b]) == [0, 1, 0, 1]


def test_a_bead_above_a_part_goes_to_the_nearest_box_too() -> None:
    a, b = body(block(0, 0, 0, 10, 10, 10), "a"), body(block(30, 0, 0, 10, 10, 10), "b")
    assert _owners(bead(5, 5, 10.4), [a, b]) == [0]


def test_a_point_in_the_notch_of_a_plug_goes_to_the_first_candidate() -> None:
    """In both boxes, in neither outline: the part listed first gets it."""
    ring = body(_ring(), "ring")
    ell = body(block(12, 12, 0, 16, 16, 10) - block(20, 20, -1, 10, 12, 12), "ell")
    tp = bead(24, 24)  # in the notch of the L, which is the hole of the ring
    assert _owners(tp, [ring, ell]) == [0]
    assert _owners(tp, [ell, ring]) == [0]


def test_the_owners_of_many_points_at_one_height_do_not_depend_on_the_batch_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ring = body(_ring(), "ring")
    plug = body(block(12, 12, 0, 16, 16, 10), "plug")
    rng = np.random.default_rng(7)
    points = rng.uniform(0.5, 39.5, size=(CHUNK + 900, 2))
    distance = np.abs(points - 20.0).max(axis=1)  # square rings round the middle
    points = points[(distance <= 8.0) | (distance >= 10.0)]  # not in the gap between them
    assert len(points) > CHUNK
    builder = ToolpathBuilder()
    for x, y in points:  # one short bead per point, so each move's centre is the point
        builder.extrude(
            [[x - 0.05, y, 0.2], [x + 0.05, y, 0.2]],
            width=WIDTH,
            height=HEIGHT,
            feed=FEED,
            feature=Feature.OUTER_WALL,
            layer=0,
        )
    tp = builder.build()
    in_plug = np.abs(points - 20.0).max(axis=1) <= 8.0
    whole = _owners(tp, [ring, plug])
    assert whole == np.where(in_plug, 1, 0).tolist()
    monkeypatch.setattr(mass_module, "CHUNK", 7)
    assert _owners(tp, [ring, plug]) == whole


# ---------------------------------------------------------------- part_masses, total_mass
@functools.cache
def _slice(shape: str) -> tuple[Toolpath, Body, F64]:
    """A real 100 % slice of a solid shape: toolpath, body and the shape's exact centre."""
    if shape == "box":
        solid = block(80, 80, 0, 20, 20, 10)
    elif shape == "L":
        solid = block(80, 80, 0, 30, 10, 10) + block(80, 80, 0, 10, 30, 10)
    else:
        cylinder = manifold3d.Manifold.cylinder(10.0, 12.0, 12.0, 96)
        hole = manifold3d.Manifold.cylinder(12.0, 4.0, 4.0, 96).translate([5.0, 2.0, -1.0])
        solid = (cylinder - hole).translate([100.0, 100.0, 0.0])
    part = body(solid, shape)
    result = slice_plate(Plate(bodies=(part,)), SliceSettings())
    return result.toolpath, part, centroid(solid)


@pytest.mark.parametrize("shape", ["box", "L", "cylinder"])
def test_a_solid_shape_has_the_center_of_the_shape(shape: str) -> None:
    toolpath, part, exact = _slice(shape)
    (mass,) = part_masses(toolpath, [part])
    assert mass is not None
    assert mass.center_mm == pytest.approx(exact, abs=0.05 if shape == "cylinder" else 0.02)
    assert mass.volume_mm3 == pytest.approx(toolpath.deposited_volume(), rel=1e-12)
    assert mass.volume_mm3 == pytest.approx(part.volume_mm3(), rel=0.05)


def test_the_box_center_is_the_middle_of_the_box() -> None:
    toolpath, part, _exact = _slice("box")
    (mass,) = part_masses(toolpath, [part])
    assert mass is not None
    assert mass.center_mm == pytest.approx([90.0, 90.0, 5.0], abs=0.02)


def test_total_mass_is_the_volume_weighted_mean_of_the_parts() -> None:
    toolpath, part, _ = _slice("box")
    other_tp, other, _ = _slice("L")
    both = concat(toolpath, other_tp)
    a, b = part_masses(both, [part, other])
    assert a is not None
    assert b is not None
    total = total_mass([a, b])
    assert total is not None
    assert total.volume_mm3 == pytest.approx(a.volume_mm3 + b.volume_mm3, rel=1e-12)
    weighted = (a.volume_mm3 * a.center_mm + b.volume_mm3 * b.center_mm) / total.volume_mm3
    assert total.center_mm == pytest.approx(weighted, abs=1e-9)
    assert total.volume_mm3 == pytest.approx(both.deposited_volume(), rel=1e-12)


def test_a_part_without_lines_has_no_mass() -> None:
    far = body(block(300, 300, 0, 10, 10, 10), "far")
    near = body(block(0, 0, 0, 10, 10, 10), "near")
    masses = part_masses(concat(bead(5, 5), bead(6, 6)), [near, far])
    assert masses[0] is not None
    assert masses[1] is None


def test_no_parts_no_masses() -> None:
    assert part_masses(concat(bead(5, 5)), []) == []
    assert part_masses(ToolpathBuilder().build(), [body(block(0, 0, 0, 1, 1, 1))]) == [None]


def test_total_of_nothing_is_none() -> None:
    assert total_mass([]) is None
    assert total_mass([None, None]) is None


def test_total_ignores_the_parts_without_mass() -> None:
    m = Mass(10.0, np.array([1.0, 2.0, 3.0]))
    total = total_mass([None, m, None])
    assert total is not None
    assert total.volume_mm3 == 10.0
    assert total.center_mm == pytest.approx([1.0, 2.0, 3.0])


def test_the_parts_plus_brim_and_support_make_the_whole_deposited_volume() -> None:
    box = body(block(0, 0, 0, 20, 20, 10), "box")
    tp = concat(
        path([[2.0, 2.0, 0.2], [18.0, 2.0, 0.2]]),
        path([[2.0, 4.0, 0.2], [18.0, 4.0, 0.2]], feature=Feature.INNER_WALL),
        path([[-3.0, 5.0, 0.2], [-3.0, 15.0, 0.2]], feature=Feature.BRIM),
        path([[10.0, 10.0, 3.0], [10.0, 15.0, 3.0]], feature=Feature.SUPPORT),
        path([[12.0, 10.0, 3.0], [12.0, 15.0, 3.0]], feature=Feature.SUPPORT_INTERFACE),
        path([[14.0, 10.0, 3.0], [14.0, 15.0, 3.0]], feature=Feature.SUPPORT_WALL),
    )
    volumes, _centers = move_masses(tp)
    owner = part_of_moves(tp, [box])
    (mass,) = part_masses(tp, [box])
    assert mass is not None
    removed = float(volumes[owner == NOT_PART].sum())
    assert removed > 0.0
    assert mass.volume_mm3 + removed == pytest.approx(tp.deposited_volume(), rel=1e-12)


def test_a_real_slice_with_a_brim_keeps_the_brim_out_of_the_part() -> None:
    toolpath, part, _ = _slice("box")
    (without,) = part_masses(toolpath, [part])
    settings_with_brim = dataclasses.replace(SliceSettings(), brim_type="outer")
    result = slice_plate(Plate(bodies=(part,)), settings_with_brim)
    (with_brim,) = part_masses(result.toolpath, [part])
    assert without is not None
    assert with_brim is not None
    assert with_brim.volume_mm3 == pytest.approx(without.volume_mm3, rel=1e-9)
    assert with_brim.center_mm == pytest.approx(without.center_mm, abs=1e-9)
    assert result.toolpath.deposited_volume() > with_brim.volume_mm3 * 1.01


def test_weight_agrees_with_the_gcode_writers_filament_weight() -> None:
    toolpath, part, _ = _slice("box")
    session = SettingsSession(BUILTIN_CATALOG, load_preset_library(BUILTIN_CATALOG, None))
    session.select(LayerKind.FILAMENT, "Generic PLA")
    post = PostSettings.from_values(session.resolved().values)
    machine = builtin_machine_configs()["bambu_a1_mini"]
    gcode = generate_gcode(toolpath, machine=machine, settings=post, plate_type="textured_pei")
    (mass,) = part_masses(toolpath, [part])
    assert mass is not None
    weight = mass.weight_g(post.filament_density_g_cm3, post.flow_ratio)
    assert weight == pytest.approx(gcode.filament_g, rel=1e-9)
    assert weight == pytest.approx(gcode.filament_mm3 / 1000.0 * post.filament_density_g_cm3)


# ------------------------------------------------------------------------- properties
@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    dx=st.floats(-200.0, 200.0),
    dy=st.floats(-200.0, 200.0),
    seed=st.integers(0, 10_000),
)
def test_moving_the_whole_plate_moves_the_centres_by_exactly_that(
    dx: float, dy: float, seed: int
) -> None:
    rng = np.random.default_rng(seed)
    corners = [(0.0, 0.0), (30.0, 0.0)]
    bodies = [body(block(x, y, 0, 20, 20, 10), f"b{i}") for i, (x, y) in enumerate(corners)]
    lines = [
        [
            [x + 2.0, y + float(rng.uniform(2.0, 18.0)), 0.2 + 0.2 * float(rng.integers(0, 40))],
            [x + 12.0, y + float(rng.uniform(2.0, 18.0)), 0.2 + 0.2 * float(rng.integers(0, 40))],
        ]
        for x, y in corners
        for _ in range(4)
    ]
    tp = concat(*(path(line) for line in lines))
    shifted = dataclasses.replace(tp, pos=tp.pos + np.array([dx, dy, 0.0]))
    moved = [b.with_transform(b.transform.translated((dx, dy, 0.0))) for b in bodies]
    before, after = part_masses(tp, bodies), part_masses(shifted, moved)
    for old, new in zip(before, after, strict=True):
        assert old is not None
        assert new is not None
        assert new.volume_mm3 == pytest.approx(old.volume_mm3, rel=1e-9)
        assert new.center_mm == pytest.approx(old.center_mm + np.array([dx, dy, 0.0]), abs=1e-6)
    total_before, total_after = total_mass(before), total_mass(after)
    assert total_before is not None
    assert total_after is not None
    assert total_after.center_mm == pytest.approx(
        total_before.center_mm + np.array([dx, dy, 0.0]), abs=1e-6
    )


@given(
    st.lists(
        st.tuples(st.floats(0.1, 1000.0), st.tuples(*[st.floats(-100.0, 300.0)] * 3)),
        min_size=1,
        max_size=8,
    ),
    st.floats(0.1, 20.0),
)
def test_scaling_every_volume_does_not_move_the_centre(
    parts: list[tuple[float, tuple[float, float, float]]], k: float
) -> None:
    masses = [Mass(v, np.array(c)) for v, c in parts]
    scaled = [Mass(v * k, np.array(c)) for v, c in parts]
    a, b = total_mass(masses), total_mass(scaled)
    assert a is not None
    assert b is not None
    assert b.center_mm == pytest.approx(a.center_mm, rel=1e-9, abs=1e-9)
    assert b.volume_mm3 == pytest.approx(a.volume_mm3 * k, rel=1e-9)
    weighted = sum(v * np.array(c) for v, c in parts) / sum(v for v, _ in parts)
    assert a.center_mm == pytest.approx(weighted, rel=1e-9, abs=1e-9)


# --------------------------------------------------------------------------------- slow
@pytest.mark.slow
def test_a_curved_part_next_to_a_flat_one_gets_every_printed_move(models_dir: Path) -> None:
    from anticline.model.anchors import toggle_anchor_face
    from anticline.ui.startup import load_dev_models

    bodies, problems = load_dev_models(models_dir)
    assert not problems
    cube, roof = bodies
    triangle = int(np.flatnonzero(roof.face_ids == 2)[0])
    anchored = toggle_anchor_face(roof, triangle)
    sparse = dataclasses.replace(SliceSettings(), sparse_infill_density_pct=15.0)
    tp = slice_plate(Plate(bodies=(cube, anchored)), sparse).toolpath
    owner = part_of_moves(tp, [cube, anchored])
    printed = tp.extruding & ~np.isin(tp.feature[1:], [int(f) for f in REMOVED])
    assert printed.any()
    assert (owner[printed] != NOT_PART).all()
    assert set(owner[printed].tolist()) == {0, 1}
    masses = part_masses(tp, [cube, anchored])
    assert all(m is not None for m in masses)
    total = total_mass(masses)
    assert total is not None
    assert total.volume_mm3 == pytest.approx(float(tp.segment_volumes()[printed].sum()), rel=1e-12)
    for m, b in zip(masses, (cube, anchored), strict=True):
        assert m is not None
        lo, hi = b.world_bounds()
        assert (m.center_mm >= lo - 0.5).all()
        assert (m.center_mm <= hi + 0.5).all()
