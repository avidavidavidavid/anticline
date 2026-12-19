# S18: physical test print #2, the roof and the pillar

**Purpose:** the first prints of the two test pieces the non-planar MVP was built around (PLAN §2.1, §2.2). We want to know three things:
- Is the stair-stepping gone on the anchored surfaces?
- Do the blend zones show flow artifacts?
- Are the walls consistent where the layers curve?

**Status:** printed twice and logged (2026-12-06). The reprint confirms the corner-blob fix. The remaining defects are in [print-quality.md](print-quality.md).

## The files

Make them with `uv run python -m anticline.testprints --stage s17`. They land in `out/test-prints/`, which git ignores. Settings are the catalog defaults: Generic PLA, 0.2 mm layers, a minimum layer of 0.12 mm (ratio 0.6), and textured PEI. Every file passed the export gate, including the collision check.

| File | Piece | Layers |
|---|---|---|
| `s17_roof.gcode` | The 5° roof test piece. Flat up to 2.8 mm, then 11 layers bending into the roof | 25 |
| `s17_pillar_angled.gcode` | An 18 × 18 × 20 mm pillar with `angled_surface` at mid-height. It blends into the 5° plane, then back to flat | 108 |
| `s17_pillar_wave.gcode` | The same pillar with `wave_surface` (about 7.3° at its steepest) | 105 |

Flow summary (`s17_summary.txt`):

| Piece | Bead height | Flow | Largest change along one move |
|---|---|---|---|
| Roof | 0.122–0.200 mm | 4.6–12.0 mm³/s | 2.7 % |
| Angled pillar | 0.122–0.200 mm | 4.6–12.0 mm³/s | 2.7 % |
| Wave pillar | 0.123–0.200 mm | 4.6–12.0 mm³/s | 2.6 % (was 6.0 % before the S17 fix) |

12 mm³/s is the hot end's volumetric limit: the fastest moves are capped there.

## Before printing: look at the flow

In Anticline, slice the piece and open Preview. Use **Color: bead height** and **Color: flow**:
- the blend layers should shade smoothly from purple (thin) to yellow (thick) across the part, with no sudden jumps along a line;
- the Show-up-to slider shows each layer of the blend in turn.

## Procedure

1. Preview each file in Bambu Studio first. The pillar's middle layers should visibly tilt, then flatten again.
2. Print the roof (short), then the angled pillar, then the wave pillar.
3. Check and measure:
   - **Anchored surfaces:** the roof top, and on the pillars the tilted band visible on the sides.
     - Stair-stepping: none expected on the roof top.
     - Smoothness: rate 1–5.
     - Nozzle drag marks.
   - **Blend zones** (the sides of the pillars, 6–14 mm up):
     - over- or under-extrusion lines;
     - gaps between walls and fill;
     - layer lines that look thicker or thinner than their neighbours.
   - **Walls:**
     - whether the outer wall stays closed where the layers tilt, especially at the roof edge (the ArcLayer −12 % wall lesson);
     - any gap between the top surface and the outer wall.
   - **Dimensions:**
     - roof: 4.13 mm at the low edge, 5.00 mm at the high edge, 10 × 10 mm;
     - pillars: 18 × 18 × 20 mm.
4. Photos: the top of each piece, and each pillar from two sides.

## Results

Printed 2026-12-05 and measured 2026-12-06. Each piece was measured at its thinnest and thickest point. The full sheet is the owner's local `docs/research/flow_rate_and_extrusion_tests.xlsx` and the photos are in `docs/test-prints/pictures of results/`, both kept local. Stair-stepping and top-finish scores weren't recorded.

| Piece | X thin / thick (mm) | Y thin / thick (mm) | Height (mm) | Notes |
|---|---|---|---|---|
| Roof (10 × 10, 4.13 to 5.00) | 9.89 / 10.30 | 9.89 / 10.30 | 4.22 at the low edge, 5.01 at the high edge | Blobs on the corners of the roof's low edge; stringing; a white smear at the bottom from the previous filament (not a slicing fault) |
| Angled pillar (18 × 18 × 20) | 17.95 / 18.35 | 17.95 / 18.35 | 20.01 | Blobs on the vertical corners in the tilted band only. Measured across a whole face including the corners: 18.09 |
| Wave pillar (18 × 18 × 20) | 17.87 / 18.31 | 17.83 / 18.17 | 20.08 | The same band of corner blobs. X runs along the wave |
| Top angle + wall-count modifier | 21.33 / 21.57 | 19.91 / 19.91 | 11.56 | The extra thickness is only at the corner on the roof's low side |

## Findings (2026-12-06)

- **What's oversize:** the thin measurements are close to nominal, from 0.05 to 0.17 mm under, as is normal for FDM. The thick ones are 0.3 to 0.4 mm over, about 0.15 to 0.2 mm per side, and the photos put that excess in **blobs at the corners, only where the layers are curved**.
- **Cause, found in the printed G-code:**
  - A short travel went straight only if both its ends were at exactly the same height. That never holds on a curved layer.
  - So every travel there became a 0.4 mm Z-hop, even the 0.38 mm hops between infill lines, and none of them retracted, being under the 1 mm threshold. There were 92 lift or lower moves per curved layer against 4 per flat layer.
  - Each hop paused the nozzle while it oozed. The outer wall's seam is at a corner, so the wall starts and ends there and the ooze landed on the corners.
- **Fixed in 931322f:** short travels within a layer go straight when they change height by at most 0.2 mm. Curved layers now have 19 lift or lower moves instead of 92, and the roof 7 instead of 50. The remaining long travels retract.
- **The roof's low edge is 0.1 mm high.** That is probably the corner blob too; re-measure on the reprint. If it persists away from the corners, thin layers are over-extruded by about 7 %, which would point at flow tuning.
- **Pressure advance:** Bambu sets it only inside the flow-calibration block, which our trimmed start G-code leaves out. Our files print with whatever value the printer holds. Corner bulges on flat layers (the angled pillar's 18.09) may come from this. It's an open question for the owner.

## Reprint

`uv run python -m anticline.testprints --stage s17` (2026-12-06, with the fix). The files that were printed are kept in `out/test-prints/printed-2026-12-05/`. Measure the same points as before:
- Are the corner blobs in the curved band gone?
- Is the roof's low edge back to 4.13 mm?

### Reprint results (v2, printed and measured 2026-12-06)

Same files and settings as above, with the travel fix (931322f). We left pressure advance alone (option (c)), so these prints used whatever pressure-advance value the printer had saved from its last calibration. Our start G-code doesn't set one. The measurements are rows 13–15 of the owner's local sheet; the photos are in `docs/test-prints/pictures of results/test coupons v2/` (local).

| Piece | X thin / thick (mm) | Y thin / thick (mm) | Height (mm) | First print, for comparison |
|---|---|---|---|---|
| Roof (10 × 10, 4.13 to 5.00) | 10.01 / 10.05 | 9.98 / 9.98 | **4.25** at the low edge, 5.02 at the high edge | 9.89 / 10.30; 4.22 / 5.01 |
| Angled pillar (18 × 18 × 20) | 17.94 / 18.02 | 17.88 / 17.97 | 20.02 | 17.95 / 18.35; 20.01 |
| Wave pillar (18 × 18 × 20) | 17.91 / 18.02 | 17.96 / 17.90 | 20.06 | 17.87 / 18.31 and 17.83 / 18.17; 20.08 |

Owner's notes:
- **Angled pillar:** a slight discontinuity at the edges, visible only under harsh light at an angle; a string on the top; elephant's foot at the top and bottom edges.
- **Wave pillar:** one string on the top surface, from the last line; elephant's foot at the top and bottom corners. Fine vertical ripples (VFA), only in the curved band.
- **Roof:** "more of the same string + foot".

## Findings from the reprint (2026-12-06)

- **The corner blobs are fixed.** The thick measurements fell from 0.30–0.40 mm oversize to 0.02–0.05 mm on the pillars and 0.05 mm on the roof. Every X/Y measurement is now within 0.12 mm of nominal.
- **The roof's low edge is still high:** 4.25 mm against 4.13 mm (+0.12; it was +0.09). So it is not the corner blob. The high edge is right (5.02), and the pillars' heights are within 0.06 mm. This is tracked as Q-07 in [print-quality.md](print-quality.md).
- **New defects, each tracked in [print-quality.md](print-quality.md)** and to be fixed one at a time in S22:
  - the top-edge lip;
  - elephant's foot;
  - seam bumps on one corner;
  - stringing;
  - ripples in the curved band;
  - a faint line where the band starts and ends.
- **S18 is logged.** The MVP's physical test print is done.

## What we'll decide from it

- Whether S19 (walls and infill that follow the layer surfaces) needs changes to how walls meet curved tops.
- Whether flow needs a slow-down where the bead height changes (Song et al., ADR-0010 §6), and whether r = 0.6 can go lower. Read this together with the S15 thinning-line results.
