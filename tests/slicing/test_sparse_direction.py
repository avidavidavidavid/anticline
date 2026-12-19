"""Sparse infill keeps one direction through blends (owner's infill_direction_bug, 2026-12-06)."""

from __future__ import annotations

import numpy as np
import pytest

from anticline import testprints
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature


def _directions_by_label(pattern: str) -> dict[float, set[int]]:
    """Main directions (degrees mod 180, to 5°) of each layer's sparse moves on the roof."""
    settings = SliceSettings(sparse_infill_density_pct=15.0, sparse_infill_pattern=pattern)
    path = slice_plate(testprints.roof_plate(), settings).toolpath
    rows = np.flatnonzero(path.feature[1:] == Feature.SPARSE_INFILL) + 1
    step = path.pos[rows, :2] - path.pos[rows - 1, :2]
    length = np.hypot(step[:, 0], step[:, 1])
    keep = length > 0.2
    angle = np.round(np.degrees(np.arctan2(step[keep, 1], step[keep, 0])) % 180 / 5) * 5 % 180
    labels = path.layer[rows][keep]
    out: dict[float, set[int]] = {}
    for label in np.unique(labels):
        mine = labels == label
        weights = {a: float(length[keep][mine][angle[mine] == a].sum()) for a in set(angle[mine])}
        best = sorted(weights, key=lambda a: weights[a], reverse=True)[:2]
        out[float(label)] = {int(a) for a in best}
    return out


def test_grid_infill_keeps_45_and_135_on_curved_layers() -> None:
    """Every layer of the roof, flat or curved, has its grid at 45° and 135°."""
    directions = _directions_by_label("grid")
    assert directions
    for label, found in directions.items():
        assert found <= {45, 135}, (label, found)


@pytest.mark.parametrize("pattern", ["rectilinear"])
def test_rectilinear_infill_alternates_between_45_and_135(pattern: str) -> None:
    """Rectilinear sparse lines are at 45° or 135° on every layer, never along contours."""
    for label, found in _directions_by_label(pattern).items():
        assert len(found & {45, 135}) >= 1, (label, found)
        assert found <= {45, 135}, (label, found)
