# Feature gap: what other slicers have that Anticline lacks

Purpose: input for the "complete list of future features". Compares [FEATURES.md](../FEATURES.md) (read 2026-12-15) with OrcaSlicer, Bambu Studio, PrusaSlicer, Cura and some non-planar slicers. Written 2026-12-15.

**Evidence levels.** Items tagged **[doc]** were checked against a page fetched in this session (links in Sources). Items tagged **[unverified]** come from general knowledge of the slicers and were not re-checked against a page. Treat value and effort as rough judgement, not measurement. Orca is the main reference (Bambu Studio is its upstream, and most Orca features also exist there).

Key: Value H/M/L = benefit for A1 mini / Qidi PLA-ASA users. Effort S (days), M (1-3 weeks), L (month+). **NP** = how it interacts with non-planar (curved) layers: *none* (works as is), *adapt* (needs the layer field or the collision cone in the algorithm), *hard* (planar assumption is deep in the method).

## 1. Print quality and walls

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| Arachne variable-width walls | Wall width varies to fill thin features without gaps (FEATURES has it as "research first") | Orca, Bambu, Prusa 2.5+, Cura 5 [unverified] | H | L | adapt: widths are 2D per layer, but bead height also varies |
| Scarf seam / seam painting / seam gap | Seam placement (nearest, aligned, random, back), paint seam on the model, scarf joint to hide it | Orca (scarf), Bambu, Prusa (paint) [unverified] | H | M | adapt: seam must follow the curved layer |
| Precise wall / precise Z height | Remove outer-inner wall overlap; adjust last layers so total height matches the model | Orca [doc: quality precision page] | M | S | adapt (Z height already handled by the field landing on the top) |
| XY hole and contour compensation | Grow or shrink holes and outer contours by a set amount | Orca, Prusa, Cura [doc for Orca] | H | S | none |
| Elephant foot compensation | Shrink first layers (Q-02 already planned) | Orca, Prusa [doc for Orca] | H | S | none (first layers are flat) |
| Polyholes | Round holes become polygons so they print to size, with per-layer twist | Orca [doc] | L | S | none |
| Slice gap closing, resolution, mesh repair | Close cracks in the mesh, simplify contours before G-code | Orca, Prusa, Cura [doc for Orca] | M | S | none |
| Arc fitting (G2/G3) | Convert short line chains into arcs; smaller files, smoother motion | Orca, Prusa [doc for Orca] | L | M | hard: arcs live in a plane, curved layers are 3D |
| Ironing | Second low-flow pass over top surfaces | Orca, Prusa, Cura [doc for Orca] | M | M | adapt: a natural fit, follow the top layer surface |
| Fuzzy skin | Random jitter on the outer wall for a textured finish | Orca, Prusa, Cura [doc: Orca wiki lists it; Prusa page 404] | L | S | adapt: jitter in the layer's normal direction |
| Detect overhang walls, slow down on overhangs | Measure overhang percentage per wall segment, slow and cool those | Orca, Bambu, Prusa [doc for Orca] | H | M | adapt: overhang is measured against the layer below, not Z |
| Extra perimeters on overhangs, reverse on even layers | Add walls under steep overhangs; reverse wall direction on even layers | Orca [doc] | M | S | adapt |
| "Make overhang printable" | Alter geometry so steep overhangs print without support (max angle setting) | Orca [doc] | M | M | overlaps wave overhangs and conical fields |
| Unsupported wall last | Delay unanchored loops until something is below | Orca [doc] | L | S | none |
| Top and bottom surface patterns, monotonic fill | Top fill order and pattern choices (monotonic, concentric, Hilbert, Archimedean) | all [unverified] | M | S | adapt: Q-01 relates |
| Infill and wall overlap, infill anchor | Bond infill to walls with overlap and short anchor links | Orca [doc], Prusa, Cura [unverified] | M | S | none |
| Pressure advance in slicer / adaptive PA | PA per feature, adaptive by flow and acceleration | Orca [doc: calibration list] | M | M | adapt: flow varies with bead height (a strength: Anticline knows it) |
| Extrusion rate smoothing | Cap the rate of change of volumetric flow to avoid pressure spikes | Orca [doc: listed under Speed; behaviour unverified] | M | M | adapt: flow already varies along a curved layer |

## 2. Infill

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| More patterns: cubic, adaptive cubic, quarter cubic, honeycomb, triangles, TPMS-D, TPMS-FK, cross hatch, concentric, Hilbert, etc. (26 in Orca) | Choice of sparse infill geometry | Orca [doc], Prusa, Cura [unverified] | M | S each | adapt: 3D patterns (gyroid, cubic, TPMS) are easy since Anticline evaluates in 3D already; 2D patterns need the surface frame |
| Lightning infill | Tree-like infill only under top surfaces, saves time and material | Orca [doc], Prusa, Cura [unverified] | M | L | hard: needs support under curved top skins |
| Adaptive / gradient density | Denser near walls or top; density varying by region | Orca (adaptive cubic), Cura (gradual infill) [unverified] | M | M | adapt: FEATURES has "region-based infill full" |
| Fill multiline | Several parallel lines per infill path | Orca [doc] | L | S | none |
| Infill combination (every N layers) | Thicker infill layers for speed | Orca, Prusa, Cura [doc: mention only] | M | M | hard: layers are field iso-surfaces; thick layers need a field with 2x spacing |
| Extra solid infill at intervals | Solid layers at set heights | Orca [doc] | L | S | adapt |
| Infill rotation template, direction angle | Per-layer angle list such as 0,90 | Orca [doc] | M | S | adapt: Anticline already alternates direction |
| Sparse infill smooth factor | Round infill corners so the head keeps speed | Orca [doc] | L | S | none |
| Skin and infill by modifier region (box, cylinder, sphere) | Per-region settings volumes | Orca, Bambu, Prusa, Cura "support blocker/modifier" [unverified] | H | M | partly built (modifier infill and walls) |

## 3. Supports and adhesion

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| Support enforcers and blockers | Paint or place volumes that force or forbid support | Orca, Bambu, Prusa, Cura [unverified] | H | M | adapt: ADR-0019 cuts supports by the field; volumes are 3D so easy |
| Paint-on supports | Brush on the model surface to add support | Orca, Bambu, Prusa [unverified] | M | M | none |
| Support interface layers, top Z gap, interface spacing, Z-distance | Dense interface with dissolvable or separate material, tunable gaps | all [unverified] | H | M | adapt (in progress: coupon work) |
| Support on build plate only, normal(auto), tree(auto/hybrid/slim/strong) | Support mode variants | Orca, Bambu [unverified] | M | M | adapt |
| Raft | Printed base under the part (layers, expansion, air gap) | Orca, Prusa, Cura [doc: Orca lists raft] | M | M | none (flat base) |
| Skirt | Priming loops around the part | all [doc: Orca lists skirt] | H | S | none |
| Brim (auto, painted, inner, outer, mouse ears) | Adhesion rim | Orca [doc]; Anticline has outer and mouse ears | M | S | none |
| Bed adhesion extras: draft shield, ooze shield, wipe tower sparse | Shields against drafts and ooze | Prusa, Cura [unverified] | L | S | none |
| Support ironing | Smooth the support interface | Orca [doc: listed] | L | M | adapt |
| Support style: snug, grid, organic, tree-slim | Style presets over the tree/grid code | Orca, Cura (tree) [unverified] | M | M | adapt |

## 4. Speed, acceleration, cooling

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| Per-feature speeds (outer, inner, infill, top, bridge, overhang tiers, first layer) | Speed per extrusion role | all [doc: Orca speed list] | H | S | adapt: needs per-vertex height limits |
| Per-feature accelerations and jerk / junction deviation | Acceleration per role, emitted as M204/M205 | Orca, Bambu, Prusa [doc: Orca lists accel and jerk] | H | S | none |
| Max volumetric speed per filament | Caps speed so flow never exceeds the hotend limit | all [unverified] | H | S | adapt: curved layers vary bead height (flow already known, so a clean fit) |
| Small-area slow down, layer time cooling | Slow down when a layer takes less than N seconds | all [unverified] | H | S | adapt |
| Fan control: per-feature, first-N-layers-off, overhang fan, auxiliary / chamber fan, fan ramp | Cooling control | all [unverified] | H | S | none |
| Slow layer on cooling, "slow down for layer cooling" | Min layer time | all [unverified] | M | S | none |
| Time estimate with acceleration model | Closer print time | Prusa, Orca, Cura [unverified] | M | M | already planned |
| Adaptive layer height (variable layer height by slope) | Thin layers on curves, thick on flats | Orca, Prusa, Cura (adaptive layers) [unverified] | H | M | NP **is** this: the layer field gives thickness; Anticline already has the machinery |
| Pressure advance, Bambu flow dynamics calibration | Q-08 planned | Orca, Bambu [doc] | H | S | none |
| Input shaping and cornering settings | Emit Klipper SET_INPUT_SHAPER, junction deviation | Orca [doc: calibration list] | L | S | none |
| Chamber temperature, heated chamber wait | M141 / chamber target | Orca, Bambu [unverified] | M | S | none |

## 5. Multi-material

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| Multi-colour (AMS) painted filament assignment | Per-face color and filament choice | Bambu, Orca, Prusa (MMU) [doc: Orca multicolor] | M | L | adapt: colors cut by the layer field |
| Wipe/prime tower, flush volumes, ooze prevention | Tower for purging at tool changes | Orca, Bambu, Prusa [doc: Orca lists prime tower] | M | L | hard: tower must stay planar and tall; collisions with curved layers |
| Filament for features (support filament, infill filament, wall filament) | Pick a filament per feature | Orca [doc] | M | M | adapt |
| Filament change at layer (M600 / color change) | Pause or swap at a given height | Prusa, Cura, Orca [unverified] | M | S | hard: "layer" must be a field level |
| Dissolvable support interface | Support interface in a second material | all multi-tool [unverified] | M | M | adapt |
| Mixed-material tool-change ordering to reduce swaps | Minimise filament switches | Orca [unverified] | L | M | none |

Anticline phase 6 lists tool changes. The above come with it.

## 6. Calibration

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| Flow ratio, PA, temperature tower, max volumetric speed, retraction, VFA, tolerance, input shaping tests | Generated test models and instructions | Orca [doc: Calibration page list] | H | M (together) | none; owner's coupon section is planned, this is the detailed list |
| Flow calibration for curved layers | Verify extrusion on varying bead height | none | H | M | NP-specific |
| Bambu auto-calibration (lidar, bed leveling, vibration compensation) | Run before print | Bambu printers [unverified] | H | S | none: a start G-code toggle (Q-08) |
| Filament profile library and import of Orca/Bambu presets | Ready materials | all | H | M | planned (Phase 5) |

## 7. UI and workflow

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| Auto-arrange / auto-orient | Pack parts on the plate; orient to minimise supports | Orca, Bambu, Prusa, Cura [unverified] | H | M | adapt: orientation changes anchors |
| Multi-plate projects | Several plates in one project | Orca, Bambu [unverified] | M | M | none |
| Cut tool (plane cut, dowels) | Split a model by a plane | Orca, Bambu, Prusa [unverified] | M | M | none |
| Mesh boolean / negative parts | Subtract volumes | Orca, Bambu, Prusa [unverified] | M | M | adapt |
| Measure tool, face/edge distance | Measure parts | Orca, Bambu, Prusa [unverified] | L | S | none |
| Text emboss, SVG emboss, shape gallery | Add text or vector shapes | Orca, Bambu, Prusa (emboss) [unverified] | M | M | none (planned primitive creator is a subset) |
| Mesh simplify, repair, hollow, hole drill | Mesh editing tools | Prusa, Orca, Bambu [unverified] | M | M | none |
| Custom support / seam / fuzzy-skin painting | Brush tools | Orca, Bambu, Prusa [unverified] | M | M | adapt |
| Preview: legends, color by speed/fan/temperature/layer time, show travel, per-layer filter | Visual checks | all [unverified] | H | S | adapt: layer filter by field level |
| Print time per feature table in preview | Time and filament per feature | Orca, Prusa [unverified] | M | S | none |
| Embedded profile compare, search, presets sync (cloud) | Compare presets, share them | Orca, Bambu [unverified] | M | M | none |
| Plugin / scripting (Cura plugins, Prusa post-process) | Extend with scripts | Cura [unverified] | M | M | planned (Phase 5) |
| Calibration/printing wizard: first-run setup | New-user flow | all [unverified] | M | M | none |
| Undo/redo for settings, param tooltips with images | Polish | Orca [doc: Orca wiki has images] | L | M | none |

## 8. Printer connectivity

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| Send to printer over LAN (Bambu LAN/MQTT+FTPS), cloud | Upload and start | Bambu Studio, Orca [unverified] | H | M | none (planned) |
| Moonraker / OctoPrint / PrusaLink / Duet / Repetier upload | Host integrations | Orca, Prusa, Cura [unverified] | H | S per host | none |
| Printer camera, print monitor, AMS state | Live view | Bambu, Orca [unverified] | M | M | none |
| Device tab: temps, jog, fans | Control | Bambu [unverified] | L | L | none |

## 9. File formats

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| 3MF import with settings and modifiers; `.gcode.3mf` export | Project interchange | Bambu, Orca, Prusa (3mf, .bgcode) [unverified] | H | M | none (3MF import planned) |
| Binary G-code (`.bgcode`) | Compact, checksummed G-code | Prusa [unverified] | L | M | none |
| AMF, OBJ with colors, STL repair | Other formats | Prusa, Cura [unverified] | L | S | none |
| SVG / DXF import for 2D shapes | Sketch to solid | Prusa (SVG emboss), Cura [unverified] | L | M | none |
| Export of preview as image / thumbnails in G-code | Thumbnails for printer screens | Orca, Prusa, Cura [unverified] | M | S | none |
| G-code flavours: Marlin, Klipper, RRF, Bambu | Per-flavour syntax | all [unverified] | H | M | Bambu done, Klipper planned |

## 10. Post-processing

| Feature | What it is | Who has it | Value | Effort | NP |
|---|---|---|---|---|---|
| Post-processing scripts | Run user scripts on the G-code | Orca, Prusa, Cura [doc: Orca lists post-processing scripts] | M | S | conflicts with SEC rules: project files must never trigger commands, so user-preset only |
| Custom G-code per layer, per height, at pause | Insert G-code at certain heights | Orca, Prusa, Cura [unverified] | M | S | hard: use a field level or a toolpath sequence index instead |
| Timelapse (park the head each layer) | Photo per layer | Bambu, Orca [unverified] | L | S | hard: no layers, and parking collides with curved layers |
| Spiral / vase mode | Continuous outer wall, no seam | all [unverified] | M | M | adapt: a very natural fit for a layer field (continuous spiral on an iso-surface) |
| Arc welder / G-code compressor | G2/G3 | external [unverified] | L | M | hard |

## Non-planar features nobody has that Anticline could lead with

Based on [CurviSlicer](https://hal-univ-tlse3.archives-ouvertes.fr/INRIA/hal-02120033v1) (slightly curved layers on 3-axis, deform then slice then map back), [S3-Slicer](https://guoxinfang.github.io/S3_Slicer) (multi-axis: support-free, strength, surface quality), [PancakeSlicer](https://hackaday.com/2026-11-15/printing-smooth-upper-surfaces-with-a-non-planar-slicer/) (planar base, morph, conformal top layers, falls back to planar where the head cannot clear) and a note on ArcLayer's conical mode (only through FEATURES.md, not read in the repo research). None of them, as far as the public pages show, have the items below. **Unverified**: I did not read their code or full papers.

1. **Per-anchor interpretation modes**: blend to next anchor, fade, continue (already built). Others ship one fixed method (top only, or one conical).
2. **Layer-field supports** (ADR-0019): supports cut by the same field as the part, so supports and wave overhangs work on curved layers. No public slicer found does this.
3. **Collision-aware design feedback**: salmon marks and a slope check drawn on the model before slicing, plus a measured clearance cone per printer and direction (P1S measured 6/16/7/22 deg). PancakeSlicer only falls back to planar [doc].
4. **Directional clearance cone**: a non-round cone from the per-direction relief. Allows steeper slopes toward the back and left.
5. **Bead-height-aware flow and pressure advance**: the toolpath carries bead height at each vertex, so flow, PA and cooling can adapt. Other slicers assume constant layer height per layer.
6. **Interlocking walls by field modulation** (Phase 3): wall-zone field offset gives wavy walls without extra geometry. Read patent claims first (PLAN §8).
7. **Spiral / vase mode on any iso-surface**, and **non-planar top skin + ironing** on the curved top layer: both are one step from the existing field.
8. **Layer-field-driven infill gradients and variable walls**: field gradient gives stiffness zones that follow the part's own layers.
9. **Surface-following textures** (fuzzy skin, knurl, ripples) displaced along the layer normal, giving texture that follows curved layers.
10. **Print-order scrubbing / playback by time** (planned) and **layer-field preview (iso-surfaces, thickness heatmap)**: layer sliders break for non-planar prints, so a better preview is a selling point.
11. **Auto-suggest anchors** from a part's top surface: tell the user which faces are good anchors (slope within the cone). Nobody has this [unverified].
12. **One-click "flatten top" for a Benchy-style roof** via partial anchors, sharing math with PancakeSlicer-style conformal tops but with the clearance gate.

## Suggested beta must-have cut (~20 % that covers most real prints)

Assumption: beta users have an A1 mini or Qidi Plus 4, print PLA, PETG or ASA, and mostly print one or a few parts. Items that are not built are in bold.

1. Already built and kept: STEP/STL import, placement, project save, presets, brim, grid/tree/fin supports, wave overhangs, gyroid infill, non-planar blends, export gate.
2. **Skirt** (S).
3. **Seam control** (Q-03) plus **scarf or aligned seam** (M).
4. **Elephant foot** and **XY hole/contour compensation** (S).
5. **Per-feature speeds, accelerations and volumetric speed cap** (S).
6. **Fan and layer-time cooling** (min layer time, first-N-layers-off, overhang fan) (S).
7. **More sparse infill patterns** (cubic, honeycomb, triangles, adaptive cubic, lightning later) (S each).
8. **Support enforcers and blockers** (M).
9. **Raft** (M), for ASA and bad adhesion.
10. **Arachne variable-width walls** (L; large, but thin features are very common).
11. **Overhang detection with slowdown and extra overhang walls** (M).
12. **Ironing** on the top skin (M), a natural non-planar showpiece.
13. **Vase mode** (M).
14. **Klipper/Qidi post-processor** and **send-to-printer** (Moonraker, Bambu LAN) (M).
15. **3MF import** (M) after `lxml` vetting (SEC-016).
16. **Calibration coupons** (flow, PA, temp tower, retraction) (M together).
17. **Preview**: color by speed, legends, per-feature filter, playback (S to M).
18. **Auto-arrange** and **auto-orient** (M).
19. **Per-object setting overrides** (M, already planned in Phase 4).
20. **Thumbnails in G-code** (S) and the **time estimate with acceleration** (M).

Not in the cut: multi-material and prime towers, lightning infill, arc fitting, fuzzy skin, polyholes, cloud sync, timelapse. They are low value for the first users or collide with curved layers.

## Open questions
- Does the Bambu A1 mini accept `G2/G3` and does Anticline's 3D path want arc fitting at all (probably no: curved layers are 3D)?
- Which of Cura's and Prusa's settings were re-checked? None: both are **[unverified]** here; only OrcaSlicer's wiki pages were read this session.

## Sources
- OrcaSlicer wiki home (process setting categories, calibration list): https://github.com/SoftFever/OrcaSlicer/wiki
- OrcaSlicer wiki, calibration: https://github.com/SoftFever/OrcaSlicer/wiki/Calibration
- OrcaSlicer wiki, quality / precision: https://github.com/SoftFever/OrcaSlicer/wiki/quality_settings_precision
- OrcaSlicer wiki, quality / overhangs: https://github.com/SoftFever/OrcaSlicer/wiki/quality_settings_overhangs
- OrcaSlicer wiki, quality / ironing: https://github.com/SoftFever/OrcaSlicer/wiki/quality_settings_ironing
- OrcaSlicer wiki, strength / infill: https://github.com/SoftFever/OrcaSlicer/wiki/strength_settings_infill
- CurviSlicer (SIGGRAPH 2019, ACM TOG 38(4) article 81): https://hal-univ-tlse3.archives-ouvertes.fr/INRIA/hal-02120033v1
- S3-Slicer (SIGGRAPH Asia 2022, ACM TOG 41(6) article 277): https://guoxinfang.github.io/S3_Slicer
- PancakeSlicer write-up (Hackaday, 2026-11-15): https://hackaday.com/2026-11-15/printing-smooth-upper-surfaces-with-a-non-planar-slicer/
- Conical slicing request (Bambu forum): https://forum.bambulab.com/t/conical-slicing/11133
- Local: [FEATURES.md](../FEATURES.md), [PLAN.md](../PLAN.md) §5 Phase 3+ table
- PrusaSlicer help page for fuzzy skin returned 404; Prusa and Cura items are from general knowledge and tagged **[unverified]**.
