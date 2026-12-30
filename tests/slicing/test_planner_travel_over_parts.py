"""Travels over parts that stand higher (``clear_other_parts`` in ``slice_plate``).

Three blocks stand in a row with anchored tops that climb about 9 degrees, each block higher
than the one before it, so that a travel from one to the next passes a part that is far ahead
in height. Until the fix the head hit the neighbor on those travels (test C1, 2026-12-30).
"""

from __future__ import annotations

import math

import manifold3d  # type: ignore[import-not-found]  # untyped, as in the source
import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.machine.clearance import ClearanceCone
from anticline.model.anchors import toggle_anchor_face
from anticline.model.body import Body, body_from_mesh
from anticline.model.project import Plate
from anticline.model.transform import Transform
from anticline.settings import BUILTIN_CATALOG
from anticline.sim.collision import check_collisions
from anticline.slicing import planner
from anticline.slicing.planner import SliceResult, SliceSettings, slice_plate
from anticline.toolpath.ir import Feature

SLOPE_LIMIT_DEG = 12.0
TILT_DEG = 9.0
CONE = ClearanceCone(12.0, 0.5, 0.2, 30.0)


def mesh_of(solid: manifold3d.Manifold) -> TriMesh:
    out = solid.to_mesh()
    return TriMesh(
        np.asarray(out.vert_properties, dtype=np.float64)[:, :3].copy(),
        np.asarray(out.tri_verts, dtype=np.int32),
    )


def block(index: int, base_mm: float) -> Body:
    """A 20 x 12 mm block whose top starts ``base_mm`` high and climbs 9 degrees along +x."""
    angle = math.radians(TILT_DEG)
    solid = manifold3d.Manifold.cube([20.0, 12.0, base_mm + 20.0 * math.tan(angle) + 2.0], False)
    normal = [-math.sin(angle), 0.0, math.cos(angle)]
    solid = solid.trim_by_plane([-v for v in normal], -(normal[2] * base_mm))
    body = body_from_mesh(f"b{index}", f"Block {index}", mesh_of(solid))
    body = body.with_transform(Transform.from_parts((40.0 + 35.0 * index, 90.0, 0.0)))
    corners = body.mesh.vertices[body.mesh.faces]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    return toggle_anchor_face(body, int(np.argmax(normals[:, 2])))


def settings() -> SliceSettings:
    values: dict[str, object] = {k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG}
    values.update(
        sparse_infill_density_pct=5.0, wall_loops=1, top_shell_layers=1, bottom_shell_layers=1
    )
    return SliceSettings.from_values(values)


def plate() -> Plate:
    return Plate(bodies=(block(0, 12.0), block(1, 16.0), block(2, 20.0)))


def collisions(result: SliceResult) -> tuple[int, int]:
    """(all violations, those on travels)."""
    report = check_collisions(result.toolpath, CONE)
    on_travels = [v for v in report.violations if result.toolpath.feature[v.row] == Feature.TRAVEL]
    return report.total, len(on_travels)


@pytest.mark.slow
def test_the_neighbors_no_longer_get_hit_on_travels() -> None:
    result = slice_plate(plate(), settings(), slope_limit_deg=SLOPE_LIMIT_DEG)
    total, on_travels = collisions(result)
    assert on_travels == 0
    assert total == 0
    assert result.toolpath.extruding.any()


@pytest.mark.slow
def test_the_check_finds_the_collisions_without_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same plate with ``clear_other_parts`` replaced by "change nothing": travels hit."""
    monkeypatch.setattr(planner, "clear_other_parts", lambda toolpath, *_a, **_k: toolpath)
    result = slice_plate(plate(), settings(), slope_limit_deg=SLOPE_LIMIT_DEG)
    total, on_travels = collisions(result)
    assert on_travels > 0
    assert total >= on_travels


@pytest.mark.slow
def test_the_fix_only_raises_travels(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = slice_plate(plate(), settings(), slope_limit_deg=SLOPE_LIMIT_DEG).toolpath
    monkeypatch.setattr(planner, "clear_other_parts", lambda toolpath, *_a, **_k: toolpath)
    original = slice_plate(plate(), settings(), slope_limit_deg=SLOPE_LIMIT_DEG).toolpath
    assert len(fixed) == len(original)
    assert np.array_equal(fixed.pos[:, :2], original.pos[:, :2])
    assert (fixed.pos[:, 2] >= original.pos[:, 2] - 1e-12).all()
    changed = fixed.pos[:, 2] != original.pos[:, 2]
    assert changed.any()
    assert (fixed.feature[changed] == Feature.TRAVEL).all()
    for name in ("width", "height", "feed", "feature", "layer", "region_id"):
        assert np.array_equal(getattr(fixed, name), getattr(original, name), equal_nan=True)


def flat_block(index: int, x: float) -> Body:
    solid = manifold3d.Manifold.cube([20.0, 12.0, 6.0 + 2.0 * index], False)
    body = body_from_mesh(f"f{index}", f"Flat {index}", mesh_of(solid))
    return body.with_transform(Transform.from_parts((x, 90.0, 0.0)))


def test_a_plate_of_flat_parts_gives_exactly_the_same_toolpath_with_and_without_the_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flat = Plate(bodies=(flat_block(0, 40.0), flat_block(1, 75.0), flat_block(2, 110.0)))
    with_call = slice_plate(flat, settings(), slope_limit_deg=SLOPE_LIMIT_DEG).toolpath
    monkeypatch.setattr(planner, "clear_other_parts", lambda toolpath, *_a, **_k: toolpath)
    without = slice_plate(flat, settings(), slope_limit_deg=SLOPE_LIMIT_DEG).toolpath
    assert len(with_call) == len(without)
    assert np.array_equal(with_call.pos, without.pos)
    for name in ("width", "height", "feed", "feature", "layer", "region_id"):
        assert np.array_equal(getattr(with_call, name), getattr(without, name), equal_nan=True)


def test_one_part_gives_exactly_the_same_toolpath_with_and_without_the_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    single = Plate(bodies=(block(0, 12.0),))
    with_call = slice_plate(single, settings(), slope_limit_deg=SLOPE_LIMIT_DEG).toolpath
    monkeypatch.setattr(planner, "clear_other_parts", lambda toolpath, *_a, **_k: toolpath)
    without = slice_plate(single, settings(), slope_limit_deg=SLOPE_LIMIT_DEG).toolpath
    assert np.array_equal(with_call.pos, without.pos)
