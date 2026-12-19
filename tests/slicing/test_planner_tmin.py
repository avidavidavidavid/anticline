"""t_min respects the printer's minimum layer height (PLAN §2.1, review finding 2)."""

from __future__ import annotations

import pytest

from anticline import testprints
from anticline.slicing.planner import SliceError, SliceSettings, slice_plate


@pytest.mark.parametrize(
    ("height", "ratio", "floor", "expected"),
    [
        (0.2, 0.6, 0.08, 0.12),  # r·h above the floor
        (0.12, 0.6, 0.08, 0.08),  # the reviewer's case: r·h 0.072 is raised to 0.08
        (0.2, 0.3, 0.08, 0.08),  # a low ratio is raised to the floor
        (0.2, 0.3, 0.0, 0.06),  # no machine floor known (tests): r·h
    ],
)
def test_min_layer_is_the_larger_of_ratio_and_printer_minimum(
    height: float, ratio: float, floor: float, expected: float
) -> None:
    settings = SliceSettings(layer_height_mm=height, min_layer_ratio=ratio)
    assert settings.with_machine_limits(floor).min_layer_mm == pytest.approx(expected)


def test_layer_height_below_the_printer_minimum_is_refused() -> None:
    settings = SliceSettings(layer_height_mm=0.06).with_machine_limits(0.08)
    with pytest.raises(SliceError, match="below the printer's minimum"):
        slice_plate(testprints.roof_plate(), settings)


def test_blend_beads_never_go_below_the_printer_minimum() -> None:
    """On the roof at 0.12 mm layers (r·h = 0.072) no bead is thinner than 0.08 mm."""
    settings = SliceSettings(
        layer_height_mm=0.12, initial_layer_height_mm=0.12
    ).with_machine_limits(0.08)
    toolpath = slice_plate(testprints.roof_plate(), settings).toolpath
    heights = toolpath.height[toolpath.height > 0]
    assert float(heights.min()) >= 0.08 - 1e-3
