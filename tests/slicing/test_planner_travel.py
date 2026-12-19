"""Short travels on curved layers go straight (owner's S17 prints, 2026-12-06)."""

from __future__ import annotations

import numpy as np

from anticline import testprints
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath


def _hops_per_layer(path: Toolpath) -> dict[float, int]:
    """Z-only travel rows (lifts and lowers) per layer label."""
    step = np.diff(path.pos, axis=0)
    travel = path.feature[1:] == Feature.TRAVEL
    z_only = travel & (np.hypot(step[:, 0], step[:, 1]) < 1e-9) & (np.abs(step[:, 2]) > 1e-9)
    labels = path.layer[1:][z_only]
    values, counts = np.unique(labels, return_counts=True)
    return dict(zip(values.tolist(), counts.tolist(), strict=True))


def test_curved_layers_hop_only_for_long_travels() -> None:
    """On the wave pillar's curved layers, short travels between neighbouring lines no
    longer hop: the hops left are a handful per layer, not one per infill line."""
    settings = SliceSettings(sparse_infill_density_pct=15.0)
    path = slice_plate(testprints.pillar_plate("wave_surface"), settings).toolpath
    extruding = np.concatenate([[False], path.extruding])
    curved = [
        float(label)
        for label in np.unique(path.layer[extruding])
        if np.ptp(path.pos[extruding & (path.layer == label), 2]) > 0.05
    ]
    assert len(curved) > 10
    hops = _hops_per_layer(path)
    worst = max(hops.get(label, 0) for label in curved)
    assert worst <= 40, worst  # it was about 92 (46 hops) before the fix


def test_every_layer_change_still_lifts() -> None:
    """The first travel onto a new layer lifts, even when it is short and only a layer
    higher: a straight climb up a slope could cut through the layer just printed."""
    path = slice_plate(testprints.pillar_plate("angled_surface"), SliceSettings()).toolpath
    labels = path.layer
    changes = np.flatnonzero(np.diff(labels) != 0) + 1  # first row of each new label
    for row in changes[:80]:
        # The row before the new layer's first extrusion is the end of a lowering leg
        # or a lift: a lifted travel goes above both ends.
        travel_rows = np.flatnonzero(path.feature[row : row + 6] == Feature.TRAVEL) + row
        if len(travel_rows) == 0:
            continue
        top = float(path.pos[travel_rows, 2].max())
        assert top > float(path.pos[row - 1, 2]) + 0.1, row
