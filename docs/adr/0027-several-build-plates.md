# ADR-0027: Several build plates, side by side

**Status:** Accepted, 2026-12-28 (owner)

## Context
- [Issue #2](https://github.com/avidavidavidavid/anticline/issues/2) asks for several build plates, and for parts outside the bed to be left out instead of stopping the slice.
- `Project.plates` has been a tuple since S5, but the app, the command line and the project file only use the first plate.
- Everything downstream works in bed coordinates (ADR-0004): the slicer, the export gate, the toolhead, the handles and the Preview. Giving each plate its own place in one shared world would touch all of it.

## Decision
1. **A part belongs to one plate and is stored in that plate's bed coordinates.** Slicing, checking and exporting a plate stay exactly as they are.
2. **`Project` gets an `active` plate index.** `Project.plate` and `with_plate` mean the active plate. Undo brings back the plate an edit was made on. Choosing a plate is not an undo step and doesn't mark the project as changed.
3. **The scene is drawn around the active plate**, which always sits at the origin. The other plates are drawn beside it at fixed offsets, with their parts dimmed. Clicking another plate, or a part on it, makes it the active one.
4. **Where a part lies decides its plate.** A part dropped with its centre on another plate moves to that plate, in one undoable step. A part that isn't fully on its plate's bed is left out of the slice, with a warning that isn't a popup.
5. **"Slice plate" slices the active plate.** The button gets a menu with "Slice all", which slices the plates one after the other. Each plate keeps its own result until that plate, a setting or the printer changes.
   - **Preview shows every sliced plate at once** (owner, 2026-12-28), each on its own bed. The "Show up to" slider, the estimate, the info card and the print head are about the active plate; clicking another plate's toolpath makes that plate active. Bead height and flow use one colour scale for all plates, and unsafe spots are marked on all of them.
6. **One G-code file per plate:** `name-plate-1.gcode`, `name-plate-2.gcode`. Empty plates are skipped. "Export all plates" is a separate entry in the export menu.
7. **Project file, `schema_version` 3:** a list of plates (name and plate type) and a plate number on each body. A project with one plate is still written as version 2, so older versions can open it.
8. **Limits:** at most 36 plates, and the existing limits on bodies and triangles count for the whole project.
9. **Command line:** `anticline slice` gets `--plate N` and `--all-plates`. Without either it slices the plate that was active when the project was saved, and says so if there are others.

## Alternatives considered
- **One shared world for all plates:** closest to Orca inside, but every bed check, toolpath and head position would need an offset. A forgotten one is a crash into the bed's edge.
- **A row of tabs that shows one plate at a time:** much less work, but the plates can't be seen together, and moving a part to another plate needs a menu.
- **A project file per plate:** no format change, but the parts, presets and undo steps of one job would be spread over several files.

## Consequences
- The slicer and the safety gate don't change, so the risk stays in the app and the file format.
- Body ids must be unique across the whole project, not only on one plate.
- Memory grows with the number of sliced plates. In Preview, beads are drawn as 3D strips up to 600,000 moves in total, the active plate first; plates beyond that are drawn as flat lines. Results of other plates may be dropped when memory runs short, which costs a new slice.
- Older versions refuse projects with several plates or a named one. Up to 0.1.0b5 the message names an unknown field; later versions check the version first and say that the file is from a newer Anticline.
