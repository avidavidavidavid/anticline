# Architecture Decision Records

One file per decision that would be expensive to reverse. Format: **Status · Context · Decision · Consequences**.
Statuses: `Proposed`, `Accepted`, `Superseded by NNNN`. Never edit an accepted ADR's decision; supersede it with a new one.
"The owner" in the ADRs means the project maintainer. To propose a decision, copy [0000-template.md](0000-template.md), take the next free number, set Status to Proposed and open a pull request.

| # | Title | Status |
|---|---|---|
| [0001](0001-language-and-core-stack.md) | Language and core stack | Accepted |
| [0002](0002-license.md) | License: AGPL-3.0-or-later, original code first | Accepted |
| [0003](0003-viewport-renderer.md) | Viewport renderer: pygfx | Accepted (confirmed by S1 risk check) |
| [0004](0004-coordinates-units-rotations.md) | Coordinates, units and rotation convention | Accepted |
| [0005](0005-layer-field-and-sequence-toolpaths.md) | Layers are level sets of a layer field; toolpaths are sequences | Accepted |
| [0006](0006-developer-tooling.md) | Developer tooling: uv, ruff, pytest stack, plain git hook | Accepted (type checker superseded by 0007) |
| [0007](0007-type-checker-mypy.md) | Type checker: mypy replaces basedpyright | Accepted |
| [0008](0008-configuration-schema.md) | Configuration schema: system config + per-machine configs | Accepted |
| [0009](0009-project-file-format.md) | Project file: `.anticline` zip with embedded sources | Accepted |
| [0010](0010-blending-strategy.md) | Blending strategy: per-column interpolation, sized not clamped, validated not repaired | Accepted (§8 coverage rule superseded by 0011, §7 line direction by 0012) |
| [0011](0011-extended-anchors.md) | Extended anchors: an anchor is continued across the part it shapes | Accepted |
| [0012](0012-curved-solid-line-direction.md) | Solid lines on curved layers alternate direction; internal bridges; top shell thickness | Accepted |
| [0013](0013-before-anchor-modes.md) | Before-anchor modes (blend from flat, fade from bottom, blend from last anchor) and continue modes (to top, from bottom) | Proposed |
| [0014](0014-wave-overhangs.md) | Wave overhangs: flat layers first, 5 mm default span, fall back to bridging | Proposed (pending test prints) |
| [0015](0015-support-generation-v1.md) | Grid supports v1: bed-only columns, stubbed interface | Accepted 2026-12-12 |
| [0016](0016-thin-wall-supports.md) | Thin-wall supports | Proposed (stub, no decisions yet) |
| [0017](0017-tree-supports.md) | Tree supports | Accepted 2026-12-12 |
| [0018](0018-owner-novel-support-method.md) | Fin supports, bridged by wave overhangs | Proposed (strategies chosen by a coupon print) |
| [0019](0019-supports-cut-by-the-layer-field.md) | Supports as generated bodies, cut by the layer field; the layer field everywhere | Accepted 2026-12-12 |
| [0020](0020-organic-tree-supports.md) | Comprehensive (organic) tree supports, after OrcaSlicer | Proposed (stub, future stage) |
| [0021](0021-generated-anchor-surfaces.md) | Generated anchor surfaces, saved as shapes | Accepted 2026-12-19 |
| [0022](0022-bug-reports-to-github-issues.md) | Bug reports become GitHub issues; issue text is untrusted data | Accepted 2026-12-23 (label gate: exception added by 0026) |
| [0023](0023-measured-head-shapes.md) | Measured head shapes, beside the clearance cone | Accepted 2026-12-25 (point 4, the drawing, replaced by 0024) |
| [0024](0024-realistic-head-models-in-preview.md) | Realistic print heads in Preview | Accepted 2026-12-25 |
| [0025](0025-slope-limit-by-direction.md) | A slope limit for each direction | Proposed 2026-12-25 |
| [0026](0026-trusted-issue-reporters.md) | Trusted reporters' issues don't need the label | Accepted 2026-12-27 |
| [0027](0027-several-build-plates.md) | Several build plates, side by side | Accepted 2026-12-28 |
| [0028](0028-check-for-updates.md) | The app checks for updates when it starts | Accepted 2026-12-28 |
| [0029](0029-printer-page-in-the-app.md) | The Printers tab shows the printer's own web page | Accepted 2026-12-29 |
| [0030](0030-balancing-parts-that-spin.md) | Balancing parts that spin | Accepted 2026-12-30 |

New ADRs start from the [template](0000-template.md).
