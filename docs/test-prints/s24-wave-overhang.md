# S24: wave-overhang spike, the flat 5 mm strip

**Purpose:** the first of the two wave-overhang spikes in ADR-0014. One question: can a band of wave rings carry a **5 mm** horizontal overhang on the A1 mini with no support under it? The second spike repeats it on a sloped layer (2026-12-10).

**Status:** the files are generated and pass the export gate (2026-12-07). Not printed yet.

## The files

```
uv run python -m anticline.testprints --stage s24
```

| File | Nozzle | Bed | What it is |
|---|---|---|---|
| `s24_wave_overhang_195.gcode` | 195 °C | 60 °C | the same print, cooler |
| `s24_wave_overhang_205.gcode` | 205 °C | 60 °C | the same print, hotter |

They differ only in the nozzle temperature: the paper uses 200 °C, and the two files bracket it, because the right temperature for a bead laid in air is the thing most likely to need tuning. Fan is 100 % in both.

## What the file contains

The model is `3d_models/5mm_wave_overhang_test.STEP`, centred on the bed.

- **The leg** is sliced normally, 25 layers, up to 5.0 mm. It is 10 × 9.58 mm, and its free edge is at y = 92.29.
- **The wave band** is one layer of beads on top of that edge: **14 rings**, 0.35 mm apart, running the width between x = 85.41 and x = 94.59, at z = 5.4. The first ring is 0.20 mm in from the leg's edge so it sits on solid material; the last stops 0.25 mm short of the arm's tip at y = 97.29.
- **Bead:** 0.46 mm wide and **0.40 mm high**, a 0.147 mm² cross-section against the paper's 0.15 mm². It is thicker than the machine's 0.28 mm layer limit on purpose: the paper's own monolayer tests used a 0.4 mm layer, and the safety gate now allows a bead as tall as the nozzle (ADR-0014).
- **Speeds:** 2 mm/s while extruding, 40 mm/s travelling, with a 0.4 mm hop between rings.
- **The block above the band is left out.** The paper's validation is a monolayer, and printing the block would hide whether the rings themselves carry the span. If this spike works, the next step is the full part.

The control is `out/spikes/wave_strip_flat.gcode`: the same model sliced normally, which prints the overhang as ordinary bridging over nothing. Comparing the two undersides is the point of the print.

## Before printing

1. Preview each file in Bambu Studio. At z = 5.4 you should see 14 separate lines, not a solid layer, and the print should stop after them - there is no material above.
2. Confirm the printer is set to the temperature in the file name. Both files set it themselves (`M109`), but the start G-code leaves pressure advance at whatever the printer holds.

## Procedure

1. Print **195** first, then **205**. Each is short: 25 layers plus one band.
2. Photograph the underside of the band from below and from the side, and the fan side of the leg.
3. Measure and record:
   - **Sag:** the lowest point of the band's underside against the leg's top plane (5.0 mm). A straight edge across the leg's free edge is enough.
   - **Ring fusion:** are the 14 rings one sheet, or 14 separate strands with gaps between them?
   - **Detachment:** did any ring fall or curl at the outer end?
   - **Bead section:** width and height of the outermost ring, measured at the tip, against 0.46 × 0.40.
   - **Strings and blobs:** between rings, and at the end of the last ring.
4. Repeat any measurement that is unclear on the second file before changing anything.

## Results (owner, printed by 2026-12-11)

Photos: `docs/test-prints/pictures of results/test coupons v3/Wave_Overhang.jpg` (local, gitignored). Any measurements are in the owner's local spreadsheet.

- **The wave overhangs work well enough.** "The geometry looks stupendous": crisp layer lines, and measurements very close to nominal if not exact.
- The photo shows the band standing on its own, flat and clean across the 5 mm span.
- Testing was lighter than planned (the owner was ill). More tuning only if later parts need it (Q-09 in [print-quality.md](print-quality.md)).

## What we'll decide from it

- **If the band holds at 5 mm** with tolerable sag, the 5 mm default span in ADR-0014 is supported by a print, and the sloped spike follows.
- **If the rings separate or sag badly**, the next variables are bead height (a thinner 0.28 mm bead may fuse better) and ring spacing, before touching the algorithm.
- **The temperature comparison** decides what the sloped spike uses. The paper's 200 °C sits between the two files, so whichever is better tells us which way to move.
- **The control print** tells us whether the wave band is actually better than the bridging the engine already does; if it is not, the feature is not worth building.
