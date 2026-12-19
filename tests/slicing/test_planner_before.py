"""End-to-end test of Fade from bottom through ``slice_plate`` (ADR-0013)."""

from __future__ import annotations

import dataclasses
import functools

import numpy as np
import pytest

from anticline.model.body import AnchorBeforeMode
from anticline.slicing.planner import SliceResult, SliceSettings, slice_plate
from anticline.testprints import pillar_plate
from anticline.toolpath.ir import Feature

SLOPE_LIMIT_DEG = 11.5
SLACK_MM = 1e-3


@functools.cache
def _result(mode: AnchorBeforeMode) -> SliceResult:
    plate = pillar_plate("wave_surface")
    anchor = plate.bodies[1]
    plate = plate.with_body(dataclasses.replace(anchor, anchor_before_mode=mode))
    return slice_plate(plate, SliceSettings(), slope_limit_deg=SLOPE_LIMIT_DEG)


def _first_curved_layer(result: SliceResult) -> int:
    """The lowest layer label whose beads are not all at one height."""
    path = result.toolpath
    rows = np.flatnonzero(path.feature != Feature.TRAVEL)
    labels = path.layer[rows]
    z = path.pos[rows, 2]
    for label in np.unique(labels):
        if np.ptp(z[labels == label]) > 0.01:
            return int(label)
    raise AssertionError("no curved layer")


@pytest.mark.slow
def test_fade_from_bottom_curves_the_layers_from_much_lower() -> None:
    fade = _first_curved_layer(_result(AnchorBeforeMode.FADE_FROM_BOTTOM))
    flat = _first_curved_layer(_result(AnchorBeforeMode.BLEND_FROM_FLAT))
    assert fade + 10 < flat


@pytest.mark.slow
@pytest.mark.parametrize(
    "mode", [AnchorBeforeMode.FADE_FROM_BOTTOM, AnchorBeforeMode.BLEND_FROM_FLAT]
)
def test_bead_heights_stay_between_tmin_and_h(mode: AnchorBeforeMode) -> None:
    settings = SliceSettings()
    path = _result(mode).toolpath
    heights = path.height[path.feature != Feature.TRAVEL].astype(np.float64)
    assert heights.min() >= settings.min_layer_mm - SLACK_MM
    assert heights.max() <= settings.layer_height_mm + SLACK_MM
