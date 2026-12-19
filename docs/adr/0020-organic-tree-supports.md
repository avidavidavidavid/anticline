# ADR-0020: Comprehensive (organic) tree supports, after OrcaSlicer

**Status:** Proposed (stub for a future stage; owner, 2026-12-12). A massive task, planned after the fin-support coupons and the coworker build.

## Context

- Tree supports v1/v2 (ADR-0017, accepted) are a bed-only seed-and-merge skeleton: a 1 mm seed grid under each bed-reachable overhang, round branches that pull together within a merge distance, hollow single-wall branches.
- **Owner finding (2026-12-12):** on `fin_support_disconnected.STEP` and `fin_support_disconnected_wave_roof.STEP`, some areas are left **unsupported** when printed with trees. The owner's Preview screenshot (local: `docs/test-prints/pictures of results/12-12-26 tree misses/`) shows the branches stopping short of the **sloped, V-shaped underside**: branch tops sit at the first layer where each column overhangs, so the underside above them, which slopes away, is left with a gap that grows along the slope, and one branch under a low section doesn't reach the part at all. Likely causes: bed-only seeding (an overhang whose column meets the part gets no branch), seeds dropped where a branch can't find a free straight path down, and no avoidance or support-on-model.
- **Speed (fixed 2026-12-12, a53c671):** tree slicing took 10 to 32 s on those coupons against 0.6 s for grid. The merge grouping compared every pair in Python; now a k-d tree plus sparse connected components, and the branch discs are united in one call: 6 to 13 times faster, identical toolpaths.
- **Research:** [tree-supports-orca-bambu.md](../research/tree-supports-orca-bambu.md) (OrcaSlicer f147b6f, Bambu Studio 58a3638, both AGPL-3.0):
  - Orca Organic (`Support/TreeSupport3D.cpp`, `TreeModelVolumes.cpp`, `TreeSupportCommon.hpp`) is Thomas Rahm's port of CuraEngine's tree: cached avoidance and collision volumes per layer and radius, branches moved by avoidance, merged, and allowed to rest on the model; 1 mm branch distance, 2 mm diameter.
  - Bambu's Tree Slim/Strong/Hybrid (`Support/TreeSupport.cpp`) use a 5 mm rotated grid of seeds, a spanning-tree merge (`drop_nodes`), a 40° branch angle, and 5 mm diameter growing at 5°.
  - Both print a branch as **wall loops only** by default (one loop, a second on wide, merged, leaning or tall branches); infill only with a chosen base pattern or Tree Hybrid.
  - Interface defaults for PLA: about 3 layers at 0.5 mm spacing, 0.2 mm top gap.

## Direction (to decide when planned)

1. **Translate Orca's organic tree** (Rahm's algorithm) rather than invent: avoidance volumes, branch movement, merging, tips, support on the model. AGPL-compatible; logged in `THIRD_PARTY.md` function by function. Several thousand lines of C++, so it is staged.
2. **Output 3D branch geometry** (capsules and spheres along each branch) as a support solid on the ADR-0019 path, so organic trees are cut by the layer field and work on anchored, curved parts. This is the main difference from Orca, which works in flat layers.
3. **Performance budget:** within about 2 times grid support on the coupons; avoidance volumes cached per radius and layer, vectorised.
4. **Validation:** the two disconnected coupons print fully supported; the 5 mm overhang test and the fin coupons as regression prints.

## Consequences

- Replaces most of ADR-0017's skeleton; ADR-0017's printing rules (hollow single-wall branches, dense interface) carry over.
- Brings support-on-model, which ADR-0015's bed-only rule has deferred.
- Needs its own spike before the build (the avoidance-volume cost in Python is the main risk).
