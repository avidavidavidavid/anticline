"""``_travel`` clears the layer's highest point along its path (2026-12-06)."""

from __future__ import annotations

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.slicing.planner import SHORT_TRAVEL_MAX_RISE_MM, SliceSettings, _travel
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

SETTINGS = SliceSettings()
LABEL = 3.0


def _start(at: tuple[float, float, float], label: float = LABEL) -> ToolpathBuilder:
    builder = ToolpathBuilder()
    builder.travel_to([list(at)], feed=100.0, layer=label)
    return builder


def _moves(builder: ToolpathBuilder) -> Toolpath:
    return builder.build()


def _bump(xy: NDArray[np.float64]) -> NDArray[np.float64]:
    """A layer at z = 1 with a 3 mm crest between x = 8 and x = 12."""
    x = xy[:, 0]
    return np.where((x > 8.0) & (x < 12.0), 4.0, 1.0).astype(np.float64)


def _nan(xy: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.full(len(xy), np.nan)


def test_lifted_travel_clears_a_crest_higher_than_both_ends() -> None:
    builder = _start((0.0, 0.0, 1.0))
    _travel(builder, np.array([20.0, 0.0, 1.0]), SETTINGS, LABEL, _bump)
    path = _moves(builder)
    assert path.pos[1:, 2].max() == pytest.approx(4.0 + SETTINGS.z_hop_mm, abs=1e-6)
    assert np.all(path.feature == Feature.TRAVEL)
    assert path.pos[-1] == pytest.approx([20.0, 0.0, 1.0], abs=1e-9)
    # The lifted leg is level and spans the whole XY path.
    high = path.pos[path.pos[:, 2] > 4.0]
    assert high[:, 0].min() == pytest.approx(0.0, abs=1e-9)
    assert high[:, 0].max() == pytest.approx(20.0, abs=1e-9)


def test_lifted_travel_without_z_of_clears_only_its_ends() -> None:
    builder = _start((0.0, 0.0, 1.0))
    _travel(builder, np.array([20.0, 0.0, 1.5]), SETTINGS, LABEL)
    path = _moves(builder)
    assert path.pos[1:, 2].max() == pytest.approx(1.5 + SETTINGS.z_hop_mm, abs=1e-6)


def test_ends_still_count_when_the_path_is_lower() -> None:
    builder = _start((0.0, 0.0, 5.0))
    _travel(builder, np.array([20.0, 0.0, 1.0]), SETTINGS, LABEL, _bump)
    assert _moves(builder).pos[1:, 2].max() == pytest.approx(5.0 + SETTINGS.z_hop_mm, abs=1e-6)


def test_z_of_all_nan_falls_back_to_the_ends() -> None:
    builder = _start((0.0, 0.0, 1.0))
    _travel(builder, np.array([20.0, 0.0, 1.5]), SETTINGS, LABEL, _nan)
    assert _moves(builder).pos[1:, 2].max() == pytest.approx(1.5 + SETTINGS.z_hop_mm, abs=1e-6)


def test_z_of_partly_nan_uses_the_finite_samples() -> None:
    def partly(xy: NDArray[np.float64]) -> NDArray[np.float64]:
        z = _bump(xy)
        z[xy[:, 0] < 3.0] = np.nan
        return z

    builder = _start((0.0, 0.0, 1.0))
    _travel(builder, np.array([20.0, 0.0, 1.0]), SETTINGS, LABEL, partly)
    assert _moves(builder).pos[1:, 2].max() == pytest.approx(4.0 + SETTINGS.z_hop_mm, abs=1e-6)


def test_short_same_layer_travel_goes_straight() -> None:
    target = np.array([0.5, 0.0, 1.0 + SHORT_TRAVEL_MAX_RISE_MM])
    assert SETTINGS.retraction_min_travel_mm > 0.5
    builder = _start((0.0, 0.0, 1.0))
    _travel(builder, target, SETTINGS, LABEL, _bump)
    path = _moves(builder)
    assert len(path) == 2
    assert path.pos[-1] == pytest.approx(target, abs=1e-9)


def test_short_travel_with_a_bigger_rise_still_lifts() -> None:
    target = np.array([0.5, 0.0, 1.0 + SHORT_TRAVEL_MAX_RISE_MM + 0.1])
    builder = _start((0.0, 0.0, 1.0))
    _travel(builder, target, SETTINGS, LABEL, _bump)
    path = _moves(builder)
    assert len(path) > 2
    assert path.pos[1:, 2].max() >= target[2] + SETTINGS.z_hop_mm - 1e-6


def test_short_travel_onto_a_new_layer_lifts() -> None:
    builder = _start((0.0, 0.0, 1.0), label=LABEL - 1.0)
    _travel(builder, np.array([0.5, 0.0, 1.1]), SETTINGS, LABEL, _bump)
    assert len(_moves(builder)) > 2


def test_first_move_of_the_print_arrives_from_above() -> None:
    builder = ToolpathBuilder()
    _travel(builder, np.array([5.0, 5.0, 1.0]), SETTINGS, LABEL, _bump)
    path = _moves(builder)
    assert path.pos[0, 2] == pytest.approx(1.0 + SETTINGS.z_hop_mm, abs=1e-9)
    assert path.pos[-1] == pytest.approx([5.0, 5.0, 1.0], abs=1e-9)
