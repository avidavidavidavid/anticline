# ADR-0016: Thin-wall supports (owner's method)

**Status:** Proposed (stub, no decisions yet), 2026-12-09

## Context

- The owner's order is grid support, then this custom thin-wall support, then tree (owner, 2026-12-08).
- The idea from earlier research: support walls about 2/3 of the nozzle diameter wide, with wave overhangs grown outward from their tops, so the interface stays as small as possible - like supports designed by hand in CAD.
- The wave front generator (`slicing.waves`) should be reusable here.
- Input is in [overhangs-wave-arc.md](../research/overhangs-wave-arc.md) §8.3 and the thin-wall row in [FEATURES.md](../FEATURES.md).
- A sub-nozzle-width bead needs reduced flow and probably a narrower height-to-width ratio; the IR's `width` can express it.

## Decision

None yet. Planned after the grid method is verified. This ADR stays a stub until the design discussion.

## Consequences

- Nothing changes yet. When planned, it will reuse the wave front generator rather than adding another one.
