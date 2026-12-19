"""The export gate only trusts measured clearance cones (review finding 3, SEC-038)."""

from __future__ import annotations

import pytest

from anticline import testprints
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.placement import set_position
from anticline.model.project import Plate
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.sim.collision import check_print, gate_cone, machine_cone
from anticline.slicing.planner import SliceError, SliceSettings, slice_plate


def _wave_pillar(x: float, y: float) -> Plate:
    plate = testprints.pillar_plate("wave_surface")
    return Plate(
        bodies=tuple(set_position(b, x, y) for b in plate.bodies), plate_type="textured_pei"
    )


def test_qidi_cone_is_assumed_so_the_gate_has_none() -> None:
    """The Qidi Plus 4's estimated cone slices but isn't trusted by the gate."""
    p1s = builtin_machine_configs()["qidi_plus4"]
    assert not p1s.toolheads[0].clearance.measured
    assert machine_cone(p1s) is not None
    assert gate_cone(p1s) is None


def test_a1_mini_cone_is_measured() -> None:
    """The A1 mini's cone is measured, so the gate uses it."""
    a1 = builtin_machine_configs()["bambu_a1_mini"]
    assert a1.toolheads[0].clearance.measured
    assert gate_cone(a1) is not None


def test_non_planar_print_is_refused_until_the_cone_is_measured() -> None:
    """A non-planar slice for the Qidi Plus 4 (cone only estimated) fails the export gate."""
    values = BUILTIN_CATALOG.defaults()
    p1s = builtin_machine_configs()["qidi_plus4"]
    cone = machine_cone(p1s)
    assert cone is not None
    result = slice_plate(
        _wave_pillar(128.0, 128.0),
        SliceSettings.from_values(values),
        slope_limit_deg=cone.max_layer_slope_deg,
    )
    report = check_print(result.toolpath, p1s)
    assert not report.ok
    assert "isn't measured" in report.violations[0].reason


def test_measured_p1s_refuses_a_curve_steeper_than_its_6_degree_cone() -> None:
    """Owner's P1S measurement (2026-12-12): 6 deg on the worst side, so about 5.5 deg slopes."""
    p1s = builtin_machine_configs()["bambu_p1s"]
    assert p1s.toolheads[0].clearance.measured
    cone = machine_cone(p1s)
    assert cone is not None
    assert cone.max_layer_slope_deg == pytest.approx(5.5)
    assert gate_cone(p1s) is not None
    with pytest.raises(SliceError, match=r"steeper than 5\.5"):
        slice_plate(
            _wave_pillar(128.0, 128.0),
            SliceSettings.from_values(BUILTIN_CATALOG.defaults()),
            slope_limit_deg=cone.max_layer_slope_deg,
        )
