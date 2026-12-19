# ADR-0018: Fin supports (the owner's support method)

**Status:** Proposed (design discussion 2026-12-12; strategies to be chosen by a multi-variant coupon print)

## Context

- **The idea (owner, 2026-12-12):** mimic the supports some designers, the owner included, model into a part by hand: **thin walls ("fins")**, 1 to 3 extrusion widths thick, rising to meet the part where a span needs help. Under surfaces shallower than the threshold angle, one or more fins rise to meet the surface. Fins meet the overhang's corners, so the edge comes out clean from there.
- **What makes it viable here: wave overhangs** (ADR-0014). The waves bridge between fins, so fins can be spaced at about **2 × the wave reach, minus a safety and quality margin**, and the underside is wave rings with thin fin contact lines.
- **Goals:** break away cleanly with very little effect on the overhanging surface; print fast; leave very little support material or post-processing; support complex or fragile models whose fine features a grid or tree would drown.
- **Prior art** ([fin-supports-prior-art.md](../research/fin-supports-prior-art.md), 2026-12-12):
  - Designed-in fins are common maker practice (the video is Slant 3D's "How to Design Better Support Fins", transcript not readable; a `support-fins` repo; a Hackaday piece; a dev.to defensive publication of fin variants, 2026-10-19). No slicer generates them.
  - **Wave-reach fin spacing with fin tops as wave seeds** turned up nowhere, which is not proof that it is new.
  - **Patents to check before release (not legal advice):** US 10,775,770 (Autodesk, to about 2038: single-bead support walls spaced under the maximum bridge distance, close to this design; claim 1 not yet read) and US 9,469,057 (3D Systems, to about 2034: discrete contact points, close to the perforated contact). Perforated contact as such is old Stratasys art (US 6,869,559, expired). The researcher recommends a freedom-to-operate check by an attorney before the public release.
  - Starting values (estimates, to test): fins 0.8 mm (0.4 to 1.2), spacing 2 × wave reach minus about 20 %, zero gap with 0.1 to 0.2 mm as the fallback, a free fin up to height/thickness about 20 before it needs T or "+" ribs.
- **Brims** ([orca-brim.md](../research/orca-brim.md)): OrcaSlicer's brim is 2D offsets of the first-layer islands plus 24-gon ears at sharp corners; under supports it widens the first support layer by 2 to 3 mm instead of adding a brim. All of it ports onto `Region`.
- **Constraints:** ADR-0019, the layer field everywhere: fins are 3D bodies cut by the part's layer field. ADR-0014 waves run on flat layers only today.

## Proposed design

1. **Where fins go.**
   - Fins go where the overhang needs support beyond what waves reach from the part (the wave fallback area, `waves.wave_band`'s unreached area), and under sub-threshold slopes.
   - Fins stand on the bed **or** on the part (both).
2. **Fin layout (2D, on the overhang's projection).**
   - Place fin centre lines so every point of the overhang is within R of a fin or the supported edge, where R = wave reach (`SPAN_LIMIT_MM`, 5 mm today) minus a margin.
   - Fins run through or into the overhang's convex corners.
   - Several layout strategies, compared on the coupon (open question 2).
3. **Fin solid.**
   - Each centre line is thickened to the fin width (n beads) and extruded from the bed (or the part below) up to the part's underside.
   - This gives a 3D support solid, which ADR-0019 cuts with the part's own layers.
4. **Waves seeded from fin tops.**
   - On the layer above a fin, the fin's top is added to the wave generator's supported footprint (`below` in `waves.wave_band`).
   - Rings then grow from the part's edge and from every fin, meeting midway.
5. **Stiffening.**
   - Thin fins buckle and tip across their plane, so fins get a second moment of area from short perpendicular ribs: a **T** at the ends, an **I** (both ends), or a **"+" or lowercase-"t" cross**. Which, and how often, is open question 3.
   - Later: use the printed-part centroid feature (FEATURES, future) to check each fin's per-layer centroid against tipping, building outward from the centroid or adding ribs where it drifts.
6. **Top contact.**
   - **No Z gap**: the fin is thin enough to break off.
   - On sloped surfaces, optionally a short extrusion stop and start (a perforation) along the contact line, as a designed breaking point.
7. **Bottom contact.**
   - On the bed: a **brim or skirt base** for strength, borrowed from OrcaSlicer's brim and mouse ears.
   - On the part: a **dotted (perforated) contact line**, so that end is weaker than the part.
8. **Non-planar.** Fins follow the layer field (ADR-0019). It also suits 5-axis later.

## Open questions (decide with the coupon)

1. **Fin width:** 1, 2 or 3 beads. One bead is an open path each layer (a start and stop per layer). Two beads can print as one closed loop.
2. **Layout strategy:** (a) parallel fins at 2R; (b) fins along the overhang's skeleton (medial axis); (c) a perimeter rib inset R from the edge plus inner fins; (d) corner fins along each convex corner's bisector; (e) a crossed fin grid, where the crossings are the "+" stiffeners.
3. **Stiffeners:** T, I or "+"; every N mm or by slenderness (height / thickness).
4. **Margin on the wave reach**, and how it scales with the span.
5. **Top contact:** zero gap vs 0.1 mm; perforated or continuous.
6. **Base:** brim width and loops, mouse ears at fin ends, a skirt joining neighbouring fins.
7. **Curved layers:** waves are flat-only today. Under a curved underside, fins fall back to the ordinary bridge distance until waves work on curved layers.

## Plan

1. **Research** (running): prior art and patents; OrcaSlicer's brim.
2. ~~**Spike**~~ **done 2026-12-12** ([fin-supports-spike.md](../research/fin-supports-spike.md)):
   - **Layout:** parallel fins with the outermost fin on the free edge cover every shape with the least fin length and meet the free corners. Skeleton, perimeter-rib and corner layouts need 1.3 to 2.0 times the length; a crossed grid costs 1.6 times and only adds stiffness.
   - **Waves from fin tops work unchanged:** `wave_band` with `below` = part ∪ fin tops leaves 0 mm² unreached on every shape (995 / 545 / 400 mm² without fins). Measured reach from a 0.8 mm fin is about 5.1 mm, so the fins only fail above about 11 mm spacing; R = 4 mm (8 mm spacing) leaves 28 % slack.
   - **Pipeline:** the fin solid cuts correctly on flat and curved layers through `planner._plan_field_supports`, never overlaps the part, and keeps a zero gap when the XY distance is 0.
   - **Printing:** 2 beads = one closed loop through `support_fill`, no new code; 1 and 3 beads need a small open-path printer.
   - **Slenderness (estimate):** a free 0.8 mm fin to about 16 mm tall; taller needs T ribs, and at 40 mm "+" ribs every H/2.
   - Proposed coupon matrix: 8 variants plus a grid control (layout, reach 3/4/5 mm, fin 0.4/0.8/1.2 mm, top gap 0/0.1 mm).
   Original spike brief:
   - the layout strategies on a few overhang shapes, with a coverage check;
   - fin solids cut by the field;
   - wave rings seeded from fin tops on the layer above;
   - one- and two-bead fin printing.
**Fins v1 built (2026-12-12, `feat/fin-supports`):** `support_pattern = fin`, settings `fin_spacing_mm` (8) and `fin_width_mm` (0.8). Parallel fins spread evenly across the overhang with the outer ones on its edges, dropped where the waves reach from the part; fins are 3D bodies on the ADR-0019 path for flat and anchored parts, bed-only, no interface, printed as closed 2-bead loops; supports are planned before waves and fin tops seed the wave fronts. On the owner's four coupons: 0 to 6 mm² unreached, export gate clean, 0.6 to 1.4 s per slice.
3. **Coupon:** the owner models it. Anticline slices N strategy variants (layout × width × stiffener × top contact × base) and prints them **side by side in one file**. The per-variant slices are interleaved layer by layer, as for the 2026-12-12 grid and tree coupons, until per-object settings exist.
4. **Decide** the open questions from the print, accept this ADR, then build.

## First coupon print (2026-12-12, PLA, Qidi Plus 4)

Stopped early by the printer's phantom touchscreen taps (not a slicer fault), but already informative (owner):
- **Fins broke away cleanly in every case.**
- **On the 30° angled block the underside sags around where it meets the fins.** The current layout puts straight X- or Y-parallel fins under a slope, whichever is shorter, with no regard for the slope's direction.
- **Decided (owner, 2026-12-12): on slopes, fins run along the fall line** (lengthwise down the slope, not crosswise), and the same rule should later apply to the other support types. Flat bridging overhangs keep the bridging-distance layout. Built the same day: `support_solid.fall_angle` (area-weighted underside normal per island; under 5° counts as flat; a V-shaped underside cancels out and counts as flat for now).

## Consequences

- A third support pattern (`support_pattern = fin`) on the ADR-0019 path, reusing the support solid, the field cut, the wave generator and the support printer.
- Waves gain a second kind of seed (fin tops); the wave planner must run after supports are planned on a layer.
- A brim feature borrowed from OrcaSlicer (AGPL-3.0, logged in `THIRD_PARTY.md`) that also serves ordinary parts.
- **Patent risk is checked before release:** read the claims of US 10,775,770 and US 9,469,057 against the final design; the owner decides on an attorney's freedom-to-operate check (to-do list).
