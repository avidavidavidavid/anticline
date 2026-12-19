"""Draw the README's blending-mode figure from the real layer stacks.

Usage (from the repo root):

    uv run python spikes/readme_media/sections.py docs/images/blend-modes.svg

Each panel is a vertical section through the S17 wave pillar (an 18 mm pillar with
the ``wave_surface`` anchor through its middle), sliced with the default settings and
one blending mode. Every line is one layer's top surface S_k(x, y) along the pillar's
centre line, computed by the slicer's own stack (``slicing.stack``), so the figure is
what the slicer does, not an illustration. Throwaway tooling: it calls private
planner functions on purpose.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

from anticline.model.anchors import set_anchor_before_mode, set_anchor_mode
from anticline.model.body import AnchorBeforeMode, AnchorMode, Role
from anticline.model.project import Plate
from anticline.slicing import planner
from anticline.slicing.planner import SliceSettings
from anticline.slicing.surface import AnchorSurface
from anticline.testprints import PILLAR_SIZE_MM, PLATE_CENTRE, _defaults, pillar_plate

PANELS = (
    ("Blend to flat (default)", AnchorMode.BLEND_TO_FLAT, AnchorBeforeMode.BLEND_FROM_FLAT),
    ("Fade to top", AnchorMode.FADE_TO_TOP, AnchorBeforeMode.BLEND_FROM_FLAT),
    ("Continue to top", AnchorMode.CONTINUE_TO_TOP, AnchorBeforeMode.BLEND_FROM_FLAT),
    ("Fade from bottom", AnchorMode.BLEND_TO_FLAT, AnchorBeforeMode.FADE_FROM_BOTTOM),
)
SCALE = 11.0  # px per mm, across
VERT = 3.0  # vertical exaggeration: the wave's relief is only about 0.8 mm
PAD = 26.0
TITLE_H = 34.0
FLAT = "#9aa3ad"
CURVED = "#e07a2f"
ANCHOR = "#1f4e79"


def section(after: AnchorMode, before: AnchorBeforeMode) -> tuple[np.ndarray, list[np.ndarray], np.ndarray, list[bool], float]:
    """(x, layer z rows, anchor z, curved flags, part top) along the pillar's centre line."""
    plate = pillar_plate("wave_surface")
    bodies = tuple(
        set_anchor_before_mode(set_anchor_mode(b, after), before) if b.role == Role.ANCHOR else b
        for b in plate.bodies
    )
    plate = Plate(bodies=bodies, plate_type=plate.plate_type)
    settings = SliceSettings.from_values(_defaults())
    (part, anchors), = planner._anchored_parts(plate, planner.printable_bodies(plate))  # noqa: SLF001
    solid = planner._solid([part])  # noqa: SLF001
    stack = planner._part_stack(part, anchors, solid, settings, None)  # noqa: SLF001
    top = float(solid.bounds()[1][2])
    half = PILLAR_SIZE_MM[0] / 2.0
    x = np.linspace(PLATE_CENTRE[1] - half, PLATE_CENTRE[1] + half, 49)  # along Y: the wave runs that way
    xy = np.column_stack([np.full_like(x, PLATE_CENTRE[0]), x])
    rows, curved = [], []
    for layer in stack.field.layers(top):
        if layer.surface is None:
            rows.append(np.full_like(x, layer.top_z))
            curved.append(False)
        else:
            rows.append(np.asarray(layer.surface.z(xy), dtype=float))
            curved.append(True)
    anchor_z = AnchorSurface.from_body(anchors[0]).z(xy)
    return x, rows, np.asarray(anchor_z, dtype=float), curved, top


def polyline(xs: np.ndarray, zs: np.ndarray, ox: float, oy: float, x0: float, top: float,
             colour: str, width: float) -> str:
    """An SVG polyline for z(x), clipped to the part (z between 0 and ``top``)."""
    ok = np.isfinite(zs) & (zs <= top + 1e-6) & (zs >= 0.0)
    if ok.sum() < 2:
        return ""
    pts = " ".join(
        f"{ox + (xv - x0) * SCALE:.1f},{oy + (top - zv) * SCALE * VERT:.1f}"
        for xv, zv in zip(xs[ok], zs[ok], strict=True)
    )
    return (f'<polyline points="{pts}" fill="none" stroke="{colour}" '
            f'stroke-width="{width}" stroke-linejoin="round"/>')


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "out/readme_media/blend-modes.svg")
    out.parent.mkdir(parents=True, exist_ok=True)
    width_mm, height_mm = PILLAR_SIZE_MM[0], PILLAR_SIZE_MM[2]
    panel_w = width_mm * SCALE + 2 * PAD
    panel_h = height_mm * SCALE * VERT + PAD + TITLE_H
    total_w, total_h = panel_w * len(PANELS), panel_h + 30
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w:.0f}" height="{total_h:.0f}" '
        f'viewBox="0 0 {total_w:.0f} {total_h:.0f}" font-family="Segoe UI, Helvetica, Arial, sans-serif">',
        f'<rect width="100%" height="100%" rx="10" fill="#ffffff"/>',
    ]
    for i, (title, after, before) in enumerate(PANELS):
        x, rows, anchor_z, curved, top = section(after, before)
        ox, oy = i * panel_w + PAD, TITLE_H
        x0 = float(x[0])
        parts.append(f'<text x="{ox + width_mm * SCALE / 2:.1f}" y="22" text-anchor="middle" '
                     f'font-size="15" font-weight="600" fill="#24292f">{title}</text>')
        parts.append(f'<rect x="{ox:.1f}" y="{oy:.1f}" width="{width_mm * SCALE:.1f}" '
                     f'height="{height_mm * SCALE * VERT:.1f}" fill="#f6f8fa" stroke="#57606a" stroke-width="1.2"/>')
        for zs, bent in zip(rows, curved, strict=True):
            parts.append(polyline(x, zs, ox, oy, x0, top, CURVED if bent else FLAT, 0.9))
        parts.append(polyline(x, anchor_z, ox, oy, x0, top, ANCHOR, 2.6))
    parts.append(
        f'<text x="{PAD:.0f}" y="{total_h - 10:.0f}" font-size="12.5" fill="#57606a">'
        f'Sections through an 18 mm pillar with a wave anchor (dark blue) at half height, vertical scale x3. '
        f'Each line is one layer as the slicer computes it: grey flat, orange curved.</text>'
    )
    parts.append("</svg>")
    out.write_text("\n".join(p for p in parts if p), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
