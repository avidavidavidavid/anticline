# ADR-0011: Extended anchors: an anchor is continued across the part it shapes

**Status:** Accepted, 2026-12-05 (owner). Supersedes the "a bent piece must be fully covered" rule of [ADR-0010](0010-blending-strategy.md) §8; the rest of ADR-0010 stands.

## Context
- ADR-0010 §8 made it an error when an anchor doesn't cover every column of the part it shapes ("partial anchors, post-MVP").
- The owner hit that error on an ordinary case (2026-12-05): the orientation cube tilted slightly, with one corner on the bed, and its top face as the anchor. Seen from above, the tilted walls make the part's shadow larger than the top face, so the columns along the leaning sides had no anchor above them.
- The same happens with any recess or hole in an anchor face (engraved text, a chimney opening), and next to an anchor (an L-shaped part with a roof on one wing).
- **Owner requirements (2026-12-05):**
  - this must slice, and it gets fixed before the rest of S16;
  - holes keep whatever part is inside them in the sliced outline;
  - fading back to flat next to the anchor is fine, provided only the solid each layer actually passes through is printed, never a shadow of the base projected upwards.
- **What already holds:** each curved layer's outline is the true cut of the part along that layer (ADR-0010 §5); the shadow is never printed. But the cut evaluates the layer surface at every point of the part inside the zone, so the surface must exist over the whole shadow.

## Decision
**An anchor is extended across the part's shadow before the zones are sized.** The extended anchor equals the anchor exactly where the anchor exists. Elsewhere it continues smoothly and settles towards a flat level away from the anchor. From then on, everything treats the extended anchor as "the anchor": sizing, closed-form layers, the curved cut, flow and the collision check.

- **Where:** the zone's shadow on the bed (the part trimmed to the zone's height range, as in ADR-0010 §2), less the anchor's own outline, plus a small margin. Holes in the anchor are part of this region.
- **How:** the region is triangulated (manifold3d, with its edges split to 1 mm). Each vertex gets a height made of two parts:
  - **Trend:** the anchor's best-fit plane, continued outwards and eased towards flat (the anchor's mean height). The easing distance is at least 10 mm, and longer if needed, so the easing never pushes the slope past the toolhead limit. Near the part, a tilted face simply continues as the same tilted plane.
  - **Detail:** the anchor's difference from that plane, exact on the anchor's edge, spread over the region by a screened Laplace equation that fades it to zero.

  On the anchor's edge, vertices take the anchor's exact height, so the join is seamless: both meshes are linear along that edge. The result is one triangle mesh joined to the anchor's triangles.

  The first try, a Laplace solve on the full height towards a flat level, bent tilted faces by up to 16° on the 10° tilted cube. Trend plus detail continues them exactly.
- **Holes** fill from their rim. In a flat face, the fill is that same flat level, so whatever part is in the hole is cut by the same layers as around it.
- **Slope:** every extension triangle is checked against the toolhead limit, like the anchor itself. If the extension would be steeper, slicing stops with a message. That can happen with an anchor near the limit and little room around it.
- **Coverage:** the coverage error from ADR-0010 §8 goes away. The S13 span check on the info card becomes a note ("extended across 12% of the part") rather than an error.

## Alternatives considered
- **A seam:** curved layers under the anchor, flat ones beside it. This leaves a step between layer heights inside one solid piece, a weak line through the part.
- **Hold the edge height outwards** (nearest-edge extension): this jumps where two edges meet (inside concave corners), and tilts every layer beside the anchor forever.
- **A plain distance fade on a raster:** this leaves a small step at the anchor's edge, from interpolation on a grid, and can't fill holes well.
- **Our own curved-surface cutter:** the problem is where the layer surface exists, not how the part is cut. A different cutter would still need the surface over the whole shadow.

## Consequences
- The tilted cube, recessed or engraved anchor faces, and parts reaching past their anchor slice. Their curved layers bend under the anchor and flatten away from it.
- One more step per sizing round: tiling, triangulating and one sparse solve. That's tens to hundreds of milliseconds for the test parts, with tile size adapted so large parts stay bounded.
- The sizing (ADR-0010 §2) runs on the extended anchor, so the extension's own height range is accounted for. Every layer stays within [t_min, h]. Away from the anchor, the layers become flat. Flat tops beside the anchor are cut by those layers like any other top.
- **Checked (2026-12-05):**
  - the owner's case, the orientation cube tilted 3°, 9° and 10° with its L-shaped top (around the corner notch) as anchor, slices with every gap in [0.12, 0.20] mm, the top layer on the tilted face, and the export gate passed;
  - the notch floor alone as anchor (a quarter of the part) slices too;
  - the roof is unchanged, since its anchor covers everything.
- **Slope check refined (2026-12-27, bug fix):** a too-steep triangle counts only if it raises the surface by more than 0.05 mm over one at the limit (`_extra_heights`).
  - A pick that grows up to the slope limit ends partway round a rounded edge. Its outline is jagged there, and the extension fills the notches with specks a few thousandths of a millimetre wide, at any slope. One of them refused the whole Benchy cabin roof on the A1 mini (13.4° reported, 0.002 mm of extra height).
  - On grown picks of real parts, such specks added at most 0.04 mm. Patches that also failed the export gate's slope check on the A1 mini added 0.16 mm or more.
  - The export gate is unchanged: it still measures every move.
- **Revisit when:**
  - real partial anchors arrive, such as a Benchy roof (PLAN §2.3), which may want a biharmonic extension;
  - prints show the fade length matters.
