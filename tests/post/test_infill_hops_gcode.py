"""No retraction before a hop between two lines of sparse infill (``reduce_infill_retraction``).

The planner leaves such a hop as one travel move; the writer doesn't retract for it when the
setting is on. Every other travel over the limit still retracts, and every retraction is undone
exactly once before the next extrusion.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any

import numpy as np
import pytest

from anticline.machine.config import MachineConfig
from anticline.model.project import Plate
from anticline.post.bambu import GcodeResult, PostSettings, generate_gcode
from anticline.settings import BUILTIN_CATALOG
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

START_END = "; MACHINE_START_GCODE_END"
END_START = "; MACHINE_END_GCODE_START"
RETRACT = re.compile(r"G1 E-0\.8 ")
DERETRACT = re.compile(r"G1 E0\.8 ")


# ------------------------------------------------------------------------ builders
def line(
    builder: ToolpathBuilder,
    y: float,
    feature: Feature,
    *,
    layer: float = 0.0,
    z: float = 0.2,
    back: bool = False,
) -> None:
    ends = [[60.0, y, z], [50.0, y, z]] if back else [[50.0, y, z], [60.0, y, z]]
    builder.extrude(
        ends,
        width=0.42,
        height=0.2,
        feed=50,
        feature=feature,
        layer=layer,
    )


def two_lines(
    first: Feature,
    second: Feature,
    *,
    gap: float = 10.0,
    layers: tuple[float, float] = (0.0, 0.0),
) -> Toolpath:
    """Two lines ``gap`` mm apart; the travel between them is one straight move."""
    builder = ToolpathBuilder()
    line(builder, 50.0, first, layer=layers[0])
    line(builder, 50.0 + gap, second, layer=layers[1], back=True)
    return builder.build()


def lifted_pair(feature: Feature = Feature.SPARSE_INFILL) -> Toolpath:
    """Two lines with a lifted travel (up, across, down) between them."""
    builder = ToolpathBuilder()
    line(builder, 50.0, feature)
    builder.travel_to(
        [[60.0, 50.0, 0.6], [60.0, 60.0, 0.6], [60.0, 60.0, 0.2]], feed=150.0, layer=0.0
    )
    builder.extrude(
        [[60.0, 60.0, 0.2], [50.0, 60.0, 0.2]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=feature,
        layer=0.0,
    )
    return builder.build()


def gcode(tp: Toolpath, machine: MachineConfig, on: bool = True, **changes: Any) -> GcodeResult:
    settings = dataclasses.replace(PostSettings(), reduce_infill_retraction=on, **changes)
    return generate_gcode(tp, machine=machine, settings=settings, plate_type="textured_pei")


def body(result: GcodeResult) -> list[str]:
    lines = result.text.splitlines()
    return lines[lines.index(START_END) + 1 : lines.index(END_START)]


def retractions(result: GcodeResult) -> int:
    """Retractions before the end-of-print one (which is not about a travel)."""
    lines = body(result)
    end = next((i for i, ln in enumerate(lines) if ln.startswith("; end of printing")), len(lines))
    return sum(1 for ln in lines[:end] if RETRACT.match(ln))


def assert_balanced(result: GcodeResult) -> None:
    """Every retraction is followed by exactly one deretraction before the next extrusion."""
    pending = False
    for ln in body(result):
        if RETRACT.match(ln):
            assert not pending, "double retract"
            pending = True
        elif DERETRACT.match(ln):
            assert pending, "deretract without retract"
            pending = False
        elif ln.startswith("G1 ") and re.search(r"\bE\d", ln.split(";")[0]) and "E-" not in ln:
            assert not pending, f"printing while retracted: {ln}"


# ---------------------------------------------------------------------------- the hop
def test_no_retraction_before_a_straight_hop_between_two_infill_lines(
    a1_mini: MachineConfig,
) -> None:
    tp = two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL)
    assert tp.extruding.tolist() == [True, False, True]  # line, one straight hop, line
    assert retractions(gcode(tp, a1_mini, on=True)) == 0


def test_with_the_setting_off_the_same_hop_is_retracted(a1_mini: MachineConfig) -> None:
    tp = two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL)
    assert retractions(gcode(tp, a1_mini, on=False)) == 1


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (Feature.OUTER_WALL, Feature.OUTER_WALL),
        (Feature.INNER_WALL, Feature.SPARSE_INFILL),
        (Feature.SPARSE_INFILL, Feature.INNER_WALL),
        (Feature.SOLID_INFILL, Feature.SOLID_INFILL),
        (Feature.SPARSE_INFILL, Feature.SOLID_INFILL),
        (Feature.TOP_SURFACE, Feature.TOP_SURFACE),
        (Feature.BRIDGE, Feature.SPARSE_INFILL),
    ],
)
def test_travels_between_other_features_are_still_retracted(
    a1_mini: MachineConfig, first: Feature, second: Feature
) -> None:
    tp = two_lines(first, second)
    assert retractions(gcode(tp, a1_mini, on=True)) == 1
    assert retractions(gcode(tp, a1_mini, on=False)) == 1


def test_a_hop_between_two_layers_is_still_retracted(a1_mini: MachineConfig) -> None:
    tp = two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL, layers=(0.0, 1.0))
    assert retractions(gcode(tp, a1_mini, on=True)) == 1


def test_a_lifted_hop_between_infill_lines_is_still_retracted(a1_mini: MachineConfig) -> None:
    tp = lifted_pair()
    assert len(tp) >= 5
    assert retractions(gcode(tp, a1_mini, on=True)) == 1
    assert retractions(gcode(tp, a1_mini, on=False)) == 1


def test_a_lifted_hop_between_other_lines_is_retracted_too(a1_mini: MachineConfig) -> None:
    assert retractions(gcode(lifted_pair(Feature.INNER_WALL), a1_mini, on=True)) == 1


def test_a_hop_below_the_travel_limit_is_not_retracted_either_way(a1_mini: MachineConfig) -> None:
    tp = two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL, gap=0.5)
    assert retractions(gcode(tp, a1_mini, on=True)) == 0
    assert retractions(gcode(tp, a1_mini, on=False)) == 0


# ------------------------------------------------------------------------ the minimum
def test_a_minimum_of_zero_with_the_setting_on_still_skips_the_hop(
    a1_mini: MachineConfig,
) -> None:
    hop = two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL)
    assert retractions(gcode(hop, a1_mini, on=True, retraction_min_travel_mm=0.0)) == 0


def test_a_minimum_of_zero_still_retracts_everything_else(a1_mini: MachineConfig) -> None:
    other = two_lines(Feature.OUTER_WALL, Feature.OUTER_WALL, gap=0.5)
    assert retractions(gcode(other, a1_mini, on=True, retraction_min_travel_mm=0.0)) == 1
    lifted = lifted_pair()
    assert retractions(gcode(lifted, a1_mini, on=True, retraction_min_travel_mm=0.0)) == 1


def test_a_minimum_of_zero_with_the_setting_off_retracts_the_hop(a1_mini: MachineConfig) -> None:
    hop = two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL)
    assert retractions(gcode(hop, a1_mini, on=False, retraction_min_travel_mm=0.0)) == 1


def test_retraction_switched_off_altogether_stays_off(a1_mini: MachineConfig) -> None:
    hop = two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL)
    assert retractions(gcode(hop, a1_mini, on=False, retraction_length_mm=0.0)) == 0
    other = two_lines(Feature.OUTER_WALL, Feature.OUTER_WALL)
    assert retractions(gcode(other, a1_mini, on=True, retraction_length_mm=0.0)) == 0


# ------------------------------------------------------------- the toolpath is the same
def test_the_setting_off_retracts_even_if_the_toolpath_has_the_straight_hops(
    a1_mini: MachineConfig,
) -> None:
    """The planner's output with the setting on, written with it off."""
    plan = SliceSettings(
        sparse_infill_density_pct=20.0, sparse_infill_pattern="grid", reduce_infill_retraction=True
    )
    from anticline.io.step_mesh import TriMesh
    from anticline.model.body import body_from_mesh

    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], dtype=np.float64)
    quads = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
    faces = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))], dtype=np.int32)
    mesh = TriMesh(corners * (30.0, 30.0, 4.0) + np.array([90.0, 90.0, 0.0]), faces)
    tp = slice_plate(Plate(bodies=(body_from_mesh("b", "b", mesh),)), plan).toolpath
    on, off = gcode(tp, a1_mini, on=True), gcode(tp, a1_mini, on=False)
    assert retractions(off) > retractions(on) > 0
    assert_balanced(on)
    assert_balanced(off)


# -------------------------------------------------------------------------- balance
def test_every_retraction_is_undone_exactly_once_before_the_next_extrusion(
    a1_mini: MachineConfig,
) -> None:
    builder = ToolpathBuilder()
    line(builder, 50.0, Feature.OUTER_WALL)
    line(builder, 60.0, Feature.SPARSE_INFILL)
    line(builder, 70.0, Feature.SPARSE_INFILL)  # a hop: no retraction
    line(builder, 80.0, Feature.SPARSE_INFILL)  # a hop: no retraction
    line(builder, 90.0, Feature.INNER_WALL)  # retracted
    builder.travel_to(
        [[60.0, 90.0, 0.6], [60.0, 100.0, 0.6], [60.0, 100.0, 0.2]], feed=150.0, layer=0.0
    )
    builder.extrude(
        [[60.0, 100.0, 0.2], [50.0, 100.0, 0.2]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.SPARSE_INFILL,
        layer=0.0,
    )
    tp = builder.build()
    on, off = gcode(tp, a1_mini, on=True), gcode(tp, a1_mini, on=False)
    assert_balanced(on)
    assert_balanced(off)
    assert retractions(on) == 3  # wall to infill, infill to wall, the lifted one
    assert retractions(off) == 5
    deretractions = sum(1 for ln in body(on) if DERETRACT.match(ln))
    assert deretractions >= retractions(on)


# ---------------------------------------------------------------------------- the CONFIG
def test_the_config_block_says_whether_the_setting_was_on(a1_mini: MachineConfig) -> None:
    tp = two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL)
    assert "; reduce_infill_retraction = 1" in gcode(tp, a1_mini, on=True).text.splitlines()
    assert "; reduce_infill_retraction = 0" in gcode(tp, a1_mini, on=False).text.splitlines()
    assert "reduce_infill_retraction = True" not in gcode(tp, a1_mini).text


def test_other_switches_in_the_config_are_not_changed_by_it(a1_mini: MachineConfig) -> None:
    text = gcode(two_lines(Feature.SPARSE_INFILL, Feature.SPARSE_INFILL), a1_mini).text
    assert "; retraction_min_travel_mm = 1.0" in text
    assert "; wipe_distance_mm = 2.0" in text


# --------------------------------------------------------------------------- from_values
def _values(**changes: object) -> dict[str, bool | int | float | str]:
    values = {k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG}
    values.update(changes)  # type: ignore[arg-type]
    return values


def test_post_settings_read_the_switch() -> None:
    assert PostSettings().reduce_infill_retraction is True
    assert PostSettings.from_values(_values()).reduce_infill_retraction is True
    assert (
        PostSettings.from_values(_values(reduce_infill_retraction=False)).reduce_infill_retraction
        is False
    )


@pytest.mark.parametrize("bad", [1, 0, "yes", "true", 1.0, "1"])
def test_post_settings_refuse_anything_but_a_true_bool(bad: object) -> None:
    with pytest.raises(TypeError, match="reduce_infill_retraction"):
        PostSettings.from_values(_values(reduce_infill_retraction=bad))


def test_the_other_settings_are_still_numbers_and_bools_are_not_numbers() -> None:
    with pytest.raises(TypeError):
        PostSettings.from_values(_values(retraction_length_mm=True))
    with pytest.raises(TypeError):
        PostSettings.from_values(_values(retraction_length_mm="0.8"))
