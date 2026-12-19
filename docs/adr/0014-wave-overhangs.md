# ADR-0014: Wave overhangs: flat layers first, 5 mm default span, fall back to bridging

**Status:** Proposed, pending test prints (not accepted; the 2026-12-07 record said Accepted, but the owner confirmed on 2026-12-08 that it is pending until testing is complete)

## Context

- The owner decided on 2026-12-07 that wave overhangs come immediately, ahead of the rest of S22, S23 and the primitive creator.
- The paper (Andersons, Sanchez, Vaneker, *Additive Manufacturing Letters* 18 (2026) 100392) is saved locally under `docs/research/` (gitignored, copyright). The research summary is [overhangs-wave-arc.md](../research/overhangs-wave-arc.md); its §10 recommendation and §11 open decisions are the input to this record.
- Supports do not exist yet, so nothing can be offered as an automatic fallback.

## Decision

Owner decisions, 2026-12-07:

1. **Scope of v1: flat layers only.** The sloped-layer spike follows as a separate print on 2026-12-10.
2. **Material scope: PLA only.** Other filaments are out of scope until tested.
3. **Default span limit: about 5 mm**, to be replaced by a tuned value. The limit is a single setting, not per-shape.
4. **When a span exceeds the limit:** warn the owner, show a dialog suggesting supports (which do not exist yet, so the dialog can only advise), finish the slice with ordinary bridging, and mark the overhang underside in salmon (the logo colour) wherever it extends beyond the limit.
5. **Two print spikes before any feature code:** first a flat strip, then the same on a sloped layer.
6. **Parameters come from the paper, not from the Orca fork:** 0.35 mm ring spacing (0.4 mm nozzle minus 0.05 mm overlap), 0.15 mm² equivalent bead area, 200 °C nozzle, 60 °C bed, 2 mm/s overhang speed, 40 mm/s travel, fan 100 %, 0.2 mm boundary offset. The first spike brackets the temperature at 195 °C and 205 °C.
7. **Reimplement the algorithm; no code is ported.** If any is, it is logged in `THIRD_PARTY.md` in the same commit.

## Consequences

- The dialog and the salmon underside need UI work that does not exist yet.
- The 5 mm value is provisional until the spikes and tuning.
- Waves print at a fixed flow, so layer height does not set the bead; the bead is thicker than a 0.2 mm layer, the highest-risk geometric question, and the first spike measures it.
- The paper establishes no maximum span, so the limit is ours to set.
- Supports do not exist, so the fallback is ordinary bridging with a warning.

## Integration decisions (owner, 2026-12-08)

1. **Bead height and layer reservation: option A.** The wave band is a monolayer whose top sits at `support_top + bead height`, so it reserves `ceil(bead_height / layer_height)` layers inside the wave region. The owner will test it after generation.
2. **The span-limit fallback is per region.** The engine must flag a region that needs the fallback (bridging now, supports once they exist), not silently bridge the whole part.
3. **A wave region must be continuous with a supported region.** A disconnected unsupported island, or one reachable only through a fold-back (> 90°), never gets an air print; it is flagged for the fallback instead.
4. **The wave band applies to every surface over air**, not only to a bridge between two parts.
5. **Fan is set per feature**, not per layer.
6. **Reserved layers suppress walls as well as fill** inside the overhang, so the perimeter does not print in the air before its support. The band layer prints its rings first, then its own walls.

## Edit record

| Date | Change |
|---|---|
| 2026-12-07 | Created; owner decisions 1-7 recorded. |
| 2026-12-08 | Status corrected to **Proposed** (pending test prints). Integration decisions 1-5 added above. The printed `S24-wave-overhang-195.gcode` had no layer above the band and no top layers, so it may be a partial generation; the S24 files are not a source of truth until regenerated. |
