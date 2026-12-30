"""Tests for modifier volumes in ``slice_plate`` (S19, PLAN S19, owner 2026-12-06)."""

from __future__ import annotations

import dataclasses
import functools

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Body, Role
from anticline.model.project import Plate
from anticline.settings import BUILTIN_CATALOG
from anticline.sim.collision import check_print
from anticline.slicing.paths import JOIN_REACH
from anticline.slicing.planner import SliceResult, SliceSettings, slice_plate
from anticline.testprints import _box_body, pillar_plate
from anticline.toolpath.ir import Feature, Toolpath

F64 = NDArray[np.float64]
X0, Y0 = 80.0, 80.0
SIZE = (20.0, 20.0, 10.0)
MID_X = X0 + SIZE[0] / 2.0
WALLS = (Feature.OUTER_WALL, Feature.INNER_WALL)


# --------------------------------------------------------- helpers


def settings_at(density: float, pattern: str = "grid") -> SliceSettings:
    """Catalog defaults with the plate's sparse infill density and pattern replaced."""
    values: dict[str, object] = {k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG}
    values["sparse_infill_density_pct"] = density
    values["sparse_infill_pattern"] = pattern
    return SliceSettings.from_values(values)


def part() -> Body:
    """The 20 x 20 x 10 mm part."""
    return _box_body("part", "part", (X0, Y0), SIZE)


def modifier(
    density: float | None,
    pattern: str | None,
    *,
    origin: tuple[float, float] = (X0, Y0),
    size: tuple[float, float, float] = (10.0, 20.0, 10.0),
    body_id: str = "mod",
    visible: bool = True,
) -> Body:
    """A modifier box; by default it covers the left half (x 80..90) of the part."""
    return dataclasses.replace(
        _box_body(body_id, body_id, origin, size),
        role=Role.MODIFIER,
        infill_density_pct=density,
        infill_pattern=pattern,
        visible=visible,
    )


def sparse_rows(result: SliceResult) -> F64:
    """Every extruding vertex of the sparse infill, (m, 3)."""
    return rows_of(result.toolpath, Feature.SPARSE_INFILL)


def rows_of(path: Toolpath, *features: Feature) -> F64:
    """Extruding vertices (m, 3) of the given features."""
    keep = path.extruding & np.isin(path.feature[1:], [int(f) for f in features])
    out: F64 = path.pos[1:][keep]
    return out


def _sorted(rows: F64) -> F64:
    """Rows in lexicographic (z, y, x) order."""
    out: F64 = rows[np.lexsort((rows[:, 0], rows[:, 1], rows[:, 2]))]
    return out


def length(rows_xy: F64, path: Toolpath, side: str) -> float:
    """Total sparse line length on one side of the middle (x < MID_X or x >= MID_X), mm."""
    keep = path.extruding & (path.feature[1:] == int(Feature.SPARSE_INFILL))
    a, b = path.pos[:-1][keep], path.pos[1:][keep]
    mid = (a[:, 0] + b[:, 0]) / 2.0
    chosen = mid < MID_X if side == "left" else mid >= MID_X
    out: float = float(np.linalg.norm((b - a)[chosen], axis=1).sum())
    return out


def side_length(result: SliceResult, side: str) -> float:
    return length(sparse_rows(result)[:, :2], result.toolpath, side)


def signature(result: SliceResult) -> tuple[int, float]:
    """A cheap fingerprint of a toolpath: vertex count and the sum of all coordinates."""
    path = result.toolpath
    return len(path.pos), round(float(path.pos.sum()), 6)


@functools.cache
def _plain(density: float, pattern: str) -> SliceResult:
    return slice_plate(Plate(bodies=(part(),)), settings_at(density, pattern))


@functools.cache
def _with_modifier(
    density: float | None, pattern: str | None, plate_density: float = 15.0
) -> SliceResult:
    plate = Plate(bodies=(part(), modifier(density, pattern)))
    return slice_plate(plate, settings_at(plate_density))


@pytest.fixture(scope="module")
def a1_mini() -> MachineConfig:
    return builtin_machine_configs()["bambu_a1_mini"]


# --------------------------------------------------------- density and pattern inside a modifier


def test_a_dense_gyroid_modifier_gives_more_sparse_line_on_its_side() -> None:
    result = _with_modifier(60.0, "gyroid")
    left, right = side_length(result, "left"), side_length(result, "right")
    assert left > right
    assert left > 1.5 * right  # 60 % against 15 %: clearly denser, not marginally


def test_a_dense_cubic_modifier_gives_more_sparse_line_on_its_side() -> None:
    result = _with_modifier(60.0, "cubic")
    left, right = side_length(result, "left"), side_length(result, "right")
    assert left > 1.5 * right  # 60 % against 15 %: clearly denser, not marginally


def test_a_dense_modifier_adds_material_over_the_plain_part() -> None:
    plain = _plain(15.0, "grid").toolpath.deposited_volume()
    modified = _with_modifier(60.0, "gyroid").toolpath.deposited_volume()
    assert modified > plain


def test_a_zero_percent_modifier_has_no_sparse_rows_on_its_side() -> None:
    result = _with_modifier(0.0, "grid")
    rows = sparse_rows(result)
    assert len(rows) > 0  # the right half is still sparse
    assert side_length(result, "left") == pytest.approx(0.0, abs=1e-6)
    assert side_length(result, "right") > 0.0
    assert rows[:, 0].min() >= MID_X - 1e-6


def test_a_modifier_with_none_fields_behaves_like_no_modifier() -> None:
    """Same material and same sparse line length; the lines are only split at the boundary."""
    result = _with_modifier(None, None)
    plain = _plain(15.0, "grid")
    assert result.toolpath.deposited_volume() == pytest.approx(
        plain.toolpath.deposited_volume(), rel=0.01
    )
    total = side_length(result, "left") + side_length(result, "right")
    expected = side_length(plain, "left") + side_length(plain, "right")
    assert total == pytest.approx(expected, rel=0.01)


def test_a_modifier_with_plate_values_behaves_like_no_modifier() -> None:
    result = _with_modifier(15.0, "grid")
    plain = _plain(15.0, "grid")
    assert result.toolpath.deposited_volume() == pytest.approx(
        plain.toolpath.deposited_volume(), rel=0.02
    )


def test_a_none_pattern_keeps_the_plates_pattern_with_the_modifiers_density() -> None:
    plate = Plate(bodies=(part(), modifier(60.0, None)))
    result = slice_plate(plate, settings_at(15.0, "rectilinear"))
    assert side_length(result, "left") > 1.5 * side_length(result, "right")


def test_a_none_density_keeps_the_plates_density_with_the_modifiers_pattern() -> None:
    result = _with_modifier(None, "gyroid")
    plain = _plain(15.0, "grid")
    assert result.toolpath.deposited_volume() == pytest.approx(
        plain.toolpath.deposited_volume(), rel=0.2
    )


# --------------------------------------------------------- the modifier is not printed


def test_the_modifier_itself_is_not_printed() -> None:
    result = _with_modifier(60.0, "gyroid")
    rows = result.toolpath.pos[1:][result.toolpath.extruding]
    assert rows[:, 0].min() >= X0 - 0.5
    assert rows[:, 0].max() <= X0 + SIZE[0] + 0.5
    assert rows[:, 1].min() >= Y0 - 0.5
    assert rows[:, 1].max() <= Y0 + SIZE[1] + 0.5


def test_a_modifier_sticking_out_of_the_part_prints_nothing_outside_it() -> None:
    big = modifier(60.0, "grid", origin=(X0 - 15.0, Y0 - 15.0), size=(30.0, 50.0, 30.0))
    result = slice_plate(Plate(bodies=(part(), big)), settings_at(15.0))
    rows = result.toolpath.pos[1:][result.toolpath.extruding]
    assert rows[:, 0].min() >= X0 - 0.5
    assert rows[:, 0].max() <= X0 + SIZE[0] + 0.5
    assert rows[:, 2].max() <= SIZE[2] + 1e-6


# --------------------------------------------------------- walls and shells are unchanged


def test_walls_are_unchanged_by_a_modifier() -> None:
    plain = rows_of(_plain(15.0, "grid").toolpath, *WALLS)
    modified = rows_of(_with_modifier(60.0, "gyroid").toolpath, *WALLS)
    assert modified.shape == plain.shape
    # Where each wall starts can change with the travel before it, so compare the
    # same vertices regardless of order.
    np.testing.assert_allclose(_sorted(modified), _sorted(plain), atol=1e-6)


def test_shells_are_unchanged_by_a_modifier() -> None:
    shells = (Feature.TOP_SURFACE, Feature.BOTTOM_SURFACE)
    plain = rows_of(_plain(15.0, "grid").toolpath, *shells)
    for density, pattern in ((60.0, "gyroid"), (0.0, "grid")):
        modified = rows_of(_with_modifier(density, pattern).toolpath, *shells)
        assert modified.shape == plain.shape
        np.testing.assert_allclose(_sorted(modified), _sorted(plain), atol=1e-6)


def test_a_modifier_gives_the_same_layer_count() -> None:
    plain = _plain(15.0, "grid").toolpath
    modified = _with_modifier(60.0, "gyroid").toolpath
    assert set(np.unique(modified.layer)) == set(np.unique(plain.layer))


@pytest.mark.slow
@pytest.mark.parametrize(("density", "pattern"), [(60.0, "gyroid"), (0.0, "grid")])
def test_a_modified_part_passes_the_export_gate(
    density: float, pattern: str, a1_mini: MachineConfig
) -> None:
    report = check_print(_with_modifier(density, pattern).toolpath, a1_mini)
    assert report.ok, report.violations[:3]


# --------------------------------------------------------- 100 % plate density


def test_at_full_plate_density_a_modifier_makes_sparse_rows_only_inside_it() -> None:
    result = _with_modifier(15.0, "grid", plate_density=100.0)
    rows = sparse_rows(result)
    assert len(rows) > 0
    assert rows[:, 0].min() > X0
    assert rows[:, 0].max() <= MID_X + 1e-6
    # The right half, outside the modifier, stays solid in the middle layers.
    solid = rows_of(result.toolpath, Feature.SOLID_INFILL)
    assert (solid[:, 0] > MID_X + 1.0).any()


def test_at_full_plate_density_the_part_without_a_modifier_is_all_solid() -> None:
    features = {int(f) for f in np.unique(_plain(100.0, "grid").toolpath.feature)}
    assert int(Feature.SPARSE_INFILL) not in features


def test_at_full_plate_density_a_modifier_saves_material() -> None:
    solid = _plain(100.0, "grid").toolpath.deposited_volume()
    modified = _with_modifier(15.0, "grid", plate_density=100.0).toolpath.deposited_volume()
    assert modified < solid


# --------------------------------------------------------- modifiers that do nothing


def test_a_modifier_fully_outside_the_part_changes_nothing() -> None:
    away = modifier(60.0, "gyroid", origin=(150.0, 80.0), size=(10.0, 10.0, 10.0))
    result = slice_plate(Plate(bodies=(part(), away)), settings_at(15.0))
    assert signature(result) == signature(_plain(15.0, "grid"))


def test_a_modifier_above_the_part_changes_nothing() -> None:
    above = dataclasses.replace(
        modifier(60.0, "gyroid", origin=(X0, Y0), size=(20.0, 20.0, 5.0)),
    )
    above = above.with_transform(above.transform.with_translation((0.0, 0.0, 20.0)))
    result = slice_plate(Plate(bodies=(part(), above)), settings_at(15.0))
    assert signature(result) == signature(_plain(15.0, "grid"))


def test_an_invisible_modifier_is_ignored() -> None:
    hidden = modifier(60.0, "gyroid", visible=False)
    result = slice_plate(Plate(bodies=(part(), hidden)), settings_at(15.0))
    assert signature(result) == signature(_plain(15.0, "grid"))


# --------------------------------------------------------- overlapping modifiers


def test_the_first_listed_modifier_wins_where_two_overlap() -> None:
    """The left modifier covers x 80..90, the other x 85..100 (overlap 85..90)."""
    dense = modifier(60.0, "grid", size=(10.0, 20.0, 10.0), body_id="dense")
    empty = modifier(0.0, "grid", origin=(85.0, Y0), size=(15.0, 20.0, 10.0), body_id="empty")
    first_dense = slice_plate(Plate(bodies=(part(), dense, empty)), settings_at(15.0))
    first_empty = slice_plate(Plate(bodies=(part(), empty, dense)), settings_at(15.0))

    def in_range(result: SliceResult, lo: float, hi: float) -> float:
        path = result.toolpath
        keep = path.extruding & (path.feature[1:] == int(Feature.SPARSE_INFILL))
        a, b = path.pos[:-1][keep], path.pos[1:][keep]
        mid = (a[:, 0] + b[:, 0]) / 2.0
        chosen = (mid >= lo) & (mid < hi)
        out: float = float(np.linalg.norm((b - a)[chosen], axis=1).sum())
        return out

    # In the overlap the first listed decides: dense first gives lines, empty first none.
    assert in_range(first_dense, 86.0, 89.0) > 0.0
    assert in_range(first_empty, 86.0, 89.0) == pytest.approx(0.0, abs=1e-6)
    # Outside the overlap each keeps its own modifier.
    assert in_range(first_dense, 81.0, 84.0) > 0.0
    assert in_range(first_empty, 81.0, 84.0) > 0.0
    assert in_range(first_dense, 91.0, 99.0) == pytest.approx(0.0, abs=1e-6)
    assert in_range(first_empty, 91.0, 99.0) == pytest.approx(0.0, abs=1e-6)


# --------------------------------------------------------- curved parts


@pytest.mark.slow
def test_a_modifier_on_the_anchored_roof_slices_and_passes_the_gate(
    dev_bodies: tuple[Body, Body], a1_mini: MachineConfig
) -> None:
    from anticline.model.anchors import toggle_anchor_face

    roof = dev_bodies[1]
    triangle = int(np.flatnonzero(roof.face_ids == 2)[0])
    anchored = toggle_anchor_face(roof, triangle)
    lo, hi = anchored.world_bounds()
    half = float(hi[0] - lo[0]) / 2.0
    mod = modifier(
        60.0,
        "gyroid",
        origin=(float(lo[0]), float(lo[1])),
        size=(half, float(hi[1] - lo[1]), float(hi[2] - lo[2])),
    )
    result = slice_plate(Plate(bodies=(anchored, mod)), settings_at(15.0))
    plain = slice_plate(Plate(bodies=(anchored,)), settings_at(15.0))
    assert result.toolpath.deposited_volume() > plain.toolpath.deposited_volume()
    report = check_print(result.toolpath, a1_mini)
    assert report.ok, report.violations[:3]


@pytest.mark.slow
def test_a_modifier_on_the_pillar_slices_and_passes_the_gate(a1_mini: MachineConfig) -> None:
    plate = pillar_plate("angled_surface")
    pillar = plate.body("pillar")
    lo, hi = pillar.world_bounds()
    mod = modifier(
        50.0,
        "grid",
        origin=(float(lo[0]), float(lo[1])),
        size=((float(hi[0] - lo[0])) / 2.0, float(hi[1] - lo[1]), float(hi[2] - lo[2])),
    )
    with_mod = Plate(bodies=(*plate.bodies, mod), plate_type=plate.plate_type)
    result = slice_plate(with_mod, settings_at(15.0))
    plain = slice_plate(plate, settings_at(15.0))
    assert result.toolpath.deposited_volume() > plain.toolpath.deposited_volume()
    report = check_print(result.toolpath, a1_mini)
    assert report.ok, report.violations[:3]


# --------------------------------------------------------- seamless wall counts (S19)

EDGE_X = MID_X  # the modifier's right edge, inside the part


def walls_modifier(wall_loops: int | None) -> Body:
    """The left-half modifier with only a wall count set."""
    return dataclasses.replace(modifier(None, None), wall_loops=wall_loops)


@functools.cache
def _walled(wall_loops: int | None) -> SliceResult:
    plate = Plate(bodies=(part(), walls_modifier(wall_loops)))
    return slice_plate(plate, settings_at(15.0))


def inner_wall_length(result: SliceResult, side: str) -> float:
    """Total inner-wall extrusion length on one side of x = MID_X (by segment midpoint), mm."""
    path = result.toolpath
    keep = path.extruding & (path.feature[1:] == int(Feature.INNER_WALL))
    a, b = path.pos[:-1][keep], path.pos[1:][keep]
    # Walls are long straight segments, so cut each into 0.05 mm pieces first.
    pieces = np.maximum(1, np.ceil(np.linalg.norm(b - a, axis=1) / 0.05)).astype(np.int64)
    edge = np.repeat(np.arange(len(pieces)), pieces)
    step = np.arange(int(pieces.sum())) - np.repeat(np.cumsum(pieces) - pieces, pieces)
    mid_x = a[edge, 0] + (b[edge, 0] - a[edge, 0]) * ((step + 0.5) / pieces[edge])
    piece_len = np.linalg.norm(b - a, axis=1)[edge] / pieces[edge]
    chosen = mid_x < EDGE_X if side == "left" else mid_x >= EDGE_X
    return float(piece_len[chosen].sum())


def test_a_five_wall_modifier_adds_inner_wall_on_its_side_only() -> None:
    plain = _plain(15.0, "grid")
    walled = _walled(5)
    assert inner_wall_length(walled, "left") > inner_wall_length(plain, "left") + 100.0
    # The turns that join pieces at the edge may reach a little over it (<= JOIN_REACH
    # spacings each), so the right side only gains a few mm, never a wall's worth.
    right_gain = inner_wall_length(walled, "right") - inner_wall_length(plain, "right")
    assert -1e-3 <= right_gain < 5.0


def test_no_inner_wall_runs_along_the_modifier_edge() -> None:
    path = _walled(5).toolpath
    keep = path.extruding & (path.feature[1:] == int(Feature.INNER_WALL))
    a, b = path.pos[:-1][keep], path.pos[1:][keep]
    inside_part = (a[:, 1] > Y0 + 1.0) & (a[:, 1] < Y0 + SIZE[1] - 1.0)
    along = (np.abs(a[:, 0] - EDGE_X) < 0.05) & (np.abs(b[:, 0] - EDGE_X) < 0.05)
    # Only a join's short turn (<= JOIN_REACH spacings, spacing < 0.5 mm here) may lie on it.
    turn = np.linalg.norm(b - a, axis=1) <= JOIN_REACH * 0.5
    assert np.all(turn[along & inside_part])
    total = float(np.linalg.norm(b - a, axis=1)[along & inside_part].sum())
    assert total < 0.05 * inner_wall_length(_walled(5), "left")


def test_a_modifier_without_a_wall_count_gives_the_same_walls_as_none() -> None:
    plain = rows_of(_plain(15.0, "grid").toolpath, *WALLS)
    modified = rows_of(_walled(None).toolpath, *WALLS)
    assert modified.shape == plain.shape
    np.testing.assert_allclose(_sorted(modified), _sorted(plain), atol=1e-6)


def test_a_one_wall_modifier_gives_less_inner_wall_on_its_side() -> None:
    plain = _plain(15.0, "grid")
    walled = _walled(1)
    assert inner_wall_length(walled, "left") < inner_wall_length(plain, "left")
    assert inner_wall_length(walled, "right") == pytest.approx(
        inner_wall_length(plain, "right"), rel=0.01
    )


def _open_pieces(path: Toolpath) -> list[tuple[F64, F64, F64]]:
    """(previous nozzle xy, first xy, last xy) of each open inner-wall extrusion."""
    extruding_inner = path.extruding & (path.feature[1:] == int(Feature.INNER_WALL))
    found: list[tuple[F64, F64, F64]] = []
    k, n = 0, len(extruding_inner)
    while k < n:
        if not extruding_inner[k]:
            k += 1
            continue
        j = k
        while j + 1 < n and extruding_inner[j + 1]:
            j += 1
        first, last = path.pos[k, :2], path.pos[j + 1, :2]
        if np.linalg.norm(first - last) > 0.5:  # open: a closed loop ends where it began
            s = k - 1
            while s >= 0 and path.feature[s + 1] == int(Feature.TRAVEL):
                s -= 1
            if s >= 0:
                found.append((path.pos[s + 1, :2], first, last))
        k = j + 1
    return found


def test_open_pieces_are_printed_from_their_nearer_end() -> None:
    pieces = _open_pieces(_walled(5).toolpath)
    assert len(pieces) > 10
    for previous, first, last in pieces:
        assert np.linalg.norm(first - previous) <= np.linalg.norm(last - previous) + 1e-9


@pytest.mark.slow
def test_a_five_wall_modifier_passes_the_export_gate(a1_mini: MachineConfig) -> None:
    report = check_print(_walled(5).toolpath, a1_mini)
    assert report.ok, report.violations[:3]
