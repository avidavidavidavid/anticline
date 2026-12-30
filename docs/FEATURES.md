# Feature List

Every feature, with the **phase** and **stage** where it is built. Stage numbers (S0–S23) refer to [PLAN.md §5](PLAN.md#5-stage-plan-mvp). Phases 3+ are post-MVP.

**Status:** ✅ means built and tested (last full pass 2026-12-06; rows updated as features land). A row without ✅ is planned or only partly built; its Notes say what exists and what is missing. When a feature is finished, prefix its name with ✅ and add the commit hash and date in Notes. "Owner checked" means the owner confirmed it in the app or on a print, as recorded in PLAN.md or the test-print docs.

## Phases at a glance

| Phase | Theme | Done when |
|---|---|---|
| 0 | Foundations: research, stack, test harness, docs, agents | S0–S3 exit criteria met. **Closed** |
| 1 | Planar pipeline → first physical print | S11 test print logged. **Closed 2026-12-05** |
| 2 | **Non-planar MVP**: blend to anchors → G-code | **Closed 2026-12-06.** Alpha from then; **beta** (0.1.0b1) and public from 2026-12-19 |
| 2.5 (alpha) | After the MVP (owner's order, 2026-12-06): the **command-line slicer**, then **time and volume estimates** in a box in the viewport, then **S22** print quality ([tracker](test-prints/print-quality.md); the ripples, Q-05, wait for the end of Phase 3), then **S23** small fixes from the MVP review (items 9–14, plus removing the unused `BlendedField`) | Each S22 defect closed or accepted; S23 items done |
| 4 (**before 3**) | **Finish the slicing engine** (owner, 2026-12-06): primitive creator first (to help testing), modifier boundary wall, per-object setting overrides, **supports (regular and tree)**, **overhangs** (research wave overhangs and arc overhangs for supportless printing), then the non-planar v2 items (partial anchors, discontinuous start, sharp discontinuities, conical and volumetric fields). Timing budgets come after the engine is complete | The engine handles every major use case |
| 3 (after 4) | Interlocking walls (wall-zone field modulation) | Pattern prints; ends with a quality-tuning pass (the ripples, Q-05) and the open security items SEC-030, 032, 033 and 036 |
| 5 | Breadth + delivery (more printers, send/monitor, installer) | |
| 6 | Multi-tool + multi-process | |
| 7 | Multi-axis | |

---

## Model import

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ STEP import: solids, multiple bodies | 1 / S1 (check), S5 | OCP in a contained worker process (SEC-013..016). 8.1 MB print-head STEP in about 2.5 s. Done 2026-12-05 (S5 step 2, `29366fd`) |
| ✅ STEP import: surface bodies (open shells) | 1 / S5 | Test inputs: `angled_surface`, `wave_surface`. Imported as anchors. Done 2026-12-05 (`29366fd`) |
| ✅ Up-axis option on import (Y-up / Z-up) | 1 / S5 | Converted in the import worker (`io/importer.py`, ADR-0004) and saved per body in projects; tests in `tests/io/test_importer.py`. Owner confirmed built and tested (2026-12-06) |
| ✅ STL import | 1 / S5 | `trimesh`, cheap to include early. Lay flat uses the coplanar region. Done 2026-12-05 (`29366fd`) |
| ✅ Closed meshes whose shells touch import as solids | 2 / S20 | Fixed Benchy and the large mesh. Done 2026-12-06 (`8037b64`) |
| ✅ IGES and BREP import | 5 | OCP readers, mostly wiring. Arrived early with the S5 importer (2026-12-05, `29366fd`) |
| 3MF and OBJ import | 5 | OBJ ✅ arrived early with the S5 importer (references never opened, SEC-015; `29366fd`). 3MF not built: needs `lxml` vetted first (SEC-016) |
| Other non-standard formats | 5+ | Reach goal |

## Viewport and placement

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ Build plate (A1 mini 180 × 180 × 180) + XYZ triad | 1 / S5 | Plus the view cube. Done 2026-12-05 (S4 step 3 `7d89069`, S5 step 3 `ce1b6f7`) |
| ✅ SolidWorks-style mouse (rotate / pan / zoom to cursor) | 1 / S5 | Plus standard-view hotkeys (Ctrl+1..7). Done 2026-12-05 (`b3abaf3`, `ce1b6f7`). The wheel no longer changes dropdowns or fields by accident (`0ff4912`) |
| ✅ Move X/Y/Z, rotate Rx/Ry/Rz, scale (uniform / per-axis) | 1 / S5 | Rotations about the fixed bed axes, X → Y → Z (ADR-0004). Panel fields and on-canvas handles; Scale X/Y/Z act on the part's own axes, with a Uniform switch (on by default). Done 2026-12-05 (`35c16be`, `0b5ec39`, `346c663`). Owner checked 2026-12-05 |
| ✅ On-canvas handles: show on click, draw over models, size with the view | 2 / S19 | Handles span about 18 % of the viewport height. Done 2026-12-06 (`2aa7cbe`) |
| ✅ Lay flat (pick face) and drop to bed | 1 / S5 | STEP uses the exact CAD face; STL uses the coplanar region. Done 2026-12-05 (`35c16be`). Owner checked 2026-12-05 |
| ✅ Face picking | 1 / S5 | Needed for lay-flat and for anchor assignment. Done 2026-12-05 (`b3abaf3`) |
| ✅ Import, delete, undo / redo on the plate | 1 / S5 | Done 2026-12-05 (`93d4b3e`). Owner checked 2026-12-05 |
| ✅ Copy, paste and duplicate bodies | 2 / S19 | Ctrl+C / Ctrl+V / Ctrl+D. Done 2026-12-06 (`43b3afd`). Owner checked 2026-12-06 |
| ✅ Multi-select with Shift | 2 / S20 | Shift+click (viewport) or Shift/Ctrl+click (list) adds or removes parts; Ctrl+A selects all. The handles sit at the combined bounding-box centre and move, turn or scale them together in one undo step. Delete, Drop, Copy/Paste and Duplicate act on all of them. Done 2026-12-06 (`436f95d`). Persistent groups are "Select and group parts" under Modifiers and UX |
| ✅ Parts sunk below the bed are cut at z = 0 | 2 / S20 | Done 2026-12-06 (`a5851e4`) |
| ✅ Parts too big for the bed are refused before slicing | 2 / S20 | The large mesh took 161 s to be refused after a full slice; now it is seconds. Done 2026-12-06 (`a5851e4`) |
| ✅ Keep-out zones drawn on the bed | 2 / S20 | Translucent red rectangles for the machine's keep-outs (P1S load line, front-left exclusion). Done 2026-12-06 (`62f834a`) |
| Body roles: Part / Anchor / Modifier / KeepOut | 1 / S5 (model), 2 / S12 (UI) | ✅ Part, Anchor and Modifier work in the UI (`bafb2d3`, `8b2a6c5`). The model and project file know `keepout`, but the Role dropdown shows "Keep-out (later)" disabled. **The keep-out role is only a stub; not built** (owner, 2026-12-06) |
| ✅ Project save / load | 1 / S5 | Plate, bodies, placement, roles, presets and edits in one `.anticline` zip with the source files embedded ([ADR-0009](adr/0009-project-file-format.md)). Done 2026-12-05 (`f9542bd`, `3df009b`). Owner checked 2026-12-05. Anchors saved (`ff20131`), per-anchor modes (`1cbb749`), before and continue modes (tests `test_project_codec_before.py`, `test_project_codec_continue.py`) |
| ✅ Per-run session folders with a stale-folder sweep | 1 / S5 | Done 2026-12-05 (`ace3ed2`) |

## Settings and UI

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ Prepare / Preview tabs | 1 / S4 | Orca-style layout. Done 2026-12-05 (S4 step 3 `7d89069`). Preview shows the sliced toolpath since S8-lite (`852d8fd`) |
| ✅ Printer / filament / process preset dropdowns | 1 / S4 | Done 2026-12-05 (`3612354`): switch, save as user preset, discard prompt |
| ✅ Schema-driven settings panel, major settings stubbed | 1 / S4 | Widgets generated from the schema; built-in settings and defaults are defined in Python. Done 2026-12-05 (`7d89069`). Free-text settings show (`fc16cef`); roomier rows (`de42a3d`) |
| ✅ Bambu Studio system-profile values as A1 mini defaults | 1 / S4 | Flow, speeds, accelerations, temperatures, layer-height limits. Done 2026-12-05 (`f83e2be`, `706927b`) |
| ✅ System config + per-machine configs (`anticline_config.json`, `machine_configs/`) | 1 / S4 | ADR-0008 (accepted); typed, versioned, strict validation with JSON-path errors. Done 2026-12-05 (`706927b`) |
| ✅ Permanent built-in printers | 2 / S20 | Built-in machine configs are rewritten into the user's `machine_configs/` at every start-up; edits made there are kept as a new printer ("… (my copy)", `<id>_user.json`) that uses the built-in's G-code templates. Done 2026-12-06 (`81c3f30`) |
| ✅ Floating, collapsible left settings panel (dark, rounded) | 1 / S4 | Done 2026-12-05 (`7d89069`, owner review fixes `d81e35d`, `2cf28ee`, `bcbd5fb`, `81d7325`). Owner signed off the design 2026-12-05 |
| ✅ Advanced toggle (hidden by default) + pin settings into the simple view | 1 / S4 | Pins live in the per-user preferences JSON in `%APPDATA%\Anticline\`. Done 2026-12-05 (`3612354`, `7d89069`) |
| ✅ Settings search with **+** to pin results | 1 / S4 | Done 2026-12-05 (`7d89069`) |
| ✅ Top bar: Prepare / Preview / Printers | 1 / S4 | Done 2026-12-05 (`7d89069`); third tab renamed Printers 2026-12-19, and shows the printer's web page since 2026-12-29 |
| ✅ Object list with a Global / Objects switch, placement fields, role and anchor controls | 1 / S5 | Done 2026-12-05 (`35c16be`, `bafb2d3`, `8eb4c92`, `e9e0118`). Per-object setting overrides are **not built**: see Modifiers and UX |
| ✅ Anchor face tool and Role dropdown | 2 / S12 | Arm the tool, click faces to toggle them; anchors drawn in amber `#CB8718`. Done 2026-12-05 (`bafb2d3`; `cf2f483` fix). Owner checked 2026-12-05 |
| ✅ Anchor picks grow on meshes, with a hover preview | Beta | Owner (2026-12-20): on a mesh without CAD faces (STL), a click floods across shared edges that turn at most 10° each and stops where the surface gets steeper than the slope limit, measured from the bed (the printer's layer-slope limit by default; owner, 2026-12-21). So a dense, nearly flat or gently curved surface is picked whole, and a face that rises past the limit is picked up to it. While the tool is armed, hovering tints the region a click would toggle in pale amber. Preferences (the gear in the top bar) > Selection: "Expand anchor selections on meshes" (on) and a slope limit that can only lower the printer's. STEP faces are still picked whole. Built 2026-12-21 |
| ✅ Modifier role with an Infill row and a Walls field | 2 / S19 | Per-modifier density, pattern and wall count, saved in projects. Done 2026-12-06 (`b1705e5`, `8b2a6c5`, `ef71e50`) |
| ✅ After-anchor and Before-anchor dropdowns | 2 / S16 | Per anchor, saved in the project. After: Blend to flat, Fade to top, Blend to next anchor, Continue to top. Before: Blend from flat (default), Fade from bottom, Blend from last anchor, Continue from bottom. Done 2026-12-05 / 2026-12-06 (`8eb4c92`, `e9e0118`, `3b12c5d`) |
| ✅ Slice-finished message with the slice time | 2 / S20 | "Sliced in 1.4 s" heads the Preview card. Done 2026-12-06 (`722d9f6`) |
| ✅ Logo as the slicing indicator | 2 / S20 | While slicing (and any other background job), the tab-bar logo cycles through three marks; default logo `anticline_black_icon`. Done 2026-12-06 (`722d9f6`) |
| ✅ Stop slicing | 2 / S20 | An underlined "[stop slicing]" link next to the "Slicing…" card; slicing stops between parts and layers. Done 2026-12-06 (`bfd26a5`). Since 2026-12-27 the window is free again at once, and changing the plate, a setting or the printer stops a running slice too (issue #3) |
| ✅ Parts beside the bed are left out of the slice | Beta | Issue #2, owner (2026-12-28): a part that isn't fully on the bed no longer stops slicing. It's left out, and a notice strip under the top bar names it (no popup); the export message and `anticline slice` name it too. If nothing is left on the bed, slicing still stops with the reason. Done 2026-12-28 |
| ✅ Several build plates | Beta | Issue #2, owner (2026-12-28): works like Orca ([ADR-0027](adr/0027-several-build-plates.md)). The plates lie side by side, up to 36; add, name or remove one with the Plates button. Click a plate to work on it, drag a part onto another plate to move it there. Slice plate slices the selected plate, and the arrow next to it has Slice all. Each plate keeps its own slice and plate type. Preview shows the toolpaths of all sliced plates at once; the slider and the estimate are for the selected plate. Export all plates writes one G-code file per plate. On the command line: `--plate N` and `--all-plates`. Done 2026-12-28 |
| ✅ Check for updates | Beta | Owner (2026-12-28), [ADR-0028](adr/0028-check-for-updates.md): when it starts, the app asks GitHub at most once a day whether there is a newer version. A strip under the top bar tells, with **Download** (opens the release page), **Not today** and **Ignore this update**. On by default, with a switch in Preferences; **Check for updates** in the logo's menu asks at once. Nothing is downloaded or installed. Betas are only offered to people who run one. Done 2026-12-28 |
| ✅ Background debug log and Report bug | 2 / S20 | A rotating debug log in the user folder (`logs/anticline.log`, one file per run); click the logo (or Ctrl+Shift+B) for Report a bug, which saves the description, app details and the last 1000 log lines as `bug reporting/bug-<date>_<time>.txt`. Local only (SEC-025). Done 2026-12-06 (`9ee0752`, `0b5dc43`) |
| ✅ Report a bug as a GitHub issue | Beta | Owner (2026-12-23): in the Report a bug window, "Save and open GitHub issue…" saves the report as before, then shows an editable preview of a redacted, sanitized issue (home folder, user and computer name, e-mail and IP addresses, tokens and the project name removed; invisible characters and hidden HTML comments stripped) and opens a pre-filled github.com page in the browser. The user presses Submit there; the app holds no token and sends nothing itself. Issue form `.github/ISSUE_TEMPLATE/bug_report.yml`. The drop-in module `anticline.issue_report` (standard library only) also has an intake for agent tooling: an `agent-ok` label gate that fails closed and a renderer that fences issue text as defanged data (ADR-0022). Issues from accounts on the maintainer's private list of trusted reporters need no label while nobody else has changed them (ADR-0026, 2026-12-27). Built 2026-12-23 (`feat/issue-report`) |
| ✅ Window opens maximized; toolhead shown by default | 2 / S20 | Done 2026-12-06 (`0b5dc43`, `722d9f6`) |
| ✅ Settings panel shows free-text settings; end-tune text box | 2 / S20 | Done 2026-12-06 (`fc16cef`, `de42a3d`) |
| User-defined setting deviations validated against an exported JSON Schema | 5 | Owner request (2026-12-05): users describe their deviations from the built-in settings in JSON, checked against a schema generated from the Python definitions |
| Import user presets from Bambu Studio / OrcaSlicer | 5 | Reads their JSON presets, including your own tuned ones |
| Calibration coupons from printer settings (auto-tuning) | Later | Owner (2026-12-07): a section in the printer settings that generates one of several coupon experiments to tune printer parameters: retraction (strings, Q-04), sloped line-width compensation, speed and acceleration, bridging. Each coupon prints a range of values to compare. Owner (2026-12-12): a **relief-angle coupon** that raises the slope step by step until the print fails, to measure a printer's clearance cone without calipers |
| ✅ Editable start and end G-code in the printer settings | 5, pulled forward (owner, 2026-12-12, for the SwapMod) | Printer settings → Machine G-code: Start G-code, End G-code and End handshake G-code, each opened in a text editor that starts from the printer's built-in template ("Reset to built-in" returns to it; text equal to the built-in is stored as empty). Same template syntax as the built-ins. Separate from the end tune. **Never loaded from or saved into project files** (SEC-045); only the user's own printer settings and presets carry them. Built 2026-12-12 (`feat/machine-gcode`) |
| ✅ End-handshake G-code section | 5–8 | Owner (2026-12-12): an open-ended G-code section after the end G-code and the tune that tells external hardware (a plate changer, for example) the print is done, between `; END_HANDSHAKE_START` / `; END_HANDSHAKE_END`. Klipper can run macros; Bambu firmware cannot (as far as we know), so it stays plain G-code. Built with the editable start/end G-code (2026-12-12) |
| A1 mini plate-swap mod support | 5 | Owner (2026-12-12): back-to-back prints. Research: [a1-mini-swapmod.md](research/a1-mini-swapmod.md). SwapMod's G-code is proprietary and the Chitu C1M's has no licence, so we write our own motion from measurements. Needs the owner's mod type and geometry |
| Filament profile library | 5 | Owner (2026-12-12): collect profiles for common filaments into our preset format. Batch 1 (12 profiles, numbers from data sheets and OrcaSlicer's AGPL profiles) is staged in `spikes/filament_profiles/` for review: [filament-profiles.md](research/filament-profiles.md) |
| UI design pass | After the MVP | Owner, using Claude Design. The MVP UI keeps styling in a theme layer so it can be redesigned |

## Layer field and slicing core

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ `LayerField` abstraction + `PlanarField` | 1 / S7 | Layers are iso-surfaces of a field; planar is the special case. Layer height is the maximum gap; layers above the first thin evenly so the top lands on the part. Done 2026-12-05 (`4dcc98f`) |
| ✅ Sequence-based toolpath IR (layers are labels only) | 1 / S7 | PLAN §4.3. `Toolpath` struct-of-arrays plus `ToolpathBuilder`; E is never stored. Done 2026-12-05 (`b6d1e16`); builder makes its arrays once (`06d083b`) |
| ✅ Perimeters (1–2) + 100% rectilinear solid fill | 1 / S7 | Inner walls first, then the outer wall; fill at ±45°, turning 90° each layer. Volume matches the part. Wall count comes from the `wall_loops` setting. Done 2026-12-05 (`74a0eaf`). The 10 mm cube printed 2026-12-05 (S11, owner checked) |
| ✅ Travel moves, retraction, nearest-neighbour ordering | 1 / S7 | Z-hop travels and nearest-neighbour ordering in the planner; retraction is added by the G-code writer. Done 2026-12-05 (`74a0eaf`, `ff6798b`) |
| ✅ No retracting or lifting between infill lines | 4 | Owner (2026-12-30). `reduce_infill_retraction`, on by default, part of the filament preset (off is better for PETG). Only while the way to the next line of sparse infill stays inside the walls and the layer doesn't rise above it. 7 to 20 % less print time on three test parts (cubic, Qidi, with acceleration). A first test block (2026-12-30, Qidi, PLA) shows no difference between bands with and without retraction on the two walls seen in the photo; the other walls and the inside are still to be looked at. Done 2026-12-30 |
| ✅ Short travels on curved layers go straight; lifted travels clear the layer's crest | 2 / S20 | Fixed the corner blobs in the S17 prints (92 lift moves per curved layer down to 19). Done 2026-12-06 (`931322f`, `3b12c5d`). Owner checked by reprint 2026-12-06: thick sides now 0.02–0.05 mm over (were 0.30–0.40) |
| ✅ Travels clear other parts that stand higher | 2 / S20 | On a plate with several curved parts, a travel could pass below the top of a part beside its way. The collision check refused such plates; now the travels go over the part. Found with the curved test blocks for the Qidi. Done 2026-12-30 |
| ✅ Wall count; top and bottom shells that follow layer surfaces | 2 / S19 | A layer's area is sparse only where covered by all shell layers above and below in the part's own list; TOP_SURFACE and BOTTOM_SURFACE features. Done 2026-12-05 (`d01e30e`) |
| ✅ Sparse infill: cubic (default), grid, rectilinear, gyroid | 2 / S19 | Cubic (owner, 2026-12-30): three directions of lines that make cubes standing on a corner, cut at each layer's own height, so they go on through curved layers and never cross in the same place twice in a row (`f406d28`). Gyroid is evaluated in 3D on each layer's own surface, so it stays continuous across curved layers (`1b9faa0`). Infill keeps one direction through blends (`d219654`). Done 2026-12-05 / 2026-12-06, cubic 2026-12-30 |
| ✅ Solid-line direction on curved layers, internal bridges, shell thickness (ADR-0012) | 2 / S19 | Curved layers alternate the solid-line direction; solid over sparse infill prints as an internal bridge at 50 mm/s; top shell at least 1.0 mm (up to 0.1.0b6, rounding could add a sixth layer to five of 0.2 mm; fixed 2026-12-30). Fixed the nozzle dragging on a gyroid Fade-to-top part. Done 2026-12-06 (`8860ddc`). Owner checked 2026-12-06 (bridges with alternating directions) |
| ✅ Region-based infill v0 (modifier volumes) | 2 / S19 | Modifier volumes change infill density and pattern inside them. Done 2026-12-06 (`e8bffa8`, `b1705e5`, `8b2a6c5`) |
| ✅ Modifier wall count, seamless, with U-turn joins at modifier edges | 2 / S19 | Extra inner walls appear only inside the modifier, no wall along its boundary; the loops end at its edge and U-turn endcaps join the pieces, for both more and fewer walls. Done 2026-12-06 (`ef71e50`, `08bdcb8`; owner request) |
| ✅ Layers at the same height share one label | 2 / S20 | Fixes first-layer handling for multi-part plates (review major 1). Done 2026-12-06 (`a0e719a`) |
| ✅ t_min never below the printer's minimum layer height | 2 / S20 | Review major 2. Done 2026-12-06 (`1431d42`) |
| ✅ Sizing loop gives up clearly; collision groups moves once | 2 / S20 | Done 2026-12-06 (`a799a30`) |
| ✅ Slicing speed-ups | 2 / S20 | Islands and shell polygons indexed per layer (`99aef7b`); collision back-fill vectorised (`2ad26af`); writer passes grouped (`c3ec48e`); height-map deposit and gate reuse (`b4ff4de`); only the window a layer's cone can reach is dilated (`66e36ad`). Benchy slices in 1.4 s (test-model table in PLAN §5 S20) |
| Variable-width walls (Arachne-style) | 4 | Research first |
| Seam placement control | 4 | Also tracked as Q-03 in S22 |
| Overhangs without supports: **wave overhangs** | 4 (next big feature) | Owner (2026-12-07): wave overhangs for any surface overhanging up to about 90°, the next big feature; test model a sideways-Benchy wave-overhang model. Research done: [overhangs-wave-arc.md](research/overhangs-wave-arc.md) (wave method: repeated 2D offsets from the supported edge, our own implementation; arcs skipped). Owner decisions (2026-12-07):
  - **Next, immediately**; **flat layers first** (test model `3d_models/5mm_wave_overhang_test.STEP`);
  - spans beyond the maximum bridge distance: warn, finish with ordinary bridging, show a dialog suggesting supports, and mark the underside salmon beyond the limit;
  - spike prints: a flat strip first, a sloped one on 2026-12-10.

  The flat spike is built (`feat/wave-overhang-spike`, 2026-12-07): `uv run python -m anticline.testprints --stage s24` writes the 195 °C and 205 °C files, and [S24](test-prints/s24-wave-overhang.md) has the procedure. Not printed yet. The paper is saved locally in `docs/research/` (gitignored).
  **Engine (2026-12-08):** overhang detection, ring planning on flat layers with layer reservation, floor layers, a per-region fallback flag (`SliceResult.wave_fallback_mm2`), and the **Bridge method** setting (Wave overhangs default / Regular) are in. Missing: the span limit and the other wave parameters as settings, the warning dialog, and the salmon underside marking |
| Supports: regular, then tree | 4 (after wave overhangs) | Owner (2026-12-06, order confirmed 2026-12-07): normal supports first, then tree supports. Expected to be hard with non-planar layers (support layers in the same field as the part, gaps, collision). Non-planar layers reduce the need, but don't remove it. **Grid support built (2026-12-09, ADR-0015):** bed-only columns with a stubbed interface, the threshold as a setting, support before the part. **Tree skeleton built (2026-12-09, ADR-0017):** round branches that merge into trunks, selected by Support pattern = Tree. Neither is printed yet; thin-wall is still open **First coupon (2026-12-12, ASA on the Qidi Plus 4):** the overhang printed and is flat where the support came off, but the support fused to the part: the interface was a crossed grid at full density. Fixed on `fix/support-grid-45`: one interface direction per layer, and the grid runs at 45° and 135° across the bed (owner). Reprint pending (Q-10) |
| ✅ Brim (outer, mouse ears), after OrcaSlicer | 4 | Owner (2026-12-12): a general brim that fins also use. Adhesion group: Brim type (none / outer / mouse ears), width 5 mm, brim-object gap 0.1 mm (Orca's defaults). Never crosses first-layer parts or supports (each grown by the gap), clipped to the bed; printed first. Fins get a solid **foot** (first layer widened by `fin_foot_mm`, 2 mm) instead, as Orca widens support bases. Known limit: keep-out zones aren't avoided yet (the export gate catches them). Built 2026-12-12 (`feat/brim`) |
| Fin supports v1 (ADR-0018) | 4 | Owner's method: thin fins spaced about 2 × wave reach, waves grown from the fin tops. v1 built 2026-12-12 (`support_pattern = fin`); coupon variants decide spacing, gap and width. **In development** (owner, 2026-12-19): the A1 mini coupons came loose on the sloped overhang, caused by the wave overhang rather than the fins ([Q-12](test-prints/print-quality.md#q-12-a1-mini-fin-coupons-parts-knocked-loose-on-the-sloped-overhang)); the waves are fixed first |
| Organic tree supports, after OrcaSlicer (ADR-0020) | Future | Owner (2026-12-12): v1/v2 trees leave areas unsupported on the disconnected fin coupons. Translate Orca's organic tree (avoidance, support on model) and output 3D branches on the ADR-0019 path. Massive; stub ADR |
| Thin-wall supports with wave overhangs | Future release (own ADR) | Owner (2026-12-07): support walls about 2/3 of the nozzle diameter wide, with wave overhangs grown outward from their tops to keep the support interface as small as possible, like supports designed by hand in CAD. Many design decisions, so a separate ADR. The wave front generator should be reusable for it |
| Supports cut by the layer field (supports on anchored parts) | 4 (next, after tree v2) | Owner (2026-12-12): supports are generated as 3D bodies **before** the layer field cuts the part, and cut with it, so any support works with any non-planar layers. [ADR-0019](adr/0019-supports-cut-by-the-layer-field.md), accepted 2026-12-12 after the spike passed. **v1 built (2026-12-12): grid supports on anchored parts**, cut by the part's own layers. Still to do: tree on anchored parts, flat pieces beside a blend, the wall offset, moving flat parts onto the same path |
| Tree supports v2: hollow branches | 4 | Owner (2026-12-12, ADR-0017 v2): a branch prints as a single wall loop, no grid inside, as OrcaSlicer and Bambu Studio do ([research](research/tree-supports-orca-bambu.md)). Built on `feat/tree-supports-v2`; tree coupon next |

## Non-planar (the core)

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ Anchor role for surface bodies and picked faces | 2 / S12 | Done 2026-12-05 (`92511c5`, `ff20131`, `bafb2d3`). Owner checked 2026-12-05 |
| ✅ Anchor clipping + validation (height function, slope vs toolhead) | 2 / S13 | `collision_surface_test` (20°) is the too-steep case; salmon `#FA8072` marks failing areas; overhang warnings on parts; an anchor must cover the parts it passes through. Done 2026-12-05 (`26c2446`, `c3a4d65`, `8362e36`, `bc6e527`). Owner checked 2026-12-05 |
| ✅ Blend from planar base to anchor (flat roof) | 2 / S15 | Roof gives z₀ = 2.8 mm, 11 curved layers, gaps 0.120–0.200 mm, lands exactly on the anchor. Done 2026-12-05 (`c2d2c37`, `936d152`, `c830b8e`, `88aa60c`). Owner checked 2026-12-05: roof looks correct in Preview and its G-code opens in Bambu Studio; roof printed (S18) |
| ✅ Thickness-bounded blend sizing | 2 / S15 | A search for N and a flat-layer z0 ([ADR-0010](adr/0010-blending-strategy.md) §2), plus a **minimum blend height** setting (owner). Done 2026-12-05 (`c830b8e`, `70f2ce8`) |
| ✅ Flow varying with local thickness; lines aligned to anchor contours | 2 / S15 | Per-vertex bead height = vertical gap; solid lines along the gap's contours (ADR-0010 §6, §7); `skin_direction` setting (contour or up the slope). Done 2026-12-05 (`54e557f`, `df9ed5d`). Ramps printed well (owner, S15 test print) |
| ✅ Chordal subdivision of non-planar segments | 2 / S15 | Chords ≤ 1 mm, split at 3 % gap change, repeated on the new points (flow jump 6.0 % to 2.6 %). Done 2026-12-05 (`54e557f`, `57bada9`, `8c391c0`) |
| ✅ Several anchored parts per plate | 2 / S16 | Each part has its own blend; parts no anchor passes through stay flat. Done 2026-12-05 (`df9ed5d`, `474078d`) |
| ✅ Blend to an internal surface body (pillar) | 2 / S16 | Free anchors shape the parts they pass through; stacked anchors; pieces not passed through stay flat (ADR-0010 §8). Done 2026-12-05 (`073907f`, `6f1ab9f`, `474078d`, `1f0d464`). Angled and wave pillars printed (S18, owner) |
| ✅ Per-anchor modes: `blend_to_neutral`, `blend_to_next_anchor`, `fade_to_top` | 2 / S16 | After-anchor dropdown, saved per anchor. All six mode combinations on the pillar slice and pass the export gate. Done 2026-12-05 (`1cbb749`, `8eb4c92`, `474078d`) |
| ✅ Before-anchor modes | 2 / S20 | Blend from flat (default), Fade from bottom, Blend from last anchor; mirrors After anchor ([ADR-0013](adr/0013-before-anchor-modes.md), proposed). Done 2026-12-06 (`e9e0118`). Owner requested; acceptance of ADR-0013 pending |
| ✅ Continue modes | 2 / S20 | Continue to top (After anchor) and Continue from bottom (Before anchor): layers keep the anchor's shape, one layer height apart, past the part's top or down to a blend from flat at the lowest point that fits. Done 2026-12-06 (`3b12c5d`, tests `ef86b1f`) |
| ✅ Partial anchors via extended anchors (tilted parts, notches, parts reaching past an anchor) | 2 / S16 | Anchors are continued across the part they shape ([ADR-0011](adr/0011-extended-anchors.md), accepted 2026-12-05). Tilts of 3°, 9° and 10° and a notch floor slice and pass the gate. Done 2026-12-05 (`ce1974f`, `fc9f504`) |
| ✅ S15 / S17 test pieces (ramps, thinning lines, roof, pillars) | 2 / S15, S17 | `python -m anticline.testprints` writes the G-code and `s17_summary.txt`, each through the export gate. Done 2026-12-05 (`ea30869`, `1e3a8f5`). Printed by the owner; procedures in [S15](test-prints/s15-ramps-and-lines.md) and [S18](test-prints/s18-roof-and-pillar.md). Results of the S15 tables are not yet filled in |
| ✅ Flow along a toolpath (`toolpath.flow`) | 2 / S17 | Bead height and flow at every extrusion vertex plus a summary. Done 2026-12-05 (`9536bc0`) |
| Layer-field visualization: iso-surface preview, local-thickness heatmap on the part | 2 / S15 (basic), 4 (polished) | Not built. Preview colour by bead height covers the toolpath, not the part |
| Partial anchors (lateral blending), e.g. a Benchy roof | 4 | 2D harmonic smoothing first |
| Discontinuous start mode | 4 | Ordinary stair-stepped layers, then the sloped layer straight on top. Needs a spike: the stair-to-anchor gap spans 0 to h, wider than the t_min to h band. **Not built** (an earlier note here said it was) |
| Sharp discontinuities in the layer field | 4 | Creases and steps in anchors, adjacent anchors at different heights, field kinks at part edges. Clean transitions without smoothing away the feature |
| Volumetric layer fields (tet / voxel solve) | 4 | |
| Toolhead-constrained field optimization (CurviSlicer-style) | 4 | Research |
| Conical layer fields (support-free overhangs) | 4 | ArcLayer's conical mode reaches about 55–60° overhangs on 3-axis (trial (unpublished notes) §6) |
| Region-based infill, full (per-region patterns, densities, gradients) | 4 | |
| Nozzle-aware minimum layer and slope check, with a clear error | 4 | **Owner (2026-12-07):** t_min must never go below a real minimum for the nozzle (a 0.2 mm nozzle prints thinner layers than a 0.4), as other slicers' per-nozzle limits do, and the slope limit must hold for the thinnest layer actually used. Check this when slicing and refuse with a clear message, instead of the export gate refusing later. Found with the CLI (2026-12-07): `top test + modifier` at 0.16 mm layers is refused by the collision gate (moves 0.05 mm too low where blend layers are about 0.10 mm thick). See PLAN §S21 for the repro. **Approach agreed (2026-12-07):** a per-nozzle minimum, set per printer, with defaults of about 0.2 × the nozzle diameter (0.08 mm for a 0.4, 0.04 mm for a 0.2), plus a slice-time slope check against the thinnest layer, using the gate's nozzle-tip model |
| Layers that start inside the part (wedge edge case) | 4 (ADR-0013 follow-up) | Owner (2026-12-07): a wedge whose top surface comes down to the first layer (`3d_models/wedge_test.STEP`: 10 × 14 mm, 3.05 mm to 0.21 mm, top at 11.5°). Every before-anchor mode refuses it today ("needs at least 36 layers"), because a fixed layer count can't fit where the part is one layer thick. Needs layers parallel to the top that each start (terminate) inside the part, rising out of the layer below with a short non-linear ramp, so no layer is thinner than t_min. **Owner (2026-12-07): it switches on automatically when a blend doesn't fit** (not a separate mode). Build it, then accept ADR-0013 | Found with the CLI (2026-12-07): `top test + modifier` at 0.16 mm layers is refused by the collision gate (moves 0.05 mm too low where blend layers are about 0.10 mm thick). See PLAN §S21 for the repro |

## Print quality (S22)

Fixed one at a time. Each is tracked in [test-prints/print-quality.md](test-prints/print-quality.md). All planned.

| ID | Feature | Phase / Stage | Notes |
|---|---|---|---|
| Q-01 | Top-edge lip and bumps at the ends of top-skin lines | 2.5 / S22 | |
| Q-02 | Elephant's foot (first-layer compensation) | 2.5 / S22 | |
| Q-03 | Seam bumps stacked on one corner (seam placement control) | 2.5 / S22 | Replaces the Phase 4 "Seam placement control" row for this defect |
| Q-04 | Stringing: the last line of the print, and at corners | 2.5 / S22 | |
| Q-05 | Fine vertical ripples (VFA) in curved bands only | 3 (end) | Owner (2026-12-06): close to good enough; tuned in the quality pass at the end of Phase 3 |
| Q-06 | A faint line where the curved band starts and ends | 2.5 / S22 | |
| Q-07 | The roof's low edge prints 0.12 mm high | 2.5 / S22 | Measured 2026-12-06 ([S18 results](test-prints/s18-roof-and-pillar.md)). Still +0.12 mm on the reprint (4.25 against 4.13), so not the corner blob. Hypotheses and checks in the tracker |
| Q-08 | Pressure advance and the flow / pressure calibration toggle | 2.5 / S22 | A switch beside Slice plate / Export G-code that keeps or drops Bambu's flow-dynamics calibration block in the start G-code (trimmed out today, so prints use the K the printer last stored). Bambu gates the block with `M1002 judge_flag extrude_cali_flag`; for exported files it would have to run unconditionally when on. Verify on a test print |
| - | Flat top layer, for **every top surface, whatever the blend mode** | 2.5 / S22 | Not only Continue to top. Removes one layer height from the top of the curved stack, then prints one flat layer on top at the right extrusion height, for a flat, accurate top (quality and fit) |
| - | Small fixes from the MVP review | 2.5 / S23 | Review items 9–14 of the MVP review, plus removing the unused `BlendedField` |

## Interlocking walls (Phase 3, after Phase 4)

| Feature | Phase / Stage | Notes |
|---|---|---|
| Wall-zone field modulation | 3 | Offsets the layer field inside a band near the surface; band width = wall thickness, configurable |
| Pattern: per-perimeter square wave (staggered beads) | 3 | Read the patent claims before distributing (PLAN §8) |
| Patterns: sine, zig-zag, wavy non-planar walls | 3 | |
| User-defined modulation pattern | 3 | |
| Quality-tuning pass, including the ripples (Q-05) | 3 (end) | |
| Close the open hardening items (SEC-030, 032, 033, 036) | 3 (end) | Bounded mesh slicing, G-code reader caps, template-engine depth limits, dev-model loading. IDs refer to the maintainers' security register (see [SECURITY.md](../SECURITY.md)) |

## Toolhead, collision and simulation

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ Toolhead model + clearance cone | 1 / S6 | Measured 12° relief angle, 0.5° margin. The CAD head is graphics only. Done 2026-12-05 (`1463e6b`, `d73703a`). Preview draws the cone and head at the Show-up-to point; head preloaded at start-up (`63a48a0`). A full accurate head model is on the owner's to-do list |
| ✅ Maximum layer slope derived from clearance | 1 / S6 | 11.5° on the A1 mini. Done 2026-12-05 (`1463e6b`) |
| ✅ Heightfield toolhead collision | 1 / S10 | `sim.heightfield` plus `sim.collision`: each layer's moves against the cone-dilated map of earlier layers; also the slope limit and gantry height. Done 2026-12-05 (`37cacfe`; fixes `35362f4`, `dc0ce89`). Export blocked on a hit (`95011df`); red marks in Preview (`49bce52`) |
| ✅ Collision markers in Preview | 1 / S10 | Red marks and a note on the info card. Done 2026-12-05 (`49bce52`). Heatmaps are Phase 4 |
| ✅ G-code reader (simulate any G-code, including Orca's) | 1 / S9 | Round-trip testing + reference oracle. Done 2026-12-05 (`eb8bc85`, `post/reader.py`): our files read back move for move with identical material, plus a golden file for the cube. Known limit: one `LAYER_HEIGHT` per layer, so varying-thickness layers need per-move heights later |
| ✅ Bed bounds, keep-out zones, Z max | 1 / S10 | `check_toolpath`: X/Y on the bed, Z from 0 to the build height, keep-out boxes (checked along each move, non-finite values refused), bad widths and feeds. `capped_feeds` limits each axis's speed. Done 2026-12-05 (`08d69ae`); along-move check 2026-12-06 (`9bcdf13`) |
| ✅ Block export on hard violations | 1 / S10 | `generate_gcode` raises `PostError` with a summary when the safety check fails. The gate ignores clearance cones that are only assumed, so those printers export flat layers only. Done 2026-12-05 (`08d69ae`, `95011df`); `7690fe7` 2026-12-06 |
| ✅ Machine-limit checks | 2 / S20 | Export refuses settings over the machine's limits. Done 2026-12-06 (`ba79ad3`) |
| Playback by sequence / time, shader scrub, no layer slider | 1 / S8 | **Partly built.** Built: a "Show up to" slider scrubs by print order using a draw range (no re-upload; `852d8fd`), the mouse wheel and Up/Down step a layer, Ctrl+wheel and Left/Right step a move (`722d9f6`). Missing: toolhead animation, time scrubbing and playback. **Owner (2026-12-07):** a Play button in Preview that runs through the G-code at a selectable 0.5×, 1×, 1.5×, 2× or 4× speed, driven by print **time** along the move sequence. It must never depend on layers, which non-planar printing can make meaningless. Wishlist, after the current Preview work |
| Time estimate | 1 / S8 (basic), 4 (acceleration model) | **Basic version built:** `post.bambu.estimate_print` gives the moves' time (axis caps and small-layer slow-down, no start/end G-code, no acceleration), the same numbers as the G-code header, shown in the viewport's estimate box (2026-12-07). Still to do: an acceleration model and the start/end G-code time |
| Full 3D collision (BVH / SDF) for varying tool orientation | 7 | |
| Material removal simulation | 6 | For subtractive tools |

## Visualization (custom shaders)

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ Persistent FPS / GPU overlay in a viewport corner | 1 / S4 | Drawn by pygfx (no widgets over the canvas, ADR-0003). Done 2026-12-05 (`7d89069`) |
| ✅ Preview toolpath view | 1 / S8 | Slice plate, colour lines, "Show up to" slider. Done 2026-12-05 (`852d8fd`). Owner checked 2026-12-05 |
| ✅ True bead width in the Feature view | 2 / S20 | Each bead is a shaded 3D strip at 85 % of its width and height, with smooth joins and rounded ends; above 600,000 segments it falls back to flat lines at the bead width. Done 2026-12-06 (`9a5fdac`, `f0bbbc1`, `fc2fe08`) |
| ✅ Colour by bead height or flow in Preview | 2 / S17 | A **Color** dropdown (feature, bead height, flow) on the viridis ramp; the colours match the prints. Done 2026-12-05 (`9536bc0`). Speed colouring and legends missing, so "Color by speed" stays open |
| ✅ Mouse wheel scrubs layers | 2 / S20 | Done 2026-12-06 (`722d9f6`) |
| Sequence playhead (draw range / shader cutoff) | 1 / S8 | **Partly built:** `Viewport.show_up_to` sets the draw range. Shader cutoff and animation not built |
| Color by speed, with legends | 1 / S8 (basic), 4 (polished) | Not built. Colour by feature, bead height and flow are done (above) |
| "Show up to" clip by layer-field level (up-arrow slider, not "Z") | 1 / S8 | Partly built: the slider cuts by print order. The cut following curved layers, flat section planes and boxes come in phase 4 |
| Extrusions drawn as lit tubes/ribbons (impostor shaders) | 4 | Shaded 3D strips exist (above); true impostor shaders not built |
| Ambient occlusion + edge outlines for depth readability | 4 | |
| Toolhead ghosting and swept-volume preview | 4 | |
| Time-since-deposition / thermal visualization | 4 | Research |
| Centroid of the printed part in Preview | Future (reach) | Owner (2026-12-12): compute and show the centroid of what will actually be printed, from the slicer output. Cheap from the toolpath IR: each extrusion's volume (width × height × length, the same numbers as E) times its midpoint, summed and divided by the total, in one vectorized pass; infill and supports counted or excluded separately |

## Output and machines

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ A1 mini printer profile | 1 / S4–S9 | Machine config (S4), A1 mini presets, trimmed start/end/layer-change templates (S9). Done 2026-12-05 (`706927b`, `a760fc8`) |
| ✅ Bambu G-code post-processor + start/end templates | 1 / S9 | Bambu's A1 mini templates, used under AGPL and logged in `THIRD_PARTY.md`. `post.template` renders them (no `eval`; `12f4d51`); `post.bambu` derives E, retraction, fan and layer blocks (`ff6798b`). Done 2026-12-05. Printed on hardware 2026-12-05 (S11 cube, S15 ramps, S17 pieces) |
| ✅ Plain `.gcode` export | 1 / S9 | **The MVP deliverable.** Print via SD card or Bambu Studio. Export G-code (Ctrl+E) writes it atomically (`0e236e9`). The owner opened an exported file in Bambu Studio 2026-12-05 and printed the 10 mm cube from SD (S11 success) |
| ✅ Air-print test export | 1 / S11 | `ccba4af`, `17bbbf8` 2026-12-05. Never run on hardware (the normal file was printed first) |
| ✅ Export the plate's models as one STEP or STL file | 4 | Owner (2026-12-30). In the Export menu, no slicing needed; parts are placed as on the bed. STL has the triangles. STEP has the exact CAD shapes: the parts' files are opened again in the contained worker; a part from a mesh file is left out and named. Done 2026-12-30 |
| ✅ End-of-print tune, per machine | 2 / S20 | Bambu `M1006`, wrapped so the A1 mini plays it; off for the P1S until a print confirms. Done 2026-12-06 (`a39fe93`, `14751ae`, `ba79ad3`) |
| ✅ No G-code injection through names written into comments | 2 / S20 | Done 2026-12-06 (`83d83a4`) |
| ✅ Bambu P1S profile | 5 (early) | Bambu's values (250 mm tall per the profile), trimmed start/end G-code, keep-outs for the load line and front-left exclusion drawn on the bed. The clearance cone was assumed at first; it has been measured since 2026-12-12 and the head has been modelled since 2026-12-25 (see Printers). Done 2026-12-06 (`62f834a`, `7690fe7`). Non-planar export came with the measurement |
| ✅ Local test-model runner | 2 / S20 | a local model runner script slices every model in a local model folder (gitignored), reports slice, gate and G-code times; `--profile` for cProfile. 9 of 11 pass; the large test part and the large mesh are bigger than the bed and are correctly refused. Done 2026-12-06 (`a85cbe7`) |
| ✅ Command-line slicing (`anticline slice project.anticline -o out.gcode`) | 2.5 (first) | Owner (2026-12-06): build it first. Same open, slice, gate and export path as the app (`anticline.pipeline`); `--machine`, `--plate-type`, `--set KEY=VALUE`, `--builtin-only`, `--json`. Done 2026-12-07 (`97be189`, `060a46b`, `92dd479`). Owner follow-up (2026-12-07): `-h` / `--help` / `-help` with an ASCII logo, descriptive options and worked examples; `--list-settings`; piping with `-` for a project on stdin and `-o -` for G-code on stdout (`feat/cli-help`). Security review: SEC-039 fixed, SEC-040 and SEC-041 accepted |
| Slicing time budgets (PLAN §6.3) | After Phase 4 | Owner (2026-12-06): after the whole slicing engine is built. Planar Benchy is well inside its 10 s budget |

## Printers (open)

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ P1S non-planar export | 2026-12-12 | Owner measured the relief by direction: 6° right, 16° left, 7° front, 22° back. The round cone uses the worst (6°), so curved layers are limited to about 5.5°; the gate now trusts it (`measured: true`). Cone start radius 0.75 mm (owner measured the tip flat, 1.5 mm across, 2026-12-25). A directional (non-round) cone would allow far more toward the back and left: an ADR when it matters |
| ✅ Print-head shapes in the collision check and Preview (P1S, H2D) | 2026-12-25 | Owner request. Fitted to the owner's photos ([head shapes](machine/head-shapes.md), ADR-0023). Tested as well as the clearance cone, never instead of it. On the P1S it adds the right fan duct's front corner (about 4.2°, below the 6° cone) |
| ✅ Realistic P1S and H2D print heads in Preview | 2026-12-25 | Owner request. Coloured, half see-through models built from the owner's photos; graphics only, the collision check keeps its own shapes (ADR-0024) |
| H2D machine profile | Slice and preview built 2026-12-25 | Right nozzle, flat layers only, **no export**: needs tested start and end G-code and a measured relief angle. The left nozzle prints 5 mm lower and clears more, so it suits curved layers better. Dual nozzle in Phase 6 |
| Printer profile library (UNTESTED until measured) | Beta | Owner (2026-12-15): the Bambu line-up, Prusa post-MK3, current Snapmaker, Creality's Vanguard flagship and the Qidi range. Machine values from vendor/Orca profiles (numbers only), marked **UNTESTED** in the printer list until someone measures the nozzle clearance; research in `docs/research/printer-profiles.md` (in progress) |
| "UNTESTED printer" measurement guide | Beta | Owner (2026-12-15): selecting an UNTESTED printer shows a popup that explains how to measure the nozzle clearance (relief angle per direction, tip flat radius, tip to heater block and gantry) and where to enter it in the printer settings; non-planar export stays blocked until then |
| ✅ Confetti on the first non-planar slice (easter egg) | Beta | Owner (2026-12-19): once per install, when a slice with an anchor finishes; drawn in the viewport overlay (ADR-0003), skipped when Windows animations are off; remembered in the preferences. Built 2026-12-19 |
| "Under development" labels in the UI | Beta | Owner (2026-12-15): label features still in development (e.g. fin supports, trees on anchored parts, mouse ears) so testers know what is experimental |
| Other Bambu printer profiles | 5 | |
| Qidi Plus 4 (Klipper post-processor) | 5, pulled forward (owner, 2026-12-11) | Remote control proven on 2026-12-11 (Moonraker: state, camera snapshot, G28; [qidi-plus4.md](research/qidi-plus4.md)). Next: a `qidi_plus4` machine config and a Klipper post-processor calling `PRINT_START BED= HOTEND= CHAMBER=`/`PRINT_END`, with `M900` for pressure advance; clearance cone assumed until the owner measures the hotend. Security first: SEC-044 |
| `.gcode.3mf` export | 5 | Best-effort: take a 3mf that Studio exported for a trivial A1 mini plate and swap in our G-code and its MD5; verify on hardware. Not built |
| Send to printer (Bambu LAN / Connect, Moonraker) | 5 | |
| ✅ Printers page: the printer's own web interface (Fluidd or Mainsail on Klipper) in the Printers tab | 5 (early) | Owner (2026-12-19, 2026-12-29). Built 2026-12-29 on Microsoft Edge WebView2 ([ADR-0029](adr/0029-printer-page-in-the-app.md)). The address is entered in the tab or in the printer settings and stays in the user's preferences. Windows only |
| Status and camera of Bambu Lab printers in the Printers tab | 5 | They have no web page. Over the local network, status (MQTT) and camera need the printer's access code, which goes in the OS credential store; control also needs LAN-only and Developer Mode on newer firmware |
| Print monitoring | 5 | |

## Modifiers and UX (open)

| Feature | Phase / Stage | Notes |
|---|---|---|
| Modifier boundary wall | 4 | **Not built.** Wishlist only (owner, 2026-12-06; the commits `649fe9c` and `6307b17` are docs). A toggle on an infill modifier that prints one wall along the boundary between its infill and the surrounding infill, so regions with different density, pattern or direction are closed off instead of ending in loose line ends. Repro: `3d_models/discontinous_infill_modifier_test.anticline` |
| Per-object setting overrides | 4 | **Not built** (owner, 2026-12-06). Only the modifier's infill and wall-count overrides exist |
| Orca/Bambu-style modifier settings | Later | A panel listing every setting, where you pick which ones the modifier overrides. Toggled against the simple panel by a persistent app setting |
| Select and group parts in the Objects menu | Later | Group parts that affect each other (modifiers with their parts). Shift multi-select exists; persistent groups do not |
| ✅ Generated anchor surfaces: tilted plane, wave, dome, barrel, saddle, ripple ([ADR-0021](adr/0021-generated-anchor-surfaces.md)) | 4 | Owner (2026-12-19): newcomers have no anchor surface for a downloaded model. Plate toolbar **Add surface**: fitted over the selected part (footprint plus 5 mm, mid-height), slope kept under the printer's limit; shape fields and the steepest slope in the selection card; saved in projects as shapes (schema 2), editable after reopening; **Export STEP** writes a smooth B-spline face. Built 2026-12-19 |
| Primitive creator (solids) | 4 (first) | Owner (2026-12-06): start Phase 4 with it; quick, and it helps testing. Anchor surfaces came first (row above). Boxes, cylinders and similar shapes for modifiers and parts, without a STEP file |
| ✅ Time and volume estimates shown in the viewport | 2.5 (second) | Owner (2026-12-06): a box at the top right of the viewport. After a slice, Preview shows a bordered box: print time, filament weight and length, and volume, from `estimate_print`, so they match the exported file's header. Time counts the moves only (no heat-up or levelling). Done 2026-12-07 (`2c40f4b`, `828e70b`) |
| Settings panel stays visible while the main window is resized | After the MVP | Owner hands-on 2026-12-05: resizing the window makes the floating panel disappear. Low priority |

## Balancing parts that spin

Owner (2026-12-30): parts such as spinning weapons of small combat robots have to be balanced. Design agreed the same day, see [PLAN](PLAN.md) and [ADR-0030](adr/0030-balancing-parts-that-spin.md).

| Feature | Phase / stage | Notes |
|---|---|---|
| ✅ Center of mass of each part and of the whole plate in Preview | 4 | `anticline.balance.mass`: worked out from the printed lines, so walls and infill count as they are printed; brim and support don't. **Center of mass** in the Preview bar shows the marks (the whole plate's is blue), the card lists position and weight. Checked against a separate reading of the G-code: the same to 0.001 mm. Done 2026-12-30 |
| ✅ Axis from a cylindrical face | 4 | Click a round hole or a round outside face in the Balance view. Fitted to the triangles, so it works for STEP and STL (`anticline.balance.axis`). Done 2026-12-30 |
| ✅ Right-click menu in Prepare | 4 | On a part: lay this face flat, mark it as an anchor, drop to plate, copy, duplicate, delete. On the bed: paste, select all, import, plates. A right-click selects the part, unless it is one of several selected ones. Done 2026-12-30 |
| ✅ **Balance…** in the right-click menu, in a view of its own | 4 | Only that part is shown, with its axis and center of mass. Weight, offset and wobble before and after, and the loads on the axle at a speed you type in (`anticline.balance.spin`). Keeping the result is one step to undo. Done 2026-12-30 |
| ✅ Balance with the width of the infill lines | 4 | Add weight, take weight away, both, or aim for a weight. Works with every infill pattern, support and modifiers. The lines belong to the part: they turn with it, copies share them, and the project file keeps them. Slicing warns when something they depend on has changed. **Calculated only: no print has confirmed it yet.** Done 2026-12-30 |
| Balance with split and merged cubes, or extra walls | 4 | For what line width can't reach. Order agreed with the owner: split cubes next, then extra walls on part of the outline, later and as an option |
| Balance by moving a loose hub inside a part | 4 | The overlap is cut from one of the two. No limit on the distance, which is shown |
| Other ways to set the axis | 4 | Dragged with the gizmo, two points, a face and a point, a face's normal at its center, where two anchor planes meet |
| Validation print with a known imbalance | 4 | Before anyone relies on the numbers |

## Phase 4 items still open

Partial anchors (lateral blending), the discontinuous start mode, sharp discontinuities and conical fields are listed under Non-planar (the core).

## Multi-tool, multi-process, multi-axis, integration (reach goals)

| Feature | Phase / Stage | Notes |
|---|---|---|
| Tool changes | 6 | `tool_id` is already in the IR |
| Multiple toolheads with different geometry | 6 | One clearance map per tool |
| Subtractive toolpaths | 6 | Drop-cutter / OpenCAMLib-style |
| Laser / galvo | 6 | |
| Camera toolhead + vision alignment | 6 | |
| 4 / 5-axis kinematics | 7 | `tool_axis` is already in the IR |
| Parallel mechanisms (e.g. tripteron) | 7 | |
| 6+-axis robot arms | 7 | |

## API

| Feature | Phase / Stage | Notes |
|---|---|---|
| Headless core usable as a Python library | 1 / S7 onward | The UI calls the same API (PLAN §4.1). Partly true since 2026-12-05: `slice_plate` and `generate_gcode` run without Qt (enforced by `tests/test_package.py`). No documented public API yet, so the row stays open |
| Documented, versioned public Python API | 5 | Semantic versioning, API reference docs |
| Plugin API (custom fields, infill patterns, post-processors) | 5 | |
| Vendor SDK bindings via ctypes (toolhead manufacturers) | 6 | ADR-0001 |

## Distribution and engineering

| Feature | Phase / Stage | Notes |
|---|---|---|
| ✅ `uv` project with `.venv`, Python 3.13 | 0 / S1 | `d331f33` 2026-12-05 |
| ✅ Windows exe (PyInstaller), coworker build | 0 / S1 (check), S25 (2026-12-12) | `uv run pyinstaller packaging/anticline.spec --noconfirm --distpath out/dist --workpath out/build`: onedir, windowed, about 390 MB; starts with an empty plate; file imports run in the exe's own contained worker mode (SEC-046). Ships with [quickstart.md](quickstart.md). Unsigned; installer and signing are Phase 5 |
| ✅ Windows installer (Inno Setup) and release workflow | 5 (beta) | Owner (2026-12-20). `packaging/anticline.iss`: per-user by default (all users optional), Start menu, optional desktop shortcut, `.anticline` association, uninstaller, in-place upgrades (fixed AppId). `.github/workflows/release.yml` builds the app, installer, zip and SHA-256 files on a `v*` tag (actions pinned by SHA, Inno Setup hash-checked). App icon from `packaging/make_icon.py`. Projects open from the command line (double-click). Built 2026-12-20 |
| Code signing (Azure Artifact Signing) | 5 (beta) | Owner (2026-12-20): Basic tier; identity validation by the owner first (1 to 30 business days), then CI signs every exe/dll/pyd and the installer via OIDC. Research: [installer-and-signing.md](research/installer-and-signing.md) |
| Command-line slicer as an optional install | 5 (release stage) | Owner (2026-12-07): `anticline slice` installable on its own as an optional module, for example without the UI dependencies (PySide6, pygfx). It is already headless (`anticline.cli` imports no UI library) |
| ✅ Test harness, pre-commit, benchmarks | 0 / S2 | |
| ✅ Docs standards, class diagram, ADRs, agent definitions | 0 / S3 | |
| Rust kernels for profiled hotspots | After the MVP, TBD | Planned for S20; only where profiling justifies them. Python speed-ups were enough so far |
