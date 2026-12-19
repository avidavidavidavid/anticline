"""Shared setup for the supports-in-field spike (throwaway)."""
from __future__ import annotations
import numpy as np
from anticline.io.importer import import_file
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import centre_at, drop_to_plate
from anticline.model.project import Plate
from anticline.sim.collision import machine_cone
from anticline.slicing.planner import SliceSettings
from anticline.testprints import MODELS_DIR, PLATE_CENTRE, PLATE_TYPE, WAVE_STRIP_FILE, _defaults, MACHINE_ID

def machine_settings():
    machine = builtin_machine_configs()[MACHINE_ID]
    settings = SliceSettings.from_values(_defaults()).with_machine_limits(machine.layer_height.min_mm)
    cone = machine_cone(machine)
    return settings, (cone.max_layer_slope_deg if cone else None)

import os
TILT = float(os.environ.get("TILT", "0"))

def part_body() -> Body:
    imp = import_file(MODELS_DIR / WAVE_STRIP_FILE).bodies[0]
    b = body_from_mesh("wave", "wave overhang test", imp.mesh, face_ids=imp.face_ids)
    if TILT:
        b = b.with_transform(b.transform.with_rotation_deg((TILT, 0.0, 0.0)))
    return drop_to_plate(centre_at(b, *PLATE_CENTRE))

def anchor_body(z: float, tilt_deg: float = 0.0) -> Body:
    imp = import_file(MODELS_DIR / "angled_surface.STEP").bodies[0]
    a = body_from_mesh("angled_surface", "angled_surface", imp.mesh, kind=BodyKind.SURFACE,
                       role=Role.ANCHOR, face_ids=imp.face_ids)
    return a.with_transform(a.transform.with_translation((PLATE_CENTRE[0], PLATE_CENTRE[1], z)))

def plate(z: float) -> Plate:
    return Plate(bodies=(part_body(), anchor_body(z)), plate_type=PLATE_TYPE)
