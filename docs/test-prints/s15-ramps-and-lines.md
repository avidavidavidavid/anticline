# S15 test prints: slope ramps and thinning lines

**Purpose:** the first prints with curved layers. They answer two questions ADR-0010 leaves to a print:
- How does the top finish change with slope? This sets `top_skin_max_slope` (ADR-0010 §3).
- Is it better to run lines along the contours or up the slope (§7)?
- Does the A1 mini's flow keep up when the bead height changes along a line (§6)?

**Status (2026-12-05):**
- Both ramp files (contour and up-slope) printed well (owner).
- The thinning lines are next.
- Photos are to follow. Fill in the tables at the bottom.

## The files

Make them with `uv run python -m anticline.testprints` (code: `src/anticline/testprints.py`). They land in `out/test-prints/`, which git ignores. The start and end G-code are the same as the S11 cube, which printed well. Plate: textured PEI. Filament: Generic PLA.

| File | What it prints | Moves only* |
|---|---|---|
| `s15_ramps_contour.gcode` | three ramps; solid lines on curved layers run **along the contours** (the default) | about 12 min |
| `s15_ramps_up_slope.gcode` | the same ramps; lines run **up the slope**, so each line thins along its length | about 11 min |
| `s15_thinning_lines.gcode` | a 50 × 30 × 0.4 mm pad with six single beads on top | about 2 min |

\* Plus the start sequence (heating, levelling and so on).

### Ramps

- **Size:** each ramp is 15 mm wide and 10 mm deep. The front edge is 4.0 mm high, and the top rises towards the back of the plate.
- **Positions:** left to right, the ramps are:

  | Slope | x (mm) | Back edge height |
  |---|---|---|
  | 5° | 60.5–75.5 | 4.87 mm |
  | 8° | 82.5–97.5 | 5.41 mm |
  | 11.4° | 104.5–119.5 | 6.02 mm |

  11.4° is just under the A1 mini's 11.5° limit; 11.5° exactly could round over it.
- **Layers:** each ramp has flat layers up to its own z0, then blend layers that tilt a little more each time until the last one is the sloped top. The sides of the ramp show the tilting layer lines.
- **Fill:** 100 % solid. Every layer is 0.12–0.20 mm thick.

### Thinning lines

- **Pad:** two flat layers, 0.4 mm tall.
- **Beads:** six single beads, each 40 mm long, running left to right from x = 70 to x = 110 mm. They are 4 mm apart, from y = 80 mm (front) to y = 100 mm (back).
- **Bead height:** the nozzle height above the pad changes along each line, and the extrusion follows it segment by segment.
- **No slow-down:** the layer-time slow-down is off for this file, so the speeds stay as listed.

| # (front → back) | y (mm) | Bead height, left → right | Speed |
|---|---|---|---|
| 1 | 80 | 0.20 → 0.12 mm | 50 mm/s |
| 2 | 84 | 0.20 → 0.12 mm | 150 mm/s |
| 3 | 88 | 0.12 → 0.20 mm | 50 mm/s |
| 4 | 92 | 0.12 → 0.20 mm | 150 mm/s |
| 5 | 96 | 0.20 (constant reference) | 50 mm/s |
| 6 | 100 | 0.12 (constant reference) | 50 mm/s |

If the flow keeps up, every bead is about the same width (about 0.42–0.45 mm) along its whole length, and lines 1–4 match the references at each end. If the flow lags, the change shows up late: lines 1–2 come out wide near the right end, and lines 3–4 narrow near the right end, more so at 150 mm/s.

## Procedure

1. Preview each file in Bambu Studio first. Check that the ramps' sides show tilting layers and that nothing leaves the plate.
2. Print `s15_thinning_lines.gcode` (short). Leave the print on the plate to measure it.
3. Print `s15_ramps_contour.gcode`, then `s15_ramps_up_slope.gcode`.
4. Measurements:
   - **Lines:** bead width 5 mm from the left end, in the middle, and 5 mm from the right end (calipers or a loupe).
   - **Ramps:** height at the front and back edges (calipers). Then the top finish, rated 1–5, where 5 is smooth like a flat top.
   - **Defects:**
     - stair-stepping;
     - nozzle drag marks on the uphill side;
     - gaps between lines;
     - a gap where the top meets the side walls (ArcLayer's lesson);
     - stringing.
5. Photos of each ramp's top and one side.

## Results: thinning lines

| # | Width left (mm) | Width middle (mm) | Width right (mm) | Notes |
|---|---|---|---|---|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |
| 5 | | | | |
| 6 | | | | |

## Results: ramps

| Ramp | File | Front height (mm) | Back height (mm) | Top finish (1–5) | Notes |
|---|---|---|---|---|---|
| 5° | contour | | | | |
| 8° | contour | | | | |
| 11.4° | contour | | | | |
| 5° | up slope | | | | |
| 8° | up slope | | | | |
| 11.4° | up slope | | | | |

The expected heights at the edges are 4.00 mm at the front, and 4.87, 5.41 and 6.02 mm at the back.

## What we'll decide from it

- **`top_skin_max_slope`:** the slope where the finish drops off (ADR-0010 §3). It defaults to the 11.5° clearance limit.
- **Line direction:** whether contour lines stay the default (§7).
- **Flow:** whether the slicer needs a slow-down where the bead height changes. That is Song et al.'s idea, an option that is off by default (§6).
- **Next:** the minimum thickness ratio experiment (r = 0.6 now), which the owner set for after the core works.
