"""End-to-end tests of the continue modes through ``slice_plate`` (ADR-0013)."""

from __future__ import annotations

import dataclasses
import functools
import itertools

import numpy as np
import pytest

from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import AnchorBeforeMode, AnchorMode
from anticline.sim.collision import check_print
from anticline.slicing.planner import SliceResult, SliceSettings, slice_plate
from anticline.testprints import pillar_plate
from anticline.toolpath.ir import Feature

SLOPE_LIMIT_DEG = 11.5
SLACK_MM = 1e-3
AFTER = (AnchorMode.BLEND_TO_FLAT, AnchorMode.CONTINUE_TO_TOP)
BEFORE = (AnchorBeforeMode.BLEND_FROM_FLAT, AnchorBeforeMode.CONTINUE_FROM_BOTTOM)
COMBOS = list(itertools.product(AFTER, BEFORE))
PART_TOP_MM = 20.0


@functools.cache
def _result(after: AnchorMode, before: AnchorBeforeMode) -> SliceResult:
    plate = pillar_plate("wave_surface")
    anchor = dataclasses.replace(plate.bodies[1], anchor_mode=after, anchor_before_mode=before)
    return slice_plate(plate.with_body(anchor), SliceSettings(), slope_limit_deg=SLOPE_LIMIT_DEG)


def _curved_labels(result: SliceResult) -> list[float]:
    """Layer labels whose beads are not all at one height, in order."""
    path = result.toolpath
    rows = np.flatnonzero(path.feature != Feature.TRAVEL)
    labels = path.layer[rows]
    z = path.pos[rows, 2]
    return [float(v) for v in np.unique(labels) if np.ptp(z[labels == v]) > 0.01]


@pytest.mark.slow
@pytest.mark.parametrize(("after", "before"), COMBOS)
def test_bead_heights_stay_between_tmin_and_h(after: AnchorMode, before: AnchorBeforeMode) -> None:
    settings = SliceSettings()
    path = _result(after, before).toolpath
    heights = path.height[path.feature != Feature.TRAVEL].astype(np.float64)
    assert heights.min() >= settings.min_layer_mm - SLACK_MM
    assert heights.max() <= settings.layer_height_mm + SLACK_MM


@pytest.mark.slow
@pytest.mark.parametrize(("after", "before"), COMBOS)
def test_the_print_passes_the_safety_check(after: AnchorMode, before: AnchorBeforeMode) -> None:
    machine = builtin_machine_configs()["bambu_a1_mini"]
    assert check_print(_result(after, before).toolpath, machine).ok


@pytest.mark.slow
def test_continue_from_bottom_curves_layers_from_near_the_first_layer() -> None:
    cont = _curved_labels(_result(AnchorMode.BLEND_TO_FLAT, AnchorBeforeMode.CONTINUE_FROM_BOTTOM))
    plain = _curved_labels(_result(AnchorMode.BLEND_TO_FLAT, AnchorBeforeMode.BLEND_FROM_FLAT))
    assert cont[0] + 10 < plain[0]
    assert cont[0] <= 3  # within the first few layers


@pytest.mark.slow
def test_continue_to_top_keeps_curved_layers_to_the_parts_top() -> None:
    cont = _result(AnchorMode.CONTINUE_TO_TOP, AnchorBeforeMode.BLEND_FROM_FLAT)
    plain = _result(AnchorMode.BLEND_TO_FLAT, AnchorBeforeMode.BLEND_FROM_FLAT)
    last_cont = _curved_labels(cont)[-1]
    last_plain = _curved_labels(plain)[-1]
    assert last_cont > last_plain
    path = cont.toolpath
    rows = np.flatnonzero((path.feature != Feature.TRAVEL) & (path.layer == last_cont))
    assert path.pos[rows, 2].max() >= PART_TOP_MM - 1.0
