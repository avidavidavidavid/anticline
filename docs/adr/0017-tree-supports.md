# ADR-0017: Tree supports

**Status:** Accepted (owner, 2026-12-12), after the v2 coupon (hollow, single-wall branches) broke away cleanly. v1 skeleton 2026-12-09; v2 2026-12-12. Tree supports on anchored parts come with ADR-0019

## Context

- Planned after grid and thin-wall supports in the owner's order, but the owner asked to start it on 2026-12-09 while thin-wall waits.
- Prior art: Cura tree supports, PrusaSlicer organic supports, Orca/Bambu Tree Organic, Slim, Strong and Hybrid.
- Non-planar layers make it harder: branch slopes depend on the local layer thickness, branches must avoid the part and each other, and the interface follows a curved underside.
- Licences: Prusa/Orca/Bambu are AGPL; CuraEngine was not verified. The research recommends an original implementation since the existing tree code is large and tied to libslic3r types.
- Background: [overhangs-wave-arc.md](../research/overhangs-wave-arc.md) §8 and the support rows in [FEATURES.md](../FEATURES.md).

## Decision

v1 is a planar, bed-only branch skeleton, reusing the grid method's interfaces:

1. **Seeds** are a 1.0 mm grid of points inside each bed-reachable overhang, started one Z gap below it.
2. **Branches are round** (0.8 mm starting radius), grow 0.02 mm per layer downward, and cap at 2.0 mm.
3. **Merging:** branches within 1.2 mm pull toward their area-weighted centre, moving at most one slope step per layer (45° limit), and combine when they meet (area-summed radius).
4. **No tunnelling:** branches only exist in columns free of the part down to the bed (the shared `overhang_regions` rule), so v1 never has to deflect around the model.
5. **Same output type as grid:** the planner still receives a `SupportLayer` per layer (union of branch discs plus the top interface), selected by the `support_pattern` setting (`grid` default, `tree`). The IR features and post-processing do not change.
6. The interface is the top two branch layers, same PLA, stubbed like the grid interface (Q-10).

## v2 decisions (owner, 2026-12-12)

From the first support coupon and the research in [tree-supports-orca-bambu.md](../research/tree-supports-orca-bambu.md) (OrcaSlicer and Bambu Studio print a branch as wall loops only by default):

1. **Branches are hollow, with a single wall.** A branch layer prints `max(support_wall_loops, 1)` wall loops (one by default) and no grid inside (`SupportLayer.hollow`). A first version added a second loop on islands wider than a 1.5 mm-radius disc, but branch tops seeded 1 mm apart merge into one wide island, so the coupon got two walls everywhere; the owner wants one wall thickness (2026-12-12).
2. **The interface stays dense:** one line direction per layer, alternating 45° and 135°, inside the walls (the 2026-12-12 interface fix).
3. **Anchored parts:** supports cut by the layer field are proposed in [ADR-0019](0019-supports-cut-by-the-layer-field.md). Until then the Preview card warns when an anchored part's supports were skipped.
4. **Later, after a print shows they are needed:** a widened cone tip where a branch meets the overhang, a seam tail on the wall loop, and infill in wide merged trunks.
5. **Next test:** a tree coupon of the 5 mm overhang test.

## Alternatives considered

- **Port an existing tree implementation:** rejected. AGPL is compatible but the code is large and tied to other slicers' types; the owner's rule is original code first.
- **Branch directly from the overhang polygon's skeleton:** deferred. The seed-and-merge skeleton is simpler to test and can be replaced later without changing the planner interface.

## Consequences

- The tree branch is a real v1 but not yet validated on a printer; a test coupon is needed.
- Branch-to-branch collision is only handled by merging. Branches can still overlap where they do not merge; the print will show whether that matters.
- Support-on-model and non-planar tree layers are not built. The interface rule will need revisiting when the support field follows the part's field.
- Open questions: wall count around a branch, interface pad shape, branch angle and merge-distance tuning, and whether trunks should be hollow.
