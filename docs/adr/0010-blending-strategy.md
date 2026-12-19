# ADR-0010: Blending strategy: per-column interpolation, sized not clamped, validated not repaired

**Status:** Accepted, 2026-12-05. The owner agreed after discussing thickness sizing, the curved cut and the edge cases in §9.

## Context
- ADR-0005 makes every layer a height function z = S_k(x, y) produced by a `LayerField`. S15 to S18 need the first non-planar field: layers that blend from flat to an anchor surface and back (PLAN §2.1, §2.2).
- Owner rules already set:
  - layer height h is the nominal **maximum** gap; layers only thin, down to t_min = max(profile minimum, r·h), r = 0.6 (PLAN §2.1);
  - the measured 12° relief cone gives an **11.5° maximum layer slope** (S6);
  - an anchor must cover the part's whole outline where it passes through it, and surface hanging past the part is fine (S13);
  - an anchor that folds back fails the angle check, and part overhangs only warn (S13);
  - anchors are whole-part for the MVP; partial anchors are post-MVP (PLAN §2.3).
- Evidence:
  - [S14 research notes](../research/s14-blending-notes.md) cover QuickCurve, CurviSlicer, Ahlers, Song, Klipper/Marlin pressure advance and wall generation in four slicers;
  - the [S14 prototype](../research/s14-blending-prototype.md) tested the roof, the angled and wave pillars, and the 20° V;
  - the ArcLayer trial (unpublished notes) §14 adds its lessons.
- The PLAN's starting recommendation was per-column interpolation plus biharmonic smoothing, always followed by a slope sweep and a thickness clamp. The prototype showed that for whole-part anchors the sweep and the clamp either never act or break the landing on the anchor.

## Decision

### 1. Field method: per-column interpolation
Each column (x, y) is interpolated on its own between two fixed ends:

```
S_k(x, y) = A(x, y) + w(k/N) · (B(x, y) − A(x, y))      k = 0..N
```

- A is the flat plane z0 or the anchor below; B is the anchor or the flat plane above.
- **w(u) = u (linear) by default.** w is a pluggable function: monotone, w(0) = 0, w(1) = 1. Easing stays an experiment: smoothstep is infeasible for any N, and a mild mix costs 2 to 4 times the layers (prototype §a).
- Layers are evaluated **in closed form at the toolpath points**. A and B come straight from the anchor's triangles, so the last layer lands on the anchor to float precision. A grid (0.1 mm default) is used only for sizing and validation, and never as a filtered height map (ArcLayer lesson).
- Only the part's footprint is read. Anchor surface hanging past the part is ignored (S13 span rule).
- There is no 2D smoothing in the MVP, because whole-part anchors define every column. Partial anchors will need a horizontal blend field and a slope repair, behind the same `LayerField` interface (PLAN §2.3).

### 2. Thickness: size the zone, don't clamp
- Choose the smallest N ≥ ceil(ΔT / (h − t_min)) for which a **planar layer boundary** z0 exists with every gap in [t_min, h]:
  - ΔT is the anchor's height range over the part's footprint;
  - for linear w, every gap is (B − A)/N;
  - in practice this is 0 to 3 more layers than the closed form (angled pillar: 24, not 22).
- The same search, mirrored, sizes the zone above an anchor and lands Z1 on a planar boundary.
- A **minimum blend height** setting (owner, 2026-12-05) stretches a zone over more layers than the minimum, for a gentler transition with gaps closer to even. The search then starts from the smallest N whose zone is at least that tall. The default, 0, gives the minimum zone.
- Between two anchors (D = B − A), the zone is feasible only if D_max / D_min ≤ 1/r. Otherwise it is an error with a clear message.
- **Assert** t_min ≤ S_{k+1} − S_k ≤ h at every column as an invariant. There is no clamp pass: a clamp can't fix an infeasible column, and on a feasible one it moves the last layer off the anchor (prototype §d).
- The first layer is always planar, so z0 ≥ the first layer's top.

### 3. Slope: validate, don't repair
- Anchors steeper than the limit (11.5°) or folding back are **errors** (owner, 2026-12-05), already flagged in salmon by S13.
- With linear w, slope(S_k) = w_k · slope(anchor). So no layer can be steeper than an anchor that passes, and the field asserts it.
- There is no QuickCurve sweep in the MVP. It never lands on the anchor (a 20° V ends 1.6 mm low), and the naive version takes minutes at 0.1 mm. It stays a post-MVP option for anchors slightly over the limit (up to about 14°) and for partial anchors, as a fast cone dilation.
- 11.5° is a **clearance** limit, not a finish limit. A `top_skin_max_slope` setting (default: the clearance limit) can lower it once a print shows where finish quality drops.
- The per-layer collision check (S10) stays the final authority.

### 4. Modes per anchor
| Where | Mode | MVP | Meaning |
|---|---|---|---|
| Below | `blend` (default) | S15 | Flat z0 (or the anchor below) → anchor, sized as in §2 |
| Below | `discontinuous` (owner, 2026-12-05) | After a prototype | Normal stair-stepped planar layers up to the anchor, then the sloped layer straight on top. The gap from a stair to the anchor spans a whole layer (0 to h), wider than the allowed t_min to h band (0.08 mm), so the stairs under the anchor need trimming or that layer needs its own bounds. A spike settles which. |
| Above | `blend_to_neutral` (default) | S16 | Anchor → flat Z1, mirrored sizing; flat layers continue above |
| Above | `blend_to_next_anchor` (owner, 2026-12-05) | S16 | Anchor → the next anchor above, with the two-anchor rule from §2 |
| Above | `fade_to_top` | S16 | Anchor → the part's flat top over all the remaining height. Used automatically when `blend_to_neutral` doesn't fit under the top. |
| Above | `continue` | Post-MVP (owner, 2026-12-05) | Stacked copies at nominal h. The flat top cuts them into slivers: 20 to 24% of the top area ends under 0.04 mm (prototype §b2). Needs a top-skin rule first. Listed with the next anchor behaviours (PLAN S16). |

The modes appear in a dropdown next to the Role dropdown.

### 5. Regions and walls of a curved layer
- Each layer's 2D region comes from slicing in **layer space**. The solid is warped by the z-only map z' = L(x, y, z) (monotone per column, so XY never moves), cut at the mid-layer level, and the cut is lifted back by the field. This uses manifold3d `refine_to_length` plus `warp_batch`, only on the pieces a zone bends (§8); everything else keeps plain sections.
- **Proof, in S15's tests:** an independent check samples points on each layer surface and tests them against the solid directly. The outline must agree within 0.01 mm on the roof, the wave pillar and a part with sloped walls. There is no separate prototype (owner). If the check ever disagrees, that is the signal to write our own curved cutter (alternatives below).
- The cutter sits behind a "cut along this surface" interface, so a custom one can replace it without touching the rest. A custom cutter becomes necessary for layers that aren't height functions (folding layers, a tilting nozzle), which a 3-axis printer can't print anyway.
- Walls are ordinary 2D offsets of that region, lifted by the layer surface. This is what CurviSlicer, the Ahlers Slic3r fork and ArcLayer all do (research §7). Vertical walls stay vertical.

### 6. Flow
- Bead height at a vertex is the **vertical gap** S_k − S_{k−1} at that point. This conserves volume: the material per unit of bed area is the vertical gap. The normal gap is smaller by cos(slope), at most 2% at 11.5°, and is ignored.
- Chords on curved layers are split at **1 mm** and wherever the gap changes by **more than 3%**. E is still derived at post-processing from width × height × length (ADR-0005), so a chord's E follows its true mean gap.
- Feed is constant within a chord, and the volumetric cap applies per chord.
- The slicer does **not** compensate pressure advance; the printer owns K. A Song-style slow-down where thickness changes is a later option, off by default.

### 7. Line direction and top skin
- Solid lines in blend layers run **along the contours** of D = B − A: one angle per layer region, perpendicular to D's area-weighted mean gradient. Each line then has constant thickness and constant flow. Planar layers keep ±45°.
- A `skin_direction = contour | gradient` setting allows the comparison on the S18 print.
- The last layer lands on the anchor, so the top skin follows it. There is no ironing in the MVP.

### 8. Edge cases: several anchors and complex parts (owner, 2026-12-05)
- **Bottom-up.** Zones are built from the bottom up, one anchor at a time. A zone runs from its flat bottom z0 to its top: Z1, the part's top, or the next anchor. Both ends are planar boundaries or anchors, so zones join the flat layers without seams.
- **Only what the anchor passes through bends.** Within a zone's height range, the part is trimmed to that range and split into its separate solid pieces (manifold3d `decompose`). The anchor's real 3D intersection with the part decides which pieces it passes through (or bounds, for anchor faces). Only those pieces get curved layers. Other pieces in that height range keep flat layers and are still printed normally. Examples are a second tower beside the anchored one, an arm folding in from above, or material underneath that isn't connected.
- **A bent piece must be fully covered.** The anchor must cover a piece it passes through over the piece's whole footprint, for the full zone height, not only at the anchor's own heights. Otherwise it's an error (a partial anchor, post-MVP). This refines the S13 rule from "the whole outline at those heights" to "every piece it passes through", so an untouched neighbour is no longer an error. Surface hanging past a piece stays fine.
- **Nothing folds or crosses.** The bend only moves material straight up or down and keeps its order in every column. Nothing can fold, and nothing below an anchor can be bent up into it or into an anchor above. Asserted: in every column of a bent piece, layers rise strictly and stay between the zone's bottom and top.
- **Stacked anchors.** If an upper anchor's zone would start before the lower one's has ended in a shared piece, the two become one anchor-to-anchor blend (`blend_to_next_anchor`). If that blend isn't feasible (§2), it's an error.
- **Order.** Pieces with different layer counts in the same height range print in order of rising layer bottom, and the collision check (S10) verifies it.

### 9. Interface change
`Layer` gains a surface object with vectorized `z(xy)` and `gap(xy)`, float64 (n, 2) → (n,), in mm. Planar layers keep `top_z`. Stages after the field call the surface whenever `planar` is False. `PlanarField` is unchanged.

## Alternatives considered
- **(b) 2D biharmonic smoothing now:** solves a problem that whole-part anchors don't have. It's kept for partial anchors.
- **Our own curved-surface cutter now:** gives the same outline to the same tolerance, for layers that are height functions. It would rewrite the robust loop-building that the flat slicer already has, and lose the shared code path between flat and curved layers.
- **One field for the whole column, bending every piece in a zone's height range:** simpler, but unrelated pieces would get curved layers, and their flat tops and bottoms would be cut at an angle into slivers. §8 bends only what the anchor passes through.
- **(c) Volumetric field / deform-slice-undeform:** general, but it loses the closed-form landing and the per-column thickness guarantee. It stays the fallback if the pillar fails in print (PLAN §8).
- **(d) CurviSlicer-style optimization:** a QP over a tetrahedral mesh every time a setting changes, too slow for interactive use. Our bounds are the same linear constraints, met by construction.
- **Slope sweep plus thickness clamp after every blend (the PLAN's starting point):** for in-limit anchors they never act, and for out-of-limit anchors they move the top off the anchor. Validation gives a clear error instead of a silently different part.
- **Eased w(k) by default:** see §1.
- **Compensating pressure advance in the slicer:** K is unknown and the printer calibrates it per print.

## Consequences
- S15 is small: sizing search, closed-form surfaces, the invariant asserts and the layer-space slicing. The prototype runs a blend in 1 to 15 ms.
- Anchors steeper than 11.5° can't be printed at all until a repair sweep exists. That's accepted for the MVP, and S13 already shows where.
- Blend zones grow with the anchor's relief: dT = 3.6 mm needs 46 layers. Lowering r shortens every zone. r = 0.6 stays the default (owner, 2026-12-05), and an experiment for the lowest workable value runs once the core works.
- Contour-only solid lines in blend zones are weaker across the zone than ±45°. The S18 print checks this.
- Needs physical checks once the engine produces a non-planar slice (owner, 2026-12-05; S17/S18):
  - a ramp test (5°, 8°, 11.5°) for top finish;
  - one line thinning from 0.20 to 0.12 mm for flow and for how the A1 mini firmware handles a changing E rate;
  - outer walls at the roof edge closing the gap (ArcLayer's −12% wall lesson).
- Revisit if:
  - partial anchors arrive (add the horizontal field and the sweep);
  - a print shows poor bonding near the anchor (try a mild ease);
  - the layer-space warp is too slow or not robust on real STEP parts.
