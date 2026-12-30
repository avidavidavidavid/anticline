# Glossary

One line per term, with a link to where it is decided. If a term here disagrees with an ADR, the ADR wins. Please open an issue.

| Term | Meaning | Where |
|---|---|---|
| **Layer field** | A function whose iso-surfaces are the layers. Each layer is a surface, not a flat plane, and a layer index is only a label. | [ADR-0005](adr/0005-layer-field-and-sequence-toolpaths.md) |
| **Anchor** | A surface (a sloped roof, a curved section inside the part) that the layers blend towards until a layer lands exactly on it. | [ADR-0010](adr/0010-blending-strategy.md) |
| **Extended anchor** | An anchor continued smoothly across the part's shadow, then settling towards flat, so it exists over every column of the part it shapes. It equals the anchor wherever the anchor exists. | [ADR-0011](adr/0011-extended-anchors.md) |
| **Blend / blend band** | The zone of layers between two levels (flat to anchor, anchor to flat, or anchor to anchor). Each column is interpolated between the two ends, and the zone is sized so every gap stays within [t_min, layer height]. | [ADR-0010](adr/0010-blending-strategy.md) §1, §2 |
| **After-anchor modes** | What layers do above an anchor: blend to flat (default), blend to the next anchor, fade to the top, or continue (copies of the anchor shape, one layer height apart). | [ADR-0010](adr/0010-blending-strategy.md) §4, [ADR-0013](adr/0013-before-anchor-modes.md) |
| **Before-anchor modes** | What layers do below an anchor: blend from flat (default), fade from bottom, blend from last anchor, or continue from bottom. | [ADR-0013](adr/0013-before-anchor-modes.md) |
| **t_min** | The thinnest layer allowed: max(the printer profile's minimum, 0.6 × layer height). The layer height is the maximum gap, and layers only thin below it. | [ADR-0010](adr/0010-blending-strategy.md) §2 |
| **Wave overhang** | Printing an unsupported overhang as concentric, ring-shaped beads that grow outward from the supported edge, instead of a flat bridge. Anticline uses it on flat layers only. | [ADR-0014](adr/0014-wave-overhangs.md), [notes](research/overhangs-wave-arc.md) |
| **Fin support** | A support made of thin walls (1 to 3 extrusion widths) that rise to meet an overhang. Wave overhangs bridge between the fins. Still in development. | [ADR-0018](adr/0018-owner-novel-support-method.md) |
| **Grid support** | Columns that rise from the bed under an overhang, with a denser top. | [ADR-0015](adr/0015-support-generation-v1.md) |
| **Tree support** | Round, hollow branches that grow from the overhang down to the bed and merge as they go. | [ADR-0017](adr/0017-tree-supports.md) |
| **Support cut by the layer field** | The support is built as a 3D body before slicing and then cut by the same layer field as the part, so its top follows a curved underside. | [ADR-0019](adr/0019-supports-cut-by-the-layer-field.md) |
| **Generated surface** | An anchor surface made in Anticline (plane, wave, dome, barrel, saddle or ripple) instead of imported, saved as its shape so it stays editable, and exportable as STEP. | [ADR-0021](adr/0021-generated-anchor-surfaces.md) |
| **Offset, wobble** | The two ways a spinning part can be out of balance. The offset is the distance from its axis to its center of mass. The wobble comes from weight on opposite sides at different heights, and stays even with no offset. | [ADR-0030](adr/0030-balancing-parts-that-spin.md) |
| **Coupon** | A small test print made to check one setting or method on a real printer. | [ADR-0015](adr/0015-support-generation-v1.md), [test-print logs](test-prints/) |
| **Export gate** | The safety check that runs after slicing and before G-code is written: bed bounds, keep-out zones and toolhead collisions. If it refuses, the message says why. | [pipeline](architecture/slicing-pipeline.md) |
| **Toolhead clearance (relief angle)** | The toolhead is modelled as everything above a cone that opens upwards from the nozzle tip. The cone's angle above the bed is the relief angle. It sets the steepest layer slope a printer can print (for the A1 mini, a 12° relief angle with a 0.5° margin gives 11.5°). | [A1 mini clearance](machine/a1-mini-clearance.md), [ADR-0010](adr/0010-blending-strategy.md) §3 |
