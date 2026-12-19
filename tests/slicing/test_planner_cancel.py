"""Stopping a slice ("[stop slicing]", owner 2026-12-06)."""

from __future__ import annotations

import pytest

from anticline import testprints
from anticline.slicing.planner import SliceCancelled, SliceSettings, slice_plate


def test_cancel_true_from_the_start_stops_the_slice() -> None:
    with pytest.raises(SliceCancelled):
        slice_plate(testprints.roof_plate(), SliceSettings(), cancel=lambda: True)


def test_cancel_after_some_layers_stops_the_slice() -> None:
    """The check runs between layers: it is asked many times and stops when told."""
    asked = 0

    def cancel() -> bool:
        nonlocal asked
        asked += 1
        return asked > 10

    with pytest.raises(SliceCancelled):
        slice_plate(testprints.roof_plate(), SliceSettings(), cancel=cancel)
    assert asked == 11


def test_cancel_never_true_slices_normally() -> None:
    result = slice_plate(testprints.roof_plate(), SliceSettings(), cancel=lambda: False)
    assert result.layer_count > 0


def test_cancelled_is_not_a_slice_error() -> None:
    """The app shows no error dialog for a stop the user asked for."""
    from anticline.slicing.planner import SliceError

    assert not issubclass(SliceCancelled, SliceError)
