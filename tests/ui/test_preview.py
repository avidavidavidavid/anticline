"""Pure tests for the S8-lite preview geometry (no GPU, no Qt widgets)."""

from __future__ import annotations

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder
from anticline.ui.viewport import (
    COLOR_MODES,
    FEATURE_COLORS,
    RAMP_STOPS,
    UNKNOWN_FEATURE_COLOR,
    ramp_colors,
    toolpath_segments,
)


def _two_extrusions() -> Toolpath:
    """Travel to (0,0,0.2), outer wall to (10,0,0.2), travel away, then infill."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [10, 0, 0.2]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
    )
    b.extrude(
        [[20, 5, 0.2], [20, 15, 0.2], [30, 15, 0.4]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.SOLID_INFILL,
    )
    return b.build()


def test_empty_toolpath_gives_empty_arrays() -> None:
    positions, colors = toolpath_segments(Toolpath.empty())
    assert positions.shape == (0, 3)
    assert colors.shape == (0, 4)


def test_single_row_toolpath_gives_empty_arrays() -> None:
    b = ToolpathBuilder()
    b.travel_to([[1.0, 2.0, 3.0]], feed=100)
    path = b.build()
    assert len(path) == 1
    positions, colors = toolpath_segments(path)
    assert positions.shape == (0, 3)
    assert colors.shape == (0, 4)


def test_travel_only_toolpath_gives_empty_arrays() -> None:
    b = ToolpathBuilder()
    b.travel_to([[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]], feed=100)
    positions, colors = toolpath_segments(b.build())
    assert positions.shape == (0, 3)
    assert colors.shape == (0, 4)


def test_travel_moves_are_left_out() -> None:
    path = _two_extrusions()
    positions, colors = toolpath_segments(path)
    n_extruding = int(path.extruding.sum())
    assert n_extruding == 3
    assert positions.shape == (2 * n_extruding, 3)
    assert colors.shape == (2 * n_extruding, 4)
    # The travel from (10,0,0.2) to (20,5,0.2) is not drawn.
    travel_start = np.array([10.0, 0.0, 0.2], dtype=np.float32)
    assert not np.any(np.all(np.isclose(positions[0::2], travel_start, atol=1e-6), axis=1))


def test_each_extrusion_move_is_two_endpoints_in_print_order() -> None:
    path = _two_extrusions()
    positions, _colors = toolpath_segments(path)
    expected = [
        ([0, 0, 0.2], [10, 0, 0.2]),
        ([20, 5, 0.2], [20, 15, 0.2]),
        ([20, 15, 0.2], [30, 15, 0.4]),
    ]
    for k, (start, end) in enumerate(expected):
        assert positions[2 * k] == pytest.approx(start, abs=1e-6)
        assert positions[2 * k + 1] == pytest.approx(end, abs=1e-6)


def test_colours_follow_the_feature_of_each_move() -> None:
    _positions, colors = toolpath_segments(_two_extrusions())
    wall = FEATURE_COLORS[int(Feature.OUTER_WALL)]
    infill = FEATURE_COLORS[int(Feature.SOLID_INFILL)]
    assert colors[0] == pytest.approx(wall, abs=1e-6)
    assert colors[1] == pytest.approx(wall, abs=1e-6)
    for row in colors[2:]:
        assert row == pytest.approx(infill, abs=1e-6)


def test_every_known_feature_has_its_own_colour() -> None:
    for feature, colour in FEATURE_COLORS.items():
        b = ToolpathBuilder()
        b.extrude(
            [[0, 0, 0.2], [1, 0, 0.2]],
            width=0.4,
            height=0.2,
            feed=10,
            feature=Feature(feature),
        )
        _positions, colors = toolpath_segments(b.build())
        assert colors.shape == (2, 4)
        assert colors[0] == pytest.approx(colour, abs=1e-6)
    assert int(Feature.TRAVEL) not in FEATURE_COLORS


def test_unknown_feature_gets_the_fallback_colour() -> None:
    path = _two_extrusions()
    feature = path.feature.copy()
    feature[1] = 200  # a value no Feature member has
    odd = Toolpath(
        pos=path.pos,
        tool_axis=path.tool_axis,
        width=path.width,
        height=path.height,
        feed=path.feed,
        feature=feature,
        tool_id=path.tool_id,
        region_id=path.region_id,
        layer=path.layer,
    )
    _positions, colors = toolpath_segments(odd)
    assert colors[0] == pytest.approx(UNKNOWN_FEATURE_COLOR, abs=1e-6)
    assert colors[1] == pytest.approx(UNKNOWN_FEATURE_COLOR, abs=1e-6)


def test_dtypes_are_float32() -> None:
    positions, colors = toolpath_segments(_two_extrusions())
    assert positions.dtype == np.float32
    assert colors.dtype == np.float32
    empty_positions, empty_colors = toolpath_segments(Toolpath.empty())
    assert empty_positions.dtype == np.float32
    assert empty_colors.dtype == np.float32


# ------------------------------------------------------------ S17: colour modes


def _ramp(values: list[float], low: float, high: float) -> NDArray[np.float32]:
    return ramp_colors(np.array(values, dtype=np.float64), low, high)


def _thickening_line() -> Toolpath:
    """One line of three moves whose bead height grows 0.10, 0.15, 0.20, 0.20 mm."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [1, 0, 0.2], [2, 0, 0.2], [3, 0, 0.2]],
        width=0.42,
        height=[0.10, 0.15, 0.20, 0.20],
        feed=50.0,
        feature=Feature.OUTER_WALL,
    )
    return b.build()


def test_color_modes_are_feature_height_flow() -> None:
    assert COLOR_MODES == ("feature", "height", "flow")


def test_ramp_low_and_high_give_the_first_and_last_stop() -> None:
    colors = _ramp([2.0, 6.0], 2.0, 6.0)
    assert colors.shape == (2, 4)
    assert colors.dtype == np.float32
    assert colors[0] == pytest.approx(RAMP_STOPS[0], abs=1e-6)
    assert colors[1] == pytest.approx(RAMP_STOPS[-1], abs=1e-6)


def test_ramp_clamps_values_outside_the_range() -> None:
    colors = _ramp([-100.0, 100.0], 2.0, 6.0)
    assert colors[0] == pytest.approx(RAMP_STOPS[0], abs=1e-6)
    assert colors[1] == pytest.approx(RAMP_STOPS[-1], abs=1e-6)


def test_ramp_midpoint_is_the_middle_stop_and_quarters_are_stops() -> None:
    colors = _ramp([0.0, 0.25, 0.5, 0.75, 1.0], 0.0, 1.0)
    for got, stop in zip(colors, RAMP_STOPS, strict=True):
        assert got == pytest.approx(stop, abs=1e-6)


def test_ramp_interpolates_between_stops() -> None:
    colors = _ramp([0.125, 0.875], 0.0, 1.0)
    assert colors[0] == pytest.approx((RAMP_STOPS[0] + RAMP_STOPS[1]) / 2, abs=1e-6)
    assert colors[1] == pytest.approx((RAMP_STOPS[3] + RAMP_STOPS[4]) / 2, abs=1e-6)


@pytest.mark.parametrize("width", [0.0, 1e-15])
def test_ramp_zero_width_range_gives_the_middle_colour(width: float) -> None:
    colors = _ramp([1.0, 1.0, 5.0], 1.0, 1.0 + width)
    for row in colors:
        assert row == pytest.approx(RAMP_STOPS[len(RAMP_STOPS) // 2], abs=1e-6)


def test_ramp_is_monotone_along_the_ramp() -> None:
    """Green never falls as the value rises; the path is continuous and in range."""
    values = np.linspace(0.0, 1.0, 101)
    colors = ramp_colors(values, 0.0, 1.0)
    # Green rises along the whole viridis ramp.
    assert np.all(np.diff(colors[:, 1]) >= -1e-6)
    # Red rises from the third stop on (it dips over the first two steps).
    assert np.all(np.diff(colors[50:, 0]) >= -1e-6)
    # Continuous: no jump bigger than one stop-step over 1/100 of the range.
    assert np.abs(np.diff(colors, axis=0)).max() < 0.1
    assert np.all((colors >= 0.0) & (colors <= 1.0))


def test_ramp_empty_input() -> None:
    assert ramp_colors(np.zeros(0), 0.0, 1.0).shape == (0, 4)


def test_height_mode_colours_each_endpoint_on_the_ramp() -> None:
    positions, colors = toolpath_segments(_thickening_line(), "height")
    assert positions.shape == (6, 3)
    assert colors.shape == (6, 4)
    assert colors.dtype == np.float32
    # Heights 0.10 .. 0.20: the first endpoint is the low end, the last the high end.
    assert colors[0] == pytest.approx(RAMP_STOPS[0], abs=1e-5)
    assert colors[-1] == pytest.approx(RAMP_STOPS[-1], abs=1e-5)
    # Continuity: a move's end colour is the next move's start colour.
    assert colors[1] == pytest.approx(colors[2], abs=1e-6)
    assert colors[3] == pytest.approx(colors[4], abs=1e-6)
    # The middle endpoint (0.15 of 0.10 to 0.20) is the middle stop.
    assert colors[1] == pytest.approx(RAMP_STOPS[2], abs=1e-4)
    # The last move is constant, so both its ends match.
    assert colors[4] == pytest.approx(colors[5], abs=1e-6)


def test_flow_mode_colours_follow_the_flow_range() -> None:
    positions, colors = toolpath_segments(_thickening_line(), "flow")
    assert positions.shape == (6, 3)
    assert colors[0] == pytest.approx(RAMP_STOPS[0], abs=1e-5)
    assert colors[-1] == pytest.approx(RAMP_STOPS[-1], abs=1e-5)
    # Flow rises with height, so green never falls along the print order.
    assert np.all(np.diff(colors[0::2, 1]) >= -1e-6)


def test_constant_height_gives_the_middle_colour_in_height_mode() -> None:
    _positions, colors = toolpath_segments(_two_extrusions(), "height")
    for row in colors:
        assert row == pytest.approx(RAMP_STOPS[2], abs=1e-6)


def test_positions_are_identical_across_modes() -> None:
    path = _thickening_line()
    reference, _ = toolpath_segments(path)
    for mode in COLOR_MODES:
        positions, colors = toolpath_segments(path, mode)
        np.testing.assert_array_equal(positions, reference)
        assert colors.shape == (len(positions), 4)


def test_feature_mode_is_the_default_and_unchanged() -> None:
    path = _two_extrusions()
    default = toolpath_segments(path)
    explicit = toolpath_segments(path, "feature")
    np.testing.assert_array_equal(default[0], explicit[0])
    np.testing.assert_array_equal(default[1], explicit[1])
    assert explicit[1][0] == pytest.approx(FEATURE_COLORS[int(Feature.OUTER_WALL)], abs=1e-6)


def test_modes_leave_travel_out_and_handle_empty_toolpaths() -> None:
    for mode in COLOR_MODES:
        positions, colors = toolpath_segments(Toolpath.empty(), mode)
        assert positions.shape == (0, 3)
        assert colors.shape == (0, 4)
        b = ToolpathBuilder()
        b.travel_to([[0, 0, 0], [5, 0, 0]], feed=100)
        positions, colors = toolpath_segments(b.build(), mode)
        assert positions.shape == (0, 3)
        assert colors.shape == (0, 4)


@pytest.mark.parametrize("mode", ["", "Height", "speed", "none"])
def test_unknown_mode_raises_value_error(mode: str) -> None:
    with pytest.raises(ValueError, match="colour mode"):
        toolpath_segments(_two_extrusions(), mode)
    with pytest.raises(ValueError, match="colour mode"):
        toolpath_segments(Toolpath.empty(), mode)
