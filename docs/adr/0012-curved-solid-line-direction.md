# ADR-0012: Solid lines on curved layers alternate direction

**Status:** Accepted, 2026-12-06 (owner). Supersedes the line-direction rule of [ADR-0010](0010-blending-strategy.md) §7 (solid lines always along the contours). The rest of ADR-0010 stands.

## Context
- ADR-0010 §7 ran every solid line on a curved layer along the contours of the gap, so each line keeps a constant thickness and flow. It noted the cost: those layers never cross each other, unlike the ±45° alternation on flat layers.
- **The owner's print `test_gyroid_infill.gcode` (2026-12-06):** 15% gyroid with Fade to top over a W-shaped surface. The nozzle dragged across the top layers ("start of dragging" photo). The G-code is geometrically sound:
  - no path runs below printed material beyond the flat tip's 0.1 mm smear on an 11.5° slope;
  - extrusion matches the real gaps;
  - every travel hops.

  But:
  - **all five top shell layers run every line at 0–15°.** Near the top of a fade the layers are almost flat, so the contour direction barely changes. Lines stack on lines, and the ridges line up.
  - **the first of them bridges the 15% gyroid** (walls about 4 mm apart) at about 212 mm/s with a 0.12–0.15 mm bead, so the strands sag and curl;
  - **the fade layers are thin,** so five shell layers add up to only about 0.7 mm.
- **The S15 ramp prints:** the owner printed one with contour lines and one with lines up the slope. Both came out well, so crossing the contour is safe.

## Decision
- **A. Alternate:** on curved layers, solid and top/bottom lines run along the contours on even layers and across them (up the slope) on odd layers. This is a new default for the `skin_direction` setting, `alternate`. `contour` and `gradient` stay available as fixed directions for comparison prints. Chords are still split at 1 mm and at 3% gap changes (ADR-0010 §6), so flow follows the thickness along crossing lines.
- **B. Internal bridge:** the part of a solid layer that sits over the layer below's sparse infill prints as `BRIDGE`, at `internal_bridge_speed_mm_s` (default 50 mm/s), on flat and curved layers alike.
- **C. Minimum top shell thickness:** `top_shell_thickness_mm` (default 1.0 mm, as in Bambu Studio) adds top shell layers until the shell is at least that thick. This matters on thin fade layers, where five layers can be well under 1 mm.

## Alternatives considered
- **Keep contour lines and only shift alternate layers by half a spacing:** this keeps constant flow along every line, but the layers still never cross. Bridges over sparse infill and top skins gain most from crossing.
- **Contour ±45° on alternate layers:** both directions then vary in thickness along their length, and the gain over contour-then-across is small.

## Consequences
- Top skins and internal bridges on curved layers behave like a flat slicer's: crossing layers, a slow first layer over infill, and a minimum shell thickness.
- Half the solid lines on curved layers now change thickness along their length. The flow summary (S17) still reports at most a 3% change per move.
- **Revisit:**
  - if prints show crossing lines hurting curved top finish, for example to keep only the very last layer along the contours;
  - when tuning internal bridge flow and fan, which are not covered yet.
