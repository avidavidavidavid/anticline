# Print-head shapes: P1S and H2D

**Status:** fitted 2026-12-25 to the owner's photos. Good to about 1 mm. The numbers are in `shape` in [`bambu_p1s.json`](../../src/anticline/machine/builtin/machine_configs/bambu_p1s.json) and [`bambu_h2d.json`](../../src/anticline/machine/builtin/machine_configs/bambu_h2d.json); the decision is [ADR-0023](../adr/0023-measured-head-shapes.md).

![The parts the collision check tests; orange marks the part that comes closest to a print](../images/print-head-models.jpg)

Preview draws a detailed model instead, fitted to the same photos ([ADR-0024](../adr/0024-realistic-head-models-in-preview.md)). It is a picture only. Never read a clearance off it.

![The models Preview draws: P1S above, H2D below](../images/print-heads-realistic.jpg)

## How they were measured
1. Photos of each head from the front, both sides and below, some with a steel ruler against it.
2. The same corners were marked in every photo. One set of corner positions and one camera position per photo were then solved together (least squares), with the ruler readings fixing the scale.
3. As a check, the P1S was first solved **without** the owner's goniometer readings. It gave 6.9° right (measured 6°), 7.2° front (7°), 14.5° left (16°) and 18.5° back (22°).
4. The final P1S heights use the goniometer readings, which are better than photos for heights.

## P1S (mm from the nozzle tip; +X right, +Y back)

| Part | Sideways | Front to back | Underside |
|---|---|---|---|
| Silicone sock | -7 to 7 | -6 to 6 | 2.0 |
| Left fan duct | -14 to -9, chamfered out to -21 | -28 to 11 | 3.8 |
| Middle fan duct | 8 to 17 | -20 to 0 | 3.5 |
| **Right fan duct** | 24 to 30, chamfered out to 37 | -28 to -14 | **3.1** |
| Front bar | -15 to 31 | -32 to -14 | 12.9 |
| Housing | -21 to 37 | -28 to 46 | 21 |

- Nozzle tip: 1.5 mm across (owner), so the cone starts 0.75 mm from the axis.
- **The front right corner of the right fan duct is at about 4.2° from the tip**, below the 6° cone. It matters only for slopes that rise towards the front right for about 40 mm. The collision check now catches them. A goniometer reading on that diagonal would settle it.

## H2D (right nozzle printing)

| Part | Sideways | Front to back | Underside |
|---|---|---|---|
| Right silicone sock | -8 to 8 | -6 to 8 | 2.8 |
| Left nozzle and sock, lifted | -33 to -17 | -6 to 8 | 7.6 (tip at 4.8) |
| Wiper under the left nozzle | -28 to -22 | -7 to 15 | 3.9 |
| **Wiper arm** | -29 to -21 | 15 to 36 | **1.1** |
| Fan shrouds | -50 to -39 and 14 to 24 | -16 to 68 | 6.7 |
| Side camera | 25 to 35 | -12 to 18 | 20.9 |

- Nozzle tip: 1.25 mm across (owner). The nozzles are 25.0 mm apart.
- **The right nozzle doesn't move. The left one does:** about 5 mm above the right one when idle, 5 mm below it when printing. With the left nozzle printing, the shrouds and the other nozzle are therefore 5 mm higher above the part, which makes it the better nozzle for curved layers. The shape above is not valid for it.
- **The wiper arm** is only 1 to 2 mm above the tip, 15 to 36 mm behind the idle nozzle. This is the least certain number here and the one that limits curved layers most, so the relief angle stays unset and the H2D prints flat layers only until it is measured.
- The profile is **slice and preview only**: there is no tested start and end G-code for the H2D yet, so export is refused.

## Room in each direction
The steepest flat, tilted layer that clears the parts above, by the side it rises towards. These are estimates from the photos and **the slicer doesn't use them yet**: it has one slope limit all the way round. The plan to use them, and a print that tests them, is [ADR-0025](../adr/0025-slope-limit-by-direction.md).

| Rises towards | P1S | H2D, right nozzle |
|---|---|---|
| Front | 6.3° | 25.6° |
| Front right | 4.3° | 15.2° |
| Right | 5.9° | 17.9° |
| Back right | 14.7° | 9.3° |
| Back | 18.2° | 2.8° |
| Back left | 12.5° | 1.7° |
| Left | 15.7° | 2.2° |
| Front left | 7.3° | 6.2° |

## Changing a model
- **What is checked:** `shape` in the machine config.
- **What is drawn:** `uv run python tools/head_models/build.py` rebuilds the meshes in `src/anticline/ui/assets/heads/`. Add `--step DIR` to get STEP files as well. The drawn head may not leave less room than the checked parts; `tests/ui/test_head_look.py` compares them.
