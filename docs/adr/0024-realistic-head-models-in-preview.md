# ADR-0024: Realistic print heads in Preview

**Status:** Accepted, 2026-12-25. Replaces point 4 of [ADR-0023](0023-measured-head-shapes.md) ("Preview draws what is checked").

## Context
Preview drew the P1S and H2D as the plain solids the collision check tests. The owner reviewed them and asked for models that look like the print heads (2026-12-25). The two jobs pull apart: the check needs a few convex solids, and a recognisable head needs thousands of triangles and colours.

## Decision
1. **Two models per head.** The solids in the machine config stay the only thing that is checked. A separate coloured mesh is only drawn.
2. **The drawing follows the measurements.** Seen from the nozzle, the drawn head may not leave less room in any direction than the checked solids. A test compares the two every 5 degrees.
3. **Original models, no logos.** They are built by a script from the owner's photos ([`tools/head_models`](../../tools/head_models/build.py)). Vendor CAD can't be distributed, and the maker's name and logo are trademarks.
4. **Packaged as `.npz`** in `ui/assets/heads/`, about 150 KB each, read without pickle. The script is the source; rebuild and commit the mesh after changing it.
5. **Only a head that fits is shown.** A user's copy of a built-in printer shows the realistic head only while it has the built-in's parts. With parts of its own it is drawn from those, as before. The A1 mini keeps the owner's CAD model.
6. **Drawn half see-through, nearest surface only.** All surfaces blended together are a blur. The head goes into the depth buffer first and is coloured second, so the print shows through one layer.

## Alternatives considered
- **Check the detailed mesh as well.** One model for both, but far slower to test, and small drawn details would count as measured.
- **STEP files instead of meshes.** 7 to 11 MB each, and they would need the import worker at every start.
- **An opaque head.** It looks best in a picture and hides the print under it.

## Consequences
- A change to a measured part means checking the drawn model too; the test fails if they drift apart.
- Details that weren't measured, such as wires and vents, are read off photos and good to 1 or 2 mm. They are not evidence of clearance.
- A new printer needs a script of its own to get a realistic head. Without one it is drawn from its parts.
