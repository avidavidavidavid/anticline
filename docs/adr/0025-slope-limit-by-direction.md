# ADR-0025: A slope limit for each direction

**Status:** Proposed, 2026-12-25. The owner asked for a plan; nothing is built yet.

## Context
The slope limit is one number all the way round, the worst relief angle minus a margin: 5.5° on the P1S. The heads are far from round. This is the steepest flat, tilted layer that clears the measured parts ([head shapes](../machine/head-shapes.md)), by the side it rises towards:

| Rises towards | P1S | Limited by | H2D, right nozzle | Limited by |
|---|---|---|---|---|
| Right | 5.9° | right fan duct | 17.9° | right shroud |
| Back right | 14.7° | silicone sock | 9.3° | lift plate |
| Back | 18.2° | silicone sock | 2.8° | wiper arm |
| Back left | 12.5° | left fan duct | 1.7° | wiper arm |
| Left | 15.7° | left fan duct | 2.2° | wiper arm |
| Front left | 7.3° | left fan duct | 6.2° | wiper arm |
| Front | 6.3° | right fan duct | 25.6° | left shroud |
| Front right | 4.3° | right fan duct | 15.2° | right shroud |

- These are photo measurements, good to about 1 mm. One millimetre is 1 to 2 degrees at the fan ducts, but 8 to 10 at the sock, which is close to the nozzle.
- They hold for a part larger than the head. A small part never reaches the far corners.
- A slope that rises one way gains a lot. A dome gains nothing: it slopes every way, so the worst direction decides.

## Decision (proposed)
1. **The limit becomes a shape, not a number.** Write a layer's slope as a gradient v, its rise per mm to the right and to the back. A head point at horizontal offset d and height z clears the layer if v · d ≤ z. All head points together leave a convex polygon of safe gradients.
2. **Why that is enough.** If the gradient stays inside the polygon everywhere along the straight line from the nozzle to a head point, the layer rises by at most z on the way there, so it can't touch. This holds for curved layers too, and it is the same argument as for today's cone, whose polygon is a circle.
3. **Where it applies:** anchor checks and painting, generated anchor surfaces, zone sizing, anchor extensions, and the final collision check. The final check tests the head's parts instead of the cone once the parts are confirmed.
4. **"Turn this part."** If a part doesn't fit, search all rotations about Z for one where all its gradients do, and offer it: "Turn the part 140° and this roof fits."
5. **Only confirmed heads use it.** A head keeps today's single number until a coupon confirms its shape. The margin stays, taken off every head point.
6. **The nozzle's flat still limits steep layers.** The tip is 1.5 mm (P1S) and 1.25 mm (H2D) across, so its uphill edge digs in. Expect 10 to 15° in practice, whatever the head allows.

## The coupon
The owner's idea: angles that rise until the head hits one, in all directions.
- **Six dishes of thin flags**, one per angle (3°, 4°, 5.5°, 7.5°, 10°, 13.5°). In a dish, the flag tops lie on a cone of that angle around an empty centre.
- After printing, the head goes above each dish, comes down once until the nozzle is at the cone's tip, moves a fraction of a millimetre sideways, and lifts off. Flags are one or two lines thick, so they bend or snap instead of loading the head.
- In each direction, the last dish whose flags all stand gives the proven angle. One photo from above records it.
- **Simulated** on the P1S with 110 flags per dish and heads that differ at random from the photos by about 1 mm: the proven angle was 1° below the true one (median). In 4% of directions it was above it, by up to 2.2°, where a corner fell between flags. So the result is the lower of the coupon and the measured parts, minus the margin.
- **First on the Qidi Plus 4**, whose relief angle is uncertain as well, then the P1S. The H2D needs a tested start and end G-code first, or the flags sliced in Bambu Studio.

## Alternatives considered
- **A goniometer in eight directions.** Simple, but there is none at the printers now, and corners between the eight directions are missed.
- **Printed ramps that get steeper until the head hits.** Closest to the idea as stated, but the head would push against solid plastic.
- **Trust the photo measurements.** At the sock they are up to 10° off.

## Open questions
1. Force on the head: the flags must give way easily. The Qidi trial decides their thickness and height.
2. The H2D's wiper arm limits half of all directions. Does it stay down while the right nozzle prints? The gap under it is on the owner's list.

## Consequences
- Steep one-way slopes become possible on the P1S, and curved layers at all on the H2D.
- On the P1S, large parts that rise towards the front right get a *lower* limit than today (4.3° instead of 5.5°). The collision check already refuses those (ADR-0023).
- Code that asks for "the" slope limit has to pass a direction. The single number stays available as the worst direction.
