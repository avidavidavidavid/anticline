# ADR-0015: Grid supports v1: bed-only columns with a stubbed interface

**Status:** Accepted (owner, 2026-12-12), after the PLA coupon on the Qidi Plus 4 broke away cleanly with an excellent bottom surface (Q-10). Proposed 2026-12-09. Supports on anchored parts are cut by the layer field ([ADR-0019](0019-supports-cut-by-the-layer-field.md))

## Context

- Supports were the next Phase 4 item after wave overhangs (owner, 2026-12-06/07). The owner's order is now **grid/normal first, then the custom thin-wall support, then tree** (owner, 2026-12-08): grid is the easiest to implement and verify, and thin-wall has fewer unknowns than tree.
- There was no support code, no support settings and no support `Feature` values before this. The UI has a real Support group since the Bridge method setting.
- Non-planar layers make supports harder: the support layers should share the part's layer field, the interface has to follow a curved underside, and branch slopes vary with the local thickness. The earlier research is in [overhangs-wave-arc.md](../research/overhangs-wave-arc.md) §8.
- The wave-overhang work now exposes the overhang area it cannot cover (`SliceResult.wave_fallback_mm2`), which is where supports will eventually seed.

## Decision

Owner decisions, 2026-12-08/09:

1. **Grid/normal support first**, then the custom thin-wall method, then tree.
2. **The support threshold is a settable model parameter** (`support_threshold_angle_deg`), not a constant.
3. **Bed-only to start.** A column rises from the plate. An overhang whose projection hits part material below gets no support in v1; its area is reported in `SliceResult.support_blocked_mm2` for the later support-on-model work.
4. **Support prints before the part** on each layer.
5. **Same material (PLA).** The interface is **stubbed from the start**: the top layers print denser, with no separate interface filament or tuning. Its gap, expansion and spacing are **Q-10** in [print-quality.md](../test-prints/print-quality.md).

Implementation decisions that follow:

- Support is a per-layer pair of `Region`s (`SupportLayer.area`, `.interface`) attached to the planner's jobs, not a `Body` or a plate object. It has no user-facing model identity.
- `Feature.SUPPORT = 9` and `Feature.SUPPORT_INTERFACE = 10` are appended to the IR.
- The overhang test is the same footprint difference as wave overhangs, now shared in `slicing.overhang`.
- v1 runs on all-flat series only, like wave overhangs.
- **Line directions (2026-12-12):** the support grid runs at 45° and 135° across the bed (owner). The interface is one line set per layer at line-width spacing, alternating between 45° and 135°. The first version filled it as a crossed grid at line-width spacing, twice the material of a solid layer, which fused it to the part on the first coupon (Q-10).

## Open questions

- **Outer support boundary (owner, 2026-12-09).** Regular support has an outer boundary that follows the overhang's edge with an offset of **one nozzle diameter** (0.4 mm on the A1 mini), so the interface is supported right up to its edge. **Decided 2026-12-09: one wall.** Still open: how the wall joins the grid, and whether it changes the bed-only/blocked rule. Needs a test print.
- **Interface tuning** (Q-10): gap, XY expansion and spacing.

## Consequences

- Tree support and non-planar supports are still open; this ADR covers only the grid method. The other methods have stubs: [ADR-0016](0016-thin-wall-supports.md), [ADR-0017](0017-tree-supports.md) and [ADR-0018](0018-owner-novel-support-method.md).
- The interface is deliberately untuned until Q-10 coupon prints.
- Bed-only means some overhangs above lower part material stay unsupported; the reported area is the input for the next step.
- Thin-wall supports reuse the wave front generator (their own ADR, later).
