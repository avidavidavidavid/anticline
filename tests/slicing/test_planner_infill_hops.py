"""Skipping retraction and Z-hop between lines of sparse infill (``reduce_infill_retraction``).

The planner makes one straight move between two lines of sparse infill while it stays inside
the walls (and, on a curved layer, doesn't run into the layer); the G-code writer knows such a
hop by its single move. Everything else keeps its lift.
"""

from __future__ import annotations

import functools

import manifold3d  # type: ignore[import-not-found]  # untyped, as in the source
import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.anchors import toggle_anchor_face
from anticline.model.body import Body, body_from_mesh
from anticline.model.project import Plate
from anticline.settings import BUILTIN_CATALOG
from anticline.sim.collision import check_print
from anticline.slicing.planner import (
    HOP_BUMP_MM,
    SliceSettings,
    _FlatHeight,
    _travel,
    slice_plate,
)
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

F64 = NDArray[np.float64]
SPARSE = int(Feature.SPARSE_INFILL)
WALLS = (int(Feature.OUTER_WALL), int(Feature.INNER_WALL))


# ------------------------------------------------------------------------ builders
def settings_with(**overrides: object) -> SliceSettings:
    values: dict[str, object] = {k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG}
    values.update(overrides)
    return SliceSettings.from_values(values)


def sparse(on: bool, pattern: str = "cubic", density: float = 20.0) -> SliceSettings:
    return settings_with(
        sparse_infill_density_pct=density,
        sparse_infill_pattern=pattern,
        reduce_infill_retraction=on,
        top_shell_layers=3,
        bottom_shell_layers=3,
    )


def solid_body(solid: manifold3d.Manifold, name: str) -> Body:
    out = solid.to_mesh()
    mesh = TriMesh(
        np.asarray(out.vert_properties, dtype=np.float64)[:, :3] + np.array([100.0, 100.0, 0.0]),
        np.asarray(out.tri_verts, dtype=np.int32),
    )
    return body_from_mesh(name, name, mesh)


def block_body() -> Body:
    return solid_body(manifold3d.Manifold.cube([40, 30, 8]), "block")


def drum_body() -> Body:
    """A drum with an off-centre hole through it: a wall inside the infill."""
    drum = manifold3d.Manifold.cylinder(6, 26, 26, 128)
    bore = manifold3d.Manifold.cylinder(6, 7, 7, 128).translate([0, 16, 0])
    return solid_body(drum - bore, "drum")


def lattice_body() -> Body:
    """A slab with 5 x 5 square windows: many walls the infill has to hop round."""
    slab = manifold3d.Manifold.cube([60, 60, 6])
    for i in range(5):
        for j in range(5):
            window = manifold3d.Manifold.cube([8, 8, 6]).translate([3 + 11.5 * i, 3 + 11.5 * j, 0])
            slab = slab - window
    return solid_body(slab, "lattice")


@functools.cache
def _slice(shape: str, on: bool, pattern: str = "cubic") -> Toolpath:
    body = {"block": block_body, "drum": drum_body, "lattice": lattice_body}[shape]()
    return slice_plate(Plate(bodies=(body,)), sparse(on, pattern)).toolpath


def runs(tp: Toolpath) -> list[tuple[int, int]]:
    """Travel runs between two extruding moves: (first row, row after the last travel move)."""
    moving = tp.extruding
    found = []
    i, n = 0, len(moving)
    while i < n:
        if moving[i]:
            i += 1
            continue
        j = i
        while j < n and not moving[j]:
            j += 1
        if i > 0 and j < n:
            found.append((i, j))
        i = j
    return found


def between_sparse(tp: Toolpath, run: tuple[int, int]) -> bool:
    """Whether the lines before and after the run are both sparse infill of the same layer."""
    i, j = run
    return bool(
        int(tp.feature[i]) == SPARSE
        and int(tp.feature[j + 1]) == SPARSE
        and tp.layer[i] == tp.layer[j + 1]
    )


def span_mm(tp: Toolpath, run: tuple[int, int]) -> float:
    return float(np.linalg.norm(tp.pos[run[1], :2] - tp.pos[run[0], :2]))


def long_runs(tp: Toolpath, *, sparse_only: bool) -> list[tuple[int, int]]:
    limit = SliceSettings().retraction_min_travel_mm
    return [
        r
        for r in runs(tp)
        if span_mm(tp, r) > limit + 1e-6 and between_sparse(tp, r) is sparse_only
    ]


def straight(run: tuple[int, int]) -> bool:
    return run[1] - run[0] == 1


# --------------------------------------------------------------------------- the setting
def test_the_setting_is_on_by_default_and_read_from_the_values() -> None:
    assert SliceSettings().reduce_infill_retraction is True
    assert settings_with().reduce_infill_retraction is True
    assert settings_with(reduce_infill_retraction=False).reduce_infill_retraction is False


# --------------------------------------------------------------------------- a convex part
@pytest.mark.parametrize("pattern", ["cubic", "grid", "rectilinear", "gyroid"])
def test_in_a_block_every_long_hop_between_infill_lines_is_one_straight_move(
    pattern: str,
) -> None:
    tp = _slice("block", True, pattern)
    hops = long_runs(tp, sparse_only=True)
    assert len(hops) > 20
    assert all(straight(run) for run in hops)
    for i, j in hops:
        assert tp.pos[i, 2] == pytest.approx(tp.pos[j, 2], abs=1e-9)  # level, no lift


@pytest.mark.parametrize("pattern", ["cubic", "grid"])
def test_with_the_setting_off_every_long_hop_lifts(pattern: str) -> None:
    tp = _slice("block", False, pattern)
    hops = long_runs(tp, sparse_only=True)
    assert len(hops) > 20
    assert not any(straight(run) for run in hops)
    lift = SliceSettings().z_hop_mm
    for i, j in hops:
        assert tp.pos[i + 1 : j, 2].max() >= tp.pos[i, 2] + lift - 1e-9


@pytest.mark.parametrize("pattern", ["cubic", "grid"])
def test_off_is_as_before_only_the_travels_differ(pattern: str) -> None:
    on, off = _slice("block", True, pattern), _slice("block", False, pattern)
    assert len(on) < len(off)
    for tp in (on, off):
        assert tp.extruding.sum() > 100
    ext_on, ext_off = on.extruding, off.extruding
    assert ext_on.sum() == ext_off.sum()
    # Each extruding move starts where the move before it ended: compare both ends.
    assert np.array_equal(on.pos[:-1][ext_on], off.pos[:-1][ext_off])
    assert np.array_equal(on.pos[1:][ext_on], off.pos[1:][ext_off])
    for name in ("feature", "width", "height", "feed", "layer", "region_id"):
        a, b = getattr(on, name)[1:][ext_on], getattr(off, name)[1:][ext_off]
        assert np.array_equal(a, b, equal_nan=name != "feature"), name


@pytest.mark.parametrize("shape", ["block", "drum"])
def test_the_deposited_volume_is_the_same_on_and_off(shape: str) -> None:
    on, off = _slice(shape, True), _slice(shape, False)
    assert on.deposited_volume() == pytest.approx(off.deposited_volume(), rel=1e-12)


def test_travels_between_other_features_still_lift() -> None:
    tp = _slice("block", True)
    others = long_runs(tp, sparse_only=False)
    assert len(others) > 5
    assert not any(straight(run) for run in others)


def test_a_hop_over_a_layer_change_still_lifts() -> None:
    tp = _slice("block", True)
    for i, j in runs(tp):
        if tp.layer[i] != tp.layer[j + 1] and span_mm(tp, (i, j)) > 1.0:
            assert j - i > 1 or abs(tp.pos[j, 2] - tp.pos[i, 2]) > 1e-9


# ---------------------------------------------------------------------------- walls
def _crossings(tp: Toolpath, hops: list[tuple[int, int]]) -> int:
    """How many straight hops cross a wall line of their own layer."""
    start, end = tp.pos[:-1], tp.pos[1:]
    feature = tp.feature[1:]
    label = tp.layer[1:]
    walls = np.isin(feature, WALLS) & tp.extruding

    def side(a: F64, b: F64, c: F64) -> NDArray[np.bool_]:
        out: NDArray[np.bool_] = (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (
            b[..., 1] - a[..., 1]
        ) * (c[..., 0] - a[..., 0]) > 0.0
        return out

    bad = 0
    for layer in np.unique([tp.layer[i] for i, _j in hops]):
        mine = [(i, j) for i, j in hops if tp.layer[i] == layer]
        wall = walls & (label == layer)
        p, q = start[wall][:, :2], end[wall][:, :2]
        s = np.array([tp.pos[i, :2] for i, _j in mine])[:, None]
        e = np.array([tp.pos[j, :2] for _i, j in mine])[:, None]
        crossed = (side(s, e, p) != side(s, e, q)) & (side(p, q, s) != side(p, q, e))
        bad += int(crossed.any(axis=1).sum())
    return bad


@pytest.mark.slow
@pytest.mark.parametrize("shape", ["drum", "lattice"])
@pytest.mark.parametrize("pattern", ["cubic", "grid"])
def test_no_straight_hop_crosses_a_wall_line(shape: str, pattern: str) -> None:
    tp = _slice(shape, True, pattern)
    hops = long_runs(tp, sparse_only=True)
    straight_hops = [run for run in hops if straight(run)]
    lifted = [run for run in hops if not straight(run)]
    assert len(straight_hops) > 10
    assert len(lifted) > 0  # the walls force some lifts
    assert _crossings(tp, straight_hops) == 0


@pytest.mark.slow
def test_the_walls_do_force_lifts_where_a_hop_would_cross_them() -> None:
    """With the setting off nothing is straight, so the straight ones above are a choice."""
    on, off = _slice("lattice", True), _slice("lattice", False)
    assert any(straight(r) for r in long_runs(on, sparse_only=True))
    assert not any(straight(r) for r in long_runs(off, sparse_only=True))
    assert len(on) < len(off)


@pytest.mark.slow
def test_a_hop_that_would_cross_a_wall_is_lifted_not_dropped() -> None:
    on = _slice("lattice", True)
    off = _slice("lattice", False)
    assert on.extruding.sum() == off.extruding.sum()
    assert on.deposited_volume() == pytest.approx(off.deposited_volume(), rel=1e-12)


# ------------------------------------------------------------------ _travel, directly
LABEL = 2.0
TRAVEL_SETTINGS = SliceSettings()


def _builder(at: tuple[float, float, float], label: float = LABEL) -> ToolpathBuilder:
    builder = ToolpathBuilder()
    builder.travel_to([list(at)], feed=100.0, layer=label)
    return builder


def _moves_of(builder: ToolpathBuilder) -> int:
    return len(builder.build()) - 1


def test_a_hidden_hop_on_a_flat_layer_is_one_move() -> None:
    builder = _builder((0.0, 0.0, 1.0))
    _travel(
        builder, np.array([20.0, 5.0, 1.0]), TRAVEL_SETTINGS, LABEL, _FlatHeight(1.0), hidden=True
    )
    tp = builder.build()
    assert len(tp) == 2
    assert tp.pos[-1].tolist() == [20.0, 5.0, 1.0]


def test_the_same_hop_not_hidden_lifts() -> None:
    builder = _builder((0.0, 0.0, 1.0))
    _travel(builder, np.array([20.0, 5.0, 1.0]), TRAVEL_SETTINGS, LABEL, _FlatHeight(1.0))
    tp = builder.build()
    assert len(tp) == 4
    assert tp.pos[:, 2].max() == pytest.approx(1.0 + TRAVEL_SETTINGS.z_hop_mm)


def test_a_hidden_hop_without_a_layer_height_function_lifts() -> None:
    builder = _builder((0.0, 0.0, 1.0))
    _travel(builder, np.array([20.0, 5.0, 1.0]), TRAVEL_SETTINGS, LABEL, None, hidden=True)
    assert len(builder.build()) == 4


def test_a_hidden_hop_to_another_layer_lifts() -> None:
    builder = _builder((0.0, 0.0, 1.0), label=1.0)
    _travel(
        builder, np.array([20.0, 5.0, 1.0]), TRAVEL_SETTINGS, LABEL, _FlatHeight(1.0), hidden=True
    )
    assert len(builder.build()) == 4


def test_a_hidden_hop_that_changes_height_on_a_flat_layer_lifts() -> None:
    builder = _builder((0.0, 0.0, 1.0))
    _travel(
        builder, np.array([20.0, 5.0, 1.5]), TRAVEL_SETTINGS, LABEL, _FlatHeight(1.5), hidden=True
    )
    assert len(builder.build()) == 4


def _tilted(xy: F64) -> F64:
    out: F64 = 1.0 + 0.02 * xy[:, 0]
    return out


def _crest(height: float) -> object:
    def layer(xy: F64) -> F64:
        base = 1.0 + 0.02 * xy[:, 0]
        out: F64 = np.where((xy[:, 0] > 8.0) & (xy[:, 0] < 12.0), base + height, base)
        return out

    return layer


def test_a_hidden_hop_on_a_curved_layer_goes_straight_along_the_layer() -> None:
    builder = _builder((0.0, 0.0, 1.0))
    _travel(builder, np.array([20.0, 0.0, 1.4]), TRAVEL_SETTINGS, LABEL, _tilted, hidden=True)
    tp = builder.build()
    assert len(tp) == 2
    assert tp.pos[-1].tolist() == [20.0, 0.0, 1.4]


def test_a_hidden_hop_goes_straight_if_the_layer_rises_no_more_than_the_bump() -> None:
    builder = _builder((0.0, 0.0, 1.0))
    layer = _crest(HOP_BUMP_MM * 0.9)
    _travel(builder, np.array([20.0, 0.0, 1.4]), TRAVEL_SETTINGS, LABEL, layer, hidden=True)  # type: ignore[arg-type]
    assert len(builder.build()) == 2


def test_a_hidden_hop_lifts_if_the_layer_rises_more_than_the_bump() -> None:
    builder = _builder((0.0, 0.0, 1.0))
    layer = _crest(HOP_BUMP_MM * 3.0)
    _travel(builder, np.array([20.0, 0.0, 1.4]), TRAVEL_SETTINGS, LABEL, layer, hidden=True)  # type: ignore[arg-type]
    tp = builder.build()
    assert len(tp) == 4
    assert tp.pos[:, 2].max() >= 1.0 + 0.02 * 12.0 + HOP_BUMP_MM * 3.0  # clears the crest


def test_a_hidden_hop_on_a_curved_layer_that_is_all_unknown_lifts_or_goes_straight_safely() -> None:
    def unknown(xy: F64) -> F64:
        return np.full(len(xy), np.nan)

    builder = _builder((0.0, 0.0, 1.0))
    _travel(builder, np.array([20.0, 0.0, 1.0]), TRAVEL_SETTINGS, LABEL, unknown, hidden=True)
    tp = builder.build()
    assert np.isfinite(tp.pos).all()
    assert tp.pos[-1].tolist() == [20.0, 0.0, 1.0]


def test_a_short_hidden_hop_still_goes_straight() -> None:
    builder = _builder((0.0, 0.0, 1.0))
    _travel(builder, np.array([0.5, 0.0, 1.0]), TRAVEL_SETTINGS, LABEL, _FlatHeight(1.0))
    assert len(builder.build()) == 2


# ------------------------------------------------------------------- a curved part
@pytest.mark.slow
def test_a_curved_part_keeps_its_hops_and_passes_the_collision_check(
    dev_bodies: tuple[Body, Body],
) -> None:
    roof = dev_bodies[1]
    triangle = int(np.flatnonzero(roof.face_ids == 2)[0])
    plate = Plate(bodies=(toggle_anchor_face(roof, triangle),))
    machine: MachineConfig = builtin_machine_configs()["bambu_a1_mini"]
    on = slice_plate(plate, sparse(True, "cubic", 15.0)).toolpath
    off = slice_plate(plate, sparse(False, "cubic", 15.0)).toolpath
    hops = long_runs(on, sparse_only=True)
    assert hops
    assert any(straight(run) for run in hops)
    assert check_print(on, machine).ok
    assert on.deposited_volume() == pytest.approx(off.deposited_volume(), rel=1e-12)
    assert on.extruding.sum() == off.extruding.sum()
