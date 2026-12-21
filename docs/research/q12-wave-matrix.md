# Q-12 wave-bead matrix: bead height and ring overlap

Spike: `spikes/q12_wave_matrix/run.py`. Question: what bead height and ring spacing give a flat,
fused wave underside without pile-up? Context: [Q-09 and Q-12](../test-prints/print-quality.md),
[ADR-0014](../adr/0014-wave-overhangs.md). Nothing below is a print result yet.

## How the bead is set today

None of the bead geometry is a user setting. The catalog has only `bridge_method` (wave_overhangs or regular).

| Quantity | Where | Value | Kind |
|---|---|---|---|
| Bead height | `waves.BEAD_HEIGHT_MM` (read by `planner._plan_waves` and `_emit_waves`) | 0.40 mm | constant |
| Bead width | `waves.BEAD_WIDTH_MM` (also used inside `wave_band` for the seed and fallback reach) | 0.46 mm | constant |
| Ring spacing | `waves.RING_SPACING_MM`, default argument of `wave_band` (the planner never passes it) | 0.35 mm (0.76 x width) | constant |
| Speed | `waves.SPEED_MM_S` | 2 mm/s | constant |
| Span limit | `waves.SPAN_LIMIT_MM` | 5 mm | constant |
| Floor layers over a band | `waves.FLOOR_LAYERS` | 2 | constant |

How the planner places a band: it finds the first layer j whose top is at least `support_top + BEAD_HEIGHT_MM`
and prints all rings there, at that layer's z, with the bead's own height in the toolpath. Consequence:
every height from 0.21 to 0.40 mm lands on the same layer with a 0.2 mm layer height (the ledge underside
at 4.0 mm gives a band at z 4.4). Only the extruded volume differs between rows 2 to 4. Row 1 (0.20 mm)
lands at z 4.2. Use a layer-height-aware placement later if rows 2 to 4 differ.

## What the spike does

- `bead height` and `ring spacing` are constants, so each coupon is sliced on its own with
  `waves.BEAD_HEIGHT_MM` set and `waves.wave_band` wrapped in `functools.partial(spacing_mm=...)`.
  Patching `RING_SPACING_MM` would do nothing, as the default is bound at definition. Done inside the
  spike process only; `src/` is untouched.
- Width stays at 0.46 mm in every coupon, so spacing / width is the only "overlap" change.
- The 16 toolpaths are merged **by layer label** (every coupon's layer k, then k + 1, with a Z-hop
  between), so the nozzle never crosses a taller neighbour. Then `check_print` (the export gate) and
  `generate_gcode`. Both files passed the gate.
- Settings come from the built-in presets: "Bambu Lab A1 mini 0.4 nozzle" + "Generic PLA" and
  "Qidi Plus 4 0.4 nozzle" + "Generic ASA" (250 degC, bed 90, chamber 55), process "0.20mm Standard".
- Each G-code starts with a `; COUPON <row>,<col> height=... spacing=...` comment per coupon.

Regenerate: `uv run python spikes/q12_wave_matrix/run.py` (writes to `out/test-prints/`, git-ignored).

## Coupon

An L-shaped block: a 6 x 10 mm leg 4 mm tall, with a 2 mm thick ledge on top that overhangs
5 mm toward **+X (right)**, flat underside at z 4.0 mm. Total 11 x 10 x 6 mm, 30 layers. The overhang is
5 mm, not 8 mm: `SPAN_LIMIT_MM` is 5 and 5 mm is the span the earlier wave test carried; an 8 mm span
would be mostly fallback bridging and would not test the waves.

## Plate layout (both printers, same positions)

Centre of each coupon, mm; plate centre (90, 90); pitch 20 mm. Row 1 is at the front (small Y).
Spacing = ratio x 0.46 mm.

| Row, col | Height mm | Ratio | Spacing mm | X | Y |
|---|---|---|---|---|---|
| 1,1 / 1,2 / 1,3 / 1,4 | 0.20 | 0.60 / 0.75 / 0.90 / 1.00 | 0.276 / 0.345 / 0.414 / 0.460 | 60 / 80 / 100 / 120 | 60 |
| 2,1 / 2,2 / 2,3 / 2,4 | 0.25 | same | same | 60 / 80 / 100 / 120 | 80 |
| 3,1 / 3,2 / 3,3 / 3,4 | 0.30 | same | same | 60 / 80 / 100 / 120 | 100 |
| 4,1 / 4,2 / 4,3 / 4,4 | 0.40 | same | same | 60 / 80 / 100 / 120 | 120 |

Today's behaviour is about coupon 4,2 (0.40 mm, 0.345 mm). Coupon 1,4 is the thinnest bead with no overlap.
Ring count per coupon: about 14 (col 1) down to 9 (col 4).

## Constants for each level

| Level | Constant | Patched value |
|---|---|---|
| Row 1 to 4 | `BEAD_HEIGHT_MM` | 0.20 / 0.25 / 0.30 / 0.40 |
| All rows | `BEAD_WIDTH_MM` | 0.46 (unchanged) |
| Col 1 to 4 | `spacing_mm` of `wave_band` (was `RING_SPACING_MM`) | 0.276 / 0.345 / 0.414 / 0.460 |

## Estimated print times

From the G-code header (moves only, no heat-up or acceleration; real time is longer):
A1 mini + PLA about 29.5 min; Qidi Plus 4 + ASA about 30 min. 30 layers; 1.84 m of filament (4.7 g)
on the Qidi file. Add roughly 10 to 15 min for heating (ASA chamber soak longer).

## How to read the results

Print, let the plate cool, then break each coupon off and look at its underside (the part that was in air).
Match the coupon to the comment in the G-code (`; COUPON r,c`) or the table above. Score 1 (bad) to 5 (good):

- **Sag:** hold a straight edge on the leg's underside plane. Caliper the gap at the ledge tip. 5 = under 0.1 mm.
- **Roughness:** run a fingernail across the rings. 5 = smooth like a bottom surface, 1 = ridged or blobby.
- **Ring fusion:** pick at the underside. 5 = one sheet, 1 = rings peel apart or leave gaps (see-through).
- **Pile-up:** extra material on the top of the ledge or an edge bulge past the 5 mm. Tick yes/no; any
  yes at a low spacing ratio means the overlap is too high.
- Also note stringing, curl at the tip and whether the nozzle dragged the ledge.

Expected: rows with 0.20 mm should be flatter but may not bridge; ratios 0.60 may fuse best but pile up;
ratio 1.00 may leave gaps. The aim is the thinnest bead and the widest spacing that still score 4 or better.

| Coupon | Height | Ratio | Sag mm | Roughness 1-5 | Fusion 1-5 | Pile-up y/n | Notes |
|---|---|---|---|---|---|---|---|
| 1,1 | 0.20 | 0.60 | | | | | |
| 1,2 | 0.20 | 0.75 | | | | | |
| 1,3 | 0.20 | 0.90 | | | | | |
| 1,4 | 0.20 | 1.00 | | | | | |
| 2,1 to 2,4 | 0.25 | 0.60 to 1.00 | | | | | |
| 3,1 to 3,4 | 0.30 | 0.60 to 1.00 | | | | | |
| 4,1 to 4,4 | 0.40 | 0.60 to 1.00 | | | | | |

(Copy one line per coupon when filling in.)

## Limits

- No print has been made; the G-code passed the export gate only.
- Heights 0.25, 0.30 and 0.40 mm are placed on the same layer (z 4.4); only flow differs.
- The ledge is a coupon, not the sloped Q-12 case; the pile-up on a slope (strips stacking each layer)
  is a different effect and needs its own coupon.
- Bead width is not swept; add a width column if height and overlap alone do not fix the roughness.
- Cooling and speed are the preset defaults (the paper's 100 % fan and 2 mm/s are not forced here).
