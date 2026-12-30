# Slicing pipeline: plate to G-code

**Purpose:** a map of how a plate becomes G-code, as the code stands on 2026-12-12 (steps 7, 9, 15 and 17 updated 2026-12-26). For the module list see the [overview](overview.md). For types see the [class diagram](class-diagram.md). Paths are under `src/anticline/`. Nothing here is planned: if it is not in the code, it is not in the chart.

## 1. The whole pipeline

```mermaid
flowchart TD
    A["UI Slice button / CLI slice"] --> B["pipeline.slice_and_check"]
    B --> C["slice_plate: check layers and bed"]
    C --> D["Split bodies: flat parts, anchored parts"]
    D --> E["Flat parts: PlanarField layers"]
    D --> F["Anchored parts: part stack"]
    F --> G["Extend anchors, blend, build stack"]
    E --> H["Jobs: one solid plus one layer each"]
    G --> H
    H --> I["Cut each layer: outline"]
    I --> J["Cut modifiers"]
    J --> K["Wave overhangs"]
    K --> L["Supports"]
    L --> M["Classify shells and infill"]
    M --> N["Sort jobs by height, label layers"]
    N --> O["Plan each layer: _plan_job"]
    O --> P["Toolpath IR"]
    P --> Q["check_print: safety gate"]
    Q -->|violations| R["Export blocked"]
    Q -->|ok| S["Preview and estimate_print"]
    S --> T["export_gcode_file / build_gcode"]
    T --> U["generate_gcode: E, feeds, templates"]
    U --> V[".gcode file"]
```

1. **Entry.** The UI (`ui.window._slice_and_check`) and the CLI (`cli`, `anticline slice`) call the same `pipeline.slice_and_check`. A file sliced on the command line matches the app's export.
2. **`pipeline.slice_and_check`.** Reads the machine's slope limit, bed size and minimum layer (`pipeline.machine_limits`), calls `slice_plate`, then the gate. Cancel is polled between parts and layers.
3. **`planner.slice_plate`.** Checks layer heights (`_check_layer_heights`), and that there is something to print. Parts that aren't fully on the bed are left out (`_leave_out_off_bed`) and named in `SliceResult.skipped_parts`. It fails early with `SliceError` if none is left, or if a part floats or is too tall (`_check_on_plate`).
4. **Split bodies.** `printable_bodies` picks the parts. `_anchored_parts` pairs each part with its anchors: its own anchor faces plus every free anchor surface passing through it. Other parts are "flat". Anchored parts may not overlap other parts. A balanced part is a group of its own as well, planned where it stood when it was balanced; its finished lines are then moved to where it stands now (`ToolpathBuilder.moved`, [ADR-0030](../adr/0030-balancing-parts-that-spin.md)).
5. **Flat parts.** Unioned (`_solid`) and laid out by `slicing.field.PlanarField`: flat layers at the nominal height. [ADR-0005](../adr/0005-layer-field-and-sequence-toolpaths.md).
6. **Anchored parts.** `_part_stack` makes a `_PartStack` (see 7). `_stack_jobs` turns it into layers. Flat pieces beside a blend zone get ordinary flat layers.
7. **Extend, blend, stack.** `slicing.extension.extend_anchor` continues each anchor across the part's shadow ([ADR-0011](../adr/0011-extended-anchors.md)). `slicing.stack.build_stack` sizes the blend zones (`slicing.blend`, [ADR-0010](../adr/0010-blending-strategy.md)) and applies each anchor's mode: continue to top, blend to flat, fade to top, and before-anchor modes ([ADR-0013](../adr/0013-before-anchor-modes.md)). Steep or folding anchors are refused here. The exact extremes of an anchor, or of the gap between two, come from the corners of their overlay (`slicing.overlay`).
8. **Jobs.** Each layer becomes a `planner._Job`: the solid to cut, the `Layer`, and slots filled by later steps (outline, shells, modifiers, wave data, support). Jobs are grouped in "series": the flat group, and each part's stack.
9. **Cut.** `planner._cut`: a flat section at mid-layer, or `Solid.section_along` the layer's middle surface for curved layers. Curved layers of a dense part are cut from a slab around sixteen of them at a time (`planner._sources`), because a curved cut moves every vertex of the solid it is given. The result is simplified to `resolution_mm`.
10. **Modifiers.** `_cut_modifiers` cuts modifier volumes at each layer (density, pattern, wall count).
11. **Wave overhangs.** `_plan_waves`, only if `bridge_method` is `wave_overhangs`. [ADR-0014](../adr/0014-wave-overhangs.md). See the supports note below.
12. **Supports.** `_plan_supports`, only if `support_enabled`. [ADR-0015](../adr/0015-support-generation-v1.md), [ADR-0016](../adr/0016-thin-wall-supports.md), [ADR-0017](../adr/0017-tree-supports.md). Groups that are planned separately (anchored parts, balanced parts, all others) don't see each other, so `_check_supports_apart` (`slicing.support_clash`) refuses the plate if the supports of one would run into another.
13. **Classify.** `_classify` sets four areas per layer: solid, top, bottom, internal bridge. Sparse infill is only where the shells above and below also cover ([ADR-0012](../adr/0012-curved-solid-line-direction.md)). It runs if infill is under 100 %, or there are modifiers or waves.
14. **Sort and label.** All jobs are sorted by height. Jobs at the same height share one layer label, so two parts' first layers count as one print layer. The label is only a tag ([ADR-0005](../adr/0005-layer-field-and-sequence-toolpaths.md)).
15. **Plan each layer.** `_plan_job` picks the lift (`FlatLift` or `CurvedLift`, `slicing.lift`), line width and fill angle, then calls `_plan_layer` (chart 2). The lines of one fill are lifted together (`many`).
16. **Toolpath IR.** `toolpath.ir.ToolpathBuilder` collects one ordered sequence of moves with a feature tag, width, height and layer label per move. No E yet. `SliceResult` also carries the layer count, volume, wave fallback area and blocked support area (mm2).
17. **Safety gate.** `sim.collision.check_print` runs `toolpath.safety.check_toolpath` first (bed, build height, keep-outs, bad values). If that passes it runs `check_collisions` with the machine's clearance cone (slope limit, gantry, earlier layers) and its head parts, if it has any (earlier layers, ADR-0023). Heights are rounded up in coarse steps first; only what those can't clear is checked in fine steps. The result is cached for the export call.
18. **Blocked.** The report is returned, not raised. The UI shows where the problems are. `generate_gcode` raises `PostError` if given such a toolpath.
19. **Preview and estimate.** The viewport draws the toolpath. `post.bambu.estimate_print` gives time and filament from the same `_motion` numbers as the file header. It runs no gate.
20. **Export.** `pipeline.export_gcode_file` (atomic write, `post.bambu.write_gcode_file`) or `pipeline.build_gcode` (text only, `-o -`) both call `post.bambu.generate_gcode`.
21. **Post-process.** `generate_gcode` re-runs the gate, derives E from bead volume (`segment_volumes * flow_ratio / filament_area`), caps feeds per axis (`toolpath.safety.capped_feeds`), slows small layers, adds retraction, fan and layer changes, and renders the start, end and layer-change templates (`post.template.render`). Dialect `bambu_marlin` keeps the `M73` progress lines. `klipper` strips them ([ADR-0008](../adr/0008-configuration-schema.md)).
22. **Output.** G-code text with a header (time, filament, layers) and config block.

## 2. Per-layer planning: `_plan_layer`

```mermaid
flowchart TD
    A["Layer outline, lift, shells"] --> B["Support first: _emit_support"]
    B --> C["Split outline into islands"]
    C --> D["Next island: nearest first"]
    D --> E["Walls: zoned_walls"]
    E --> F["Wave rings: _emit_waves"]
    F --> G["Print walls, inner then outer"]
    G --> H["Fills: _fills, solid then sparse"]
    H --> I["Travels between paths: _travel"]
    I --> D
```

1. **Input.** Outline `Region`, the lift that puts XY paths on the layer, shells, modifiers, wave data and the layer's `SupportLayer`.
2. **Support first.** `_emit_support` prints wall loops, grid, then dense interface (`slicing.supports.support_fill`), before any part geometry on the layer ([ADR-0015](../adr/0015-support-generation-v1.md)).
3. **Islands.** `Region.islands()`. Slivers with no polygon are dropped. Islands are visited nearest-first from the nozzle.
4. **Walls.** `slicing.paths.zoned_walls` makes the loops, honouring modifier wall counts.
5. **Wave rings.** `_emit_waves` prints rings before the walls, because the overhang's own wall lands on them ([ADR-0014](../adr/0014-wave-overhangs.md)). On reserved layers the overhang's walls wait for the band above.
6. **Print walls.** Inner loops first, outer last. Each loop starts at the vertex nearest the nozzle.
7. **Fills.** `_fills` yields paths for solid, top, bottom, bridge and sparse areas, with modifier density. Solid lines alternate per layer or follow contours on curved layers. Sparse infill keeps one direction, and gets the widths of a balanced part (`slicing.widths.vary_width`).
8. **Travels.** `_travel` retracts and Z-hops over the highest point of the layer along the path. Short hops on the same layer go straight. Parts with anchors and balanced parts are planned one by one, so at the end `travels.clear_other_parts` lifts the travels that would run into another part standing higher.

## 3. Where supports plug in today

- **Overhang detection.** `slicing.overhang.detect_overhang(outline, below, reach_mm)` is a 2D test: the layer's outline minus the layer below's outline grown by `reach_mm`. Waves and supports share it. Detection works on the **cut layer outlines**, after the layer field has cut the part.
- **Attaching.** `planner._plan_supports(members, settings)` runs once per series. It calls `slicing.tree.plan_tree_supports` (pattern `tree`) or `slicing.supports.plan_supports` (grid). Each returns one `SupportLayer` per layer, and the planner stores it in `job.support`. Supports are bed-only: an overhang over part material is counted as blocked area (mm2) and gets no support.
- **Printing.** `_plan_job` passes `job.support` to `_plan_layer`, which calls `_emit_support` first on that layer.
- **All-flat-series limit.** `_plan_supports` returns at once if any layer in the series has a curved `surface`. `slice_plate` also skips series with `own` false (flat context around blend pieces). So a part with anchors gets **no supports** today, and neither do its flat pieces. Only the flat group of unanchored parts can be supported. The wave pass has the same limit ([ADR-0014](../adr/0014-wave-overhangs.md) decision 1).
- **Consequence for 3D support bodies.** Nothing exists before the cut: no support solid is built, and the layer field never sees one. A support generated as a 3D body would have to be made after parts are placed and before `_cut`, then cut by the same field as the part. That is a new step. Today's code has no hook for it.
- **Status.** ADR-0015 and ADR-0017 are Proposed (implemented, pending a test print). [ADR-0018](../adr/0018-owner-novel-support-method.md) is a stub with no decisions.
