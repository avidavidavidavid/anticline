"""Spike 1 (owner, 2026-12-07): a hand-written FLAT wave-overhang strip for the A1 mini.

Context:
    Wave overhangs are the next feature (docs/PLAN.md, 2026-12-07 notes;
    docs/research/overhangs-wave-arc.md). Before building them into the planner,
    this throwaway script writes one test coupon by hand to check the core
    assumptions on the printer:

    - a solid support block, ``BLOCK_X`` x ``BLOCK_Y`` x ``BLOCK_Z`` mm;
    - on its top layer, the overhang region beyond the block's +Y edge
      (``OVERHANG_Y`` mm into the air) is filled with **wave fronts**: lines
      parallel to the supported edge, each printed from the previous one outward,
      slow, as near-round beads, with the part fan at 100 %;
    - ``FLOOR_LAYERS`` solid layers over the whole top (block plus waves) at
      normal speed, which the research says do most of the settling.

    For a straight supported edge the paper's front generator, repeated
    ``offset(front, spacing) ∩ region``, gives straight parallel fronts, so a
    hand-written strip is exact here. Curved edges come with the real
    implementation.

Settings (Orca fork defaults per the research doc, 0.4 mm nozzle, PLA; to be
checked against the paper's text copy, which is local in docs/research/):
    spacing 0.35 mm; round bead about 0.44 mm (0.15 mm³/mm); 2 mm/s; fan 100 %.

Run:
    ``uv run python spikes/wave_overhang/strip.py [OUT.gcode]``
    (default ``out/spikes/wave_strip_flat.gcode``; ``out/`` is gitignored).

Status: spike. Not tested on hardware yet. Spike 2, the same strip on a 5°
sloped layer, is due Thursday 2026-12-10.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

from anticline.machine.configfile import builtin_machine_configs
from anticline.post.bambu import PostSettings, generate_gcode
from anticline.toolpath.ir import Feature, ToolpathBuilder

# Coupon geometry, mm. Bed centre of the A1 mini is (90, 90).
X0, Y0 = 80.0, 80.0
BLOCK_X, BLOCK_Y, BLOCK_Z = 20.0, 10.0, 5.0
OVERHANG_Y = 10.0
LAYER = 0.2
LINE_W = 0.42

# Wave settings (research doc §1; verify against the paper).
WAVE_SPACING = 0.35
WAVE_BEAD = 0.44  # a round bead of this diameter: 0.152 mm3 per mm (research doc)
WAVE_AREA = np.pi * (WAVE_BEAD / 2) ** 2
# The export gate caps bead height (a 0.44 mm tall bead is out of range), so the
# spike keeps the layer's 0.2 mm height and widens the bead until the stadium
# cross-section (w - h) * h + pi * (h / 2) ** 2 equals the round bead's area: the
# same filament per mm. Only E matters to the printer; Preview shows it wide.
WAVE_WIDTH = (WAVE_AREA - np.pi * (LAYER / 2) ** 2) / LAYER + LAYER
WAVE_SPEED = 2.0  # mm/s
FLOOR_LAYERS = 2

PRINT_SPEED = 60.0  # mm/s, walls and fill of the block (kept moderate for a coupon)
TRAVEL_SPEED = 200.0


def rect_loop(x0: float, y0: float, x1: float, y1: float, z: float) -> np.ndarray:
    """Closed rectangle at height ``z``, inset by half a line width."""
    h = LINE_W / 2
    return np.array(
        [[x0 + h, y0 + h, z], [x1 - h, y0 + h, z], [x1 - h, y1 - h, z], [x0 + h, y1 - h, z],
         [x0 + h, y0 + h, z]]
    )


def fill_lines(x0: float, y0: float, x1: float, y1: float, z: float, along_x: bool):
    """Rectilinear solid fill inside the wall, one line per ``LINE_W``, alternating."""
    inset = LINE_W * 1.5
    lines = []
    if along_x:
        ys = np.arange(y0 + inset, y1 - inset + 1e-9, LINE_W)
        for i, y in enumerate(ys):
            a, b = (x0 + inset, x1 - inset) if i % 2 == 0 else (x1 - inset, x0 + inset)
            lines.append(np.array([[a, y, z], [b, y, z]]))
    else:
        xs = np.arange(x0 + inset, x1 - inset + 1e-9, LINE_W)
        for i, x in enumerate(xs):
            a, b = (y0 + inset, y1 - inset) if i % 2 == 0 else (y1 - inset, y0 + inset)
            lines.append(np.array([[x, a, z], [x, b, z]]))
    return lines


def solid_layer(b: ToolpathBuilder, x1: float, y1: float, z: float, layer: int) -> None:
    """One solid layer over the rectangle (X0, Y0)-(x1, y1): a wall loop, then fill."""
    loop = rect_loop(X0, Y0, x1, y1, z)
    b.extrude(loop, width=LINE_W, height=LAYER, feed=PRINT_SPEED, feature=Feature.OUTER_WALL,
              layer=layer, travel_feed=TRAVEL_SPEED)
    for line in fill_lines(X0, Y0, x1, y1, z, along_x=layer % 2 == 0):
        b.extrude(line, width=LINE_W, height=LAYER, feed=PRINT_SPEED,
                  feature=Feature.SOLID_INFILL, layer=layer, travel_feed=TRAVEL_SPEED)


def build() -> ToolpathBuilder:
    """The coupon's toolpath: block, wave layer, floor layers."""
    b = ToolpathBuilder()
    block_layers = round(BLOCK_Z / LAYER)
    x1, y_edge = X0 + BLOCK_X, Y0 + BLOCK_Y
    for k in range(block_layers):
        solid_layer(b, x1, y_edge, LAYER * (k + 1), k)

    # The wave layer: the block's own top layer is solid as usual, then the fronts
    # march out from the supported edge (y_edge) into the air, one at a time, each
    # resting against the one before (wave overhangs, research doc §1).
    k = block_layers
    z = LAYER * (k + 1)
    solid_layer(b, x1, y_edge, z, k)
    fronts = np.arange(y_edge + WAVE_SPACING / 2, y_edge + OVERHANG_Y, WAVE_SPACING)
    for i, y in enumerate(fronts):
        a, c = (X0 + LINE_W, x1 - LINE_W) if i % 2 == 0 else (x1 - LINE_W, X0 + LINE_W)
        b.extrude(np.array([[a, y, z], [c, y, z]]), width=WAVE_WIDTH, height=LAYER,
                  feed=WAVE_SPEED, feature=Feature.BRIDGE, layer=k, travel_feed=TRAVEL_SPEED)

    # Floor layers over block plus overhang, at normal speed.
    for j in range(FLOOR_LAYERS):
        k += 1
        solid_layer(b, x1, y_edge + OVERHANG_Y, LAYER * (k + 1), k)
    return b


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("out/spikes/wave_strip_flat.gcode")
    machine = builtin_machine_configs()["bambu_a1_mini"]
    result = generate_gcode(build().build(), machine=machine, settings=PostSettings(),
                            plate_type="textured_pei")
    # Fan to 100 % for the wave fronts only (the writer sets fan per layer); the
    # wave lines are the Bridge feature in this spike.
    text = result.text.replace("; FEATURE: Bridge\n", "; FEATURE: Bridge\nM106 S255 ; waves: full fan\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(text.encode("ascii", errors="replace"))
    fronts = text.count("M106 S255 ; waves")
    print(f"wrote {out}: {result.layer_count} layers, about {result.estimated_time_s / 60:.1f} min, "
          f"{result.filament_g:.2f} g; wave blocks with full fan: {fronts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
