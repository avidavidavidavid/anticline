"""Stopping a slice while supports are planned for an anchored part (issue #3)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from anticline.io.importer import import_file
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import centre_at, drop_to_plate
from anticline.model.project import Plate
from anticline.sim.collision import machine_cone
from anticline.slicing.planner import SliceCancelled, SliceSettings, slice_plate
from anticline.testprints import (
    MACHINE_ID,
    MODELS_DIR,
    PLATE_CENTRE,
    PLATE_TYPE,
    WAVE_STRIP_FILE,
    _defaults,
)

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def anchored_plate() -> Plate:
    """The wave strip with ``angled_surface`` as a free anchor through its arm."""
    imported = import_file(MODELS_DIR / WAVE_STRIP_FILE).bodies[0]
    strip: Body = body_from_mesh("wave", "wave strip", imported.mesh, face_ids=imported.face_ids)
    strip = drop_to_plate(centre_at(strip, *PLATE_CENTRE))
    surface = import_file(MODELS_DIR / "angled_surface.STEP").bodies[0]
    anchor = body_from_mesh(
        "angled_surface",
        "angled_surface",
        surface.mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=surface.face_ids,
    )
    anchor = anchor.with_transform(
        anchor.transform.with_translation((PLATE_CENTRE[0], PLATE_CENTRE[1], 6.0))
    )
    return Plate(bodies=(strip, anchor), plate_type=PLATE_TYPE)


def _settings(*, supports: bool) -> tuple[SliceSettings, float | None]:
    machine = builtin_machine_configs()[MACHINE_ID]
    base = SliceSettings.from_values(_defaults()).with_machine_limits(machine.layer_height.min_mm)
    cone = machine_cone(machine)
    settings = replace(
        base, support_enabled=supports, support_pattern="grid", bridge_method="regular"
    )
    return settings, (cone.max_layer_slope_deg if cone else None)


def _asked(plate: Plate, *, supports: bool, stop_after: int | None = None) -> tuple[int, int]:
    """(how often ``cancel`` was asked, layers of the slice) with a counting ``cancel``."""
    asked = 0

    def cancel() -> bool:
        nonlocal asked
        asked += 1
        return stop_after is not None and asked > stop_after

    settings, limit = _settings(supports=supports)
    result = slice_plate(plate, settings, slope_limit_deg=limit, cancel=cancel)
    return asked, result.layer_count


def test_support_planning_asks_cancel_before_every_layer(anchored_plate: Plate) -> None:
    plain, layers = _asked(anchored_plate, supports=False)
    with_supports, _ = _asked(anchored_plate, supports=True)
    assert layers > 0
    assert with_supports - plain >= layers


def test_cancel_during_support_planning_stops_at_the_next_layer(anchored_plate: Plate) -> None:
    plain, layers = _asked(anchored_plate, supports=False)
    asked = 0

    def cancel() -> bool:
        nonlocal asked
        asked += 1
        return asked > plain + 3  # true only once support planning is under way

    settings, limit = _settings(supports=True)
    with pytest.raises(SliceCancelled):
        slice_plate(anchored_plate, settings, slope_limit_deg=limit, cancel=cancel)
    assert asked == plain + 4  # it stopped at the first check after turning true
    assert layers > 4
