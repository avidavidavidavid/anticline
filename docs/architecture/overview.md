# Architecture overview

**Purpose:** what exists in the codebase *now*, what each part is responsible for, and the rules for how parts depend on each other. The target design and its reasoning are in [PLAN §4](../PLAN.md). Types are in the [class diagram](class-diagram.md). Update this file in the same commit series as any structural change.

## Current state (2026-12-08)
| Path | Status | Responsibility |
|---|---|---|
| `src/anticline/__init__.py` | Implemented | Package root, `__version__`, conventions docstring |
| `src/anticline/core/` | Implemented | `jsonfile`: safe JSON read/decode/write for every user-editable file (bounded, depth-safe, atomic); `paths`: per-user folder; `session_dir`: per-run scratch folder with a lock file and a stale-folder sweep (SEC-020); `debuglog`: the per-run debug log behind Report bug (SEC-025) |
| `src/anticline/machine/` | Implemented | ADR-0008 schemas (`config`), loaders and cross-field validation (`configfile`), `clearance` (the measured toolhead cone; 11.5° slope limit on the A1 mini), `headshape` (measured head parts as meshes and boxes, ADR-0023), built-in A1 mini, P1S, Qidi Plus 4 and H2D (preview only) configs (`builtin/`). Built-in printers are rewritten into the user's folder at start-up; edits are kept as a user copy (`81c3f30`) |
| `src/anticline/io/` | Implemented | `importer` (the only path for user files: contained worker, validated output), `import_worker` (child: OCCT for STEP/IGES/BREP, trimesh for STL/OBJ/3MF, `.npy` + manifest out), `worker_process` (isolated interpreter, Job Object memory cap and tree kill, bounded stderr, timeout), `model_export` (a plate's parts as one STEP or STL file) with its child `export_worker` (places the original CAD shapes), `step_mesh` (B-rep reading, body split, tessellation with face ids), `project_file` (the `.anticline` zip: strict `ProjectDoc`, bounded and hash-checked reading, atomic writing; [ADR-0009](../adr/0009-project-file-format.md)), `project_codec` (`save_project_file` / `open_project_file`: `Project` to and from the file; opening re-imports the embedded sources through the worker) |
| `src/anticline/model/` | Implemented | `transform` (ADR-0004 placement), `body` (mesh + face ids + role + transform), `placement` (drop, centre, rotate, scale, lay flat), `project` (Plate, Project with its active plate, History for undo/redo), `plate_layout` (the plates side by side, and which one a part is over, [ADR-0027](../adr/0027-several-build-plates.md)), `anchors` (anchor faces and triangles, S12), `overhangs` (the 45° rule, S13), `balance` (a part's axis and infill widths, ADR-0030) |
| `src/anticline/settings/` | Implemented | Setting definitions, built-in catalog with Bambu A1 mini / Generic PLA defaults, preset layering and validation, preset JSON files; `library` (built-in + user presets), `session` (selected presets + unsaved edits), `prefs` (pins, Advanced, selected presets in prefs.json) |
| `src/anticline/slicing/` | Implemented | `field` (`Layer`, `LayerField` protocol, `PlanarField`); `geometry` (`Solid` and `Region`: typed adapter over `manifold3d`); `paths` (island walls, scanline fill, ordering); `planner` (`slice_plate`, `SliceSettings`, `SliceResult`, `SliceError`: layers → sections → islands → one `Toolpath`); `surface` (`AnchorSurface`: exact anchor heights); `blend` (`size_blend`, `BlendSurface`, `BlendedField`: flat → anchor, ADR-0010); `stack` (a part's layer stack with any number of anchors and per-anchor modes, S16); `anchor_clip` (anchor coverage and validity, S13); `lift` (lift XY paths onto a layer with a per-vertex bead height, S15); `extension` (continue an anchor across the part it shapes, ADR-0011); `waves` (wave rings from a supported edge, ADR-0014); `overhang` (the shared footprint-difference test); `supports` (bed-only grid columns and interface, ADR-0015); `tree` (merging branch skeletons, ADR-0017); `widths` (infill lines that get wider and narrower, ADR-0030); `support_clash` (supports that would run into a part beside them); `travels` (travels go over other parts that stand higher) |
| `src/anticline/toolpath/` | Implemented | `ir` (`Feature`, `Toolpath` struct-of-arrays, `ToolpathBuilder`, `bead_area`; row conventions in the module docstring), `safety` (`check_toolpath`: bed, build height, keep-outs, bad values; `capped_feeds`: per-axis speed cap; `SafetyReport`, `Violation`), `flow` (bead height and flow at every extrusion vertex, S17) |
| `src/anticline/sim/` | Implemented | `heightfield` (the deposited-material map H), `collision` (`check_print`, `machine_cone`: cone against earlier layers, slope limit and gantry height, S10) |
| `src/anticline/balance/` | In progress | `mass`: volume and center of mass of every move, which part it belongs to, and each part's total; `axis`: the axis, radius and extent of the cylindrical face at a triangle; `spin`: offset and wobble of a part about an axis; `widths`: the line widths that balance a part (linear programs); `solver`: runs SciPy's solver on one lasting thread, since it hangs or crashes when the threads that call it end; `part`: slices a part alone, balances and measures it, and tells whether a balance is out of date. [ADR-0030](../adr/0030-balancing-parts-that-spin.md) |
| `src/anticline/post/` | Implemented | `template` (`render`, `evaluate`, `format_value`, `TemplateError`: the Bambu/Prusa placeholder language, hand-written, no `eval`), `bambu` (`generate_gcode` with the safety gate, feed caps, derived E, retraction, layers and fan; `estimate_print` for time and filament without writing G-code; `write_gcode_file`; `PostError`), `reader` (`read_gcode`, `read_gcode_file`: G-code back to a `Toolpath`), `tune` (the per-machine end-of-print tune), `builtin/bambu_a1_mini/` (trimmed `start`/`end`/`layer_change` templates, and `reference/` with Bambu's longer originals; the code does not load them) |
| `src/anticline/pipeline.py` | Implemented (S20, `97be189`) | The one plate-to-G-code path shared by the app and the CLI: `machine_limits` (slope limit, bed, t_min), `slice_and_check` (`slice_plate` + `check_print`), `export_gcode_file` (`generate_gcode` + atomic write), `plate_gcode_path` (the file name of each plate) |
| `src/anticline/cli.py` | Implemented (2.5, `92dd479`, `2aff09d`) | `anticline slice`: project file to G-code without the UI, with `--plate N` / `--all-plates`, `--machine`, `--plate-type`, `--set KEY=VALUE`, `--builtin-only`, `--json`, `--list-settings`, stdin/stdout piping and help with worked examples |
| `src/anticline/updates.py` | Implemented | The app's own network client: asks GitHub's list of releases for the newest version ([ADR-0028](../adr/0028-check-for-updates.md)); `ui.update_ui` decides when and shows the strip |
| `src/anticline/ui/printer_page.py`, `ui/web_view.py` | Implemented | The Printers tab ([ADR-0029](../adr/0029-printer-page-in-the-app.md)): the printer's own web page on Microsoft Edge WebView2, kept on the printer's address. `settings/printer_address.py` checks and stores the address |
| `testprints.py` | Implemented | Dev runners: slice every model in a local model folder and report timings; write the staged test prints (S15/S17/S24) |
| `src/anticline/ui/` | Implemented | `app` entry point (`uv run anticline`), `window` (workspaces, project New/Open/Save, Slice, Preview, Export), `topbar`, `panel` (floating panel; `PanelTracker` shows the floating windows of the active workspace only), `viewport` (the only pygfx/wgpu user: plates, camera, toolhead, toolpath segments, `set_preview`, `show_up_to`, estimate box), `toolhead`, `head_look` (the realistic P1S and H2D models in `assets/heads/`, graphics only, ADR-0024; built by `tools/head_models/`), `layer_slider`, `maximized` (the window size, and a repair if Windows maximizes it wrongly), `theme`, `startup`, `settings_view`, `presets_ui`, `placement_view`, `widgets`, `icons`, `assets`, `bug_report`, `notice_bar`, `context_menu` (the right-click menu), `update_ui` |
| `tests/` | Implemented | Mirrors `src/anticline/`; offscreen Qt, Hypothesis profiles, model fixtures, and the architecture test (`tests/test_package.py`) |
| `spikes/viewport/` | Throwaway | S1 pygfx/PySide6 risk check (reference only, never imported) |

## Planned packages (PLAN §4.5)
Every package in the PLAN §4.5 layout exists except `anticline.native` (Rust kernels), which waits on profiling that proves a hotspot. What is left is features inside existing packages: see [FEATURES](../FEATURES.md) and the Phase 4 rows in [PLAN §5](../PLAN.md#5-stage-plan-mvp).

## The pipeline as it runs today
For a node-by-node walk-through (slicing, supports, safety gate, post-processing) see [slicing-pipeline](slicing-pipeline.md).

The headless path is `anticline.pipeline`: the UI and `anticline slice` call the same functions, so a file sliced on the command line matches the one the app exports.

```mermaid
flowchart TD
    plate[Plate + MachineConfig] --> limits[machine_limits<br/>slope limit, bed, t_min]
    limits --> slice[slice_plate<br/>LayerField, regions, paths, lift]
    slice --> tp[Toolpath]
    tp --> preview[Preview<br/>toolpath_segments, show_up_to]
    tp --> check[check_print<br/>bed, keep-outs, collision]
    check -->|ok| gen[generate_gcode<br/>+ GcodeTemplates via render]
    check -->|violations| blocked[export blocked]
    gen --> file[.gcode file<br/>write_gcode_file]
    gen --> estimate[estimate_print<br/>time and filament]
    file --> reader[read_gcode]
    reader --> tp2[Toolpath again<br/>round trip]
```

- `machine_limits` takes the slope limit from the toolhead cone, the bed bounds and the printer's minimum layer height (t_min = max(printer minimum, r·h), PLAN §2.1).
- `slice_plate` lays out layers with a `LayerField` (`PlanarField`, or a `BlendedField`/stack for anchored parts), cuts each layer, plans walls and fill per island and joins everything into one `Toolpath`. Curved layers are cut along their middle surface and lifted with a per-vertex bead height (ADR-0010).
- `check_print` is the S10 gate: bed bounds, keep-outs, heightfield toolhead collision, slope limit and gantry height. A printer whose cone isn't measured may only export flat layers. A head with a measured shape (P1S) is tested part by part as well as with the cone (ADR-0023).
- `generate_gcode` runs the safety gate itself, so no caller can skip it. It derives E, adds retraction, fan and layer blocks and renders the templates. Bambu's start G-code turns the soft endstops off, so this check is the only guard.
- `estimate_print` gives the same time and filament numbers without writing G-code; the viewport box shows them.
- The reader goes the other way: G-code to `Toolpath` plus per-move filament, for round-trip checks and for reading other slicers' files.

### Known gaps (2026-12-08)
- **Output:** plain `.gcode` only. No `.gcode.3mf`, send-to-printer or print monitoring.
- **Preview:** draw-range scrubbing exists. Missing: playback/toolhead animation, time scrubbing, colour by speed and legends. Layer-field visualisation (iso-surface preview, thickness heatmap on the part) is Phase 4.
- **Slicing:** grid and tree supports exist for flat series (bed-only, interface stubbed, ADR-0015/0017); thin-wall and non-planar supports, partial anchors, discontinuous start, sharp discontinuities and volumetric/conical fields are not built.
- **Roles and UX:** the keep-out role is a stub in the UI; per-object setting overrides and the modifier boundary wall are open.
- **Printers:** The H2D profile is slice and preview only (no start and end G-code yet, clearance not measured); other profiles are planned.
- **Print quality:** the S22 items are tracked in [print-quality.md](../test-prints/print-quality.md).

## Dependency rules
```mermaid
flowchart LR
    ui[anticline.ui] --> core[headless core:\nsettings, model, io, machine,\nslicing, toolpath, sim, post, core]
    core --> libs[numpy, scipy, OCP,\ntrimesh, manifold3d, msgspec]
    ui --> gui[PySide6, pygfx,\nwgpu, rendercanvas]
```
- One direction only: `ui` → core → libraries. The core never imports `ui` or the GUI libraries. `tests/test_package.py` enforces this.
- The core is the Python API. The CLI (`anticline.cli`) and a later public API are thin layers over it.
- Between pipeline stages, data is immutable (frozen dataclasses / msgspec Structs holding numpy arrays).

## History
Refreshed 2026-12-08. The previous version was last updated in `f44d863` (2026-12-05, S7–S10-lite); the code it describes changed a lot since. Milestones that made the old text stale: heightfield collision `37cacfe`, blend sizing `c830b8e`, stacked anchors and per-anchor modes `474078d`, extended anchors `ce1974f`, continue modes `3b12c5d`, the shared pipeline `97be189`, the CLI `92dd479`/`2aff09d`, the print estimate `2c40f4b`/`828e70b`. `git log -- docs/architecture/overview.md` lists this file's own commits; the hashes above are code commits.
