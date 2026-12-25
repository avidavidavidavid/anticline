# ADR-0023: Measured head shapes, beside the clearance cone

**Status:** Accepted, 2026-12-25. Point 4 (what Preview draws) is replaced by [ADR-0024](0024-realistic-head-models-in-preview.md).

## Context
The clearance cone (PLAN S6) is one relief angle all the way round, measured with a goniometer. It sets the slope limit and it is what the collision check tests. That fits the A1 mini. The P1S and H2D heads are not round:

- The owner measured the P1S in four directions: 6° right, 16° left, 7° front, 22° back. The cone uses the worst, 6°.
- Four directions don't bound the diagonals between them. A tilted plane that touches a duct corner at 6° to the right and at 7° to the front can touch it at about 4.5° on the diagonal.
- The H2D has a second nozzle, a wiper arm and two fan shrouds around the active nozzle. One angle says little about them.

The owner asked for both heads to be modelled for clearance and shown when slicing, and supplied photos with a ruler (2026-12-25). [Head shapes](../machine/head-shapes.md) has the measurements.

## Decision
1. **A toolhead may have a shape:** `ExtruderToolhead.shape`, a list of named convex solids (`HeadPart`), each given by its corner points relative to the nozzle tip. It is optional; no schema version change.
2. **The cone stays the limit.** The slope limit and the cone check are unchanged. The shape is tested *as well*, so it can only add refusals. It never relaxes the cone, however generous the measured shape looks.
3. **The check:** each part becomes upright boxes at or below its underside, in 1 mm steps (`machine.headshape`). A box hits if anything printed on an earlier layer under it is higher than its underside. Boxes that lie wholly above the cone are skipped, because the cone check already covers them. On the P1S that leaves one part, the right fan duct. A head gets at most 256 boxes in all, so a hostile config file can't make the check take hours.
4. **Preview draws what is checked:** the same parts, plus the nozzle. A user's copy of a built-in printer that has no shape of its own uses the built-in's, for the check and the drawing alike (`configfile.head_shape`). The A1 mini keeps its CAD model, which stays graphics only.
5. **The nozzle is not a part.** The cone starts at its tip. A part there would "hit" every layer that rises beside it.
6. **A shape doesn't count as measured clearance.** `Clearance.measured` still decides whether curved prints may be exported. Photo fits are good to about 1 mm, which is not enough to set a relief angle.

## Checked (2026-12-25)
Sloped slabs on the P1S, uphill in six directions, with the cone alone and with the shape added:
- 60 mm long, 4.6° to 5.4° towards the front right: the cone accepts them, the shape refuses them (the right fan duct would hit).
- The other five directions, 3.5° in any direction, and 25 mm parts at 5.4° in any direction: accepted by both.
- The added check costs a few percent of the collision check's time.

## Alternatives considered
- **Replace the cone with the shape.** It would allow steeper layers to the P1S's left and back, but rests on photo measurements, and a layer that slopes one way on one side of a part usually slopes the other way on the other side. A directional limit needs caliper-grade numbers first.
- **Lower the cone to the worst diagonal (about 4°).** Simple, but it would forbid slopes on every part because of a corner 41 mm from the nozzle, which small parts never reach.
- **Boxes in the config instead of points.** Easier to read, but the chamfered ducts would look and test like bricks.
- **The CAD model of the head.** Exact, but vendor CAD can't be distributed, and testing a mesh against a height map is far slower.

## Consequences
- A P1S print with a long slope that rises towards the front right can now be refused where it was accepted before. That is the point.
- The check compares with *earlier* layers. Within one layer the slope limit still stands in, so a hit can be up to one layer height deeper than reported.
- A shape belongs to one head state. The H2D's is for the right nozzle printing; the left one needs its own.
- Shape points come from config files, which are untrusted: their size is bounded, there can be 2,048 per file, and a flat part is refused on load.
- Revisit when someone measures relief angles all the way round a head, for a directional slope limit.
