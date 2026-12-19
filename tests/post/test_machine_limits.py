"""Per-machine end tune (review finding 4) and machine limits at export (audit F4, SEC-029)."""

from __future__ import annotations

import dataclasses

import pytest
import trimesh

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate
from anticline.post.bambu import PostError, PostSettings, generate_gcode
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Toolpath


def _toolpath(machine: MachineConfig) -> Toolpath:
    """A 10 mm cube, sliced flat at the middle of ``machine``'s bed."""
    body = body_from_mesh("c", "cube", trimesh.creation.box(extents=(10, 10, 10)), role=Role.PART)
    v = machine.build_volume
    body = set_position(body, v.x_mm / 2, v.y_mm / 2, 0.0)
    return slice_plate(Plate(bodies=(body,), plate_type="textured_pei"), SliceSettings()).toolpath


@pytest.mark.parametrize(("machine_id", "tune"), [("bambu_a1_mini", True), ("bambu_p1s", False)])
def test_end_tune_only_where_verified(machine_id: str, tune: bool) -> None:
    """The A1 mini gets the tune (verified there); the P1S doesn't (unverified)."""
    machine = builtin_machine_configs()[machine_id]
    assert machine.post_processor.end_tune is tune
    text = generate_gcode(
        _toolpath(machine), machine=machine, settings=PostSettings(), plate_type="textured_pei"
    ).text
    assert ("M1006" in text.split("; MACHINE_END_GCODE_START")[1]) is tune


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("nozzle_temp_c", 350.0),
        ("nozzle_temp_initial_layer_c", 301.0),
        ("bed_temp_c", 120.0),
        ("bed_temp_initial_layer_c", float("nan")),
        ("default_acceleration_mm_s2", 50_000.0),
        ("initial_layer_acceleration_mm_s2", 20_001.0),
    ],
)
def test_settings_above_machine_limits_block_export(field: str, value: float) -> None:
    """A temperature or acceleration over the A1 mini's limits is refused, by name."""
    machine = builtin_machine_configs()["bambu_a1_mini"]
    overrides: dict[str, object] = {field: value}
    settings = dataclasses.replace(PostSettings(), **overrides)  # type: ignore[arg-type]
    with pytest.raises(PostError, match="above what the Bambu Lab A1 mini allows"):
        generate_gcode(
            _toolpath(machine), machine=machine, settings=settings, plate_type="textured_pei"
        )


def test_settings_at_the_limits_export() -> None:
    """Exactly at the limits is allowed."""
    machine = builtin_machine_configs()["bambu_a1_mini"]
    settings = dataclasses.replace(
        PostSettings(),
        nozzle_temp_c=machine.toolheads[0].max_nozzle_temp_c,
        bed_temp_c=machine.bed.max_temp_c,
    )
    generate_gcode(
        _toolpath(machine), machine=machine, settings=settings, plate_type="textured_pei"
    )
