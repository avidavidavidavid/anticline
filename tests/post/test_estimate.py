"""``estimate_print`` and ``format_duration``: the viewport's print estimate (black-box)."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from anticline.machine.config import MachineConfig
from anticline.post.bambu import (
    PostError,
    PostSettings,
    PrintEstimate,
    estimate_print,
    format_duration,
    generate_gcode,
)
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder


def _line(x0: float = 50.0, length: float = 40.0) -> Toolpath:
    """One 0.42 x 0.2 mm bead of ``length`` mm along X on the bed, at 50 mm/s."""
    b = ToolpathBuilder()
    b.travel_to([[x0, 50.0, 0.2]], feed=100.0, layer=0)
    b.extrude(
        [[x0, 50.0, 0.2], [x0 + length, 50.0, 0.2]],
        width=0.42,
        height=0.2,
        feed=50.0,
        feature=Feature.OUTER_WALL,
        layer=0,
    )
    return b.build()


# ------------------------------------------------------------- equals the G-code header


def test_estimate_equals_gcode_header_numbers(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    settings = PostSettings()
    est = estimate_print(cube_toolpath, a1_mini, settings)
    gcode = generate_gcode(
        cube_toolpath, machine=a1_mini, settings=settings, plate_type="textured_pei"
    )
    assert est.time_s == pytest.approx(gcode.estimated_time_s, abs=1e-6)
    assert est.filament_mm == pytest.approx(gcode.filament_mm, abs=1e-6)
    assert est.filament_mm3 == pytest.approx(gcode.filament_mm3, abs=1e-6)
    assert est.filament_g == pytest.approx(gcode.filament_g, abs=1e-9)


def test_estimate_is_positive_and_finite(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    est = estimate_print(cube_toolpath, a1_mini, PostSettings())
    for value in (est.time_s, est.filament_mm3, est.filament_mm, est.filament_g):
        assert math.isfinite(value)
        assert value > 0.0


def test_estimate_units_are_consistent(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    """mm = mm3 / filament area, g = mm3 / 1000 x density."""
    s = PostSettings()
    est = estimate_print(cube_toolpath, a1_mini, s)
    area = math.pi * (s.filament_diameter_mm / 2.0) ** 2
    assert est.filament_mm == pytest.approx(est.filament_mm3 / area, rel=1e-9)
    assert est.filament_g == pytest.approx(est.filament_mm3 / 1000.0 * s.filament_density_g_cm3)


def test_cube_filament_is_near_its_volume(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    """A 10 mm cube is 1000 mm3; the flow ratio (0.98) and shell gaps keep it within 15%."""
    est = estimate_print(cube_toolpath, a1_mini, PostSettings())
    assert est.filament_mm3 == pytest.approx(1000.0, rel=0.15)


# ------------------------------------------------------------------------ degenerate


def test_empty_toolpath_is_all_zeros(a1_mini: MachineConfig) -> None:
    assert estimate_print(Toolpath.empty(), a1_mini, PostSettings()) == PrintEstimate(
        0.0, 0.0, 0.0, 0.0
    )


def test_single_row_toolpath_is_all_zeros(a1_mini: MachineConfig) -> None:
    b = ToolpathBuilder()
    b.travel_to([[10.0, 10.0, 0.2]], feed=100.0)
    path = b.build()
    assert len(path) == 1
    assert estimate_print(path, a1_mini, PostSettings()) == PrintEstimate(0.0, 0.0, 0.0, 0.0)


def test_travel_only_toolpath_has_time_but_no_filament(a1_mini: MachineConfig) -> None:
    b = ToolpathBuilder()
    b.travel_to([[10.0, 10.0, 0.2], [60.0, 10.0, 0.2]], feed=100.0)
    est = estimate_print(b.build(), a1_mini, PostSettings())
    assert est.filament_mm3 == 0.0
    assert est.filament_mm == 0.0
    assert est.filament_g == 0.0
    assert est.time_s >= 0.0


def test_estimate_runs_no_safety_gate(a1_mini: MachineConfig) -> None:
    """A toolpath far off the bed is refused by export but still estimated."""
    path = _line(x0=-500.0)
    with pytest.raises(PostError):
        generate_gcode(path, machine=a1_mini, settings=PostSettings(), plate_type="textured_pei")
    est = estimate_print(path, a1_mini, PostSettings())
    assert est.time_s > 0.0
    assert est.filament_mm3 > 0.0


def test_straight_bead_filament_matches_hand_calculation(a1_mini: MachineConfig) -> None:
    """40 mm long: volume = length x area of the bead cross-section x flow ratio."""
    s = PostSettings()
    est = estimate_print(_line(length=40.0), a1_mini, s)
    cross_section = est.filament_mm3 / s.flow_ratio / 40.0
    # Rounded-rectangle bead model: between the plain rectangle and the full ellipse.
    assert 0.42 * 0.2 * 0.7 < cross_section < 0.42 * 0.2 * 1.05
    # A 40 mm bead at the 50 mm/s feed takes about 0.8 s (slow-down switched off).
    fast = estimate_print(_line(length=40.0), a1_mini, PostSettings(slow_down_layer_time_s=0.0))
    assert fast.time_s == pytest.approx(40.0 / 50.0, rel=0.1)
    # With the default 8 s layer target the lone layer is slowed to the 20 mm/s floor.
    assert est.time_s == pytest.approx(40.0 / s.slow_down_min_speed_mm_s, rel=0.1)


# ---------------------------------------------------------------------- sensitivities


def test_more_flow_ratio_means_more_filament(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    lo = estimate_print(cube_toolpath, a1_mini, PostSettings(flow_ratio=0.9))
    hi = estimate_print(cube_toolpath, a1_mini, PostSettings(flow_ratio=1.1))
    assert hi.filament_mm > lo.filament_mm
    assert hi.filament_mm3 > lo.filament_mm3
    assert hi.filament_g > lo.filament_g
    assert hi.filament_mm3 / lo.filament_mm3 == pytest.approx(1.1 / 0.9, rel=1e-9)
    assert hi.time_s == pytest.approx(lo.time_s, abs=1e-9)  # flow doesn't change the feeds


def test_density_scales_weight_only(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    base = estimate_print(cube_toolpath, a1_mini, PostSettings(filament_density_g_cm3=1.0))
    heavy = estimate_print(cube_toolpath, a1_mini, PostSettings(filament_density_g_cm3=2.0))
    assert heavy.filament_g == pytest.approx(2.0 * base.filament_g, rel=1e-9)
    assert heavy.filament_mm == pytest.approx(base.filament_mm, abs=1e-9)


def test_larger_filament_diameter_means_shorter_length(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    thin = estimate_print(cube_toolpath, a1_mini, PostSettings(filament_diameter_mm=1.75))
    thick = estimate_print(cube_toolpath, a1_mini, PostSettings(filament_diameter_mm=2.85))
    assert thick.filament_mm < thin.filament_mm
    assert thick.filament_mm3 == pytest.approx(thin.filament_mm3, rel=1e-9)


def test_small_layer_slow_down_raises_time(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    """The 10 mm cube's layers are quick, so a larger target slows them and adds time."""
    off = estimate_print(cube_toolpath, a1_mini, PostSettings(slow_down_layer_time_s=0.0))
    short = estimate_print(cube_toolpath, a1_mini, PostSettings(slow_down_layer_time_s=4.0))
    long_ = estimate_print(cube_toolpath, a1_mini, PostSettings(slow_down_layer_time_s=30.0))
    assert short.time_s >= off.time_s
    assert long_.time_s > short.time_s
    assert long_.time_s > off.time_s
    assert long_.filament_mm3 == pytest.approx(off.filament_mm3, rel=1e-9)  # filament unaffected


def test_slow_down_equals_gcode_for_other_settings(
    cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    """Still equal to the file's header when the slow-down and flow are changed."""
    s = dataclasses.replace(PostSettings(), slow_down_layer_time_s=30.0, flow_ratio=1.05)
    est = estimate_print(cube_toolpath, a1_mini, s)
    gcode = generate_gcode(cube_toolpath, machine=a1_mini, settings=s, plate_type="textured_pei")
    assert est.time_s == pytest.approx(gcode.estimated_time_s, abs=1e-6)
    assert est.filament_mm3 == pytest.approx(gcode.filament_mm3, abs=1e-6)


def test_estimate_does_not_mutate_toolpath(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    before = cube_toolpath.pos.copy()
    estimate_print(cube_toolpath, a1_mini, PostSettings())
    assert np.array_equal(before, cube_toolpath.pos)


# -------------------------------------------------------------------- format_duration


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0 s"),
        (59, "59 s"),
        (60, "1 min 0 s"),
        (125, "2 min 5 s"),
        (3599, "59 min 59 s"),
        (3600, "1 h 0 min"),
        (3725, "1 h 2 min"),
        (86400, "24 h 0 min"),
    ],
)
def test_format_duration(seconds: float, text: str) -> None:
    assert format_duration(seconds) == text


def test_format_duration_rounds_to_whole_seconds() -> None:
    assert format_duration(59.4) == "59 s"
    assert format_duration(59.6) == "1 min 0 s"


@pytest.mark.parametrize("seconds", [-1.0, -3600.0, -0.4])
def test_format_duration_negative_counts_as_zero(seconds: float) -> None:
    assert format_duration(seconds) == "0 s"


@pytest.mark.parametrize("seconds", [math.nan, math.inf, -math.inf])
def test_format_duration_non_finite_is_unknown(seconds: float) -> None:
    assert format_duration(seconds) == "unknown"
