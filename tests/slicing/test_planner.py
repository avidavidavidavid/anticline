"""Tests for ``anticline.slicing.planner``: the S7 exit invariants and the planner rules."""

from __future__ import annotations

import dataclasses
from functools import cache
from pathlib import Path

import numpy as np
import pytest
import trimesh
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh, tessellate_step
from anticline.model.body import Body, Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate
from anticline.settings import BUILTIN_CATALOG
from anticline.slicing.field import PlanarField
from anticline.slicing.geometry import Solid
from anticline.slicing.planner import (
    SliceError,
    SliceResult,
    SliceSettings,
    off_bed_reason,
    printable_bodies,
    slice_plate,
)
from anticline.toolpath.ir import Feature, Toolpath, bead_area
from anticline.toolpath.safety import EDGE_TOLERANCE_MM

# A1 mini build volume: 180 x 180 x 180 mm (machine config builtin).
BUILD_MM = 180.0
CASES = ["cube", "roof", "both"]


def plate_for(case: str, cube: Body, roof: Body) -> Plate:
    """The plate for a case name."""
    bodies = {"cube": (cube,), "roof": (roof,), "both": (cube, roof)}[case]
    return Plate(bodies=bodies)


@pytest.fixture(scope="module")
def sliced(dev_bodies: tuple[Body, Body]) -> dict[str, tuple[Plate, SliceResult]]:
    """Each case sliced once with default settings."""
    out: dict[str, tuple[Plate, SliceResult]] = {}
    for case in CASES:
        plate = plate_for(case, *dev_bodies)
        out[case] = (plate, slice_plate(plate, SliceSettings()))
    return out


def inside_polygons(
    points: NDArray[np.float64], polygons: list[NDArray[np.float64]]
) -> NDArray[np.bool_]:
    """Even-odd point-in-polygons test for (m, 2) points."""
    inside = np.zeros(len(points), dtype=bool)
    for poly in polygons:
        a = poly
        b = np.roll(poly, -1, axis=0)
        for p in range(len(points)):
            x, y = points[p]
            crosses = (a[:, 1] > y) != (b[:, 1] > y)
            with np.errstate(divide="ignore", invalid="ignore"):
                xi = a[:, 0] + (y - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1])
            if np.count_nonzero(crosses & (x < xi)) % 2 == 1:
                inside[p] = not inside[p]
    return inside


def extruding_moves(path: Toolpath) -> NDArray[np.bool_]:
    """Mask (N-1,) of moves that extrude."""
    return path.extruding


# --- S7 exit invariants -----------------------------------------------------------------


@pytest.mark.parametrize("case", CASES)
def test_deposited_volume_within_five_percent(
    case: str, sliced: dict[str, tuple[Plate, SliceResult]]
) -> None:
    """Deposited volume is within +-5 % of the part volume."""
    _plate, result = sliced[case]
    assert result.part_volume_mm3 > 0
    ratio = result.toolpath.deposited_volume() / result.part_volume_mm3
    assert ratio == pytest.approx(1.0, abs=0.05)


def test_part_volume_matches_bodies(sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """The reported part volume is the cube's 875 mm³ for the cube plate."""
    assert sliced["cube"][1].part_volume_mm3 == pytest.approx(875.0, abs=1e-3)


@pytest.mark.parametrize("case", CASES)
def test_no_extrusion_leaves_the_part(
    case: str, sliced: dict[str, tuple[Plate, SliceResult]]
) -> None:
    """Every extruding endpoint lies in the part's XY box and in its section at that layer."""
    plate, result = sliced[case]
    path = result.toolpath
    bodies = printable_bodies(plate)
    solid = Solid.from_bodies(bodies)
    lo = np.min([b.world_bounds()[0] for b in bodies], axis=0)
    hi = np.max([b.world_bounds()[1] for b in bodies], axis=0)
    mask = extruding_moves(path)
    ends = np.concatenate([path.pos[:-1][mask], path.pos[1:][mask]])
    labels = np.concatenate([path.layer[1:][mask], path.layer[1:][mask]])
    assert len(ends) > 0
    assert ends[:, 0].min() >= lo[0] - 0.01
    assert ends[:, 0].max() <= hi[0] + 0.01
    assert ends[:, 1].min() >= lo[1] - 0.01
    assert ends[:, 1].max() <= hi[1] + 0.01
    layers = PlanarField(0.2, 0.2).layers(float(hi[2]))
    for k in np.unique(labels).astype(int):
        polygons = solid.section(layers[k].section_z).offset(0.05).polygons()
        pts = ends[labels == k][:, :2]
        assert inside_polygons(pts, polygons).all(), f"layer {k} leaves the part"


@pytest.mark.parametrize("case", CASES)
def test_inside_build_volume(case: str, sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """Every vertex is inside the 180 mm A1 mini build volume."""
    pos = sliced[case][1].toolpath.pos
    assert pos.min() >= 0.0
    assert pos.max() <= BUILD_MM


@pytest.mark.parametrize("case", CASES)
def test_layer_labels_never_decrease(
    case: str, sliced: dict[str, tuple[Plate, SliceResult]]
) -> None:
    """Layer labels are monotone non-decreasing along the toolpath."""
    layer = sliced[case][1].toolpath.layer
    assert not np.isnan(layer).any()
    assert (np.diff(layer) >= 0).all()


@pytest.mark.parametrize("case", CASES)
def test_layer_count_and_top(case: str, sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """Layer count matches the field and the highest extrusion is at the part's top."""
    plate, result = sliced[case]
    top = max(float(b.world_bounds()[1][2]) for b in plate.bodies)
    assert result.layer_count == len(PlanarField(0.2, 0.2).layers(top))
    path = result.toolpath
    assert path.pos[:-1][path.extruding][:, 2].max() == pytest.approx(top, abs=1e-6)


@pytest.mark.parametrize("case", CASES)
def test_inner_walls_before_outer_wall(
    case: str, sliced: dict[str, tuple[Plate, SliceResult]]
) -> None:
    """Within a layer, an island's inner walls come before its outer wall."""
    path = sliced[case][1].toolpath
    feature = path.feature[1:]
    layer = path.layer[1:]
    for k in np.unique(layer):
        seq = feature[layer == k]
        seen_outer = False
        for f in seq:
            if f == Feature.OUTER_WALL:
                seen_outer = True
            elif f == Feature.SOLID_INFILL:
                seen_outer = False  # next island starts after the fill
            elif f == Feature.INNER_WALL:
                assert not seen_outer, f"inner wall after outer wall in layer {k}"


def test_walls_present_per_layer(sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """With the default two wall loops each layer of the cube has inner and outer walls."""
    path = sliced["cube"][1].toolpath
    for k in np.unique(path.layer[1:]):
        feats = set(path.feature[1:][path.layer[1:] == k].tolist())
        assert {Feature.INNER_WALL, Feature.OUTER_WALL, Feature.SOLID_INFILL} <= feats


def test_first_layer_width_and_speed(sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """First-layer extrusions use the initial width and the initial speed."""
    s = SliceSettings()
    path = sliced["cube"][1].toolpath
    mask = path.extruding & (path.layer[1:] == 0.0)
    assert mask.any()
    assert np.allclose(path.width[1:][mask], s.initial_layer_line_width_mm, atol=1e-6)
    assert np.allclose(path.feed[1:][mask], s.initial_layer_speed_mm_s, atol=1e-4)
    later = path.extruding & (path.layer[1:] > 0.0)
    assert np.allclose(path.width[1:][later], s.line_width_mm, atol=1e-6)


def test_feature_speeds_above_first_layer(sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """Above the first layer each feature uses its own configured speed (when not capped)."""
    s = SliceSettings()
    path = sliced["cube"][1].toolpath
    upper = path.layer[1:] > 0.0
    area = float(bead_area(s.line_width_mm, s.layer_height_mm))
    cap = s.max_volumetric_speed_mm3_s / area
    for feature, speed in (
        (Feature.OUTER_WALL, s.outer_wall_speed_mm_s),
        (Feature.INNER_WALL, s.inner_wall_speed_mm_s),
        (Feature.SOLID_INFILL, s.solid_infill_speed_mm_s),
    ):
        m = (path.feature[1:] == feature) & upper
        assert m.any()
        assert np.allclose(path.feed[1:][m], min(speed, cap), rtol=1e-4)


@pytest.mark.parametrize("case", CASES)
def test_feed_never_exceeds_volumetric_limit(
    case: str, sliced: dict[str, tuple[Plate, SliceResult]]
) -> None:
    """Feed times bead area never exceeds ``max_volumetric_speed``."""
    s = SliceSettings()
    path = sliced[case][1].toolpath
    m = path.extruding
    area = bead_area(path.width[1:][m], path.height[1:][m])
    flow = path.feed[1:][m].astype(np.float64) * area
    assert (flow <= s.max_volumetric_speed_mm3_s * (1 + 1e-4)).all()


def test_low_volumetric_limit_caps_feed(dev_bodies: tuple[Body, Body]) -> None:
    """A low volumetric limit lowers the feed to exactly limit / bead area."""
    s = dataclasses.replace(SliceSettings(), max_volumetric_speed_mm3_s=2.0)
    path = slice_plate(Plate(bodies=(dev_bodies[0],)), s).toolpath
    m = path.extruding
    area = bead_area(path.width[1:][m], path.height[1:][m])
    flow = path.feed[1:][m].astype(np.float64) * area
    assert np.allclose(flow, 2.0, rtol=1e-3)


@pytest.mark.parametrize("case", CASES)
def test_travels_lift_by_z_hop(case: str, sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """Layer changes and long travels run at least ``z_hop`` above the layer's top."""
    s = SliceSettings()
    path = sliced[case][1].toolpath
    travel = ~path.extruding
    xy = np.linalg.norm(np.diff(path.pos[:, :2], axis=0), axis=1)
    long_moves = np.flatnonzero(travel & (xy > s.retraction_min_travel_mm + 1e-6))
    assert len(long_moves) > 0
    for i in long_moves:
        k = round(float(path.layer[i + 1]))
        z_here = min(path.pos[i, 2], path.pos[i + 1, 2])
        assert z_here >= layer_top(path, k, s) + s.z_hop_mm - 1e-6


def layer_top(path: Toolpath, k: int, s: SliceSettings) -> float:
    """Top height of layer ``k``: the z of its extrusions."""
    m = path.extruding & (np.rint(path.layer[1:]).astype(int) == k)
    return float(path.pos[:-1][m][:, 2].max())


def test_layer_change_lifts(sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """The move that begins a new layer rises by ``z_hop`` above the new layer's height."""
    s = SliceSettings()
    path = sliced["cube"][1].toolpath
    changes = np.flatnonzero(np.diff(path.layer) > 0) + 1
    assert len(changes) > 5
    for i in changes:
        assert path.feature[i] == Feature.TRAVEL
        new_top = layer_top(path, round(float(path.layer[i])), s)
        assert path.pos[i, 2] == pytest.approx(new_top + s.z_hop_mm, abs=1e-6)


def test_short_level_hops_do_not_lift(sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """Short travels at the same height go straight, without lifting."""
    s = SliceSettings()
    path = sliced["cube"][1].toolpath
    xy = np.linalg.norm(np.diff(path.pos[:, :2], axis=0), axis=1)
    dz = np.diff(path.pos[:, 2])
    short = ~path.extruding & (xy > 1e-9) & (xy < s.retraction_min_travel_mm)
    assert short.any()
    assert np.allclose(dz[short], 0.0, atol=1e-9)


def test_first_move_arrives_from_above(sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """The first two vertices are a lifted point and the point below it."""
    s = SliceSettings()
    pos = sliced["cube"][1].toolpath.pos
    assert pos[0, :2] == pytest.approx(pos[1, :2], abs=1e-9)
    assert pos[0, 2] - pos[1, 2] == pytest.approx(s.z_hop_mm, abs=1e-9)


def test_fill_alternates_direction(sliced: dict[str, tuple[Plate, SliceResult]]) -> None:
    """Fill lines on consecutive layers are perpendicular (+-45 degrees)."""
    path = sliced["cube"][1].toolpath

    def mean_direction(k: int) -> float:
        m = (path.feature[1:] == Feature.SOLID_INFILL) & (path.layer[1:] == k)
        d = np.diff(path.pos[:, :2], axis=0)[m]
        angle = np.arctan2(d[:, 1], d[:, 0]) % np.pi
        return float(np.median(angle))

    assert mean_direction(2) == pytest.approx(np.pi / 4, abs=1e-3)
    assert mean_direction(3) == pytest.approx(3 * np.pi / 4, abs=1e-3)


def test_multiple_wall_loops_setting(dev_bodies: tuple[Body, Body]) -> None:
    """Three wall loops give two inner walls then one outer wall per layer, volume still right."""
    s = dataclasses.replace(SliceSettings(), wall_loops=3)
    result = slice_plate(Plate(bodies=(dev_bodies[0],)), s)
    path = result.toolpath
    feats = path.feature[1:]
    layer = path.layer[1:]
    seq = [int(f) for f in feats[(layer == 3) & (feats != Feature.TRAVEL)]]
    runs = [seq[0]]
    for f in seq[1:]:
        if f != runs[-1]:
            runs.append(f)
    assert runs == [Feature.INNER_WALL, Feature.OUTER_WALL, Feature.SOLID_INFILL]
    ratio = path.deposited_volume() / result.part_volume_mm3
    assert ratio == pytest.approx(1.0, abs=0.05)


def test_zero_wall_loops_still_fills(dev_bodies: tuple[Body, Body]) -> None:
    """Zero wall loops print fill only."""
    s = dataclasses.replace(SliceSettings(), wall_loops=0)
    path = slice_plate(Plate(bodies=(dev_bodies[0],)), s).toolpath
    kinds = set(path.feature[1:][path.extruding].tolist())
    assert kinds == {int(Feature.SOLID_INFILL)}


def test_explicit_field_is_used(dev_bodies: tuple[Body, Body]) -> None:
    """A supplied layer field overrides the settings' layer heights."""
    result = slice_plate(Plate(bodies=(dev_bodies[0],)), SliceSettings(), PlanarField(0.4, 0.4))
    assert result.layer_count == 25


# --- errors and selection ---------------------------------------------------------------


def test_empty_plate_raises() -> None:
    """An empty plate raises ``SliceError``."""
    with pytest.raises(SliceError, match="nothing to print"):
        slice_plate(Plate(), SliceSettings())


def test_floating_part_raises(dev_bodies: tuple[Body, Body]) -> None:
    """A part 2 mm above the bed raises ``SliceError`` naming the body."""
    cube = set_position(dev_bodies[0], 60.0, 90.0, 2.0)
    with pytest.raises(SliceError, match="floats") as info:
        slice_plate(Plate(bodies=(cube,)), SliceSettings())
    assert cube.name in str(info.value)


def test_part_below_plate_is_cut_at_the_floor(dev_bodies: tuple[Body, Body]) -> None:
    """A part dipping below the bed prints only its part above z = 0 (owner, 2026-12-06)."""
    cube = set_position(dev_bodies[0], 60.0, 90.0, -1.0)
    top = float(cube.world_bounds()[1][2])
    path = slice_plate(Plate(bodies=(cube,)), SliceSettings()).toolpath
    printing = np.concatenate([[False], path.extruding])
    z = path.pos[printing, 2]
    assert z.min() > 0.0
    assert z.max() == pytest.approx(top, abs=0.2)
    whole = slice_plate(
        Plate(bodies=(set_position(dev_bodies[0], 60.0, 90.0, 0.0),)), SliceSettings()
    ).toolpath
    assert path.deposited_volume() < whole.deposited_volume()


def test_part_wholly_below_plate_raises(dev_bodies: tuple[Body, Body]) -> None:
    """A part with nothing above the bed raises ``SliceError``."""
    cube = set_position(dev_bodies[0], 60.0, 90.0, -50.0)
    with pytest.raises(SliceError, match="entirely below"):
        slice_plate(Plate(bodies=(cube,)), SliceSettings())


def test_part_off_the_bed_raises_before_slicing(dev_bodies: tuple[Body, Body]) -> None:
    """With ``bed_mm``, a part outside the printable box is refused by name."""
    cube = set_position(dev_bodies[0], 180.0, 90.0, 0.0)  # centred on the edge
    with pytest.raises(SliceError, match="off the bed: X"):
        slice_plate(Plate(bodies=(cube,)), SliceSettings(), bed_mm=(180.0, 180.0, 180.0))
    with pytest.raises(SliceError, match="build height"):
        slice_plate(Plate(bodies=(cube,)), SliceSettings(), bed_mm=(400.0, 400.0, 5.0))


def test_slice_error_is_value_error() -> None:
    """``SliceError`` is a ``ValueError``."""
    assert issubclass(SliceError, ValueError)


def test_non_solid_part_raises_slice_error(models_dir: Path) -> None:
    """An open surface typed as a solid is reported as ``SliceError``, not a raw error."""
    body = body_from_mesh("s", "Sheet", tessellate_step(models_dir / "wave_surface.STEP"))
    body = set_position(body, 60.0, 90.0, 0.0)
    with pytest.raises(SliceError, match="Sheet"):
        slice_plate(Plate(bodies=(body,)), SliceSettings())


def test_anchor_is_not_printed(dev_bodies: tuple[Body, Body]) -> None:
    """A body with the anchor role is left out of the print."""
    cube, roof = dev_bodies
    anchor = dataclasses.replace(cube, role=Role.ANCHOR)
    plate = Plate(bodies=(anchor, roof))
    assert printable_bodies(plate) == [roof]
    path = slice_plate(plate, SliceSettings()).toolpath
    mask = path.extruding
    assert path.pos[1:][mask][:, 0].min() > 100.0


def test_hidden_body_is_not_printed(dev_bodies: tuple[Body, Body]) -> None:
    """A hidden body is left out of the print."""
    cube, roof = dev_bodies
    hidden = dataclasses.replace(cube, visible=False)
    plate = Plate(bodies=(hidden, roof))
    assert printable_bodies(plate) == [roof]
    result = slice_plate(plate, SliceSettings())
    assert result.part_volume_mm3 == pytest.approx(Solid.from_bodies([roof]).volume, abs=1e-6)
    mask = result.toolpath.extruding
    assert result.toolpath.pos[1:][mask][:, 0].min() > 100.0


def test_only_anchor_or_hidden_raises(dev_bodies: tuple[Body, Body]) -> None:
    """A plate with nothing printable (anchor only) raises ``SliceError``."""
    anchor = dataclasses.replace(dev_bodies[0], role=Role.ANCHOR)
    with pytest.raises(SliceError):
        slice_plate(Plate(bodies=(anchor,)), SliceSettings())
    hidden = dataclasses.replace(dev_bodies[0], visible=False)
    with pytest.raises(SliceError):
        slice_plate(Plate(bodies=(hidden,)), SliceSettings())


# --- SliceSettings ---------------------------------------------------------------------


@cache
def catalog_defaults() -> tuple[tuple[str, object], ...]:
    """The catalog's default value for every setting."""
    return tuple((k, BUILTIN_CATALOG[k].default) for k in BUILTIN_CATALOG)


def test_from_values_builds_from_catalog_defaults() -> None:
    """``from_values`` accepts the catalog defaults and yields sane numbers."""
    values = dict(catalog_defaults())
    s = SliceSettings.from_values(values)
    assert s.layer_height_mm == float(values["layer_height_mm"])  # type: ignore[arg-type]
    assert s.line_width_mm > 0
    assert s.layer_height_mm > 0
    assert isinstance(s.wall_loops, int)
    assert s.wall_loops >= 0
    assert s.solid_infill_speed_mm_s == float(values["internal_solid_infill_speed_mm_s"])  # type: ignore[arg-type]


def test_catalog_default_settings_slice(dev_bodies: tuple[Body, Body]) -> None:
    """Catalog defaults at 100 % infill slice the cube within the volume invariant."""
    values = {**dict(catalog_defaults()), "sparse_infill_density_pct": 100.0}
    s = SliceSettings.from_values(values)
    result = slice_plate(Plate(bodies=(dev_bodies[0],)), s)
    assert result.toolpath.deposited_volume() / result.part_volume_mm3 == pytest.approx(
        1.0, abs=0.05
    )


def test_catalog_default_sparse_infill_prints_less_than_the_part(
    dev_bodies: tuple[Body, Body],
) -> None:
    """S19: the catalog's 15 % infill prints shells and walls plus a sparse core."""
    s = SliceSettings.from_values(dict(catalog_defaults()))
    toolpath = slice_plate(Plate(bodies=(dev_bodies[0],)), s).toolpath
    share = (
        toolpath.deposited_volume()
        / slice_plate(
            Plate(bodies=(dev_bodies[0],)),
            SliceSettings.from_values(
                {**dict(catalog_defaults()), "sparse_infill_density_pct": 100.0}
            ),
        ).toolpath.deposited_volume()
    )
    assert 0.3 < share < 0.95


@pytest.mark.parametrize("bad", ["0.2", None, True, [0.2]])
def test_from_values_rejects_non_number(bad: object) -> None:
    """A non-number (including bool) raises ``TypeError`` naming the key."""
    values = dict(catalog_defaults())
    values["line_width_mm"] = bad
    with pytest.raises(TypeError, match="line_width_mm"):
        SliceSettings.from_values(values)


def test_from_values_missing_key_raises() -> None:
    """A missing key raises ``KeyError``."""
    values = dict(catalog_defaults())
    del values["z_hop_mm"]
    with pytest.raises(KeyError):
        SliceSettings.from_values(values)


# ---------------------------------------------------- parts that aren't on the bed

BED = (180.0, 180.0, 180.0)


def _box_body(name: str, lo: tuple[float, float, float], size: float = 10.0) -> Body:
    """A closed cube with its low corner at ``lo`` (bed coordinates, mm)."""
    box = trimesh.creation.box(extents=(size, size, size))
    vertices = np.asarray(box.vertices, dtype=np.float64) + np.asarray(lo) + size / 2.0
    mesh = TriMesh(vertices=vertices, faces=np.asarray(box.faces, dtype=np.int32))
    return body_from_mesh(name, name, mesh)


def test_off_bed_reason_none_for_a_part_on_the_bed() -> None:
    """A part inside the bed has no reason to be left out."""
    assert off_bed_reason(_box_body("ok", (50.0, 50.0, 0.0)), BED) is None


def test_off_bed_reason_names_part_and_axis() -> None:
    """The sentence names the part and the first offending axis."""
    reason = off_bed_reason(_box_body("Lid", (175.0, 50.0, 0.0)), BED)
    assert reason is not None
    assert "Lid" in reason
    assert "X" in reason
    reason_y = off_bed_reason(_box_body("Lid", (50.0, -20.0, 0.0)), BED)
    assert reason_y is not None
    assert "Y" in reason_y


def test_off_bed_reason_ignores_the_sunk_portion() -> None:
    """Only the part above z = 0 counts: a sunk base may overhang the bed."""
    base = trimesh.creation.box(extents=(40.0, 10.0, 8.0))
    base.apply_translation((0.0, 50.0, -4.0 - 1.0))  # x -20..20, z -9..-1
    tower = trimesh.creation.box(extents=(10.0, 10.0, 12.0))
    tower.apply_translation((30.0, 50.0, 1.0 - 1.0 + 5.0))  # x 25..35, z -1..11
    both = trimesh.util.concatenate([base, tower])
    assert isinstance(both, trimesh.Trimesh)
    mesh = TriMesh(
        vertices=np.asarray(both.vertices, dtype=np.float64),
        faces=np.asarray(both.faces, dtype=np.int32),
    )
    assert off_bed_reason(body_from_mesh("sunk", "sunk", mesh), BED) is None


def test_off_bed_reason_judges_a_part_below_the_plate_by_its_outline() -> None:
    """A part wholly below z = 0 is judged by its full outline."""
    assert off_bed_reason(_box_body("deep", (-20.0, 50.0, -30.0)), BED) is not None
    assert off_bed_reason(_box_body("deep", (50.0, 50.0, -30.0)), BED) is None


def test_off_bed_part_is_left_out_and_toolpath_matches(dev_bodies: tuple[Body, Body]) -> None:
    """An off-bed part is skipped; toolpath and volume equal slicing the kept part."""
    cube, roof = dev_bodies
    gone = set_position(roof, 300.0, 90.0, 0.0)
    both = slice_plate(Plate(bodies=(gone, cube)), SliceSettings(), bed_mm=BED)
    alone = slice_plate(Plate(bodies=(cube,)), SliceSettings(), bed_mm=BED)
    assert both.skipped_parts == (gone.name,)
    assert alone.skipped_parts == ()
    assert both.part_volume_mm3 == pytest.approx(alone.part_volume_mm3, abs=1e-6)
    assert both.toolpath.pos.shape == alone.toolpath.pos.shape
    assert np.allclose(both.toolpath.pos, alone.toolpath.pos, atol=1e-6)


def test_skipped_parts_keep_plate_order() -> None:
    """Several left-out parts are named in plate order."""
    plate = Plate(
        bodies=(
            _box_body("far-b", (300.0, 50.0, 0.0)),
            _box_body("ok", (50.0, 50.0, 0.0)),
            _box_body("far-a", (50.0, 400.0, 0.0)),
        )
    )
    result = slice_plate(plate, SliceSettings(), bed_mm=BED)
    assert result.skipped_parts == ("far-b", "far-a")


def test_bed_none_skips_nothing() -> None:
    """Without ``bed_mm`` nothing is left out, wherever the part is."""
    plate = Plate(bodies=(_box_body("far", (300.0, 50.0, 0.0)),))
    assert slice_plate(plate, SliceSettings()).skipped_parts == ()


def test_all_parts_off_the_bed_raises() -> None:
    """If nothing is left to print the slice fails, saying "off the bed"."""
    plate = Plate(bodies=(_box_body("far", (300.0, 50.0, 0.0)),))
    with pytest.raises(SliceError, match="off the bed"):
        slice_plate(plate, SliceSettings(), bed_mm=BED)


def test_off_bed_part_that_floats_or_is_too_tall_is_skipped_not_refused() -> None:
    """A part beside the bed is skipped even if it also floats or is too tall."""
    plate = Plate(
        bodies=(
            _box_body("ok", (50.0, 50.0, 0.0)),
            _box_body("floating", (300.0, 50.0, 20.0)),
            _box_body("tall", (300.0, 100.0, 0.0), size=200.0),  # 200 mm > 180 mm build height
        )
    )
    result = slice_plate(plate, SliceSettings(), bed_mm=BED)
    assert result.skipped_parts == ("floating", "tall")


@pytest.mark.parametrize(
    ("lo", "match"),
    [
        ((50.0, 50.0, 20.0), "floats"),
        ((50.0, 50.0, -30.0), "below the plate"),
        ((50.0, 50.0, 0.0), "build height"),
    ],
)
def test_on_bed_part_still_refused(lo: tuple[float, float, float], match: str) -> None:
    """A part on the bed that floats, is below the plate or is too tall is refused."""
    bed = (180.0, 180.0, 5.0) if match == "build height" else BED
    plate = Plate(bodies=(_box_body("p", lo),))
    with pytest.raises(SliceError, match=match):
        slice_plate(plate, SliceSettings(), bed_mm=bed)


@given(
    x=st.floats(-40.0, 220.0, allow_nan=False),
    y=st.floats(-40.0, 220.0, allow_nan=False),
)
def test_property_skipped_exactly_when_outline_leaves_the_bed(x: float, y: float) -> None:
    """A 10 mm box is skipped exactly when it leaves the bed by more than the tolerance."""
    reason = off_bed_reason(_box_body("p", (x, y, 0.0)), BED)
    margin = max(-x, -y, x + 10.0 - BED[0], y + 10.0 - BED[1])
    if margin > EDGE_TOLERANCE_MM + 1e-9:
        assert reason is not None
    elif margin < EDGE_TOLERANCE_MM - 1e-9:
        assert reason is None
