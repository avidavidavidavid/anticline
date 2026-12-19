# ADR-0019: Supports as generated bodies, cut by the layer field

**Status:** Accepted (owner, 2026-12-12: "start building it"). The spike passed the same day; see Plan step 1.

## Principle: the layer field everywhere (owner, 2026-12-12)

Non-planar slicing is the point of Anticline. **Every feature that produces material is cut by the same layer field as the part it belongs to**, supports included; no feature may fall back to flat layers just because it is easier. This extends ADR-0005 (nothing assumes flat layers) from the slicing core to every feature. It holds even if the first coupons fail: a failed print is data for tuning, not a reason to go flat.

## Context

- Non-planar printing is the point of Anticline. Today supports work **only on all-flat parts**: `slicing.planner._plan_supports` skips any series that contains a curved layer, so an anchored part loses its supports. Since 2026-12-12 the Preview card at least says so.
- The current method (ADR-0015, ADR-0017) is 2D and layer-by-layer. It compares flat outlines to find overhangs, then builds a `SupportLayer` per flat layer. It has no 3D support geometry and no hook before the layer field cuts the part ([slicing-pipeline.md](../architecture/slicing-pipeline.md)).
- ADR-0005 says nothing may assume flat layers. Supports are the main place that still does.
- **Owner's idea (2026-12-12):** generate the support structure as 3D geometry **before** the layer field cuts the part, and cut it alongside the part. Any support style then works with any non-planar layer field.

## Proposal

1. **A support stage before slicing.** Detect overhangs on the 3D mesh, from face normals against the threshold angle, as the S13 overhang warnings already do. Build support **solids**:
   - **grid:** the overhang's footprint extruded down to the bed, minus the part grown by the XY distance;
   - **tree:** branches as swept discs (spheres and cylinders along each branch polyline, united), avoiding the part grown by the XY distance;
   - **thin-wall and the owner's method** (ADR-0016, ADR-0018) fit the same slot later.
2. **Generated bodies.** The support solid joins the plate as a generated body with a support role. It is never saved as a user body, it is rebuilt on every slice, and it may be drawn translucent in Prepare.
3. **One layer field for part and support.** The field is a height function per XY column, so support under an overhang lies in the overhang's own columns and gets the same iso-surfaces. The support's top layer then follows a curved underside exactly. Where support sticks out past the part's footprint (the wall offset, leaning branches), the field extension (ADR-0011) has to cover it too.
4. **Gap in layers, not in Z.** The Z gap becomes "skip N layers below the part's lowest layer in this column", counted along the field. A curved underside then gets the same gap everywhere.
5. **Printing is unchanged.** Each layer's support region still goes through `supports.support_fill` (walls, grid or hollow branches, one-direction interface), lifted onto the curved layer like any other path. The collision gate and the slope limit see support moves like part moves.

## Alternatives considered

- **Keep the 2D method and run it on curved series.** Footprint differences of curved layers are not overhangs in any simple sense, and the interface would not follow the underside. Rejected as a dead end.
- **Supports under the flat part of an anchored part only** (option (b) from 2026-12-12). It helps some prints, but overhangs in or above the curved band still get nothing. It could be a stopgap if this ADR takes long.
- **Status quo plus the warning.** In place now, as the interim state.

## Open questions

- Overhangs **relative to the layer**: a curved layer can print some overhangs that a flat layer cannot. Should detection use the local layer normal instead of vertical? (Later; v1 of this ADR uses the mesh normal against vertical.)
- Cost of the 3D booleans for trees with hundreds of branches (manifold3d), against the 10 s Benchy budget.
- Support-on-model (branches that land on the part) becomes natural with 3D solids. In scope or not?
- How the blend sizing (ADR-0010) treats support columns: as part of the shaped object, or does it ignore them?

## Plan

1. ~~**Spike**~~ **done 2026-12-12** ([supports-in-field-spike.md](../research/supports-in-field-spike.md)): a grid support solid under the 5 mm overhang with `angled_surface` through the arm (38 curved layers).
   - It works: cut with the part's own layer surfaces, the support stops exactly one layer below the part in all 760 columns.
   - The gap is even in layers (0.17–0.19 mm to the part's lowest layer) but not against a flat underside that the tilted layers cross (0.09–0.28 mm).
   - It's cheap: 0.02 s to build, +0.04 s on a 0.34 s slice; 400 tree-like branches take 0.77 s to unite and 0.15 s to cut.
   - Only one route works: cut the support solid with the **part's own layer stack**. Adding it as a plate part gives it an unrelated stack.
   - Hard limit: the field extension (ADR-0011) must cover support that leans past the part's shadow, or `section_along` refuses it.
2. ~~Accept~~: accepted 2026-12-12. Open questions are decided as the build reaches them.
3. Build it behind the existing `support_pattern` setting, so grid and tree keep their printing code.

**v1 built 2026-12-12 (`feat/supports-in-field`):** grid supports on anchored parts.
- `slicing.support_solid.grid_support_solid`: one prism per overhang triangle down to the bed, united, minus the part; only pieces standing on the bed are kept (bed-only, ADR-0015), the rest is reported as blocked.
- `planner._plan_field_supports` cuts it with the part's own layers (the zone-trimmed, refined solid inside the curved range); `supports.layers_from_cuts` applies the gap in layers, the XY distance, the interface and the walls; the existing printer prints it.
- On the spike's test (5 mm overhang, `angled_surface` through the arm) the interface layers follow the curved field (Z 4.52 to 4.89 under a 5.0 underside), the slice takes 1.9 s and the export gate is clean.
- **Not yet:** tree supports on anchored parts, overhangs on flat pieces beside a blend, and the wall offset (walls sit inside the footprint, because the field only covers the part's shadow); each is logged and warned about on the Preview card. Flat parts still use the 2D planners.

## Consequences

- Supports would work with anchors, which is the point of the software.
- The per-series 2D support planning (`_plan_supports`, `plan_supports`, `plan_tree_supports`) is replaced by a 3D generator. The per-layer printing stays.
- Overhang detection moves to 3D, shared with the S13 warnings.
- This is a major change to the slicing engine, so it gets a spike first.
