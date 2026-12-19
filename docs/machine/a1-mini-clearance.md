# A1 mini toolhead clearance and the layer-slope limit (S6)

**Status:** measured 2026-12-05 by the owner. This page is the S6 exit item: the slope limit sits next to the geometry it comes from.

## Model (owner decisions, PLAN S6)

- **Caliper (and goniometer) measurements are the final truth.** CAD models of the print head are for graphics only. A full, accurate CAD head is on the owner's to-do list (PLAN §9).
- The toolhead is modelled as **everything above a cone that opens upwards from the nozzle tip**.

```
            toolhead (somewhere above the cone)
     \                                   /
      \  cone surface, α above the bed  /
       \_____________   _______________/
                     \_/  <- nozzle tip (cone starts at r0 from the axis)
  ─────────────────────────────────────────────  layer below / bed plane
```

At horizontal distance r from the nozzle axis, the toolhead's underside is at least

C(r) = max(0, r − r0) · tan α   above the nozzle tip,

up to the X gantry 25 mm above the tip, where the gantry spans the whole bed.

## Measured values

| Value | Number | Source |
|---|---|---|
| Relief angle α (from the bed plane) | **12°** | Owner, goniometer against a flat surface, 0.4 mm nozzle (2026-12-05). "Not a crazy accurate measurement, but good enough." |
| Safety margin | **0.5°** | Owner (2026-12-05) |
| Cone start radius r0 | 0.2 mm | Assumption: the edge of the 0.4 mm nozzle bore (the owner measured "from the 0.4 mm nozzle"). Re-measure if the tip flat matters. |
| Tip to gantry underside | 25 mm | Bambu profile `extruder_clearance_height_to_rod` |

These live in `src/anticline/machine/builtin/machine_configs/bambu_a1_mini.json` under `toolheads[0].clearance`, and `anticline.machine.clearance.ClearanceCone` reads them.

## What follows from them

- **Steepest layer allowed: 11.5°** (α − margin), a rise of 0.2035 mm per mm. A layer surface sloping less than the cone can't rise into the toolhead next to the nozzle. Layer fields (S12 onwards) must keep every layer surface at or below this slope.
- Clearance C(r) at a few distances:

| r from the nozzle axis | Toolhead underside above the tip |
|---|---|
| 1 mm | 0.17 mm |
| 5 mm | 1.02 mm |
| 10 mm | 2.08 mm |
| 20 mm | 4.21 mm |
| 47.2 mm | 10 mm |
| ≥ 118 mm | capped at 25 mm (gantry) |

- **Speed on the steepest slope:** with the A1 mini's 30 mm/s Z limit, a move climbing at 11.5° can go at most 30 / sin 11.5° ≈ 150 mm/s along the path. `toolpath.safety.capped_feeds` enforces this per move.
- The roof test piece's 5° roof (PLAN §2.1) is well inside the limit.

## Where it is used

- **S6:** Preview's Toolhead toggle draws the cone (and the CAD head, see-through) at the Show-up-to point.
- **S10:** the collision check compares the deposited-material heightfield H with z_nozzle + C(dx, dy) (PLAN §4.4).
- **S12 onwards:** layer fields read `ClearanceCone.max_layer_slope_deg`. A toolhead with no measured relief angle refuses non-planar slopes.
