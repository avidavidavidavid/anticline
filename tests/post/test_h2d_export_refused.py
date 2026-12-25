"""The H2D has no tested start/end G-code, so it never exports (security finding L2).

Whatever the route (the built-in, a user's copy of it, custom start/end G-code, the
air-print test), ``generate_gcode`` must refuse with a ``PostError`` that says why.
"""

from __future__ import annotations

import msgspec
import pytest
import trimesh

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate
from anticline.post.bambu import GcodeTemplates, PostError, PostSettings, generate_gcode
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Toolpath

NO_TEMPLATES = "no start and end G-code"


@pytest.fixture(scope="module")
def h2d() -> MachineConfig:
    """The built-in Bambu H2D (slice and preview only)."""
    return builtin_machine_configs()["bambu_h2d"]


@pytest.fixture(scope="module")
def flat_toolpath(h2d: MachineConfig) -> Toolpath:
    """A small flat 10 mm cube, sliced in the middle of the H2D's bed."""
    body = body_from_mesh("c", "cube", trimesh.creation.box(extents=(10, 10, 10)), role=Role.PART)
    v = h2d.build_volume
    body = set_position(body, v.x_mm / 2, v.y_mm / 2, 0.0)
    return slice_plate(Plate(bodies=(body,), plate_type="textured_pei"), SliceSettings()).toolpath


def _copy(h2d: MachineConfig, **changes: object) -> MachineConfig:
    return msgspec.structs.replace(h2d, id="my_h2d", based_on="bambu_h2d", **changes)


def _export(
    toolpath: Toolpath,
    machine: MachineConfig,
    settings: PostSettings | None = None,
    **kwargs: object,
) -> None:
    generate_gcode(
        toolpath,
        machine=machine,
        settings=settings or PostSettings(),
        plate_type="textured_pei",
        **kwargs,  # type: ignore[arg-type]
    )


def test_the_builtin_h2d_refuses_to_export(h2d: MachineConfig, flat_toolpath: Toolpath) -> None:
    """A flat print on the built-in H2D is refused: no templates."""
    with pytest.raises(PostError, match=NO_TEMPLATES):
        _export(flat_toolpath, h2d)


def test_a_user_copy_of_the_h2d_refuses_to_export(
    h2d: MachineConfig, flat_toolpath: Toolpath
) -> None:
    """A copy with ``based_on`` uses the H2D's (missing) templates, so it is refused too."""
    with pytest.raises(PostError, match=NO_TEMPLATES):
        _export(flat_toolpath, _copy(h2d))


def test_custom_start_and_end_gcode_does_not_unlock_the_h2d(
    h2d: MachineConfig, flat_toolpath: Toolpath
) -> None:
    """Own start/end G-code in the settings doesn't make a copy exportable."""
    settings = PostSettings(machine_start_gcode="G28", machine_end_gcode="M84")
    for machine in (h2d, _copy(h2d)):
        with pytest.raises(PostError, match=NO_TEMPLATES):
            _export(flat_toolpath, machine, settings)


def test_air_print_mode_is_refused_for_the_h2d_too(
    h2d: MachineConfig, flat_toolpath: Toolpath
) -> None:
    """The air-print test runs the start and end G-code, so it needs them as well."""
    with pytest.raises(PostError, match=NO_TEMPLATES):
        _export(flat_toolpath, h2d, air_print_lift_mm=5.0)
    with pytest.raises(PostError, match=NO_TEMPLATES):
        _export(flat_toolpath, _copy(h2d), air_print_lift_mm=5.0)


def test_the_builtin_templates_of_the_h2d_do_not_exist() -> None:
    """``GcodeTemplates.builtin("bambu_h2d")`` is a ``PostError``, naming the printer."""
    with pytest.raises(PostError, match=NO_TEMPLATES) as info:
        GcodeTemplates.builtin("bambu_h2d")
    assert "bambu_h2d" in str(info.value)


def test_a_copy_of_the_h2d_without_a_base_is_refused_as_well(
    h2d: MachineConfig, flat_toolpath: Toolpath
) -> None:
    """A config written from scratch has no templates either."""
    scratch = msgspec.structs.replace(h2d, id="my_h2d", based_on=None)
    with pytest.raises(PostError, match=NO_TEMPLATES):
        _export(flat_toolpath, scratch)


def test_the_other_machines_still_export() -> None:
    """Sanity: the refusal is the H2D's own; the P1S's templates exist."""
    GcodeTemplates.builtin("bambu_p1s")
    GcodeTemplates.builtin("bambu_a1_mini")
