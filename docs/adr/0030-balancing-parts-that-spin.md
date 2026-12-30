# ADR-0030: Balancing parts that spin

**Status:** Accepted, 2026-12-30 (owner)

## Context
- Parts that spin fast, such as weapons of small combat robots, shake when their center of mass isn't on the axis. At 10,000 rpm, 100 g that sits 0.1 mm off pulls with about 11 N.
- There are two separate errors. The **offset** is the distance from the axis to the center of mass. The **wobble** (products of inertia) comes from weight on opposite sides at different heights, and stays even with no offset.
- The CAD shape doesn't say where the weight is. With 15 % infill, the walls around a hole weigh more than the infill that is gone, so the side with the hole is the heavier one. Only the toolpath knows.
- The owner wants to add weight, take weight away, do both, or aim for a weight. The infill doesn't have to be cubic, and extra walls are worth considering.

## Decision
1. **Measured on the toolpath** (`anticline.balance.mass`): every printed line except brim and support. A uniform error of the flow changes the weight, not the balance.
2. **The axis** comes from a cylindrical face first (`anticline.balance.axis`), other ways later. It is stored in the part's own frame.
3. **One search, several ways to change the weight.** Each way offers a list of small changes with their exact effect on weight, offset and wobble, taken from a slice. A linear program, or an integer one for changes that are all or nothing (both SciPy's HiGHS), picks the changes that balance the part with the least plastic moved, or that reach the wanted weight. The part is then sliced for real and measured again, and that measurement is what the user sees. Ways, in this order:
   - **Line width of the infill** (0.35 to 0.60 mm with a 0.4 mm nozzle). Works with every infill pattern, adds no lines and no stops. The default.
   - **Split and merged cubes** of cubic infill, for what line width can't reach. The planes of all sizes coincide, so lines pass from one size to the next without a cut. Cubes that hold up a top surface are never merged.
   - **Extra inner walls on part of the outline**, later, as a choice for weapons: weight at the rim moves the center the most per gram, and adds hitting energy. Every patch adds a start and a stop inside the part, so this needs a test print first.
4. **The infill of a balanced part belongs to the part, not to the bed.** It moves and turns with it, so moving the part, turning it on the bed or copying it keeps the balance. Tilting or scaling it does not.
5. **Saved with the part:** the axis, what was asked for, the changes that were picked, and a fingerprint of everything the answer depends on (shape, tilt, scale, and the settings that change the lines). If the fingerprint no longer matches, the part is marked "balance out of date", and slicing warns without a popup. It is never worked out again without being asked, since a change of weight is a change of the part.
6. **Project file:** a new optional block on a body. Only projects with a balanced part get the next `schema_version`, so all others still open in older versions.
7. **Moving a loose hub** inside a part is a second, separate method. It corrects the offset only, shows how far the hub moved, and has no limit on it. The overlap is cut from one of the two parts. It changes placements and needs nothing in the file format.
8. **In the app:** right-click a part, **Balance…**, in a view with only that part. All of it lives in `anticline.balance` and in UI modules of its own.

## What a first try gave
Drums of 52 mm across and 34 mm high at 15 % cubic infill, sliced for real and searched with a throwaway script. Weight added until offset and wobble are practically zero:

| Way | One tooth (21.27 g, 1.449 mm off) | Two teeth at different heights (21.38 g, 285 g·mm² wobble) | A round piece missing (20.38 g, 0.092 mm off) |
|---|---|---|---|
| Line width, only thicker | not enough | not enough | +0.10 g |
| Line width, thicker and thinner | +0.80 g | +1.04 g | +0.05 g |
| Cubes, only split | +1.66 g | +1.49 g | +0.09 g |
| Cubes, split and merged | +0.31 g | +0.82 g | +0.09 g |
| One extra wall outside | not enough | not enough | +0.08 g |
| Up to three extra walls outside | +1.31 g | +0.99 g | +0.06 g |

- **Extra stops:** none for line width; about 1,900 short lines for the split cubes of the one-tooth drum.
- **Only taking weight away** isn't possible for the first two drums at 15 % with the cubes under the top surface left alone. At 25 % it is.
- These are calculated values. A print will be worse, by how much its lines differ from the plan.

## Line width as built (2026-12-30)
- **A grid of widths.** Points 5 mm apart in the part's own space each hold a share of the usual line width; between them it changes linearly. A sparse infill line is cut into pieces of at most 2 mm, and each piece gets the width at its middle. The limits are 0.875 to 1.5 times the nozzle's diameter.
- **Exact, not approximate.** The plastic in a line is proportional to its width, so weight, offset and wobble are linear in the grid's values. The search is two linear programs of about 20 ms together: how much of the imbalance can go, then the least plastic moved for that. What it predicts and what the second slice measures agree to a millionth of a gram.
- **The solver has a thread of its own.** SciPy's solver (HiGHS) hung or crashed the app after a few calls from threads that had ended, and the app starts one per job. Every call now goes to one thread that stays (`balance/solver.py`).
- **Partly is an answer too.** If the limits don't allow all of it, the part gets as much as they do, and the view says how much.
- **Home.** A balanced part is sliced where it stood when it was balanced, and its lines are then moved and turned to where it stands now. So a part that was only moved prints exactly the lines that were measured. Collisions are checked on the moved lines.
- **Its own group.** A balanced part is cut on its own, so neither it nor its supports may run into another part. If they do, slicing says so and stops. The same check now covers supports of parts with anchors, which had that gap since ADR-0019.
- **The fingerprint is a reminder, not a proof.** It tells that something changed since the part was balanced. Anyone can write one into a project file, so a balance in somebody else's project says nothing about the part: open **Balance…**, which measures it again, and check the axis.

| Demo drum | Off the axis | Wobble | Weight |
|---|---|---|---|
| One tooth | 1.550 → 0.000 mm | 0 | 21.33 → 22.11 g |
| Two teeth at different heights | 0.024 → 0.000 mm | 308 → 0 g·mm² | 21.03 → 22.15 g |
| A round piece missing | 0.090 → 0.000 mm | 0 | |

## Alternatives considered
- **A density for each side of the part** (modifier volumes): works today by hand, but it is coarse, and it leaves cut lines at the edges of each volume.
- **Solid pockets of plastic:** the most weight in the least space, but a pocket needs its own walls and support inside the part, and shrinks differently.
- **Gyroid with a period that changes through the part:** no cuts either, but the waves bend where the period changes, so the effect of a change is no longer local or exact. Line width gives gyroid the same freedom without that.
- **Changing the outside of the part:** changes the design.
- **Balancing on the CAD volume:** wrong sign in some cases, see Context.

## Consequences
- Not every wish can be met. Then the app says so, and how close it could get.
- Two extra slices for each run.
- Thinner lines and merged cubes make the infill weaker where weight is taken away.
- The numbers mean nothing until a print has confirmed them: a validation print with a known imbalance comes before this is announced.
