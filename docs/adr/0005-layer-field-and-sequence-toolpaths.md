# ADR-0005: Layers are level sets of a layer field; toolpaths are sequences

**Status:** Accepted, 2026-12-05

## Context
The core goal is non-planar printing: layers blend from flat to user-defined anchor surfaces. The process must also be simulated continuously, without assuming discrete flat layers. A pipeline built around flat layers would need rewriting to support this.

## Decision
- Every layer is an **iso-surface of a scalar layer field L(x, y, z)**. Planar slicing is the special case L = z. Non-planar slicing swaps in a different field implementation behind the `LayerField` protocol (`PlanarField`, `BlendedField`, and volumetric fields later).
- On 3-axis machines, every layer surface must be a height function z = S_k(x, y). Fields validate this.
- **Every pipeline stage after the field works on general layer surfaces.** Nothing assumes flatness.
- The **toolpath IR is one ordered sequence of moves** (struct-of-arrays numpy, PLAN §4.3). The layer index is an optional, possibly fractional, label. Nothing groups by layer structurally.
- **Preview and simulation scrub by sequence or time.** There is no traditional layer slider. Height clip planes and label filters are optional views.
- Extrusion (E) is derived at post-processing from width × height × length.

## Consequences
- Non-planar support is added by implementing fields, not by rewriting stages.
- Per-vertex `height` (local thickness) varies within a layer, so flow varies along paths. This has to be handled in path planning (PLAN §2.1).
- `tool_axis` and `tool_id` are reserved in the IR from the start for multi-tool and multi-axis work.
