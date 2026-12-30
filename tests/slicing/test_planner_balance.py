"""Balanced parts in ``slice_plate`` (ADR-0030): the part's own lines, wherever it lies.

A balanced part is planned where it was balanced and its lines are moved to where it is now,
so moving, turning or copying it keeps the lines, and only the sparse infill changes its width.
"""

from __future__ import annotations

import dataclasses
import functools
from collections import Counter

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import toggle_anchor_face
from anticline.model.balance import Balance, BalanceGoal, WidthField
from anticline.model.body import Body, Role, body_from_mesh
from anticline.model.placement import drop_to_plate
from anticline.model.project import Plate
from anticline.model.transform import BedMove, Transform
from anticline.settings import BUILTIN_CATALOG
from anticline.slicing.planner import SliceError, SliceResult, SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath

F64 = NDArray[np.float64]
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
SPARSE = int(Feature.SPARSE_INFILL)
BRIM = int(Feature.BRIM)
HOME = Transform.from_parts((80.0, 80.0, 0.0))
MOVED = Transform.from_parts((120.0, 60.0, 0.0), (0.0, 0.0, 37.0))


# ------------------------------------------------------------------------ builders
def settings(brim: str = "none", pattern: str = "cubic") -> SliceSettings:
    values: dict[str, object] = {k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG}
    values.update(
        sparse_infill_density_pct=15.0,
        sparse_infill_pattern=pattern,
        top_shell_layers=3,
        bottom_shell_layers=3,
        brim_type=brim,
    )
    return SliceSettings.from_values(values)


def box_mesh(sx: float = 22.0, sy: float = 17.0, sz: float = 8.0) -> TriMesh:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    return TriMesh(corners * (sx, sy, sz), np.array(tris, dtype=np.int32))


def part(name: str = "part", transform: Transform = HOME, mesh: TriMesh | None = None) -> Body:
    return body_from_mesh(name, name, mesh or box_mesh()).with_transform(transform)


def width_field(share: float = 1.0) -> WidthField:
    return WidthField(np.array([0.0, 0.0, -1.0]), 100.0, np.full((3, 3, 3), share))


def balanced(body: Body, share: float = 1.0, home: Transform | None = None) -> Body:
    balance = Balance(
        home=home if home is not None else body.transform,
        axis_point=np.array([10.0, 10.0, 0.0]),
        axis_direction=np.array([0.0, 0.0, 1.0]),
        goal=BalanceGoal.EITHER,
        widths=width_field(share),
    )
    return dataclasses.replace(body, balance=balance)


def sliced(*bodies: Body, config: SliceSettings | None = None) -> SliceResult:
    return slice_plate(Plate(bodies=bodies), config or settings())


@functools.cache
def _plain() -> SliceResult:
    return sliced(part())


def move_between(before: Transform, after: Transform) -> BedMove:
    move = BedMove.between(before, after)
    assert move is not None
    return move


def matrix_of(move: BedMove) -> F64:
    m = np.eye(4)
    m[:2, :2] = [[move.cos, -move.sin], [move.sin, move.cos]]
    m[:2, 3] = move.shift
    return m


def same_lines(a: Toolpath, b: Toolpath, *, atol: float = 1e-6) -> None:
    assert len(a) == len(b)
    assert a.pos == pytest.approx(b.pos, abs=atol)
    for name in ("width", "height", "feed", "feature", "layer", "region_id"):
        assert np.allclose(getattr(a, name), getattr(b, name), atol=1e-6, equal_nan=True), name


def keyed_lines(
    tp: Toolpath,
    *,
    brim: bool = True,
    inside: Transform | None = None,
    unordered: bool = False,
) -> Counter[tuple[object, ...]]:
    """Every extruding move as a comparable key (rounded to a tenth of a micrometre).

    ``inside`` keeps only the lines that start above the footprint of the test box placed
    there, ``unordered`` ignores which end of a line is printed first.
    """
    ext = tp.extruding
    start, end = tp.pos[:-1][ext], tp.pos[1:][ext]
    feature, width, height = tp.feature[1:][ext], tp.width[1:][ext], tp.height[1:][ext]
    if inside is not None:
        corners = inside.apply(box_mesh().vertices)[:, :2]
        low, high = corners.min(axis=0) - 1.0, corners.max(axis=0) + 1.0
        keep = ((start[:, :2] >= low) & (start[:, :2] <= high)).all(axis=1)
        start, end = start[keep], end[keep]
        feature, width, height = feature[keep], width[keep], height[keep]
    keys: Counter[tuple[object, ...]] = Counter()
    for s, e, f, w, h in zip(start, end, feature, width, height, strict=True):
        if not brim and int(f) == BRIM:
            continue
        ends = (
            sorted((tuple(np.round(s, 4)), tuple(np.round(e, 4))))
            if unordered
            else [
                tuple(np.round(s, 4)),
                tuple(np.round(e, 4)),
            ]
        )
        keys[(*ends[0], *ends[1], int(f), round(float(w), 4), round(float(h), 4))] += 1
    return keys


def undone(moved: SliceResult, before: Transform, after: Transform) -> Toolpath:
    """The lines of a moved part, put back where the part was balanced."""
    tp = moved.toolpath
    return dataclasses.replace(tp, pos=move_between(before, after).undo(tp.pos))


# ---------------------------------------------------------------------- shares of 1
def test_a_balanced_part_with_every_share_1_prints_exactly_what_it_did_before() -> None:
    plain = _plain().toolpath
    same = sliced(balanced(part(), 1.0)).toolpath
    same_lines(plain, same, atol=0.0)
    assert plain.deposited_volume() == same.deposited_volume()


@pytest.mark.parametrize("pattern", ["cubic", "grid", "gyroid", "rectilinear"])
def test_every_pattern_keeps_its_lines_with_shares_of_1(pattern: str) -> None:
    plain = sliced(part(), config=settings(pattern=pattern)).toolpath
    same = sliced(balanced(part()), config=settings(pattern=pattern)).toolpath
    same_lines(plain, same, atol=0.0)


def test_a_part_that_is_not_balanced_has_no_lost_balance() -> None:
    assert _plain().lost_balance == ()
    assert _plain().old_balance == ()


# --------------------------------------------------------------------------- widths
def test_only_sparse_infill_changes_its_width() -> None:
    plain = _plain().toolpath
    wide = sliced(balanced(part(), 1.2)).toolpath
    assert len(wide) == len(plain)
    assert wide.pos == pytest.approx(plain.pos, abs=1e-9)  # the lines are where they were
    printing = np.r_[False, plain.extruding]  # a travel's width means nothing
    other = (plain.feature != SPARSE) & printing
    assert np.array_equal(wide.width[other], plain.width[other])
    assert np.array_equal(wide.height, plain.height)
    assert np.array_equal(wide.feature, plain.feature)
    lines = (plain.feature == SPARSE) & np.r_[False, plain.extruding]
    assert lines.sum() > 50
    assert wide.width[lines] == pytest.approx(plain.width[lines] * 1.2, rel=1e-5)


def test_wider_sparse_lines_deposit_more_and_only_there() -> None:
    plain = _plain().toolpath
    wide = sliced(balanced(part(), 1.2)).toolpath
    assert wide.deposited_volume() > plain.deposited_volume()
    sparse_moves = plain.feature[1:] == SPARSE
    assert wide.segment_volumes()[~sparse_moves] == pytest.approx(
        plain.segment_volumes()[~sparse_moves], rel=1e-12
    )
    assert (wide.segment_volumes()[sparse_moves] > plain.segment_volumes()[sparse_moves]).all()


def test_narrower_lines_deposit_less() -> None:
    narrow = sliced(balanced(part(), 0.9)).toolpath
    assert narrow.deposited_volume() < _plain().toolpath.deposited_volume()


def test_a_field_that_changes_across_the_part_changes_the_widths_across_it() -> None:
    shares = np.ones((3, 3, 3))
    shares[1:, :, :] = 1.4  # wider towards +x, from the middle of the part
    field = WidthField(np.array([80.0, 70.0, -1.0]), 20.0, shares)
    balance = Balance(HOME, np.zeros(3), np.array([0.0, 0.0, 1.0]), BalanceGoal.ADD, field)
    tp = sliced(dataclasses.replace(part(), balance=balance)).toolpath
    lines = (tp.feature == SPARSE) & np.r_[False, tp.extruding]
    x, w = tp.pos[lines, 0], tp.width[lines]
    assert w.max() > w.min() * 1.1
    assert np.corrcoef(x, w)[0, 1] > 0.5


# ------------------------------------------------------------------ moved and turned
def test_the_part_moved_and_turned_on_the_bed_prints_the_same_lines() -> None:
    home = sliced(balanced(part(), 1.15)).toolpath
    moved = sliced(balanced(part(), 1.15, home=HOME).with_transform(MOVED))
    same_lines(home, undone(moved, HOME, MOVED), atol=1e-6)
    assert moved.lost_balance == ()
    low = MOVED.apply(box_mesh().vertices)[:, :2].min(axis=0)
    assert moved.toolpath.pos[:, :2].min(axis=0) == pytest.approx(low, abs=2.0)


@pytest.mark.parametrize("pattern", ["cubic", "grid", "gyroid", "rectilinear"])
def test_every_pattern_follows_the_part(pattern: str) -> None:
    config = settings(pattern=pattern)
    home = sliced(balanced(part(), 1.1), config=config).toolpath
    moved = sliced(balanced(part(), 1.1, home=HOME).with_transform(MOVED), config=config)
    same_lines(home, undone(moved, HOME, MOVED), atol=1e-6)


def test_a_part_that_is_not_balanced_is_laid_out_where_it_lies() -> None:
    """Without a balance the infill is cut by the bed, so it isn't the same after a move."""
    home = sliced(part(transform=HOME)).toolpath
    moved = sliced(part(transform=MOVED)).toolpath
    back = dataclasses.replace(moved, pos=move_between(HOME, MOVED).undo(moved.pos))
    assert len(back) != len(home) or not np.allclose(back.pos, home.pos, atol=1e-6)


def test_a_copy_of_the_part_elsewhere_prints_the_same_lines_beside_it() -> None:
    first = balanced(part("one", HOME), 1.1)
    elsewhere = Transform.from_parts((20.0, 130.0, 0.0), (0.0, 0.0, 200.0))
    copy = dataclasses.replace(first, id="two", name="two").with_transform(elsewhere)
    result = sliced(first, copy)
    assert result.lost_balance == ()
    here = keyed_lines(result.toolpath, inside=HOME)
    back = dataclasses.replace(
        result.toolpath, pos=move_between(HOME, elsewhere).undo(result.toolpath.pos)
    )
    there = keyed_lines(back, inside=HOME)
    assert sum(here.values()) > 500
    assert there == here


def test_the_lines_stay_the_same_beside_another_part() -> None:
    neighbour = part("b", Transform.from_parts((30.0, 120.0, 0.0)), box_mesh(15.0, 15.0, 6.0))
    at_home = sliced(balanced(part("a", HOME), 1.15), neighbour).toolpath
    body = balanced(part("a", HOME), 1.15, home=HOME).with_transform(MOVED)
    moved = sliced(body, neighbour).toolpath
    back = dataclasses.replace(moved, pos=move_between(HOME, MOVED).undo(moved.pos))
    assert keyed_lines(back, inside=HOME) == keyed_lines(at_home, inside=HOME)


def test_a_balanced_part_beside_a_plain_one_leaves_the_plain_one_alone() -> None:
    where = Transform.from_parts((30.0, 120.0, 0.0))
    other = part("b", where, box_mesh(15.0, 15.0, 6.0))
    with_balance = sliced(balanced(part("a", HOME), 1.3), other).toolpath
    without = sliced(part("a", HOME), other).toolpath
    footprint = keyed_lines(
        without, inside=where, unordered=True
    )  # (the box is bigger than the part: fine)
    assert sum(footprint.values()) > 100
    assert keyed_lines(with_balance, inside=where, unordered=True) == footprint


def test_the_layers_are_still_labelled_in_order() -> None:
    tp = sliced(balanced(part(), 1.1, home=HOME).with_transform(MOVED)).toolpath
    assert (np.diff(tp.layer[1:][tp.extruding]) >= -1e-9).all()
    assert tp.pos[1:][tp.extruding, 2].max() == pytest.approx(8.0, abs=1e-6)


def test_brim_lines_may_differ_after_a_move_but_nothing_else_may() -> None:
    config = settings(brim="outer")
    home = sliced(balanced(part(), 1.1), config=config).toolpath
    moved = sliced(balanced(part(), 1.1, home=HOME).with_transform(MOVED), config=config)
    back = undone(moved, HOME, MOVED)
    assert (home.feature == BRIM).any()
    assert (back.feature == BRIM).any()
    # (the first layer's fill may run the other way: it starts where the brim ended)
    assert keyed_lines(home, brim=False, unordered=True) == keyed_lines(
        back, brim=False, unordered=True
    )


# ----------------------------------------------------------------------------- lost
@pytest.mark.parametrize(
    "after",
    [
        Transform.from_parts((80.0, 80.0, 0.0), (0.0, 0.0, 0.0), (1.1, 1.1, 1.0)),
        Transform.from_parts((80.0, 80.0, 0.0), (0.0, 0.0, 0.0), (1.0, 1.0, 1.2)),
    ],
    ids=["scaled in the plane", "scaled up"],
)
def test_a_scaled_part_is_named_and_sliced_like_any_other(after: Transform) -> None:
    body = balanced(part(), 1.3, home=HOME).with_transform(after)
    result = sliced(body)
    assert result.lost_balance == ("part",)
    plain = sliced(dataclasses.replace(body, balance=None)).toolpath
    same_lines(plain, result.toolpath, atol=0.0)  # the widths are not used


def test_a_tilted_part_is_named() -> None:
    tilted = drop_to_plate(
        part().with_transform(Transform.from_parts((80.0, 80.0, 0.0), (8.0, 0.0, 0.0)))
    )
    result = sliced(balanced(tilted, 1.3, home=HOME))
    assert result.lost_balance == ("part",)
    assert result.toolpath.extruding.any()


def test_a_lifted_part_is_not_balanced_any_more() -> None:
    lifted = part().with_transform(Transform.from_parts((80.0, 80.0, 0.00002)))
    try:
        result = sliced(balanced(lifted, 1.3, home=HOME))
    except SliceError:  # a part that floats is refused before that
        return
    assert result.lost_balance == ("part",)


def test_only_the_parts_that_lost_it_are_named() -> None:
    good = balanced(part("good", HOME), 1.1)
    far = Transform.from_parts((30.0, 130.0, 0.0), (0.0, 0.0, 0.0), (1.2, 1.2, 1.0))
    bad = balanced(part("bad", HOME), 1.1, home=HOME).with_transform(far)
    plain = part("plain", Transform.from_parts((120.0, 130.0, 0.0)), box_mesh(10.0, 10.0, 6.0))
    assert sliced(good, bad, plain).lost_balance == ("bad",)


# -------------------------------------------------------------------------- overlaps
def test_a_balanced_part_that_overlaps_another_is_a_slice_error() -> None:
    other = part("other", Transform.from_parts((90.0, 85.0, 0.0)))
    with pytest.raises(SliceError, match="overlaps another part"):
        sliced(balanced(part("a", HOME), 1.1), other)


def test_it_does_not_matter_which_comes_first() -> None:
    other = part("other", Transform.from_parts((90.0, 85.0, 0.0)))
    with pytest.raises(SliceError, match="overlaps"):
        sliced(other, balanced(part("a", HOME), 1.1))


def test_two_balanced_parts_that_overlap_are_refused() -> None:
    a = balanced(part("a", HOME), 1.1)
    b = balanced(part("b", Transform.from_parts((95.0, 90.0, 0.0))), 1.1)
    with pytest.raises(SliceError, match="overlaps"):
        sliced(a, b)


def test_parts_that_only_touch_are_fine() -> None:
    a = balanced(part("a", HOME), 1.1)
    b = part("b", Transform.from_parts((102.0, 80.0, 0.0)))
    assert sliced(a, b).toolpath.extruding.any()


# ------------------------------------------------------------------------- modifiers
def modifier(transform: Transform, density: float = 60.0) -> Body:
    body = body_from_mesh("mod", "mod", box_mesh(10.0, 10.0, 8.0), role=Role.MODIFIER)
    return dataclasses.replace(body.with_transform(transform), infill_density_pct=density)


def test_a_modifier_inside_a_balanced_part_moves_with_it() -> None:
    inside = Transform.from_parts((85.0, 85.0, 0.0))
    home = sliced(balanced(part(), 1.1), modifier(inside)).toolpath
    moved_modifier = modifier(Transform(matrix_of(move_between(HOME, MOVED)) @ inside.matrix))
    moved = sliced(balanced(part(), 1.1, home=HOME).with_transform(MOVED), moved_modifier)
    same_lines(home, undone(moved, HOME, MOVED), atol=1e-6)
    plain = sliced(balanced(part(), 1.1)).toolpath
    assert home.deposited_volume() > plain.deposited_volume()  # the modifier did something


def test_a_modifier_that_stays_put_while_the_part_moves_no_longer_touches_it() -> None:
    stays = modifier(Transform.from_parts((85.0, 85.0, 0.0)))
    body = balanced(part(), 1.1, home=HOME).with_transform(MOVED)
    with_modifier = sliced(body, stays).toolpath
    without = sliced(body).toolpath
    assert with_modifier.deposited_volume() == pytest.approx(without.deposited_volume(), rel=1e-9)


# ----------------------------------------------------------------------- anchored part
@pytest.mark.slow
def test_an_anchored_roof_with_a_tilted_plane_keeps_its_lines_when_moved(
    dev_bodies: tuple[Body, Body],
) -> None:
    roof = dev_bodies[1]
    anchored = toggle_anchor_face(roof, int(np.flatnonzero(roof.face_ids == 2)[0]))
    config = settings()
    plain = slice_plate(Plate(bodies=(anchored,)), config).toolpath
    same = slice_plate(Plate(bodies=(balanced(anchored, 1.0),)), config).toolpath
    same_lines(plain, same, atol=1e-9)
    home = anchored.transform
    turn = Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 25.0)).matrix
    after = np.array(home.matrix)
    after[:3, :3] = turn[:3, :3] @ after[:3, :3]
    after[:3, 3] = turn[:3, :3] @ after[:3, 3] + np.array([-30.0, 25.0, 0.0])
    shifted = Transform(after)
    wide_home = slice_plate(Plate(bodies=(balanced(anchored, 1.15),)), config).toolpath
    moved_body = balanced(anchored, 1.15, home=home).with_transform(shifted)
    moved = slice_plate(Plate(bodies=(moved_body,)), config)
    assert moved.lost_balance == ()
    back = dataclasses.replace(
        moved.toolpath, pos=move_between(home, shifted).undo(moved.toolpath.pos)
    )
    same_lines(wide_home, back, atol=1e-6)
