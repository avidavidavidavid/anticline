"""Tests for ``ToolpathBuilder.moved``: planning where a part was, printing where it is."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.transform import BedMove, Transform
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

F64 = NDArray[np.float64]
angle = st.floats(-180.0, 180.0)
offset = st.floats(-100.0, 100.0)


def move_of(x: float, y: float, turn: float) -> BedMove:
    move = BedMove.between(
        Transform.identity(), Transform.from_parts((x, y, 0.0), (0.0, 0.0, turn))
    )
    assert move is not None
    return move


def plan(builder: ToolpathBuilder) -> None:
    """A little job: travel in, a wall with changing size, a hop, a line, a lifted travel."""
    builder.travel_to([[10.0, 10.0, 0.4]], feed=100.0, layer=0.0)
    builder.extrude(
        [[10.0, 10.0, 0.2], [30.0, 10.0, 0.2], [30.0, 25.0, 0.25]],
        width=[0.4, 0.5, 0.45],
        height=[0.2, 0.2, 0.25],
        feed=40.0,
        feature=Feature.OUTER_WALL,
        layer=0.0,
    )
    builder.extrude(  # starts elsewhere: the builder travels there itself
        [[12.0, 14.0, 0.2], [28.0, 14.0, 0.2]],
        width=0.42,
        height=0.2,
        feed=60.0,
        feature=Feature.SPARSE_INFILL,
        layer=0.0,
    )
    builder.travel_to(
        [[28.0, 14.0, 0.6], [15.0, 20.0, 0.6], [15.0, 20.0, 0.2]], feed=150.0, layer=0.0
    )
    builder.extrude(
        [[15.0, 20.0, 0.2], [20.0, 20.0, 0.2]],
        width=0.42,
        height=0.2,
        feed=60.0,
        feature=Feature.SOLID_INFILL,
        layer=0.0,
    )


def plain() -> Toolpath:
    builder = ToolpathBuilder()
    plan(builder)
    return builder.build()


def moved(move: BedMove | None) -> Toolpath:
    builder = ToolpathBuilder()
    with builder.moved(move):
        plan(builder)
    return builder.build()


def same_but_place(a: Toolpath, b: Toolpath) -> None:
    for name in ("width", "height", "feed", "feature", "layer", "tool_id", "region_id"):
        assert np.array_equal(getattr(a, name), getattr(b, name), equal_nan=True), name
    assert np.array_equal(a.tool_axis, b.tool_axis)


@settings(deadline=None)
@given(x=offset, y=offset, turn=angle)
def test_positions_move_and_everything_else_stays(x: float, y: float, turn: float) -> None:
    move = move_of(x, y, turn)
    base, shifted = plain(), moved(move)
    assert len(shifted) == len(base)
    assert shifted.pos == pytest.approx(move.apply(base.pos), abs=1e-9)
    assert shifted.pos[:, 2].tolist() == base.pos[:, 2].tolist()
    same_but_place(base, shifted)


@settings(deadline=None)
@given(x=offset, y=offset, turn=angle)
def test_lengths_and_volumes_are_unchanged(x: float, y: float, turn: float) -> None:
    base, shifted = plain(), moved(move_of(x, y, turn))
    assert shifted.segment_lengths() == pytest.approx(base.segment_lengths(), abs=1e-9)
    assert shifted.segment_volumes() == pytest.approx(base.segment_volumes(), abs=1e-9)
    assert shifted.deposited_volume() == pytest.approx(base.deposited_volume(), rel=1e-12)
    assert shifted.extruding.tolist() == base.extruding.tolist()


def test_no_move_changes_nothing_at_all() -> None:
    base, same = plain(), moved(None)
    assert np.array_equal(base.pos, same.pos)
    same_but_place(base, same)


def test_a_move_that_stays_changes_nothing() -> None:
    stay = BedMove.between(Transform.identity(), Transform.identity())
    assert np.array_equal(plain().pos, moved(stay).pos)


# ---------------------------------------------------------------------------- position
def test_inside_the_block_the_position_is_read_as_before_the_move() -> None:
    move = move_of(50.0, -20.0, 33.0)
    builder = ToolpathBuilder()
    with builder.moved(move):
        builder.travel_to([[10.0, 20.0, 1.0]], feed=100.0)
        here = builder.position
        assert here is not None
        assert here == pytest.approx([10.0, 20.0, 1.0], abs=1e-9)


def test_right_after_the_block_the_position_is_where_the_nozzle_is() -> None:
    move = move_of(50.0, -20.0, 33.0)
    builder = ToolpathBuilder()
    with builder.moved(move):
        builder.travel_to([[10.0, 20.0, 1.0]], feed=100.0)
    placed = move.apply(np.array([[10.0, 20.0, 1.0]]))[0]
    assert builder.position == pytest.approx(placed, abs=1e-9)
    assert builder.build().pos[-1] == pytest.approx(placed, abs=1e-9)


def leave_with_an_error(builder: ToolpathBuilder, move: BedMove) -> None:
    with builder.moved(move):
        builder.travel_to([[10.0, 20.0, 1.0]], feed=100.0)
        raise RuntimeError("halfway")


def test_the_position_is_right_after_the_block_also_when_an_exception_leaves_it() -> None:
    move = move_of(50.0, -20.0, 33.0)
    builder = ToolpathBuilder()
    with pytest.raises(RuntimeError, match="halfway"):
        leave_with_an_error(builder, move)
    placed = move.apply(np.array([[10.0, 20.0, 1.0]]))[0]
    assert builder.position == pytest.approx(placed, abs=1e-9)
    # Later points are taken as they are again.
    builder.travel_to([[0.0, 0.0, 0.0]], feed=100.0)
    assert builder.position == pytest.approx([0.0, 0.0, 0.0])


def one_point_extrusion(builder: ToolpathBuilder) -> None:
    with builder.moved(move_of(5.0, 5.0, 10.0)):
        builder.extrude(
            [[0.0, 0.0, 0.2]], width=0.4, height=0.2, feed=50.0, feature=Feature.OUTER_WALL
        )


def test_a_bad_call_inside_the_block_still_leaves_it() -> None:
    builder = ToolpathBuilder()
    with (
        pytest.raises(ValueError, match="at least 2 points"),
        builder.moved(move_of(5.0, 5.0, 10.0)),
    ):
        builder.extrude(
            [[0.0, 0.0, 0.2]], width=0.4, height=0.2, feed=50.0, feature=Feature.OUTER_WALL
        )
    builder.travel_to([[1.0, 2.0, 3.0]], feed=10.0)
    assert builder.position == pytest.approx([1.0, 2.0, 3.0])


def test_blocks_nest_and_the_outer_move_comes_back() -> None:
    outer, inner = move_of(10.0, 0.0, 0.0), move_of(0.0, 5.0, 0.0)
    builder = ToolpathBuilder()
    with builder.moved(outer):
        builder.travel_to([[0.0, 0.0, 0.0]], feed=10.0)
        with builder.moved(inner):
            builder.travel_to([[0.0, 0.0, 0.0]], feed=10.0)
        builder.travel_to([[1.0, 1.0, 0.0]], feed=10.0)
    pos = builder.build().pos
    assert pos[0].tolist() == [10.0, 0.0, 0.0]
    assert pos[1].tolist() == [0.0, 5.0, 0.0]
    assert pos[2].tolist() == [11.0, 1.0, 0.0]


def test_no_position_before_the_first_move_inside_or_outside() -> None:
    builder = ToolpathBuilder()
    assert builder.position is None
    with builder.moved(move_of(1.0, 2.0, 3.0)):
        assert builder.position is None


def test_a_planner_that_reads_the_position_gets_a_consistent_job() -> None:
    """Planning from ``position`` inside the block gives the same job as without a move."""
    move = move_of(33.0, 44.0, 71.0)
    builder = ToolpathBuilder()
    with builder.moved(move):
        builder.travel_to([[5.0, 5.0, 0.2]], feed=100.0)
        for _ in range(3):
            here = builder.position
            assert here is not None
            builder.extrude(
                [[here[0], here[1], 0.2], [here[0] + 4.0, here[1], 0.2]],
                width=0.4,
                height=0.2,
                feed=50.0,
                feature=Feature.OUTER_WALL,
            )
    base = ToolpathBuilder()
    base.travel_to([[5.0, 5.0, 0.2]], feed=100.0)
    for _ in range(3):
        here = base.position
        assert here is not None
        base.extrude(
            [[here[0], here[1], 0.2], [here[0] + 4.0, here[1], 0.2]],
            width=0.4,
            height=0.2,
            feed=50.0,
            feature=Feature.OUTER_WALL,
        )
    assert builder.build().pos == pytest.approx(move.apply(base.build().pos), abs=1e-9)
