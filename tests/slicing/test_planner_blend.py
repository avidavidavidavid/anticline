"""Tests for the non-planar (S15) behaviour of ``slice_plate`` (PLAN S15, ADR-0010)."""

from __future__ import annotations

import dataclasses
import itertools
import math

import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.anchors import toggle_anchor_face
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import drop_to_plate, set_rotation
from anticline.model.project import Plate
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.sim.collision import check_print
from anticline.slicing import extension
from anticline.slicing.field import PlanarField
from anticline.slicing.planner import SliceError, SliceResult, SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath

ROOF_FACE = 2
SLOPE_LIMIT_DEG = 11.5
FLAT_LAYERS = 13
"""Roof alone: first layer + 13 flat + 11 curved = 25 (PLAN S15 exit check)."""
CURVED_LAYERS = 11

F64 = np.ndarray


# ------------------------------------------------------------------ helpers


def _anchor_roof(roof: Body) -> Body:
    """The roof with its sloped top face (face id 2) marked as the anchor."""
    return toggle_anchor_face(roof, int(np.flatnonzero(roof.face_ids == ROOF_FACE)[0]))


def _slice(
    *bodies: Body, settings: SliceSettings | None = None, limit: float | None = SLOPE_LIMIT_DEG
) -> SliceResult:
    return slice_plate(
        Plate(bodies=tuple(bodies)), settings or SliceSettings(), slope_limit_deg=limit
    )


def _extrusion_rows(path: Toolpath) -> np.ndarray:
    """Indices of rows that end an extruding move."""
    return np.flatnonzero(path.feature != Feature.TRAVEL)


def _anchor_plane(body: Body) -> tuple[F64, F64]:
    """(point, normal) of the plane through the body's anchor triangles, from the mesh."""
    tri = body.world_vertices()[body.mesh.faces[body.anchor_mask()]]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normal = normals.sum(axis=0)
    normal /= np.linalg.norm(normal)
    return tri[0, 0], normal


def _plane_z(point: F64, normal: F64, xy: F64) -> F64:
    out: F64 = (
        point[2]
        - (normal[0] * (xy[:, 0] - point[0]) + normal[1] * (xy[:, 1] - point[1])) / normal[2]
    )
    return out


def _quad(x0: float, x1: float, y0: float, y1: float, z: float) -> Body:
    """A free anchor surface: a flat rectangle at height z."""
    vertices = np.array([[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]], dtype=np.float64)
    faces = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32)
    return body_from_mesh(
        "quad", "free anchor", TriMesh(vertices, faces), kind=BodyKind.SURFACE, role=Role.ANCHOR
    )


def _hollow_block(centre_xy: tuple[float, float]) -> Body:
    """A 10 mm block with an almost-full-width internal cavity whose floor is the anchor.

    The cavity floor (z = 3, facing up) covers the part's footprint to within the
    coverage tolerance, yet material sits above it (the ceiling at z = 7..10).
    """

    def box(half: float, z0: float, z1: float, offset: int, flip: bool) -> tuple[F64, F64]:
        v = np.array(
            [[x, y, z] for z in (z0, z1) for y in (-half, half) for x in (-half, half)],
            dtype=np.float64,
        )
        f = np.array(
            [[0, 2, 3], [0, 3, 1], [4, 5, 7], [4, 7, 6], [0, 1, 5], [0, 5, 4],
             [2, 6, 7], [2, 7, 3], [0, 4, 6], [0, 6, 2], [1, 3, 7], [1, 7, 5]],
            dtype=np.int32,
        )  # fmt: skip
        if flip:
            f = f[:, ::-1]
        return v, f + offset

    outer_v, outer_f = box(5.0, 0.0, 10.0, 0, False)
    inner_v, inner_f = box(4.99, 3.0, 7.0, 8, True)
    vertices = np.vstack([outer_v, inner_v])
    vertices[:, 0] += centre_xy[0]
    vertices[:, 1] += centre_xy[1]
    faces = np.vstack([outer_f, inner_f]).astype(np.int32)
    body = body_from_mesh("hollow", "hollow block", TriMesh(vertices, faces))
    floor = np.flatnonzero((vertices[faces][:, :, 2] == 3.0).all(axis=1))
    assert len(floor) == 2
    return dataclasses.replace(body, anchor_triangles=frozenset(int(i) for i in floor))


# ------------------------------------------------------------------ fixtures


@pytest.fixture(scope="module")
def a1_mini() -> MachineConfig:
    return builtin_machine_configs()["bambu_a1_mini"]


@pytest.fixture(scope="module")
def cube(dev_bodies: tuple[Body, Body]) -> Body:
    return dev_bodies[0]


@pytest.fixture(scope="module")
def roof(dev_bodies: tuple[Body, Body]) -> Body:
    return _anchor_roof(dev_bodies[1])


@pytest.fixture(scope="module")
def roof_result(roof: Body) -> SliceResult:
    """The anchored roof alone, sliced once."""
    return _slice(roof)


@pytest.fixture(scope="module")
def both_result(cube: Body, roof: Body) -> SliceResult:
    """The cube and the anchored roof on one plate, sliced once."""
    return _slice(cube, roof)


@pytest.fixture(scope="module")
def cube_result(cube: Body) -> SliceResult:
    return _slice(cube)


# ------------------------------------------------------------------ S15 exit check: roof alone


def test_roof_layer_count_is_first_plus_flat_plus_curved(roof_result: SliceResult) -> None:
    assert roof_result.layer_count == 1 + FLAT_LAYERS + CURVED_LAYERS == 25


def test_roof_bead_heights_lie_between_tmin_and_h(roof_result: SliceResult) -> None:
    path = roof_result.toolpath
    heights = path.height[_extrusion_rows(path)].astype(np.float64)
    assert heights.min() >= 0.12 - 1e-6
    assert heights.max() <= 0.2 + 1e-6
    assert heights.min() == pytest.approx(0.12, abs=0.01)
    assert heights.max() == pytest.approx(0.2, abs=1e-6)


def test_roof_last_layer_lies_on_the_anchor_plane(roof: Body, roof_result: SliceResult) -> None:
    path = roof_result.toolpath
    point, normal = _anchor_plane(roof)
    last = np.nanmax(path.layer)
    rows = np.flatnonzero((path.feature != Feature.TRAVEL) & (path.layer == last))
    assert len(rows) > 100
    expected = _plane_z(point, normal, path.pos[rows, :2])
    assert path.pos[rows, 2] == pytest.approx(expected, abs=0.01)
    # The anchor tilts 0.875 mm over 10 mm in y: the layer is not flat.
    assert np.ptp(path.pos[rows, 2]) > 0.5


def test_roof_flat_layers_are_planar_below_the_blend(roof_result: SliceResult) -> None:
    """Layers 0..13 are flat, at 0.2, 0.4 ... 2.8 mm."""
    path = roof_result.toolpath
    rows = _extrusion_rows(path)
    labels = path.layer[rows]
    for k in range(FLAT_LAYERS + 1):
        z = path.pos[rows[labels == k], 2]
        assert len(z) > 0, k
        assert z == pytest.approx(0.2 * (k + 1), abs=1e-6), k
    curved = path.pos[rows[labels > FLAT_LAYERS], 2]
    assert curved.min() > 2.8 - 1e-6


def test_roof_curved_layers_tilt_more_with_each_layer(roof_result: SliceResult) -> None:
    """The blend goes from flat (z0) to the 5 deg anchor: each layer tilts more than the last."""
    path = roof_result.toolpath
    rows = _extrusion_rows(path)
    labels = path.layer[rows]
    spans = [
        float(np.ptp(path.pos[rows[labels == k], 2]))
        for k in range(FLAT_LAYERS + 1, FLAT_LAYERS + 1 + CURVED_LAYERS)
    ]
    assert spans[0] > 0.01
    assert all(b > a for a, b in itertools.pairwise(spans))
    # The last layer is the anchor: 0.875 mm over its 10 mm in y (less the wall inset).
    assert spans[-1] == pytest.approx(0.875, abs=0.1)


def test_roof_deposited_volume_matches_the_part(roof_result: SliceResult) -> None:
    assert roof_result.part_volume_mm3 > 0.0
    assert roof_result.toolpath.deposited_volume() == pytest.approx(
        roof_result.part_volume_mm3, rel=0.05
    )


def test_roof_solid_infill_runs_along_the_contours(roof_result: SliceResult) -> None:
    """For the roof (sloping in y) fill lines on curved layers are parallel to X."""
    path = roof_result.toolpath
    rows = np.arange(1, len(path))
    continuing = (
        (path.feature[rows] == Feature.SOLID_INFILL)
        & (path.feature[rows - 1] == Feature.SOLID_INFILL)
        & (path.layer[rows] > FLAT_LAYERS)
    )
    picked = rows[continuing]
    assert len(picked) > 100
    dy = path.pos[picked, 1] - path.pos[picked - 1, 1]
    assert np.abs(dy).max() < 1e-9
    dx = path.pos[picked, 0] - path.pos[picked - 1, 0]
    assert np.abs(dx).max() > 0.1


def test_flat_layers_fill_runs_at_45_degrees(roof_result: SliceResult) -> None:
    """The flat layers still turn their fill diagonally (not along the contours)."""
    path = roof_result.toolpath
    rows = np.flatnonzero(
        (path.feature == Feature.SOLID_INFILL) & (path.layer >= 1) & (path.layer <= FLAT_LAYERS)
    )
    assert len(rows) > 0
    delta = path.pos[rows, :2] - path.pos[rows - 1, :2]
    assert np.abs(np.abs(delta[:, 0]) - np.abs(delta[:, 1])).max() < 1e-6


def test_roof_extrusion_is_never_steeper_than_the_limit(roof_result: SliceResult) -> None:
    path = roof_result.toolpath
    moves = np.flatnonzero(path.extruding)
    delta = path.pos[moves + 1] - path.pos[moves]
    run = np.hypot(delta[:, 0], delta[:, 1])
    rise = np.abs(delta[:, 2])
    steep = rise > 1e-6
    assert (run[steep] > 0).all()
    slope = np.degrees(np.arctan2(rise, np.maximum(run, 1e-12)))
    assert slope.max() <= SLOPE_LIMIT_DEG
    # The roof is 5 deg; a chord on it can't be much steeper.
    assert slope.max() == pytest.approx(math.degrees(math.atan(0.875 / 10.0)), abs=0.5)


def test_roof_passes_the_collision_check(roof_result: SliceResult, a1_mini: MachineConfig) -> None:
    report = check_print(roof_result.toolpath, a1_mini)
    assert report.ok, report.violations[:3]


def test_roof_layer_labels_do_not_decrease(roof_result: SliceResult) -> None:
    labels = roof_result.toolpath.layer
    assert not np.isnan(labels).any()
    assert (np.diff(labels) >= 0).all()
    assert labels.max() == roof_result.layer_count - 1


# ------------------------------------------------------------------ settings


def test_larger_min_blend_height_gives_more_roof_layers(
    roof: Body, roof_result: SliceResult
) -> None:
    """A 4 mm minimum blend starts lower (fewer flat layers) and bends over more layers."""

    def curved_layers(result: SliceResult) -> int:
        path = result.toolpath
        rows = _extrusion_rows(path)
        labels = path.layer[rows]
        return sum(1 for k in np.unique(labels) if np.ptp(path.pos[rows[labels == k], 2]) > 1e-6)

    deeper = _slice(roof, settings=SliceSettings(min_blend_height_mm=4.0))
    assert curved_layers(deeper) > curved_layers(roof_result) == CURVED_LAYERS
    path = deeper.toolpath
    rows = _extrusion_rows(path)
    heights = path.height[rows].astype(np.float64)
    assert heights.min() >= 0.12 - 1e-6
    assert heights.max() <= 0.2 + 1e-6
    # The blend is at least 4 mm tall: the first curved layer sits at or below 5 - 4 mm.
    assert path.pos[rows, 2].min() < 5.0
    assert path.deposited_volume() == pytest.approx(deeper.part_volume_mm3, rel=0.05)


def test_from_values_reads_the_non_planar_settings() -> None:
    values = {key: BUILTIN_CATALOG[key].default for key in BUILTIN_CATALOG}
    built = SliceSettings.from_values(values)
    assert built.min_layer_ratio == pytest.approx(0.6)
    assert built.min_blend_height_mm == pytest.approx(0.0)
    assert built.chord_length_mm == pytest.approx(1.0)
    assert built.min_layer_mm == pytest.approx(0.12, abs=1e-9)


def test_from_values_picks_up_changed_values() -> None:
    values: dict[str, object] = {key: BUILTIN_CATALOG[key].default for key in BUILTIN_CATALOG}
    values.update(min_layer_ratio=0.5, min_blend_height_mm=4.0, chord_length_mm=0.5)
    built = SliceSettings.from_values(values)
    assert built.min_layer_ratio == pytest.approx(0.5)
    assert built.min_blend_height_mm == pytest.approx(4.0)
    assert built.chord_length_mm == pytest.approx(0.5)
    assert built.min_layer_mm == pytest.approx(0.1, abs=1e-9)


def test_from_values_rejects_a_non_number() -> None:
    values: dict[str, object] = {key: BUILTIN_CATALOG[key].default for key in BUILTIN_CATALOG}
    values["chord_length_mm"] = "long"
    with pytest.raises(TypeError):
        SliceSettings.from_values(values)


# ------------------------------------------------------------------ cube + roof


def test_cube_beside_a_roof_keeps_planar_layers(both_result: SliceResult) -> None:
    path = both_result.toolpath
    rows = _extrusion_rows(path)
    cube_rows = rows[path.pos[rows, 0] < 90.0]
    assert len(cube_rows) > 0
    grid = path.pos[cube_rows, 2] / 0.2
    assert grid == pytest.approx(np.round(grid), abs=1e-4)
    # Each layer of the cube is level.
    for label in np.unique(path.layer[cube_rows]):
        z = path.pos[cube_rows[path.layer[cube_rows] == label], 2]
        assert np.ptp(z) < 1e-6


def test_cube_plus_roof_layers_at_one_height_share_a_label(
    both_result: SliceResult, roof_result: SliceResult, cube_result: SliceResult
) -> None:
    """Flat layers of both parts at the same height are one print layer.

    Review finding 1 (2026-12-06): with a label per part group, the second part's
    first layer was treated as layer 2 by the post-processor (full acceleration,
    fan on, outside the levelling box). Now the count is less than the sum, and
    every first-layer row of both parts has label 0.
    """
    total = roof_result.layer_count + cube_result.layer_count
    assert both_result.layer_count < total
    path = both_result.toolpath
    labels = path.layer
    assert len(np.unique(labels)) <= both_result.layer_count
    extruding = np.concatenate([[False], path.extruding])
    first = extruding & (path.pos[:, 2] <= path.pos[extruding, 2].min() + 1e-6)
    assert set(np.unique(labels[first]).tolist()) == {0.0}
    # Both parts print in that first layer (they sit apart in X).
    assert np.ptp(path.pos[first, 0]) > 20.0


def test_cube_plus_roof_labels_never_decrease(both_result: SliceResult) -> None:
    labels = both_result.toolpath.layer
    assert not np.isnan(labels).any()
    assert (np.diff(labels) >= 0).all()


@pytest.mark.slow
def test_cube_plus_roof_volume_and_collisions(
    both_result: SliceResult, a1_mini: MachineConfig
) -> None:
    assert both_result.toolpath.deposited_volume() == pytest.approx(
        both_result.part_volume_mm3, rel=0.05
    )
    report = check_print(both_result.toolpath, a1_mini)
    assert report.ok, report.violations[:3]


def test_cube_plus_roof_roof_part_still_follows_its_anchor(
    roof: Body, both_result: SliceResult
) -> None:
    path = both_result.toolpath
    point, normal = _anchor_plane(roof)
    rows = _extrusion_rows(path)
    roof_rows = rows[path.pos[rows, 0] > 100.0]
    top = roof_rows[path.layer[roof_rows] == path.layer[roof_rows].max()]
    expected = _plane_z(point, normal, path.pos[top, :2])
    assert path.pos[top, 2] == pytest.approx(expected, abs=0.01)


# ------------------------------------------------------------------ no anchors: as before


def test_plate_without_anchors_uses_the_planar_field(cube: Body, cube_result: SliceResult) -> None:
    settings = SliceSettings()
    expected = PlanarField(settings.layer_height_mm, settings.initial_layer_height_mm).layers(10.0)
    assert cube_result.layer_count == len(expected) == 50
    assert cube_result.part_volume_mm3 == pytest.approx(cube.volume_mm3(), rel=1e-6)


def test_slope_limit_does_not_change_a_plate_without_anchors(
    cube: Body, cube_result: SliceResult
) -> None:
    other = _slice(cube, limit=None)
    assert other.layer_count == cube_result.layer_count
    assert np.array_equal(other.toolpath.pos, cube_result.toolpath.pos)
    assert np.array_equal(other.toolpath.height, cube_result.toolpath.height)


def test_cube_layers_are_all_flat(cube_result: SliceResult) -> None:
    path = cube_result.toolpath
    rows = _extrusion_rows(path)
    for label in np.unique(path.layer[rows]):
        assert np.ptp(path.pos[rows[path.layer[rows] == label], 2]) < 1e-9


def test_free_anchor_outside_every_part_is_ignored(cube: Body, cube_result: SliceResult) -> None:
    result = _slice(cube, _quad(150.0, 170.0, 80.0, 100.0, 3.0))
    assert result.layer_count == cube_result.layer_count
    assert np.array_equal(result.toolpath.pos, cube_result.toolpath.pos)


# ------------------------------------------------------------------ errors


def test_a_folding_anchor_is_refused(roof: Body) -> None:
    folded = drop_to_plate(set_rotation(roof, (180.0, 0.0, 0.0)))
    assert folded.world_bounds()[0][2] == pytest.approx(0.0, abs=1e-9)
    with pytest.raises(SliceError, match="folds back"):
        _slice(folded, limit=None)
    with pytest.raises(SliceError, match="steeper"):
        _slice(folded)


def test_a_steep_anchor_is_refused_with_the_limit_in_the_message(roof: Body) -> None:
    with pytest.raises(SliceError, match="steeper") as info:
        _slice(roof, limit=3.0)
    assert "3" in str(info.value)


def test_two_parts_with_anchor_faces_each_get_their_own_blend(cube: Body, roof: Body) -> None:
    """Several anchored parts: each blends into its own anchor (S16 step 1)."""
    second = dataclasses.replace(cube, id="second", name="second anchored cube")
    second = toggle_anchor_face(second, int(np.flatnonzero(second.face_ids == 1)[0]))
    toolpath = _slice(second, roof).toolpath
    printing = toolpath.feature != Feature.TRAVEL
    on_cube = printing & (toolpath.pos[:, 0] < 70.0)
    on_roof = printing & (toolpath.pos[:, 0] > 105.0)
    assert toolpath.pos[on_cube, 2].max() == pytest.approx(10.0, abs=1e-9)
    # The outer wall runs half a line width inside the high edge: 5 - 0.21 * tan 5 deg.
    assert toolpath.pos[on_roof, 2].max() == pytest.approx(5.0, abs=0.03)
    assert np.all(np.diff(toolpath.layer[~np.isnan(toolpath.layer)]) >= 0)


def test_a_flat_top_face_anchor_slices_and_ends_on_the_top(cube: Body) -> None:
    """The cube's flat top as anchor: a valid, flat blend that ends exactly on the top.

    Regression: the first footprint used to be taken at the anchor's own height,
    which is empty for a top face ("the part has no footprint to blend over").
    """
    top = toggle_anchor_face(cube, int(np.flatnonzero(cube.face_ids == 1)[0]))
    toolpath = _slice(top).toolpath
    printing = toolpath.feature != Feature.TRAVEL
    assert toolpath.pos[printing, 2].max() == pytest.approx(10.0, abs=1e-9)
    heights = toolpath.height[printing]
    assert heights.min() >= 0.12 - 1e-6
    assert heights.max() <= 0.2 + 1e-6


def test_a_free_anchor_surface_through_a_part_shapes_it(cube: Body) -> None:
    """S16: a free anchor surface through a part: a layer lands on it, then flat again."""
    # The cube spans x 55..65, y 85..95; the flat quad crosses it at z = 3.
    toolpath = _slice(cube, _quad(50.0, 70.0, 80.0, 100.0, 3.0)).toolpath
    printing = toolpath.feature != Feature.TRAVEL
    z = toolpath.pos[printing, 2]
    assert np.isclose(z, 3.0, rtol=0.0, atol=1e-9).any()
    assert z.max() == pytest.approx(10.0, abs=1e-6)
    heights = toolpath.height[printing]
    assert heights.min() >= 0.12 - 1e-6
    assert heights.max() <= 0.2 + 1e-6


def test_material_above_an_anchor_face_blends_back_to_flat() -> None:
    """S16: material above an anchor (the cavity's ceiling) gets a zone above it."""
    hollow = _hollow_block((60.0, 90.0))
    toolpath = _slice(hollow).toolpath
    printing = toolpath.feature != Feature.TRAVEL
    assert toolpath.pos[printing, 2].max() == pytest.approx(10.0, abs=1e-6)


def test_an_anchor_too_close_to_the_bed_is_refused(roof: Body) -> None:
    squashed = drop_to_plate(
        dataclasses.replace(roof, transform=roof.transform.with_scale((1.0, 1.0, 0.1)))
    )
    with pytest.raises(SliceError, match="too close to the bed"):
        _slice(squashed)


def test_a_partial_anchor_is_extended_across_the_part(cube: Body) -> None:
    """ADR-0011: the pocket floor (face 8) covers a quarter of the cube; it slices.

    The flat floor is continued across the whole cube, so one layer lands exactly
    at the floor's height everywhere.
    """
    pocket = toggle_anchor_face(cube, int(np.flatnonzero(cube.face_ids == 8)[0]))
    floor = float(pocket.world_vertices()[pocket.mesh.faces[pocket.face_ids == 8]][:, :, 2].max())
    toolpath = _slice(pocket).toolpath
    printing = toolpath.feature != Feature.TRAVEL
    assert np.isclose(toolpath.pos[printing, 2], floor, rtol=0.0, atol=1e-9).any()
    heights = toolpath.height[printing]
    assert heights.min() >= 0.12 - 1e-6
    assert heights.max() <= 0.2 + 1e-6


@pytest.mark.parametrize("rotation", [(3.0, 2.0, 0.0), (8.0, 5.0, 0.0), (0.0, 10.0, 30.0)])
def test_a_tilted_cube_with_its_top_as_anchor_slices(
    cube: Body, rotation: tuple[float, float, float], a1_mini: MachineConfig
) -> None:
    """The owner's case (2026-12-05): a slightly tilted cube, its L-shaped top as anchor.

    Its shadow is wider than the top face and the corner notch isn't covered; the
    anchor is extended (ADR-0011). Every layer stays in [t_min, h], the top layer
    lies on the tilted top face, and the export gate passes.
    """
    tilted = drop_to_plate(set_rotation(cube, rotation))
    top = toggle_anchor_face(tilted, int(np.flatnonzero(tilted.face_ids == 1)[0]))
    toolpath = _slice(top).toolpath
    printing = toolpath.feature != Feature.TRAVEL
    heights = toolpath.height[printing]
    assert heights.min() >= 0.12 - 1e-6
    assert heights.max() <= 0.2 + 1e-6
    face = top.world_vertices()[top.mesh.faces[top.face_ids == 1]]
    normal = np.cross(face[0, 1] - face[0, 0], face[0, 2] - face[0, 0])
    last = printing & (toolpath.layer == np.nanmax(toolpath.layer))
    on_plane = (toolpath.pos[last] - face[0, 0]) @ normal / np.linalg.norm(normal)
    assert np.abs(on_plane).max() < 0.01
    assert check_print(toolpath, a1_mini).ok


def test_nothing_to_print_is_refused() -> None:
    with pytest.raises(SliceError, match="nothing to print"):
        _slice()


# ------------------------------------------------------------------ jagged picks (ADR-0011)


def _rounded_slab(seed: int) -> tuple[Body, int]:
    """A 24 mm slab with a 3 mm rounded top edge, as an irregular mesh without face ids.

    The top tilts 3 degrees along y. Its rim is a quarter circle, finely and unevenly
    triangulated (the vertices of the grid are jittered), as on a scanned or
    sculpted STL. Walls and base are plain. Returns (body, a triangle on the flat top).
    """
    width, radius, z0, tilt = 24.0, 3.0, 6.0, math.tan(math.radians(3.0))
    rng = np.random.default_rng(seed)

    def axis() -> F64:
        """Grid lines: random ones across each rim, a few across the middle."""
        rim = np.concatenate([[0.0], np.sort(rng.uniform(0.0, radius, 12)), [radius]])
        middle = np.linspace(radius, width - radius, 5)[1:-1]
        return np.concatenate([rim, middle, width - rim[::-1][1:]])

    xs, ys = axis(), axis()
    nx, ny = len(xs), len(ys)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    for i in range(1, nx - 1):
        for j in range(1, ny - 1):  # jitter inner vertices only; the rim stays on the outline
            gx[i, j] += rng.uniform(-1.0, 1.0) * 0.35 * min(xs[i] - xs[i - 1], xs[i + 1] - xs[i])
            gy[i, j] += rng.uniform(-1.0, 1.0) * 0.35 * min(ys[j] - ys[j - 1], ys[j + 1] - ys[j])
    out_x = np.maximum(np.maximum(radius - gx, gx - (width - radius)), 0.0)
    out_y = np.maximum(np.maximum(radius - gy, gy - (width - radius)), 0.0)
    reach = np.minimum(np.hypot(out_x, out_y), radius)  # distance into the rim, mm
    gz = z0 - radius + np.sqrt(radius**2 - reach**2) + tilt * gy
    top = np.column_stack([gx.ravel(), gy.ravel(), gz.ravel()])

    def vertex(i: int, j: int) -> int:
        return i * ny + j

    faces: list[list[int]] = []
    for i in range(nx - 1):
        for j in range(ny - 1):
            a, b, c, d = vertex(i, j), vertex(i + 1, j), vertex(i + 1, j + 1), vertex(i, j + 1)
            faces += [[a, b, c], [a, c, d]] if rng.random() < 0.5 else [[a, b, d], [b, c, d]]
    n_top = len(faces)
    ring = (
        [vertex(i, 0) for i in range(nx - 1)]
        + [vertex(nx - 1, j) for j in range(ny - 1)]
        + [vertex(i, ny - 1) for i in range(nx - 1, 0, -1)]
        + [vertex(0, j) for j in range(ny - 1, 0, -1)]
    )
    foot = top[ring].copy()
    foot[:, 2] = 0.0
    centre = np.array([[width / 2, width / 2, 0.0]])
    vertices = np.vstack([top, foot, centre])
    first_foot, hub, n = len(top), len(top) + len(ring), len(ring)
    for k in range(n):
        a, b = ring[k], ring[(k + 1) % n]
        a2, b2 = first_foot + k, first_foot + (k + 1) % n
        faces += [[a, a2, b2], [a, b2, b], [hub, b2, a2]]  # wall, wall, base
    mesh = TriMesh(vertices, np.array(faces, dtype=np.int32))
    body = body_from_mesh("slab", "rounded slab", mesh)
    centroids = vertices[mesh.faces[:n_top]].mean(axis=1)
    seed_tri = int(np.argmin(np.hypot(centroids[:, 0] - 12.0, centroids[:, 1] - 12.0)))
    return body, seed_tri


def test_jagged_grown_pick_slices_but_would_fail_without_the_extra_height_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression (Benchy cabin roof, 2026-12-27): specks in a jagged pick's edge.

    The grown pick ends partway round the rounded rim. The extension fills the notches
    of its edge with microscopic triangles of any slope; they must not refuse the slice.
    Without the filter (``EXTRA_HEIGHT_MM`` = 0) the very same slice is refused, which
    shows that the mesh reproduces the bug.
    """
    body, seed_tri = _rounded_slab(0)
    body = toggle_anchor_face(body, seed_tri, max_slope_deg=SLOPE_LIMIT_DEG)
    assert 50 < len(body.anchor_triangles) < len(body.mesh.faces) // 2  # the top, not the rim
    settings = SliceSettings(layer_height_mm=0.4, initial_layer_height_mm=0.4)
    result = _slice(body, settings=settings)
    assert result.layer_count > 10
    with monkeypatch.context() as patch:
        patch.setattr(extension, "EXTRA_HEIGHT_MM", 0.0)
        with pytest.raises(SliceError, match="beside the anchor"):
            _slice(body, settings=settings)


def _box_part(height: float) -> Body:
    """A 20 x 20 mm box part, ``height`` mm tall, with no anchor."""
    vertices = np.array(
        [[x, y, z] for z in (0.0, height) for y in (0.0, 20.0) for x in (0.0, 20.0)],
        dtype=np.float64,
    )
    faces = np.array(
        [[0, 2, 3], [0, 3, 1], [4, 5, 7], [4, 7, 6], [0, 1, 5], [0, 5, 4],
         [2, 6, 7], [2, 7, 3], [0, 4, 6], [0, 6, 2], [1, 3, 7], [1, 7, 5]],
        dtype=np.int32,
    )  # fmt: skip
    return body_from_mesh("box", "box", TriMesh(vertices, faces))


def _stepped_anchor(gap: float, low: float, high: float) -> Body:
    """A free anchor of two flat rectangles, ``gap`` mm apart, at ``low`` (left) and ``high``."""
    mid = 10.0
    vertices = np.array(
        [[2, 2, low], [mid - gap / 2, 2, low], [mid - gap / 2, 18, low], [2, 18, low],
         [mid + gap / 2, 2, high], [18, 2, high], [18, 18, high], [mid + gap / 2, 18, high]],
        dtype=np.float64,
    )  # fmt: skip
    faces = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=np.int32)
    return body_from_mesh(
        "step", "stepped anchor", TriMesh(vertices, faces), kind=BodyKind.SURFACE, role=Role.ANCHOR
    )


def test_a_really_steep_extension_is_still_refused() -> None:
    """Two flat rectangles 5 mm apart in height with a 0.5 mm gap: the gap is a 84 degree step."""
    settings = SliceSettings(layer_height_mm=0.4, initial_layer_height_mm=0.4)
    with pytest.raises(SliceError, match="beside the anchor") as info:
        _slice(_box_part(60.0), _stepped_anchor(0.5, 20.0, 25.0), settings=settings)
    message = str(info.value)
    assert "steeper than 11.5 deg" in message
    assert "rest of the part" in message
