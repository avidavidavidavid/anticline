# ADR-0004: Coordinates, units and rotation convention

**Status:** Accepted, 2026-12-05

## Context
Placement, slicing, simulation and G-code must agree on frames, units and how three rotation angles combine. Three angles are ambiguous without a stated axis order and frame. The owner chose Rx/Ry/Rz naming.

## Decision
- **Frame:** right-handed, **Z up**. The machine/bed frame origin is at the **bed's front-left corner** (Bambu convention). +X points right, +Y points to the back.
- **Units:** millimetres, seconds, mm/s, °C. Angles are **degrees in the UI and in files**, radians in internal math.
- **Rotations:** labelled **Rx, Ry, Rz**. They are rotations about the **fixed bed axes**, applied in the order **X, then Y, then Z** (extrinsic XYZ). In matrix form, applied to column vectors: `R = Rz · Ry · Rx`.
- **Storage:** each body's placement is a 4×4 float64 matrix (`Transform`). Rx/Ry/Rz are derived from it for display. Editing the angles rebuilds the matrix, so it never drifts.
- **Scale** applies in the body's local frame, before rotation: `M = T · R · S`.
- **Import up-axis:** importers take an `up_axis` option (`Z` default, `Y` for Y-up CAD exports) and convert to Z-up on load.
- **Precision:** geometry math in float64; GPU buffers and bulk toolpath attributes in float32.

## Consequences
- The orientation test cube checks this end to end: import → place → slice → G-code → simulation.
- Euler angles have a singularity (gimbal lock at Ry = ±90°). Storing the matrix avoids drift; the UI shows equivalent angles there.
