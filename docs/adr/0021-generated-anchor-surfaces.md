# ADR-0021: Generated anchor surfaces, saved as shapes

**Status:** Accepted, 2026-12-19 (owner chose the shapes, option B and auto-fit).

## Context
- Anticline's headline feature needs an **anchor surface**, but a model downloaded as STL never comes with one. Today a newcomer needs CAD software before they can try non-planar printing at all.
- `Body.source` already allows `None` for generated bodies, but a project file can only store bodies that come from an embedded source file; anything else is dropped with a warning when saving.
- People tune a blend by trying surfaces: a little more tilt, a longer wave. A surface that can be edited after reopening a project is worth much more than a frozen mesh.

## Decision
1. **Six generated surfaces**, built in the headless core (`anticline.model.primitives`) as a regular triangle grid in the body's own frame, centred on the origin. Each is a height field z = f(x, y) over a `width` × `depth` rectangle, rotated by a `direction` angle about Z:

   | Shape | z = f(u, v), with u along `direction` and v across it | Parameters |
   |---|---|---|
   | Tilted plane | tan(slope) · u | slope, direction |
   | Wave | amplitude · sin(2π u / wavelength) | amplitude, wavelength, direction |
   | Dome (bowl if height < 0) | height · (1 − ((x/a)² + (y/b)²) / 2) | height |
   | Barrel (trough if height < 0) | a circular arc across v that rises by `height` | height, direction |
   | Saddle | height · ((u/a)² − (v/b)²) | height, direction |
   | Ripple | amplitude · cos(2π r / wavelength), r from the centre | amplitude, wavelength |

   a and b are the half width and half depth. Every shape has a closed-form steepest slope, so the UI can show it and keep defaults under the printer's slope limit.
2. **They come in as anchors.** A generated surface is a `BodyKind.SURFACE` with the Anchor role, so it slices straight away. With a part selected it is **auto-fitted**: its rectangle covers the part's footprint plus a margin (5 mm), centred on the part at its mid-height, with parameters chosen to keep the steepest slope well under the limit.
3. **Projects store the shape, not the mesh (option B).** `Body.generated` holds the shape and its parameters; the project file's body entry stores them instead of a source reference, and opening a project rebuilds the mesh. The project `schema_version` goes to 2; version 1 files still open. Shape parameters from a file are **untrusted input**: every value is range-checked and the grid size is capped, so a hostile file can't ask for a huge mesh.
4. **Export to STEP.** A generated surface can be exported as a STEP file (a B-spline face fitted through the grid, written by OpenCascade, which is already a dependency), placed where it sits on the bed, so it can be used in CAD next to the part.

## Alternatives considered
- **Bake to a mesh and embed it as a source file (option A):** no format change, but the surface can't be edited after reopening; rejected by the owner.
- **A free-form surface editor (control points):** far more work and harder to keep under the slope limit; the six shapes cover the common cases, and STEP export plus import handles the rest.

## Consequences
- Newcomers can try non-planar printing on any downloaded model.
- The project format has a second body kind (from a source file, or generated); the codec must validate both, and the security review covers the new fields.
- New shapes later only add a shape name and its formula; the file format already carries them.
- STEP export runs in the app process; it writes a file the user chose and parses nothing untrusted.
