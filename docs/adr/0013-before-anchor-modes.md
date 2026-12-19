# ADR-0013: Before-anchor modes and continue modes

**Status:** Proposed, 2026-12-06 (owner request; awaiting acceptance). Extends [ADR-0010](0010-blending-strategy.md) §4, which defines what the layers do *after* an anchor. Nothing in ADR-0010 changes.

## Context
- ADR-0010 §4 gives each anchor an *after* mode: blend to flat, fade to top, or blend to next anchor.
- The zone *below* an anchor was always the shortest blend up from flat layers (`size_blend`).
- The owner asked for the mirror choice (2026-12-06): "Blend from flat", "Fade from bottom" and "Blend from last anchor".

## Decision
Each anchor gets a `before` mode (`AnchorBeforeMode`, Before anchor in the Objects panel):

| Mode | Zone below the anchor |
|---|---|
| **Blend from flat** (default) | The shortest blend up from flat layers, as before (`size_blend`). |
| **Fade from bottom** | The blend starts at the first layer's top: the whole part below bends gradually into the anchor (`size_fade_from`, the fewest layers with every gap in [t_min, h]). The minimum blend height setting doesn't apply: this zone is already the tallest possible. |
| **Blend from last anchor** | Straight from the anchor below, sized on the gap between them (`size_between`). |

**Continue modes** (owner, 2026-12-06): keep the anchor's shape instead of blending it away.

| Mode | Where | Layers |
|---|---|---|
| **Continue to top** | After anchor | Copies of the anchor shifted up by one layer height at a time, each exactly h thick, until even the anchor's lowest point is past the part's top. A zone from the anchor to itself shifted by n·h (`OffsetLevel`) gives these n parallel layers. Where the copies leave the part, its top is stepped and partly discontinuous, which is intended. The normal top skin is still printed there, so the top is closed. |
| **Continue from bottom** | Before anchor | Copies shifted down, the same way, as far as the part allows. Then a normal blend from flat brings the planar first layer up into the lowest copy that fits (`_continue_from_bottom`: the largest m for which `size_blend` reaches the anchor lowered by m·h). |

Rules, mirroring the after modes:
1. **Two anchors join if either asks.** Anchors i and i+1 blend straight into each other if anchor i says *blend to next anchor* **or** anchor i+1 says *blend from last anchor*. Both describe the same zone (`stack._joined`).
2. ***Fade from bottom* or *continue from bottom* above another anchor means *blend from last anchor*.** "Bend all the way from what's below" is that anchor. Likewise *fade to top* or *continue to top* below another anchor means *blend to next anchor*.
3. ***Blend from last anchor* on the lowest anchor means *blend from flat*.** There is nothing below it. This mirrors *blend to next anchor* on the top anchor.

Every zone is still per-column interpolation (ADR-0010 §1), so the [t_min, h] gap invariant and the no-crossing rule hold. A fade that can't fit, because the anchor comes too close to the first layer or varies too much in height, is an error that suggests *blend from flat*.

## Consequences
- The project file gains an optional `anchor_before_mode` per body, so older files still load with the default.
- Fade from bottom makes the zone as tall as possible, so more layers are curved, and their thickness varies less from layer to layer than in a short blend.
