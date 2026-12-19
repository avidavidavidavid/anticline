"""A1 mini G-code of the S17 wave pillar that pauses where the README preview is cut.

Usage (from the repo root):

    uv run python spikes/readme_media/paused_print.py 0.52 out/test-prints/readme_wave_pillar_pause_a1mini.gcode

It slices the wave pillar exactly as the S17 test print does, finds the layer that the
Preview shows at the given "Show up to" fraction (0.52 for the README shot), and adds a
pause after that layer: retract, lift 10 mm, move the head to the left, ``M400 U1``
(the A1 mini's pause; resume on the printer's screen), then return and unretract.
The print can then be photographed next to the preview. The pause block is added
after the export gate ran, so its moves are kept simple: straight up, sideways, back.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np

from anticline.machine.configfile import builtin_machine_configs
from anticline.sim.collision import machine_cone
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.testprints import _defaults, piece_gcode, pillar_plate

LIFT_MM = 10.0
PARK_X_MM = 5.0
RETRACT_MM = 0.8


def pause_layer(fraction: float) -> tuple[int, float, float]:
    """(1-based layer number, lowest z, highest z) of the move at ``fraction`` of the toolpath."""
    machine = builtin_machine_configs()["bambu_a1_mini"]
    settings = SliceSettings.from_values(_defaults()).with_machine_limits(
        machine.layer_height.min_mm
    )
    cone = machine_cone(machine)
    limit = cone.max_layer_slope_deg if cone is not None else None
    toolpath = slice_plate(pillar_plate("wave_surface"), settings, slope_limit_deg=limit).toolpath
    labels = np.asarray(toolpath.layer)
    index = int(round((len(labels) - 1) * fraction))
    finite = labels[np.isfinite(labels)]
    label = labels[index] if np.isfinite(labels[index]) else finite[finite <= index].max()
    order = np.unique(finite)
    number = int(np.searchsorted(order, label)) + 1
    z = np.asarray(toolpath.pos)[labels == label, 2]
    return number, float(z.min()), float(z.max())


def insert_pause(gcode: str, layer: int) -> str:
    """Add the pause block just before the change to layer ``layer + 1``."""
    lines = gcode.splitlines()
    marks = [i for i, line in enumerate(lines) if line.startswith("; CHANGE_LAYER")]
    if layer >= len(marks):
        raise SystemExit(f"layer {layer} is the last layer; nothing to pause before")
    at = marks[layer]  # marks[0] starts layer 1, so marks[layer] starts layer + 1
    x = y = z = None
    for line in lines[:at]:
        if line.startswith(("G0 ", "G1 ", "G2 ", "G3 ")):
            for axis, value in re.findall(r"([XYZ])(-?\d+(?:\.\d+)?)", line.split(";")[0]):
                if axis == "X":
                    x = float(value)
                elif axis == "Y":
                    y = float(value)
                else:
                    z = float(value)
    if x is None or y is None or z is None:
        raise SystemExit("could not find the head position before the pause")
    block = [
        f"; ANTICLINE README PAUSE after layer {layer}: photograph the print, then resume",
        "M83",
        f"G1 E-{RETRACT_MM:.2f} F1800",
        "G91",
        f"G1 Z{LIFT_MM:.1f} F600",
        "G90",
        f"G1 X{PARK_X_MM:.1f} F12000",
        "M400 U1",
        f"G1 X{x:.3f} Y{y:.3f} F12000",
        f"G1 Z{z:.3f} F600",
        f"G1 E{RETRACT_MM:.2f} F1800",
        "; END PAUSE",
    ]
    return "\n".join(lines[:at] + block + lines[at:]) + "\n"


def main() -> int:
    fraction = float(sys.argv[1]) if len(sys.argv) > 1 else 0.52
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "out/test-prints/readme_wave_pillar_pause_a1mini.gcode")
    layer, z_lo, z_hi = pause_layer(fraction)
    machine = builtin_machine_configs()["bambu_a1_mini"]
    text, layers, _flow = piece_gcode(machine, pillar_plate("wave_surface"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(insert_pause(text, layer), encoding="utf-8")
    print(f"pause after layer {layer} of {layers} (its top runs from z {z_lo:.2f} to {z_hi:.2f} mm)")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
