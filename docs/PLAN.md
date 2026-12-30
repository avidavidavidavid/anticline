# Anticline: Project Plan

**Status:** v0.3, 2026-12-19. **Phase: beta** (version 0.1.0b1). The repository went public on GitHub on 2026-12-19.
- **Done:** the non-planar MVP (S0–S21, closed 2026-12-06), the CLI, viewport estimates, wave overhangs, grid and tree supports cut by the layer field (ADR-0019), fin supports v1 (in development), brim, the Qidi Plus 4 and P1S profiles, and the Windows build (S25). The stage-by-stage log is in [§5](#5-stage-plan-mvp).
- **Now:** fix the wave overhang on gently sloped undersides ([Q-12](test-prints/print-quality.md#q-12-a1-mini-fin-coupons-parts-knocked-loose-on-the-sloped-overhang)), then the beta list in [FEATURES.md](FEATURES.md): "under development" labels, the printer profile library (UNTESTED, with a measurement guide), a Marlin 2 dialect, and the wedge (layers that start inside the part).
- **Print quality** is tracked issue by issue in [print-quality.md](test-prints/print-quality.md).
- Items marked **[DECIDE]** need a maintainer decision before the stage that depends on them. "The owner" in these docs means the project maintainer.

---

## 1. What we are building

A desktop slicer for 3-axis FFF printers first (Bambu Lab A1 mini as the prototype target, then the rest of the Bambu lineup and the Qidi Plus 4). Later it extends to multi-tool, subtractive, and multi-axis machines. What sets it apart:

1. **Non-planar blending.** The user defines *anchor surfaces*, such as a sloped roof or a curved section in the middle of a part. The slicer builds layers that change gradually from flat to the anchor's shape, so the anchor is printed as a continuous "flat" top surface with no stair-stepping.
2. **Toolhead-aware.** The real toolhead geometry limits how steep a layer can be and drives collision checks.
3. **Continuous process simulation.** It plays back the toolpath like Fusion's G-code simulation, with machine collisions shown. Layers are metadata only. Nothing in the pipeline depends on discrete flat layers.
4. **B-rep native import.** STEP, IGES and BREP are read through OpenCascade, plus STL, 3MF and OBJ.
5. **Fast and light.** Vectorized numerics, GPU-driven preview, and native kernels where profiling shows they are needed.

---

## 2. The core idea: layers are level sets of a field

Every layer is an **iso-surface of a scalar field L(x, y, z)**:

| Slicing mode | Field | Layer k |
|---|---|---|
| Planar (classic) | L = z | the plane z = z_k |
| Blended non-planar (MVP) | L interpolates between anchor surfaces | the surface S_k(x, y) |
| Volumetric (post-MVP) | L solved over the part volume (Laplace/biharmonic, or deform-slice-undeform) | general iso-surface |

**Convention set in Stage 7 and kept for the life of the project:** every downstream step (region classification, walls, infill, flow, ordering, simulation, collision) works on *a layer surface*. None of them assume it is flat. Planar slicing is just the simplest field. Non-planar support then slots in by swapping the field, not by rewriting the pipeline.

On a 3-axis printer, every layer surface must be a **height function** z = S_k(x, y) (it cannot fold back over itself). This keeps most of the math 2.5D and fast. It also means toolhead collision can be checked against a height map instead of full 3D geometry (see §4.4).

### 2.1 Worked example: the 5° roof test piece

From `3d_models/Sloped_roof_test_piece.STEP`: a 10 × 10 mm footprint. The model origin is at mid-height (z = −2.5), so it must be laid flat first. After lay-flat, the roof runs from **z = 4.125 mm** (low edge) to **z = 5.000 mm** (high edge), a **5.0°** slope. ΔT = 0.875 mm.

Interpolating between a flat plane z₀ and the roof T(x, y) over N layers gives:

```
S_k(x,y) = z0 + (k/N) · (T(x,y) − z0)          k = 0..N
t(x,y)   = (T(x,y) − z0) / N                     local layer thickness
slope(S_k) = (k/N) · slope(T)                    steepest at the roof itself
```

**Thickness rule (owner decision):** the layer height setting h is the **nominal, maximum** thickness. Layers only ever get *thinner* than h across the field, down to a minimum t_min = max(profile min layer height, r·h), with r = 0.6 by default. ArcLayer uses the same ratio; it gets tuned by test prints. So t_min ≤ t ≤ h everywhere, and z₀ lands on a planar layer boundary.

With h = 0.2 mm and r = 0.6 (t_min = 0.12 mm):
- N = **11** blend layers
- z₀ = **2.8 mm**, a planar boundary
- the roof's high edge builds at full 0.2 mm in every blend layer; everything else thins, down to **0.120 mm** at the low edge
- the final layer S₁₁ is the roof exactly, so the top skin is printed along the 5° surface.

General sizing: `N = ceil(ΔT / (h − t_min))`, then `z0 = T_max − N·h`. The highest anchor point stays at nominal thickness and the rest of the layer thins. Since t_min ≤ t ≤ h, the thickness ratio never exceeds 1/r (1.67 at r = 0.6).

**Toolpath consequence:** within a blend layer, thickness varies across the part. Lines that run **along the anchor's contour lines** (perpendicular to the slope) keep constant thickness and constant flow along each line. Lines that run up the slope need flow that changes along the line, which pressure advance handles poorly. Stage 14 has to decide this.

**Nozzle smear limit (estimate, to be measured):** the nozzle's flat tip face is horizontal. On a slope θ, the uphill edge of a tip of radius r_f sits r_f·tanθ below the surface. With r_f ≈ 0.5 mm: 5° → 0.04 mm (fine); 20° → 0.18 mm (a whole layer). A stock nozzle will probably top out around **10–15°** for good top surfaces, before the heater block or fan duct even come into play.

### 2.2 Second test: non-planar section in the middle of a pillar

Anchors stacked bottom to top: **build plate (flat) → internal surface body → pillar top (flat)**.

Test inputs:
- `3d_models/angled_surface.STEP`: a 5° plane, 20 × 20 mm
- `3d_models/wave_surface.STEP`: a B-spline wave, 20 × 20 mm, about ±3 mm of relief. It is probably too steep in places, which makes it a useful validation case.

**What happens above an anchor is a per-anchor setting:**

| Mode | Above the anchor |
|---|---|
| `blend_to_neutral` | Layers blend back to flat over a configurable height (sized with the §2.1 formula), then continue planar |
| `continue` | Layers keep the anchor's shape, stacked upward at nominal thickness, until the part top or the next anchor's blend zone |

`blend_to_neutral` gives two blend zones, flat → surface and surface → flat, each sized with the same formula. It proves the anchor stack works in both directions. `continue` needs two checks: that the stacked copies stay inside the part, and that wherever the part's top cuts through them it is treated as top skin. When another anchor sits above, the region between them always blends from one anchor to the next.

### 2.3 Beyond MVP: partial anchors (e.g. a Benchy roof)

When an anchor covers only part of a layer's footprint, the field also has to blend *sideways*. Candidates, in rising cost: 2D harmonic/biharmonic smoothing of a layer offset field on a grid (scipy sparse) → volumetric field on a tetrahedral mesh (S³/S4-style) → CurviSlicer-style optimization with toolhead constraints. The `LayerField` interface (§4.2) is designed so these can be swapped in.

---

## 3. Technology stack (Stage 1 recommendations)

### 3.1 Language: Python 3.13, with Rust kernels later where profiling shows they are needed

- **Why Python:** it's what you're comfortable with. The only mature open-source STEP/IGES kernel (OpenCascade) has solid Python bindings (`cadquery-ocp`), and algorithms iterate fastest there.
- **Why not pure Rust:** there is no mature Rust STEP/B-rep kernel, and iterating on research-grade algorithms is slower.
- **Hot paths:** start with vectorized numpy. Profile. Move proven hotspots (path ordering, simulation step, heightfield collision) into a **Rust extension via PyO3 + maturin**. Prefer this over numba: no JIT warm-up at app start (bad for responsiveness), and a compiled `.pyd` packages cleanly into the exe.
- **Why 3.13 specifically:** this machine's default `python` is 3.15.2, which is too new for the key binary wheels. `cadquery-ocp` 7.9.3.1 ships cp313 Windows wheels; cp314 exists only for the `-novtk` variant. 3.13.11 is already installed. Pin it with **`uv`**, which also creates and manages the project's `.venv` virtual environment. `uv` isn't installed on this machine yet, so installing it is the first step of S1.

### 3.2 Candidate packages

Every package passes the vetting checklist (§6.4) before it is added.

| Need | Recommended | License | Notes |
|---|---|---|---|
| Env + lockfile | `uv` | MIT/Apache-2.0 | Hash-pinned lockfile, pins Python 3.13 |
| STEP / IGES / BREP | `cadquery-ocp-novtk` (no VTK stack) | LGPL-2.1 + exception (OCCT) | Run imports in a **worker process**: malformed CAD can segfault OCCT |
| Higher-level B-rep helpers | `build123d` (optional) | Apache-2.0 | Only if it saves real code |
| Mesh IO + utilities | `trimesh` | MIT | STL/OBJ/3MF/PLY, ray casts, convex hulls |
| Robust booleans, plane sections, 2D offsets | `manifold3d` | Apache-2.0 | `CrossSection` wraps Clipper2: fast, robust offsets |
| Numerics | `numpy`, `scipy` | BSD | scipy.sparse for field solves |
| GUI | `PySide6-Essentials` | LGPL-3.0 | Official Qt binding. Essentials subset keeps the exe smaller |
| 3D viewport | **`pygfx`** (wgpu) | BSD-2 | Chosen from prior art (§3.3). Fallback: `QOpenGLWidget` + `moderngl` (the Cura route) |
| Settings schema | `msgspec` (zero dependencies) | BSD-3-Clause | One schema drives validation, file IO and the settings UI |
| Collision (non-3-axis, later) | `coal` (ex hpp-fcl) or own BVH/SDF | BSD | 3-axis uses the heightfield method (§4.4) |
| Tests | `pytest`, `hypothesis`, `pytest-qt`, `pytest-benchmark`, `syrupy` | MIT/MPL | Property tests for geometry, snapshots for G-code |
| Lint / format / types | `ruff`, `mypy` (+ `cadquery-ocp-stubs`) | MIT / Apache-2.0 | ruff's `S` rules cover bandit's checks; mypy strict, no Node runtime (ADR-0007) |
| Security / licenses | `pip-audit`, `pip-licenses` | Apache-2.0 / MIT | Run in pre-commit and before releases |
| Packaging | `PyInstaller` (onedir) + Inno Setup | GPL w/ bootloader exception / free | Evaluate Nuitka later for startup time |

### 3.3 Viewport: decided from prior art, plus one short risk check

Existing slicers already answer most of this:
- **OrcaSlicer, PrusaSlicer and Bambu Studio** all render G-code previews with their own OpenGL shaders. None uses a general-purpose scene library for that.
- **Cura** is the closest match to our stack: a Python + Qt front end that draws its layer and simulation view with custom OpenGL shaders. It shows Python + Qt is responsive enough for a slicer, *provided* the toolpath drawing happens in shaders.
- **CQ-editor** (CadQuery's GUI) uses OpenCascade's own viewer. That's good for B-rep display but offers no path to millions of toolpath segments or custom shaders.

**Whatever we pick, the toolpath view needs custom shaders.** That favours `pygfx` (custom shaders and instancing are first-class) or a raw `QOpenGLWidget` + `moderngl` (the Cura route). It rules against VTK, which can be made to do it but fights you the whole way.

**Decision: `pygfx`, pinned to an exact version** (it is pre-1.0). The fallback is `moderngl`.

**Risk check (S1):** one throwaway script, a couple of hours of agent time plus about 10 minutes of you orbiting it. It answers only what prior art can't:
1. Does pygfx embed cleanly in PySide6?
2. Does a 2-million-segment synthetic toolpath scrub at ≤ 16 ms per frame using a shader cutoff?
3. Does it survive PyInstaller?

If any check fails, we switch to the fallback before any real UI code exists.

### 3.4 "Lightweight" means responsive

Installed size is **not a constraint** (owner decision, 2026-12-04). "Lightweight" means **runtime**: fast start, low memory, a 60 fps viewport, slices measured in seconds, and a UI that never blocks. Dependencies are chosen for function, not trimmed for size.

---

## 4. Architecture

### 4.1 Principles

1. **Headless core.** `core`/`slicing`/`toolpath`/`sim`/`post` never import Qt. Everything runs from tests and a CLI. The UI is a thin shell.
2. **Pure stages over immutable data.** Each pipeline stage is a function `input → output` on frozen dataclasses holding numpy arrays. That makes stages cacheable (unchanged settings skip work), parallel, and testable in isolation.
3. **Machines are data.** Printer profiles (build volume, limits, toolhead model, keep-outs, G-code dialect, start/end templates) live in TOML/JSON files, not code. Adding a printer should mean adding a file.
4. **Machine-agnostic toolpath IR.** Only post-processors know G-code dialects (Bambu-Marlin, Klipper, later robot languages).
5. **Responsive UI.** Compute runs off the UI thread. Untrusted file parsing runs in a separate process.
6. **The core is the API.** From day one, the headless core is the project's Python API. A CLI, and later a documented, versioned public API, are thin layers over it (FEATURES → API). The UI uses the same API, so anything the UI does can be scripted.

### 4.2 Pipeline

```mermaid
flowchart LR
    A[Import<br/>STEP/IGES/BREP/STL/3MF] --> B[Body<br/>B-rep handle + mesh]
    B --> C[Placement<br/>transform, lay-flat, scale]
    C --> D[Plate + roles<br/>Part / Anchor / Modifier / KeepOut]
    D --> E[LayerField<br/>Planar / Blended / Volumetric]
    E --> F[Layer surfaces<br/>S_k clipped to bodies]
    F --> G[Regions<br/>walls / top / bottom / infill]
    G --> H[Paths<br/>perimeters, infill, ordering, travel]
    H --> I[Toolpath IR]
    I --> J[Simulation + collision]
    I --> K[Post-processor<br/>dialect + templates]
    K --> L[.gcode / .gcode.3mf]
    L -. reload .-> M[G-code reader] --> J
```

### 4.3 Toolpath IR conventions (designed in Stage 7, frozen early)

- **One ordered sequence of moves.** A layer index is optional metadata (and may be fractional). Nothing groups or loops by layer.
- **Struct-of-arrays numpy**, one row per vertex:

| Field | dtype | Unit | Notes |
|---|---|---|---|
| `pos` | float64 (N,3) | mm | Machine coordinates |
| `tool_axis` | float32 (N,3) | unit vector | Always (0,0,1) on 3-axis. Reserved for 5-axis/robots |
| `width` | float32 | mm | Extrusion width |
| `height` | float32 | mm | **Local** layer thickness (varies in blend zones) |
| `feed` | float32 | mm/s | |
| `feature` | uint8 enum | — | outer wall, inner wall, top, bottom, solid, sparse, bridge, travel, … |
| `tool_id` | uint8 | — | Multi-tool ready |
| `region_id` | int32 | — | Region-based infill/settings |

- Extrusion (E) is **derived** at post-processing, never stored as primary data, which keeps flow conservation testable ([research](research/slicer-architecture-reference.md) §2):
  - Bead area per vertex: `A_i = h_i · (w_i − h_i · (1 − π/4))` (the Slic3r stadium model).
  - Segment volume: `V = L_3D · (A_i + A_{i+1}) / 2`, using the **3D** segment length.
  - `E = V · flow_ratio / filament_area`.
  - Feed is capped per vertex: `feed_i ≤ V̇_max / A_i` (12 mm³/s for Generic PLA).
- **`height` is the vertical gap Δz** (measured along the bed normal) between a layer surface and the one below it (owner decision, 2026-12-05).
  - The user-facing **layer height** setting is the *maximum* Δz anywhere in a layer. It is capped by the nozzle, using the machine profile's max layer height.
  - The rest of the layer modulates down from that maximum, never below the profile's minimum, to build the non-planar shape the next layer propagates from.
  - Combined with XY line spacing, Δz conserves volume exactly.
- Non-planar segments are subdivided until the chordal deviation from the layer surface is ≤ 0.02 mm (tunable), with a minimum segment length so the firmware's planner doesn't stutter.
- **Coordinates:** right-handed, Z up, mm, origin at bed front-left (Bambu convention). Angles are radians internally and degrees in the UI and files. GPU buffers are float32; geometry math is float64.

### 4.4 Simulation and collision

- **Playback.** Every extrusion is uploaded to the GPU once, tagged with its sequence index. A shader uniform hides everything past the playhead, so scrubbing is instant at any size. The toolhead mesh is drawn at the interpolated position, and time comes from a feed/acceleration model.
- **3-axis toolhead collision via heightfield:**
  - Keep a height map H(x, y) of deposited material (≈0.1 mm grid).
  - Precompute the toolhead's **clearance map** C(dx, dy): the height of the toolhead's underside above the nozzle tip at each lateral offset.
  - A move collides if H(p + d) > z_nozzle + C(d) for any offset d outside the tip radius.
  - **The same clearance map gives the slicer its maximum layer slope.**
- **Machine checks:** bed bounds, Z max, profile keep-out zones (purge/wipe/cutter areas), and gantry clearance for sequential printing.
- **Travel moves** lift to the deposition heightfield's maximum along the travel path, plus a clearance, rather than a constant Z-hop. Sloped regions can rise above the current layer.
- Full 3D collision (BVH/SDF) is only needed once tool orientation varies (5-axis, robots).

### 4.5 Package layout (initial)

```
src/anticline/
  core/        units, numeric helpers, logging, errors
  model/       Project, Plate, Body, Transform, roles, placement ops (lay-flat, scale)
  io/          importers (OCP worker process, trimesh), exporters (.gcode, .gcode.3mf)
  machine/     printer profiles, toolhead geometry + clearance map, keep-outs, kinematics
  settings/    schema (msgspec), preset layering printer → filament → process → object
  slicing/
    field/     LayerField protocol, PlanarField, BlendedField
    layers/    layer-surface extraction and clipping
    regions/   wall/top/bottom/infill classification
    paths/     perimeters, infill patterns, ordering, travel
  toolpath/    IR, feature enums, validation
  sim/         time model, deposition heightfield, collision
  post/        PostProcessor protocol, BambuPost, KlipperPost, template engine, G-code reader
  ui/          Qt main window, tabs, settings panels (schema-driven), viewport adapter
  native/      (later) Rust extension for hotspots
tests/         mirrors src/; a fixture loads the CAD test pieces from 3d_models/
3d_models/     owner's CAD sources (.SLDPRT) and exports (.STEP/.STL): test parts, anchor surfaces, toolhead
docs/          PLAN.md, architecture/, adr/, algorithms/, conventions/, research/, test-prints/
```

### 4.6 Preliminary domain model

The class diagram now lives in [architecture/class-diagram.md](architecture/class-diagram.md). It splits implemented classes from planned ones, and it is updated together with the code.

---

## 5. Stage plan (MVP)

The stages follow the original project brief. Changes are marked **Δ**:
- The brief had no stage 8 and two stage 16s, so the stages are renumbered.
- Surface-body *import* moved into Stage 5. Stage 12 is now about giving them a *role*.
- **Simulation preview** is a new stage, so paths can be checked before the first physical print.
- **Walls** moved forward to Stage 7, because dimensional accuracy needs an outer perimeter.

Each stage ends with its exit criteria met, docs updated, a review pass, and small commits.

### Phase 0: Foundations

**S0: Research** → `docs/research/*.md`, ADRs
- Reference slicers: OrcaSlicer, Bambu Studio, PrusaSlicer, CuraEngine (all AGPL-3.0). Study the architecture, Arachne walls, ordering, and A1 mini start/end G-code.
- Non-planar prior art:
  - **CurviSlicer** (INRIA, 2019): 3-axis curved layers with toolhead constraints, the closest academic match
  - **S4_Slicer** (GPL-3.0): deform → planar slice → un-deform
  - **S³-Slicer** (multi-axis)
  - Ahlers' non-planar Slic3r fork (top surfaces only)
  - PancakeSlicer
  - Z-anti-aliasing top-surface approaches
- **FullControl** (design-led G-code). Useful for generating hand-made test toolpaths.
- Simulation references: Fusion G-code simulation (target UX), CAMotics (CNC sim), OpenCAMLib (later, for subtractive).
- **Bambu file delivery:** the **MVP output is a G-code file**, which you print via SD card or by loading it into Bambu Studio. Forum reports say plain `.gcode` runs from SD on the A1 mini, while `.gcode.3mf` is the standard container and is needed for AMS. Sending to the printer and monitoring come after the MVP (see [FEATURES.md](FEATURES.md)).
- **Brick layers:** prior art is the GeekDetour post-processor and Orca's stagger-perimeters option. **Patent check:** ADDMAN Group holds a US patent ("3D printing bead configuration", granted 2020, expected expiry ~2040; its validity is publicly disputed). Stratasys' 1995 patent has expired. Resolve before shipping the feature in a distributed exe.
- **A1 mini toolhead geometry:** find or measure a CAD model of the hotend, nozzle, heater block and part-cooling duct (needed in S6).
- *Exit:* research notes written; ADR-0001 (language), ADR-0002 (license), ADR-0003 (viewport) drafted.

**S1: Stack decision + packaging spike**
- Install `uv`. Create the project on Python 3.13 with a `.venv` and a `src/` layout.
- Viewport risk check (§3.3).
- **Packaging check, done now rather than at the end:** a PySide6 window + OCP STEP import + viewport, built with PyInstaller into an exe and run from a clean Windows user account. Record the cold-start time.
- *Exit:* ADRs accepted; the exe opens the orientation cube.

**S2: Test harness**
- pytest config, shared fixtures (the test models), hypothesis profiles, pytest-qt smoke test, pytest-benchmark baseline, coverage report.
- pre-commit (a plain git hook, ADR-0006): ruff, ruff-format, mypy, a fast test subset, and pip-audit when dependencies change.
- *Exit:* `uv run pytest` is green; hooks are installed; benchmarks are recorded.

**S3: Documentation and agent standards**
- `CLAUDE.md` (conventions every session and agent follows), `docs/conventions/` (code, docs, testing, commits, security), docstring template, ADR template, `docs/architecture/overview.md` + `class-diagram.md`.
- `.claude/agents/` definitions (§7).
- *Exit:* templates exist; the reviewer agent has reviewed one sample change end to end.

### Phase 1: Planar pipeline to first print

**S4: UI shell**
- Main window with **Prepare / Preview** tabs (Orca-style).
- Printer / filament / process preset dropdowns.
- **A1 mini defaults come from Bambu Studio's system profiles**: speeds, accelerations, flow ratio, volumetric limits, fan, temperatures, min/max layer height ([research](research/bambu-a1-mini.md) §1, §5). Flow tuning starts from Bambu's work, not ours.
- **Schema-driven settings panel.** Widgets are generated from the settings schema, never hand-built per setting.
- Stub the major settings groups: layer height, walls, top/bottom shells, infill, speeds, temperatures, cooling, retraction, support (disabled).
- **Owner decisions (2026-12-05):**
  - **Permanent dark theme.** No light mode.
  - **Look and layout close to Bambu Studio / OrcaSlicer**, so it's familiar immediately.
  - **A floating settings panel on the left:** darker, rounded corners, over the viewport. Each section collapses to a flat title bar. With every section collapsed, the viewport shows behind it.
    - **Technical constraint:** ADR-0003's screen-present canvas is a native window, so Qt widgets can't simply overlay it. **The [overlay spike](research/overlay-panel-spike.md) passed (2026-12-05):** a frameless translucent top-level panel window works over the live viewport, with click-through, focus, shortcuts and window tracking all working and no frame-time cost. The owner's hands-on check also passed, with FPS ≥ 90 under load. Production work:
      - a max height with a scroll area (fixes the panel hanging below short windows)
      - hide and re-place the panel across snap/maximise (fixes a brief jump outside the window)
      - animated collapse
      - a mixed-DPI test on a second display
  - **Settings:**
    - an Advanced toggle at the top of each group
    - a simple view you can customise: pin any advanced setting into it with a **+** icon
    - a **search bar** that reveals any setting, each result with a **+** to pin it
    - **Advanced is hidden by default.** The default view is the simple list plus anything pinned from Advanced.
  - **Object list with per-object overrides**, plus a **Global / Objects** switch. Object types include parts, anchors, modifiers, keep-outs and **layer field** objects that hold layer-field modifiers.
  - **Configuration ([ADR-0008](adr/0008-configuration-schema.md), proposed):**
    - a system-level `anticline_config.json` listing every machine and its connection
    - one `machine_configs/<machine_id>.json` per machine, describing its real capabilities (axis extents, limit switches and I/O, typed toolheads, keep-outs)
  - **Top bar:** Prepare | Preview | **Printers**. The Printers tab shows the printer's own web page ([ADR-0029](adr/0029-printer-page-in-the-app.md)); sending a print comes later.
  - **A persistent FPS / GPU overlay** in an unused corner of the viewport, drawn by pygfx (ADR-0003: no widgets over the canvas).
  - **Preset layering** for machines and for material/process types, stored as JSON with a schema version.
  - **Mock the UI in Claude Design first** (from Claude Code). Then carry its design tokens (colours, radii, spacing, type) into a Qt stylesheet.
- **Implementation approach (agreed 2026-12-05):**
  1. Headless settings model: built-in settings and defaults defined in Python (group, label, unit, type, default, limits, choices with display labels, help, Quick Access default); presets layer built-in → user → project → object; JSON save/load with `schema_version`.
  2. ADR-0008 accepted: `anticline_config.json` + `machine_configs/bambu_a1_mini.json`, MVP subset; A1 mini and Generic PLA defaults from Bambu Studio's profiles (logged in THIRD_PARTY.md).
  3. Main window: top bar, pygfx viewport with the plate and FPS/GPU readout, floating panel window with the spike fixes (max height + scroll; hide and re-place across snap/maximise).
  4. Panel widgets generated from the settings model: search, pins, Advanced accordion, per-setting reset, help card, preset switching.
  5. Dark theme: mockup tokens carried into one Qt stylesheet.
  - Per-user preferences (including pins) are one JSON file in `%APPDATA%\Anticline\`.
  - Until import exists (S5), the app loads the test models from `3d_models/` at startup.
  - Later (FEATURES, phase 5): user-defined deviations from the built-in settings, validated against a JSON Schema exported from the Python definitions.
- *Exit:* switching presets updates the panel; settings round-trip to disk.

**S5: 3D viewport and placement**
- Build plate: A1 mini is 180 × 180 × 180 mm. Show the grid, origin and bed outline, plus an XYZ triad.
- **SolidWorks mouse mapping:** middle-drag rotates, Ctrl+middle pans, scroll and Shift+middle zoom about the cursor, plus standard view hotkeys.
- Import STEP, with multiple bodies and **surface bodies** (Δ merged from stage 12). Add an **up-axis option on import** (Y-up vs Z-up). The orientation test cube exists to verify exactly this.
- Placement panel (X, Y, Z plus three rotation angles), uniform and per-axis scale, **lay flat** (pick a face to align it to the bed), and auto-drop to z = 0.
- Rotations are stored internally as a matrix/quaternion and shown as three angles. The axis order and naming convention gets fixed in an ADR (see §9).
- Project save/load: plate, bodies, placement and roles.
- Add a large-STEP import benchmark (~10 MB) against the ≤ 3 s budget (§6.3), and use `--benchmark-autosave/--benchmark-compare` for the 20% regression rule. The S2 baseline (a 10 mm cube) is too small to track the budget.
  - Done 2026-12-05: `tests/io/test_import_benchmark.py`, 8.1 MB print-head STEP, mean 2.47 to 2.71 s through the full worker path. The baseline is saved locally in `.benchmarks/`.
- STL import must not assume an STL shares the frame of a STEP of the same part. SolidWorks exports STLs translated into positive space (found in S2).
- Fix the S1 hands-on finding: resizing the window vertically quickly briefly flashes side-panel contents into the viewport (a screen-present native-window artifact; see the [risk check](research/viewport-risk-check.md#owner-hands-on-result-2026-12-05)).
  - Owner re-check 2026-12-05: the panel now floats in its own window, and resizing the main window makes the settings panel disappear. **Deferred to after the MVP (owner: low priority)**, tracked in FEATURES.
- *Exit:* the orientation cube's features face the expected directions; after lay-flat, the roof piece's bottom sits at z = 0 and its roof spans 4.125–5.000 mm.
- **Implementation approach (agreed 2026-12-05):**
  1. Headless object model (`anticline.model`): `Transform` (4×4, ADR-0004), `Body` (mesh in its own frame, per-triangle source-face ids, role, transform), `Plate`, `Project`; pure placement operations (drop to plate, centre, lay flat, rotate, scale) and an undo/redo history of immutable project states.
  2. Importer in a **worker process** with a timeout: STEP/IGES/BREP via OCCT, STL/3MF/OBJ via trimesh; results come back as `.npy` arrays (`allow_pickle=False`) plus JSON metadata, never pickle; up-axis option (Z default, Y); surface bodies kept as anchor candidates.
  3. Viewport: SolidWorks mouse mapping and view hotkeys, picking and selection, selection info card, view cube.
  4. Panel Objects mode with placement fields; plate toolbar (Move, Rotate, Scale, Lay flat, Drop, Delete) **and** on-canvas move/rotate handles (owner: both).
  5. Project save/load as a zip-style **`.anticline`** file that embeds the source CAD files (owner: yes).
  6. Large-STEP benchmark (the owner is separating the A1 mini printhead from the full assembly; the rest of that model gets `.gitignore`d), the S1 resize-flash fix, and the exit checks.
  - **Lay flat** (owner: agreed): click a face; STEP uses the exact CAD face (all triangles of that B-rep face), STL uses the coplanar region around the clicked triangle.

**S6: Toolhead representation**
- A simplified A1 mini toolhead model (nozzle cone, heater block/sock, fan duct, carriage underside), shown at the nozzle position.
- **The MVP builds it from the profile's clearance numbers plus caliper measurements.** Profile numbers: nozzle height 4.76 mm, clearance radius 57 mm, height to rod 25 mm (research §1.2). The owner's full CAD model, a Fusion file that won't currently open, is optional.
- Measure with calipers on the real A1 mini (only the region near the nozzle matters):
  - nozzle protrusion below the heater block/sock
  - the fan duct's lowest point and its offset from the nozzle
  - the height of the carriage underside
- Compute the clearance map C(dx, dy) and derive the maximum layer slope from it.
- *Exit:* the clearance map is visualized; the slope limit is documented next to the measured geometry.
- **Owner decisions (2026-12-05):**
  - **Caliper measurements are the final truth.** The clearance model is a **cone from the nozzle tip upwards at the measured relief angle**: everything of the toolhead is above that cone. The slope limit comes from that cone.
  - The CAD print head (`3d_models/Bambu Labs A1 Mini printhead.STEP`, owner-modified) is **for graphics only**. It is never used for clearance or collision. A full, accurate print-head model is on the owner's to-do list (§9).
  - After S6 comes S10 (collision, using the cone). **Full S8 waits until there is non-planar G-code to look at.**
- **S6 done (2026-12-05):**
  - Relief angle 12° (owner, goniometer) with a 0.5° margin, so the layer-slope limit is 11.5°. The numbers are in the machine config and `machine.clearance`.
  - Preview draws the cone and the CAD head at the Show-up-to point.
  - Exit doc: [a1-mini-clearance.md](machine/a1-mini-clearance.md).
- **S10 done (2026-12-05); exit met: a suite of deliberately bad toolpaths is all caught (`tests/sim/test_collision.py`):**
  - `sim.heightfield` keeps the deposited-material map H, on a 0.2 mm grid.
  - `sim.collision` checks each layer's moves against the cone-dilated H of earlier layers. It also enforces the 11.5° slope limit and the gantry height.
  - Export is blocked on any hit, and Preview marks hits in red with a note on the info card. Planar layers skip the work.
  - Known limit: material of the layer being checked isn't in H yet. The slope check stands in for it.

**Fast path to the first test print** (agreed with the owner 2026-12-05: this order, S8-lite before the first print, 100 % solid fill, inner walls before outer). The order becomes **S7 → S9 → S10-lite → S11**. S6 (toolhead), full S8 (preview) and S10 collision move after the first print, because a planar print doesn't need them.
- **S7, no new dependencies:**
  - Planar sections and wall offsets come from `manifold3d`, which is already vetted: `Manifold.slice(z)`, then `CrossSection.offset` (Clipper2). Tessellated STEP meshes are merged into one manifold first.
  - Rectilinear fill is our own numpy scanline code.
  - `LayerField` protocol with `PlanarField`; the IR per §4.3.
  - Walls come from the `wall_loops` setting (inner walls before the outer one, as in Bambu); 100 % solid rectilinear fill everywhere, alternating ±45° (sparse infill stays in S19).
  - Nearest-neighbour ordering; travel moves with retraction from the settings.
- **S8-lite:** draw the IR as coloured lines in the Preview tab, a cheap check before anything reaches the printer.
- **Progress (2026-12-05):**
  - S7 is done: the IR, `PlanarField`, sections via `manifold3d`, walls and solid fill, and the planner. The exit invariants are tested: volume within 5 %, extrusions inside the footprint, everything inside the build volume.
  - S8-lite is done: Slice plate, Preview lines and a "show up to" slider. The owner confirmed slicing and Preview work.
  - S9 so far: the template engine and the trimmed A1 mini templates.
  - S10-lite so far: the safety gate and per-axis feed caps.
  - S9: Export G-code works in the app. The owner opened an exported file in Bambu Studio successfully (2026-12-05).
  - **S9 exit met (2026-12-05):** golden-file test for the cube; every kept start/end line matches the verbatim template; our files read back (reader) the same as the IR, move for move with identical material.
  - **S11, first physical print (2026-12-05): success.** The 10 mm cube in Generic PLA printed from Anticline G-code (SD card): bed levelling ran, first-layer adhesion was good, no elephant's foot ([results](test-prints/s11-first-print.md#results)). The air print was skipped, because the real file was run first.
- **S9:**
  - `BambuPost` with E derived from the IR (§4.3), the trimmed start and end G-code, and a small template engine without `eval`;
  - the Slice button and Export `.gcode`;
  - a headless `anticline slice` CLI for tests.
- **S10-lite, the safety gate before any print:** bed bounds (0–180 mm on X and Y while printing), Z ≥ 0, Z max, and the Z-speed feed cap. Export is blocked on any violation. This matters because Bambu's start G-code turns the soft endstops off.
- **S11:** an air print of the start and end G-code, then the 10 mm orientation cube in Generic PLA.

- `LayerField` protocol plus `PlanarField`.
- Section the bodies by layer surfaces; generate 1–2 perimeters (Δ) plus 100% rectilinear solid fill, alternating direction per layer; travel moves, retraction, and simple nearest-neighbour ordering.
- IR per §4.3.
- *Exit (invariant tests):*
  - Deposited volume (Σ width·height·length) is within ±5% of the part volume.
  - No extrusion leaves the part footprint.
  - Every move is within the build volume.

**S8: Preview + simulation v1** (Δ new)
- Render the IR colored by feature, speed or local thickness. Scrubbing is by **sequence/time** (a shader cutoff), with toolhead animation and an estimated time.
- **No traditional layer slider.** A "show up to" clip by layer-field level (an up-arrow slider, deliberately not labelled "Z"), or a filter on the optional layer label, covers that need without making layers structural.
- *Exit:* 2 M segments scrub smoothly; the orientation cube preview looks right.

**S9: G-code export**
- `BambuPost`: a Marlin-derived dialect with Bambu-specific M-codes. The code meanings are in [research/bambu-a1-mini.md](research/bambu-a1-mini.md) §4.
- **Start/end G-code** (research §8):
  - The verbatim A1 mini templates are kept as a **reference preset** (Bambu Studio v02.09.02.62, AGPL-3.0, logged in `THIRD_PARTY.md`).
  - **The MVP default is a trimmed start**: home, heat, bed-level the full print footprint, purge line, plus the resets `M975 S1`, `M220 S100`, `M221 S100`, `M201.2 K1.0`, `M73.2 R1.0`. It is the verbatim template with the flag-gated calibration, AMS, timelapse and sound blocks removed. Those blocks depend on per-job flags, so how they behave from a bare SD file is unverified.
- **Template engine:** a small one supporting `[var]`, `[vec[var]]`, `{expr}`, `{if}/{elsif}/{else}/{endif}`, arithmetic, comparisons, `&& || !`, string equality and indexing. No `eval`.
- **Output format:**
  - Always emit the HEADER / CONFIG / EXECUTABLE block markers, plus `M73 P/R` progress lines and `M73 L` layer-label lines.
  - Never copy Bambu's legal notice, and never imitate Bambu identifiers or authorizations.
- **Export** plain `.gcode`, the MVP deliverable. `.gcode.3mf` is best-effort: take a 3mf that Studio exported for a trivial A1 mini plate and swap in our G-code and its MD5.
- A **G-code reader**, so the simulator can load any file: our own (round-trip test) and Orca's output for the same cube (reference oracle).
- *Exit:* golden-file tests pass; every line the trimmed start keeps matches the verbatim template; our file reloads and simulates the same as the IR.

**S10: Collision, keep-outs, bed limits**
- Heightfield toolhead collision (§4.4), keep-out zones from the profile, Z max.
- **Bambu's start G-code leaves the soft endstops off for the whole print** (`M211 X0 Y0 Z0`), so our validation is the only guard. Every printing move must stay within 0–180 mm on X and Y and at Z ≥ 0. Purge and wipe moves outside the bed are allowed only inside the start/end templates.
- **Feed cap from Z speed:** on a sloped segment, v_xy ≤ v_z,max / tan θ. With the A1 mini's 30 mm/s Z limit, that is 343 mm/s at 5° and 112 mm/s at 15°. **This applies to travel moves too.** In the ArcLayer trial, 29 travels exceeded the Z limit.
- Violations are marked in the viewport; export is **blocked on hard violations**.
- *Exit:* a suite of deliberately bad toolpaths is all caught.

**S11: Physical test print #1**
- First, an **air print** of the trimmed start and end G-code: no filament, bed cold, Z offset raised.
- Then a short **segment-rate and Z-speed test pattern** (dense short segments, combined XYZ moves). Speeds and accelerations come from Bambu's profiles. What no profile states is how many very short moves per second the firmware can process before it stutters, and that matters for finely subdivided non-planar paths.
- Orientation cube and roof piece, printed planar, in generic PLA.
- Results go in `docs/test-prints/YYYY-MM-DD-*.md`: calipers (target ±0.1 mm), orientation, first layer, photos.

### Phase 2: Non-planar MVP

**S12: Anchor surfaces** (Δ was "import 2D surface bodies")
- Give surface bodies, or picked faces of solids such as the roof face, the role **Anchor**.
- *Exit:* the roof face of the test piece, `angled_surface` and `wave_surface` can each be made an anchor in two clicks.
- **Owner decisions (2026-12-05):**
  - Anchor faces of a part stay attached to it: stored as B-rep face ids, or as triangle indices on an STL. They move, rotate and scale with the part and are saved in the project file.
  - Controls: an **Anchor face** toolbar tool (arm it, then click faces to toggle them) and a **Role** dropdown in the Objects panel.
  - Anchors are drawn in the logo amber, **#CB8718**.
- **Built (2026-12-05):**
  - `model.anchors`: toggle, set role, area and steepest-slope stats.
  - `Body.anchor_faces` and `Body.anchor_triangles`, saved in project files.
  - The UI: the Anchor face tool, the Role dropdown, amber colouring, a marker in the Objects list, and the anchor's area and slope against the 11.5° limit on the info card.
  - Exit check met: the roof face is two clicks (tool, then face). Imported surfaces are anchors on import, or one dropdown change.

**S13: Intersection and validation**
- Clip anchors to bodies.
- Verify each one is a height function (3-axis); report its maximum slope against the toolhead limit.
- *Exit:* invalid anchors (overhanging, too steep) give clear, specific errors. For example, `wave_surface` is flagged exactly where it exceeds the toolhead's slope limit.
- **Owner decisions (2026-12-05):**
  - Areas of an anchor that fail are drawn in **salmon (#FA8072)**.
  - A free anchor outside every part is **warned about and ignored**.
  - **Revised the same day:** surface hanging **past a part is fine**, because the field only reads it over the part. A part hanging **past its anchor is an error**: where an anchor passes through a part, it must cover the part's whole outline at those heights. This applies to free anchors and to anchor faces (`anchor_spans`; partial anchors are post-MVP, §2.3). The owner checked it in the app the same day.
  - **Overhangs on parts only warn**, because there is no support material yet.
  - An **anchor that folds back fails the angle check**.
- **S13 done (2026-12-05); exit met:** `collision_surface_test` is flagged in every triangle at 11.5°, and the passing surfaces in none (`tests/model/test_anchor_validation.py`).
- **Built (2026-12-05):**
  - Signed triangle slopes, so a fold reads as steeper than 90°.
  - The steep-anchor mask, drawn in salmon.
  - `model.overhangs` (45° rule, ignoring faces on the bed).
  - `slicing.anchor_clip`: coverage of free anchors from equal-area samples, tested against each part's footprint and height.
  - Info-card warnings.
  - Results:
    - The owner's edited `wave_surface` (7.3°) and `angled_surface` (5.0°) pass.
    - `collision_surface_test` (20°) fails everywhere.
    - A flipped roof face folds.

**S14: Blending strategy (discussion → ADR)**
- Compare:
  - (a) per-column interpolation between stacked anchors (§2.1)
  - (b) 2D smoothing for partial anchors
  - (c) volumetric field / deform-slice-undeform
  - (d) optimization (CurviSlicer)
- Also decide: thickness bounds, flow modulation, line direction relative to contours, segment subdivision, top-skin finishing, and how walls follow the surface.
- Recommendation going in, updated after the [prior-art survey](research/nonplanar-prior-art.md): **(a) per-column interpolation, with (b) biharmonic smoothing for the horizontal blend field.** Always follow it with:
  - a **slope-limiting sweep** (QuickCurve-style, top to bottom), so the toolhead limit is guaranteed rather than hoped for
  - a **thickness clamp** (min/max, the CurviSlicer idea)
- **Outcome:** [ADR-0010](adr/0010-blending-strategy.md) (Accepted, 2026-12-05): linear per-column interpolation; zones sized by a search, not clamped; slope validated, not repaired; layer-space slicing for regions and walls; E per chord from the vertical gap; contour-direction lines in blend zones.
- Before implementing, read **ArcLayer** (AGPL-3.0, Python, tested on a Bambu A1, computes E from true local thickness) and the **QuickCurve** and **CurviSlicer** papers.
- **Prototype both test cases (roof and pillar) numerically before writing the ADR.** No surveyed work verifies curving interior layers, so the pillar case is our least-proven idea.
- Lessons from a trial run of ArcLayer's slicing (notes not published):
  - **Thickness = the actual gap** between consecutive layer surfaces, integrated along each printed chord, not a point gradient. Split chords wherever the gap changes by more than a few percent.
  - **Cap chord length at about 1 mm on curved layers**, and check sag at several points per chord. 5 mm chords let a 0.233 mm gap open under a 0.200 mm extrusion.
  - **Land exactly on the anchor.** No max-filtered or quantized height maps; ArcLayer's top was off by up to 0.14 mm.
  - **Consider an eased blend weight w(k)** instead of k/N, still landing exactly on the anchor, so the last layers come out near-parallel to it.
  - Adopt the z-only height transform with a monotonic inverse and the closed-form ramp sizing `R = 1.5·D / (1/r − 1)`.

**S15: Blend to a flat roof**
- `BlendedField` with a planar base and one anchor.
- *Exit:* the roof piece matches §2.1 (z₀ = 2.8 mm, 11 layers, 0.120–0.200 mm).
- *Invariant tests:*
  - S_{k+1} − S_k ≥ t_min everywhere.
  - S_N equals the anchor within 0.01 mm.
  - The slope never exceeds the toolhead limit.
  - Flow conservation still holds.

- **Built (2026-12-05):**
  - `slicing.surface.AnchorSurface`: exact anchor heights from its triangles;
  - `slicing.blend`: `size_blend` (search for N and a flat-layer z0), `anchor_range`, `BlendSurface`, `BlendedField`;
  - `Solid.section_along`: the curved cut. It is checked against an independent ray-cast oracle on a box, a wavy-cut frustum and the roof;
  - `slicing.lift`: chords of at most 1 mm, split at a 3% gap change, with a bead height per vertex;
  - the planner: anchor-face parts blend and other parts stay flat, with contour-direction fill;
  - the UI passes the toolhead slope limit;
  - a fix in the collision check: straight-up lifts are skipped.
- **Results on the roof:**
  - layers: 25 (first + 13 flat + 11 curved), z0 = 2.8, gaps 0.1205–0.200 mm;
  - the top layer lies on the roof to float precision;
  - deposited volume is +2.6% of the part;
  - the collision check passes, with the roof alone and with the cube beside it;
  - the G-code carries Z on curved moves, and E thins with the gap.
- **Limits until S16:**
  - free anchor surfaces inside a part and material above an anchor are refused with a message;
  - the `after_anchor` setting is not used yet.
- **Owner check (2026-12-05):** the roof looks correct in Preview, and its G-code opens in Bambu Studio.
- **Owner requirement (2026-12-05):** a part only partly under its anchor face must still slice. Today it is an error: "the anchor leaves X% of the part below it uncovered". That contradicts the rule in ADR-0010 §8 that a bent piece must be fully covered, so it needs a design decision, and a new or superseding ADR, before code.
- **Test prints (2026-12-05):** ramps at 5°, 8° and 11.4°, in a contour version and an up-slope version, plus thinning single lines. The files come from `uv run python -m anticline.testprints`; the procedure and results tables are in [test-prints/s15-ramps-and-lines.md](test-prints/s15-ramps-and-lines.md).
- **S16 progress (2026-12-05):**
  - Several anchored parts per plate, each with its own blend.
  - The `skin_direction` setting: contour or up the slope.
  - Free anchor surfaces shape the parts they pass through.
  - Zones above an anchor: `blend_to_neutral`, which falls back to `fade_to_top` when there's no room below the part's top.
  - Pillar results (18 mm box, anchor at 10 mm):
    - `angled_surface`: 108 layers in 0.8 s, volume +1.5%;
    - `wave_surface`: 105 layers in 1.1 s, volume +1.3%;
    - both keep gaps within 0.12–0.20 mm and pass the export gate.
  - **Finished (2026-12-05):**
    - the per-anchor **After anchor** dropdown (Blend to flat, Fade to top, Blend to next anchor), saved in project files; the global `after_anchor` setting is retired (old presets still load);
    - stacked anchors in one part (`slicing.stack`); zones between anchors are sized on their gap;
    - the per-piece rule (ADR-0010 §8): pieces no anchor passes through stay flat;
    - partial coverage (see below).
  - **Exit check:** the pillar with `angled_surface` at 8 mm and `wave_surface` at 16 mm slices in all six mode combinations: gaps 0.122–0.200 mm, volume +1.6 to +1.8 %, export gate passed, 2.9–4.7 s. Anchors too close for Blend to flat get a message naming the fix. Two towers with an anchor through one keep the other flat.
- **Partial coverage built (2026-12-05), as [ADR-0011](adr/0011-extended-anchors.md):**
  - What it fixes: the owner's slightly tilted cube with its L-shaped top as anchor was refused.
  - How: anchors are now continued across the part they shape. The best-fit plane eases to flat within the slope limit, the anchor's detail fades out, and holes fill from their rim.
  - Results: tilts of 3°, 9° and 10°, and the notch floor alone, slice and pass the export gate.
  - The info-card coverage line is now a note.
  - The owner accepted ADR-0011 (2026-12-05).

**S16: Blend to an internal surface body**
- A pillar with an internal non-planar section (`angled_surface`, then `wave_surface`), with the after-anchor modes `blend_to_neutral`, `blend_to_next_anchor` and `fade_to_top` (ADR-0010 §4; `continue` moves post-MVP).
- ADR-0010 §8 rules apply here:
  - zones are built bottom-up;
  - only the pieces an anchor passes through bend;
  - the S13 span check becomes per piece, over the whole zone height.
- **Owner request (2026-12-05), after the next prototyping:**
  - `blend_to_next_anchor` as a choice in the mode dropdown;
  - a `discontinuous` start mode: ordinary stair-stepped layers, then the sloped layer straight on top. It needs a spike first, because the stair-to-anchor gap spans 0 to h, which is wider than the t_min to h band;
  - `continue` (stacked copies of the anchor), moved out of the MVP by the owner. It needs a top-skin rule for the slivers where the flat top cuts the copies.
- *Exit:* the same invariants hold, in both directions and in both modes.

**S17: G-code for test pieces**
- Export, simulate and collision-check both pieces.
- Review the flow plots for thickness transitions.
- **Built (2026-12-05):**
  - `toolpath.flow`: bead height and flow at every extrusion vertex, plus a summary;
  - Preview **Color** dropdown: feature, bead height or flow, on the viridis ramp;
  - `python -m anticline.testprints --stage s17`: G-code for the roof, the angled pillar and the wave pillar, each through the export gate, plus `s17_summary.txt`.
- **Found and fixed:** the wave pillar's flow jumped 6.0% within one move. The 3% split only compared each move's two ends, so splitting now repeats on the new points, bringing it down to 2.6%.
- **Exit:** all three pieces export and pass the collision check:
  - bead height 0.122–0.200 mm, flow 4.6–12.0 mm³/s, at most 2.7% change along a move;
  - the print procedure is in [test-prints/s18-roof-and-pillar.md](test-prints/s18-roof-and-pillar.md).

**S18: Physical test print #2**
- Roof piece and pillar piece, logged in `docs/test-prints/`.
- **In progress (2026-12-05):**
  - the owner is printing the S17 pieces ([procedure](test-prints/s18-roof-and-pillar.md)) and their own new test surfaces (`2x_angled_surface`, `w_angled_surface`, `complex_bowed_surface`, plus an "insane pillar");
  - the Preview colours match the prints;
  - there are some flow artifacts; photos to follow.
- **Running task (owner):** flow tuning for curved layers, driven by these prints and the S15 thinning lines.
- **Added by the owner (2026-12-05), once the engine produces a non-planar slice:**
  - ramps at 5°, 8° and 11.5° for top finish;
  - one line thinning from 0.20 to 0.12 mm, for flow;
  - then an experiment for the lowest workable thickness ratio r (0.6 stays the default).
- Assess: is the stair-stepping gone, are there flow artifacts in the blend zone, are walls consistent.

**S19: Walls and infill**
- **Approach (2026-12-05; the owner said start, no blockers):**
  - **Shells:** a layer's area is sparse only where it is covered by all `top_shell_layers` layers above it and all `bottom_shell_layers` below it, in the part's own layer list. Everything else is solid.
    - Because the neighbours are the field's own layers, shells follow curved layers. A top under an anchor is a curved top skin.
    - Area not covered by the next layer up is `TOP_SURFACE`; area not covered by the next layer down is `BOTTOM_SURFACE`.
    - Pieces kept flat beside a zone (ADR-0010 §8) use the part's layers below and above the zone as their neighbours.
  - **Sparse infill:**
    - rectilinear at spacing w / density, alternating ±45° by layer index;
    - grid, both directions each layer, at 2·w / density;
    - gyroid after that, evaluated in 3D at each layer surface, so it stays continuous across curved layers.
    - Infill uses the same lift as solid lines (per-vertex bead height).
  - `SliceSettings()` keeps 100 % density as its plain default, so existing tests and the planar volume check are unchanged. The app uses the catalog's 15 % cubic (grid until 2026-12-30).
  - **Modifier volumes** (region-based infill v0) come last. They need a small per-modifier settings UI, to discuss first.
- **Step 1 built (2026-12-05, d01e30e):**
  - top/bottom shells from the part's own layer list;
  - TOP_SURFACE and BOTTOM_SURFACE features;
  - sparse rectilinear and grid infill;
  - print order: sparse, solid, bottom, then top.
  - Cube plus roof at 15 % grid: 54 % of the part's volume, export gate passed. `SliceSettings()` stays at 100 % solid.
  - **Gyroid built (1b9faa0):**
    - the 3D gyroid is cut at each layer's own surface, so it stays continuous through blend zones;
    - period 2.75 · w / density, measured;
    - traced lines are joined into polylines;
    - it prints the same share of material as grid (53–54 % of the part on the cube and roof) and passes the export gate.
  - **Fixed:** sparse infill overlapped top and bottom surfaces when a shell count was 0.
  - **Owner decisions on modifiers (2026-12-06):**
    - start with infill density and pattern;
    - wall count later, if a seamless version is practical (extra inner walls only where a modifier asks for more; Orca and Bambu leave discontinuities);
    - a small panel shown for Role Modifier;
    - shapes from imported STEP files;
    - the full Orca-style panel, part grouping and a primitive creator are on the feature list for later.
  - **Also requested:** copy and paste of bodies.
- **Built (2026-12-06):**
  - copy and paste (Ctrl+C, Ctrl+V, Ctrl+D);
  - modifier volumes for density and pattern, with the Role choice and Infill row.
- **Bug fix (2026-12-06), from the owner's print `test_gyroid_infill.gcode`:** the nozzle dragged on the top layers of a gyroid Fade-to-top part. [ADR-0012](adr/0012-curved-solid-line-direction.md) fixes it:
  - A: curved layers alternate the solid-line direction;
  - B: solid over sparse infill prints as an internal bridge at 50 mm/s;
  - C: top shell thickness of at least 1.0 mm.
  - Checked on a W-surface Fade-to-top box: a bridge layer at 50 mm/s, then layers alternating 0° and 90°, with six shell layers.
- **The owner confirmed (2026-12-06):** copy/paste works; bridges appear with the alternating directions.
- **Seamless modifier wall count (started 2026-12-06; the owner said start):**
  - A modifier may set `wall_loops`.
  - Each island's loops are computed for the largest count in play. Loop i is kept only where the zone's count is above i: closed where that holds all round, otherwise cut into open paths that end at the modifier's edge. So extra inner walls appear only inside the modifier (or stop inside it), with no wall along its boundary.
  - Each zone's fill reaches to that zone's innermost wall.
  - **Built (ef71e50):** a Walls field for modifiers. On a 20 mm box, a 5-wall modifier over the left half adds inner walls only there, with none along its edge.
- **UI refinements, built (2aa7cbe):**
  - the on-canvas handles show on whatever is clicked;
  - they draw over every model (depth cleared first);
  - they span about 18 % of the viewport height.
- Wall count and thickness, top/bottom shells that **follow the layer surfaces**, sparse infill (rectilinear, grid, gyroid).
- Shell depth is counted in field units, and infill direction alternates by ⌊L⌋ rather than by layer parity.
- Walls start as classic offsets. Arachne variable-width walls need a segment Voronoi, which scipy lacks, so they are deferred to Phase 4 (research §3.2).
- **Region-based infill v0**, driven by modifier volumes.

**S20: MVP testing**
- A local test-model set (Benchy, brackets, the user's parts).
- Profile and set performance budgets (§6.3); port hotspots to Rust where they are justified.
- **Started (2026-12-06):**
  - a local model runner (the model folder is gitignored; `--profile` for cProfile);
  - seeded with the cube, the roof and the A1 mini print head, all of which pass;
  - the owner is to add Benchy, brackets and their own parts.
- **Profile of the print head** (6,384 triangles, 370 layers):
  - flat `maximum.at` in the height-map deposit;
  - the export gate result reused between Slice and Export;
  - result: gate 2.8 → 1.7 s, G-code 2.8 → 0.4 s.
- **11 local test models (2026-12-06, night):** the owner added Benchy, a large test part, a phone-mount test part, the box test part, a lattice test part, a figurine test part and a large mesh.
  - Closed meshes whose shells touch now import as solids (8037b64). That fixed Benchy and the large mesh.
  - Speed-ups, each checked for byte-identical G-code on five models:
    - islands and shell polygons indexed per layer (99aef7b);
    - the collision check's layer back-fill vectorised (2ad26af);
    - the G-code writer groups its per-layer passes and loops over lists (c3ec48e);
    - the toolpath builder makes its arrays once, in `build` (06d083b).
  - 9 of 11 pass. The large test part (231 mm) and the large mesh are bigger than the 180 mm bed, and the gate refuses them correctly.

  | Model | Triangles | Slice s | Gate s | G-code s |
  |---|---|---|---|---|
  | Benchy | 225,706 | 3.5 → **1.4** | 0.4 | 0.2 |
  | A1 mini print head | 6,384 | 3.5 → **1.4** | 2.0 → 1.5 | 1.0 → 0.2 |
  | phone-mount test part | 26,188 | 6.7 → **2.9** | 3.1 → 2.1 | 2.4 → 0.4 |
  | box test part | 300,872 | 14.2 → **6.4** | 5.6 → 4.1 | 3.6 → 0.7 |
  | Lattice test part | 24,462 | 52.5 → **20.2** | 6.9 → 4.3 | 13.4 → 2.6 |
  | Large mesh (too big) | 2,650,788 | **161** | n/a | n/a |

  Benchy's "before" figure is from its first passing run under the profiler, so it is approximate. Benchy is well inside its 10 s budget.
- **Next:**
  - check the bed bounds before slicing, so a model that is too big is refused in seconds, not after a full slice (the large mesh took 161 s);
  - the remaining hotspots: region `_and`/`_minus` per island, `order_paths`, `scanline_fill` and the height-map `deposit`;
  - budgets for non-planar slicing and the gate (§6.3).
- **Also done (2026-12-06):** U-turn endcaps join wall pieces at modifier edges, for both more and fewer walls (owner request).
- **Done 2026-12-06 (day), all committed with tests:**
  - **Review and audit:** the MVP code review and security audit are done (maintainer's notes, not published).
    - All three review majors are fixed:
      - layers at the same height share one label, so every part's first layer is treated as the first;
      - the thinnest layer never goes below the printer's minimum;
      - the P1S's assumed cone doesn't gate non-planar export.
    - Audit items SEC-009 and SEC-026 to SEC-029, 031, 034, 035 and 038 are resolved.
  - **Bed and printers:**
    - parts sunk below the floor are cut there;
    - parts too big for the bed are refused before slicing;
    - the end tune is fixed (and per machine);
    - the P1S profile, with keep-outs and a flat stand-in head;
    - built-in printers are permanent, and edits are kept as a copy.
  - **UI:**
    - the logo animates while busy;
    - "Sliced in X s" on the Preview card;
    - wheel and Up/Down step a layer on the slider;
    - the toolhead shows by default;
    - Shift multi-select;
    - beads drawn as 3D strips with smooth joins and rounded ends;
    - debug log, Report bug and "[stop slicing]";
    - the window opens maximized.
  - **Slicing:**
    - sparse infill keeps one direction through blends;
    - short travels on curved layers go straight, which fixed the corner blobs in the owner's S17 prints;
    - lifted travels clear the layer's crest along their path;
    - before-anchor modes and the continue modes (ADR-0013, proposed).
- **Waiting on the owner:**
  - accept ADR-0013;
  - ~~the S17 reprint measurements~~: done 2026-12-06; the corner blobs are fixed ([results](test-prints/s18-roof-and-pillar.md#reprint-results-v2-printed-and-measured-2026-12-06));
  - P1S toolhead measurements;
  - pressure advance: now Q-08 in [print-quality.md](test-prints/print-quality.md).
- **Not built, moved to after the MVP (owner, 2026-12-06):**
  - command-line slicing of a project file;
  - time budgets for non-planar slicing and the export gate.
- **Roadmap items added** (docs/FEATURES.md):
  - flat top layer for continue to top;
  - modifier boundary wall;
  - pressure-calibration toggle;
  - H2D profile (deferred);
  - the rest of the open audit items (SEC-030, 032, 033, 036).

**S21: Plan the next phases. Done (roadmap review with the owner, 2026-12-06).**
- **The MVP is closed (2026-12-06) and the project is in alpha.**
  - S18 is logged: the reprint confirmed the corner-blob fix.
  - The MVP review and security audit are done.
  - From now on, work goes on feature branches merged into `main` ([workflow](conventions/workflow.md)).
- `doc-writer` brought FEATURES.md up to date from the commit history, for the owner to check.
- **Order of work after the MVP (owner, revised 2026-12-06 late):**
  1. **The command-line slicer**: `anticline slice project.anticline -o out.gcode`.
  2. **Time and volume estimates** in a boxed card at the top right of the viewport, with the other information.
  3. **S22: print quality.** Fix the defects in [print-quality.md](test-prints/print-quality.md) one at a time, each confirmed by a reprint, and build the **flat top layer** for every top surface, whatever the blend mode. The ripples (Q-05) wait for the end of Phase 3. High-quality output is a requirement for the final deliverables.
  4. **S23: the small MVP-review fixes**, minors 9–14 of the MVP review, plus removing the unused `BlendedField`, and `generate_gcode` refusing a plate type the machine doesn't offer (found by the CLI tests; an unknown name only changes the bed-type label in the start G-code today). The owner doesn't need the reviewer on every feature.
  5. **Phase 4 comes before Phase 3:** finish the slicing engine for every major use case first. **Owner, 2026-12-07:** wave overhangs come **immediately**, ahead of the rest of S22, S23 and the primitive creator; then supports (normal, then tree). See the 2026-12-07 notes below. The order before that update:
     - the **primitive creator** (quick, and it helps testing);
     - the **modifier boundary wall**;
     - **per-object setting overrides**;
     - **supports, regular and tree**;
     - **overhangs:** research wave overhangs and arc overhangs for supportless printing;
     - then partial anchors, the discontinuous start, sharp discontinuities, and conical and volumetric fields.
  6. **Phase 3: interlocking walls** (ADR first). It ends with a quality-tuning pass (including the ripples) and the open security items SEC-030, 032, 033 and 036 (SEC-037 closes with 030).
  7. **Slicing time budgets** only once the whole slicing engine is built.
- **Later:**
  - the Orca-style modifier panel, grouping, and the settings panel disappearing on resize;
  - printers: P1S non-planar export once measured, H2D, Qidi Plus 4.

  The full list is in [FEATURES.md](FEATURES.md).

**Command-line slicer (built 2026-12-07, `feat/cli-slice`).**
- **Usage:** `anticline slice PROJECT.anticline [-o OUT.gcode] [--plate N | --all-plates] [--machine ID] [--plate-type NAME] [--set KEY=VALUE ...] [--builtin-only] [--json] [-q]`. Exit codes: 0 written, 1 failed, 2 bad options, 130 interrupted.
- **Same path as the app:**
  - `anticline.pipeline` holds `machine_limits`, `slice_and_check` and `export_gcode_file`;
  - `project_codec.apply_settings` and `configfile.load_printers` are shared;
  - the window now calls them too, so a CLI file matches the app's export.
- **Headless:** `anticline/__main__.py` sends `slice` to `anticline.cli` and everything else to the UI.
- **Security review:** no medium or high findings. SEC-039 is fixed (catch-all error boundary). SEC-040 (no slicing timeout) and SEC-041 (output overwrite) are accepted.
- **Found with it:** `top test + modifier.anticline` at `--set layer_height_mm=0.16` is **refused by the collision gate**.
  - 13 wall and infill moves in layers 43–44, where the blend layers are about 0.10 mm thick (near t_min = 0.096), read 0.05–0.06 mm too low against the layer before.
  - It passes at the saved height, at 0.18 and at 0.24 mm. At 0.12 the blend can't be sized, which is correct.
  - Either thin layers on a steep blend really push the nozzle tip into the uphill bead, in which case the slope limit should depend on the thinnest layer, or the gate's bead model is too cautious: it takes bead tops at nozzle height across the whole width.
  - Investigate in Phase 4. Repro: `anticline slice "3d_models/top test + modifier.anticline" -o out/cli/top.gcode --set layer_height_mm=0.16`.

**Estimate box (built 2026-12-07, `feat/viewport-estimate`).**
- **What it shows:** after a slice, Preview has a bordered box at the viewport's top right with the print time, the filament weight and length, and the volume.
- **Same numbers as the export:** `post.bambu.estimate_print` uses the same per-segment numbers as `generate_gcode` (`_motion`): axis speed caps, the small-layer slow-down and the flow ratio. So the box matches the exported file's header.
- **Limits:** it counts the moves only. No heat-up, levelling or acceleration; those belong to the Phase 4 acceleration model.
- **Off the GUI thread:** it is computed in the background slice job, and it is cleared when the slice is dropped.

**2026-12-07: what was done, and the owner's decisions (read this first next session).**
- **Merged into `main`:**
  - CLI help with the ASCII mark and examples; `--list-settings`; piping (`-` for stdin, `-o -` for stdout) (`feat/cli-help`, c28ef96);
  - the Preview card's filament line removed;
  - **Q-04, end-of-print retract and wipe** (`fix/end-wipe`, 693e8c9).

  The S17 files in `out/test-prints/` were regenerated for a Q-04 reprint; the v2 prints are kept in `printed-2026-12-06/`.
- **Session rules (owner):**
  - read all the docs at the start of a session;
  - set a 5.1-hour wake-up timer, which resumes work if the usage limit stopped it.
- **Next: wave overhangs, immediately** (owner, ahead of the rest of S22, S23 and the primitive creator). Research: [overhangs-wave-arc.md](research/overhangs-wave-arc.md).
  - **The paper** (Andersons et al.) is saved locally in `docs/research/` as a PDF plus a text copy (gitignored, copyright). Read the text copy first.
  - **Flat layers first.** Test model: `3d_models/5mm_wave_overhang_test.STEP`.
  - **Wide spans** (beyond the default maximum bridge distance):
    - warn, and finish the slice with ordinary bridging;
    - show a dialog suggesting supports (supports don't exist yet);
    - mark the overhang's underside in salmon (the logo colour) where it extends beyond the maximum bridge distance.
  - **Spike prints:**
    - **first**, a hand-written flat wave-overhang strip for the A1 mini (G-code). This is the first task of the next session;
    - **second**, the same strip on a sloped layer, **Thursday 2026-12-10**.
  - **The flat spike is built** (2026-12-07, `feat/wave-overhang-spike`). `uv run python -m anticline.testprints --stage s24` writes `s24_wave_overhang_195.gcode` and `s24_wave_overhang_205.gcode`; the procedure and the points to measure are in [s24-wave-overhang.md](test-prints/s24-wave-overhang.md), with `out/spikes/wave_strip_flat.gcode` as the bridging control.
    - The leg is sliced normally to 5.0 mm and one 0.40 mm bead band of 14 rings, 0.35 mm apart, crosses the 5 mm span. The block above the band is left out on purpose: the paper's validation is a monolayer, and printing the block would hide whether the rings carry the span.
    - The band prints at 2 mm/s with 40 mm/s travel and 100 % fan, per the paper, and the two files bracket its 200 °C.
    - **The safety gate changed with it:** a bead may now be as tall as the nozzle, not just the layer height (ADR-0014). Planar slices are still held to the machine's layer range by the slicer.
  - Supports follow: normal, then tree. Thin-wall supports are a future release with their own ADR.
- **The wedge** (ADR-0013 follow-up): layers that start inside the part come on **automatically** when a blend doesn't fit, not as a separate mode.
  - The layers run parallel to the anchor, one layer height apart. Each starts where it would come closer than t_min to the layer below, rising out of that layer on a short non-linear ramp.
  - Test model: `3d_models/wedge_test.STEP`; every mode refuses it today.
  - ADR-0013 stays Proposed until this is built.
- **Minimum layer and slope check** (owner confirmed):
  - a per-nozzle minimum layer height, set **per printer**, with defaults of about 0.2 × the nozzle diameter (0.08 mm for a 0.4 nozzle, 0.04 mm for a 0.2);
  - when slicing, check each curved layer's slope against the thinnest layer actually used, with the collision check's nozzle-tip model;
  - refuse with a clear message naming the anchor, the slope, the thinnest layer and the fixes.
  - It replaces the late refusal at export (repro: `top test + modifier` at 0.16 mm).

**2026-12-11 (evening): agent harness, results and today's goals.**
- **Agents:**
  - The OpenCode harness's first week is cleaned up: `AGENTS.md` has the file layout, `.gitignore` is fixed, the S24 model is committed, and the S24 tests are fixed.
  - AI agents help with routine work; see [conventions/agents.md](conventions/agents.md).
  - SEC-043 covers the remote models.
- **Merged into `main`:** wave overhangs (S24) and grid supports v1 (9defda1), plus the ADR-0018 scaffold.
- **Test results (owner):**
  - Wave overhangs work well (S24 results).
  - The S17 v3 reprints were "incredible": Q-04 is fixed.
  - Grid supports generate; their behaviour still needs checking.
- **Money (owner decision):**
  - The source stays AGPL and free.
  - **No watermark or crippled free tier:** anyone can build from source and post a mirror, so it would only annoy honest users.
  - Pay-what-you-want official builds (about $5 suggested) plus sponsorship.
  - A contributor licence agreement (CLA) from the first outside contribution, to keep dual licensing for companies possible.
- **Owner's goals for 2026-12-11 and after, in order:**
  1. Finish fixing the agents' first-week output and the agent workflow.
  2. **Qidi Plus 4:**
     - a proof of concept of controlling it from here (Klipper and Moonraker, with a camera; first step: home with G28);
     - an Anticline profile for it (owner to measure the hotend, see coupons-todo.md);
  3. Fix grid supports: an outer support wall and a basic support interface (ADR-0015).
  4. Get tree supports working (ADR-0017; the work on `feat/tree-support` is incomplete).
  5. Research, plan and build the owner's novel support method (ADR-0018).
  6. **S25:** a Windows build (PyInstaller) for coworkers, with a quick start. **S26:** prepare a public FOSS release on GitHub from a **fresh repository snapshot**, with README, CI, a security-reporting note, the CLA and a licence audit.
  7. Discuss the next steps: how we handle PRs and issues.

**2026-12-11, evening and night: supports, Qidi, first remote print.**
- **Merged into `main`, each from a written task spec:**
  - outer support wall (`build`);
  - tree supports v1 (`build`): safe merges, settings, walls, property tests;
  - 0.35 mm support XY gap (local Qwen's first task: correct, about an hour);
  - Qidi Plus 4 profile (main session; tests by the Sonnet `test-writer`): Klipper dialect, `PRINT_START` and a 275 mm two-pass front purge, `PRINT_END` without unloading the filament, keep-outs including the purge, `chamber_temp_c`, the Generic ASA preset;
  - explicit default presets (PLA). Adding ASA had made it the default by alphabetical order.
- **Qidi control:**
  - Moonraker API proof of concept: state, camera, G28, upload and start;
  - input shaper recalibrated and saved: X mzv 52.0 Hz, Y zv 40.8 Hz;
  - clearance estimated from photos at about 13°, `measured: false`;
- **First remote print** (ASA grid-support coupon) ran to **layer 42/50**.
  - The printer's filament tangle sensor then paused it. Recovery and cancel came from a client, probably the touchscreen.
  - No slicer or G-code fault: temperatures, chamber (55 °C) and layers were fine. The partial coupon is for the owner to inspect.
- **Agents:**
  - The OpenCode free tier ran out for every remote model; `researcher` now runs on local Qwen.
  - Qwen overflowed its 131k context on a broad multi-file test task, so it gets narrow tasks only.
  - The owner wants more Sonnet subagents for routine work.

**2026-12-12: support coupon results, quick fixes and the next goals.**
- **Support coupon (ASA, Qidi Plus 4):** the overhang printed and its underside is flat where the support came off, but the support does not break away cleanly. Cause found in the G-code: the interface was a crossed grid at full density, twice a solid layer. Details in Q-10 ([print-quality.md](test-prints/print-quality.md)).
- **The print stopped on the filament sensor**, not on temperature: the Klipper log shows `runout event detected` with the chamber at 55 °C ([qidi-plus4.md](research/qidi-plus4.md)).
- **Fixed (`fix/support-grid-45`):**
  - the support grid runs at 45° and 135° across the bed (owner);
  - the interface is one line set per layer, alternating direction;
  - the Z gap setting is labelled "Support interface Z distance" so it can be found (the owner looked for it).
- **Qidi clearance:** the white ducts are about 4 mm above the tip (owner). The profile keeps 13° until the right-hand cylinder is measured.
- **Next goals (owner, 2026-12-12), in order:**
  1. tree supports working (ADR-0017);
  2. the owner's novel support method (ADR-0018);
  3. the coworker build (S25), then the repository clean-up and FOSS preparation (S26).
- **Later on 2026-12-12 (owner):**
  - ADR-0017 v2 agreed: hollow branches (a single wall, owner), dense interface; cone tip, seam tail and trunk infill only if a print asks for them. Built on `feat/tree-supports-v2`.
  - **Supports cut by the layer field** ([ADR-0019](adr/0019-supports-cut-by-the-layer-field.md), proposed): the owner's idea to generate supports as 3D bodies before the field cuts the part. Spike first. Until then the Preview card warns when an anchored part's supports were skipped.
  - mm settings show two decimals (0.25 mm interface Z distance).
  - New FEATURES rows: editable start/end G-code, the end-handshake section, the A1 mini swap mod, the filament library, the part centroid in Preview.
  - Pipeline flowchart: [slicing-pipeline.md](architecture/slicing-pipeline.md).
  - **ADR-0019 accepted** after the spike passed: supports are built as 3D bodies and cut by the part's own layer stack. **Principle (owner): the layer field everywhere**; every feature, supports included, is cut by the field, even if the first coupons fail.
  - Tree branches print a single wall (the first v2 doubled it on merged tops). Handle drags commit on mouse release (bug: they only committed on deselect).
  - **First two-coupon print** (grid and tree side by side, PLA, Qidi Plus 4): started 11:40, interleaved per layer from two slices because the support pattern is still global; **completed** (24 min). Owner's verdict pending.
  - **ADR-0019 v1 merged** (45f124c): grid supports on anchored parts, cut by the part's own layers.
  - The owner's checkout was still on the stale `feat/tree-support` branch (the Qidi `klipper` error dialog); it is on `main` now, and finished work is merged straight into it.
  - **Editable start/end G-code and the end handshake** (owner, for the SwapMod v1), never loaded from project files (SEC-045), reviewed by `security-auditor`.

**2026-12-12, afternoon and evening (all merged into `main`):**
- **Built:**
  - editable start/end/handshake G-code (SEC-045; the owner's SwapMod G-code saved and persisted);
  - grid supports on anchored parts (ADR-0019 v1);
  - **fin supports v1** (ADR-0018; per-island layout; fall-line fins on slopes);
  - **brim** (outer, mouse ears as corner rings) and fin feet, after OrcaSlicer;
  - tree supports 6 to 13 times faster;
  - grid and tree supports now hold the overhang, so waves only bridge the rest (owner's `wave_overhang_quality_issue`);
  - P1S relief measured (6° worst side; non-planar export unblocked);
  - mm settings with two decimals; handle drags commit on release.
- **S25, the coworker build:** `packaging/anticline.spec` (PyInstaller onedir, windowed, contained worker mode, SEC-046), `docs/quickstart.md`, `out/dist/Anticline-alpha-2026-12-12-win64.zip` with a SHA-256.
- **Accepted:** ADR-0015, ADR-0017, ADR-0019 ("the layer field everywhere"). ADR-0020 (organic trees after Orca) is a stub.
- **Prints (Qidi, PLA):**
  - grid and tree coupons broke away cleanly (Q-10 closed);
  - the first fin coupon stopped early, and showed sag on the 30° block (Q-11, hence fall-line fins);
  - a 3-variant fin coupon completed, but the bed was badly out of level after a phantom-touch crash, so the result is not a fair test.
- **Qidi:** its touchscreen sends phantom taps that ran power-loss resume mid-print. Power-loss recovery is off (`plr.cfg`; backups in `%LOCALAPPDATA%\Anticline\printer-backups`). The bed needs a manual level (owner).
- **Next:** the fin coupons on the A1 mini (`out/test-prints/a1mini_fin_coupons_3_pla.gcode`, `a1mini_angled_fin_fall_line_pla.gcode`), then fin v2 from the results. After that the open support items: trees on anchored parts, flat pieces beside a blend, the wall offset, moving flat parts onto the 3D path, and organic trees (ADR-0020). Then S26 (FOSS prep, after the patent research the owner deferred).

**2026-12-15: what "done" means (owner).**
- **Beta, not 1.0,** is the next public milestone: a newcomer installs it, prints a curved-top part on an A1 mini with good quality and working supports, and gets clear refusals for anything unsafe. Unfinished features are labelled as under development.
- **Beta adds:** a printer profile library (Bambu, Prusa post-MK3, Snapmaker, Creality Vanguard, Qidi), marked UNTESTED with a measurement guide; contributor-ready docs before GitHub.
- **80/20 (owner):** the expensive last 20 % is print quality: supports on par with other slicers (port Orca's organic tree to Python, or bind to its C++: to decide, ADR-0020) and many quality experiments.
- **Patents:** the owner wants to pursue fin supports but may not; the coworker `.exe` ships regardless (private distribution).

**2026-12-19 (owner back):**
- **A1 mini fin coupons:** 2 of 3 came loose on the sloped part of the overhang. The G-code shows the wave overhang piling up material on the narrow per-layer strips of a gently sloped underside ([Q-12](test-prints/print-quality.md#q-12-a1-mini-fin-coupons-parts-knocked-loose-on-the-sloped-overhang)). Fall-line fins on the 30° block follow the slope but still sag (Q-11). The Qidi ASA plate also looks like a failure.
- **Decisions (owner):** fix the wave overhang first; fin supports are labelled "in development". **Goal today: make the GitHub repo public.**
- All 43 old local branches are deleted; the unfiltered pre-clean history is kept only as a bundle outside the repo.
- **Public-release prep:** README with real previews, a blending-mode figure and a build GIF (`spikes/readme_media/`); CONTRIBUTING, SECURITY, Code of Conduct, CLA (New York law); 0.1.0b1; coupon models added (CC BY 4.0).
- **Fixed:** the estimate box no longer hides under the Preview bar on scaled screens; "fade from bottom" on a Benchy (225k triangles) sliced in 336 s, now about 56 s (anchor heights remembered across a zone's layers).
- **Printers tab:** the third tab is now Printers (send to printer, later the printer's own web page).
- The public repository starts from a fresh single-commit snapshot; the earlier history is kept offline.
- **Generated anchor surfaces** ([ADR-0021](adr/0021-generated-anchor-surfaces.md)): six shapes from the plate toolbar, fitted to the selected part, saved as shapes (project schema 2), STEP export. Built before the Q-12 wave fix (owner).
- **2026-12-21:** A1 mini Benchy with its cabin roof as an anchor printed a clean, smooth flat roof (owner: "very impressed"). Qidi ASA fin plate: wave beads too thick, rough undersides; next tests are a minimum wave bead thickness and ring overlap (Q-12). v0.1.0b2 released through the new workflow.
- **2026-12-20: Windows installer** (Inno Setup, per-user, `.anticline` association) and a tag-driven release workflow; code signing via Azure Artifact Signing once the owner's identity validation completes ([research](research/installer-and-signing.md)).

**2026-12-26: faster slicing and opening (owner: complex parts with several anchors took up to a minute).** Every step gives bit-identical toolpaths on eleven projects and a Benchy.

| Case | Slice before, s | Slice now, s | Check before, s | Check now, s |
|---|---|---|---|---|
| Benchy (225,706 triangles) through a curved surface, fade from bottom | 52.3 | **9.5** | 1.3 | 0.7 |
| 40 mm cylinder through two generated curved surfaces | 209 | **1.8** | 2.6 | 1.2 |
| The same through four | not measured | **3.9** | 5.0 | 2.3 |
| Multiplane tower (eight anchors) | 7.4 | **1.3** | 0.7 | 0.4 |
| Demo project | 4.0 | **2.0** | 2.7 | 0.8 |

- **Layout of blend layers:** only nearby edges of two surfaces are tested against each other (`slicing.overlay`), each edge once, and a stack whose footprint doesn't change is sized once.
- **Cutting:** sixteen curved layers at a time are cut from a slab of the part, not from the whole refined part.
- **Lifting:** all lines of a fill go onto the curved layer together.
- **Collision check:** coarse height steps first; only the spots they can't clear get the fine ones.
- **Opening projects:** identical files are imported once and, on Windows, up to four small ones side by side with a shared memory cap (security review done). A project with nine CAD parts opens in 2 s, before in 8 s. Cancelling stops a running import at once.
- **Next, if it is ever needed:** cutting (`Solid.section_along`) is still the largest part on dense meshes.

**2026-12-28: several build plates (issue #2, owner: like Orca, one file per plate; [ADR-0027](adr/0027-several-build-plates.md)).**
- **Off the bed:** a part that isn't fully on the bed is left out of the slice, with a notice instead of an error.
- **Plates:** every part is stored in its own plate's bed coordinates, so the slicer and the safety gate didn't change. The app draws the plates around the active one (`model.plate_layout`).
- **Slices:** each plate keeps its own until that plate, a setting or the printer changes. Slice all runs the plates one after the other; a plate that can't be sliced doesn't stop the others.
- **Preview** shows the toolpaths of all sliced plates at once; the slider, estimate and print head are about the active one.
- **Project file:** `schema_version` 3, written only for a project with several plates or a named one. Security review done.
- **Not built:** arranging parts automatically, different settings or filaments per plate.

**2026-12-29: the Printers tab shows the printer's own web page (owner: Fluidd in the tab, its address in the printer settings; [ADR-0029](adr/0029-printer-page-in-the-app.md)).**
- **Klipper printers:** Fluidd or Mainsail inside the app, on Microsoft Edge WebView2. It adds three small files to the installer, no browser engine.
- **Bambu Lab printers** have no web page; the tab says so. Status and camera over the local network would be our own page: open (FEATURES).
- **Packaging fix:** PyInstaller looks libraries up on the PATH and takes the first copy, whoever it belongs to. An app packaged on the owner's PC got Git's OpenSSL and didn't start; releases, built on GitHub, worked but carried about 50 files of a Java installation. The build now sees only Windows and Python, and stops if anything else gets in.
- **To do after 2027-01-09:** the pinned `cadquery-ocp-novtk`, `-proxy` and `-stubs` 8.0.1.1.0 were withdrawn on PyPI ("license fixes in newer release"). They still install from the lock. 8.0.1.2.0 came out on 2026-12-26 and is in quarantine until then; vet it and move the pins.

**2026-12-30: balancing parts that spin (owner; branch `feat/center-of-mass`).** Agreed design:
- **What counts:** the center of mass of what is really printed, from the toolpath. A uniform flow error changes the weight, never the center.
- **Two numbers about an axis:** the offset of the center of mass, and the wobble (the products of inertia), which appears even without an offset when the weight sits on opposite sides at different heights.
- **Two ways to balance:** more or less plastic inside the part in the right places (which way is compared in [ADR-0030](adr/0030-balancing-parts-that-spin.md)), and moving a loose hub inside a part, with the overlap cut from one of them. Moving a hub corrects the offset only.
- **Where:** right-click a part, "Balance…", in a view with only that part, in code areas of its own. The result belongs to the part, is saved in the project and turns with it.
- **Order:** cubic infill (built, the default since 2026-12-30), center of mass in Preview (built), axis from a cylindrical face (built), balancing with the width of the infill lines (built, not printed yet), split cubes, moving a hub, other ways to set the axis. A small validation print with a known imbalance comes before anyone relies on the numbers.
- **First finding:** a hole can make its side heavier. With 15 % infill, the walls around the hole weigh more than the infill that is gone.

### Phase 3+ (post-MVP roadmap, so the reach goals have a home)

The full feature list, with the stage each feature lands in, is in [FEATURES.md](FEATURES.md).

| Phase | Scope |
|---|---|
| 3: Interlocking walls (first after MVP) | **Wall-zone field modulation:** offset the layer field inside a band near the part surface (band width = wall thickness, configurable). Patterns: per-perimeter square wave, sine, zig-zag, user-defined. Read the relevant patent claims before distributing (§8) |
| 4: Non-planar v2 | Partial anchors with lateral blending (Benchy roof); volumetric fields; full region-based infill; toolhead-constrained optimization |
| 5: Breadth + delivery | Profiles for the rest of the Bambu lineup; Qidi Plus 4 (`KlipperPost`); send-to-printer + monitoring; IGES/BREP/3MF/OBJ import polish; installer + code signing |
| 6: Multi-tool + multi-process | Tool changes; toolheads with different geometry (per-tool clearance maps); subtractive (drop-cutter / OpenCAMLib-style); laser/galvo; camera toolhead + vision alignment |
| 7: Multi-axis | Kinematics module with IK; 4/5-axis; parallel mechanisms (e.g. tripteron); 6+-axis robot arms. `tool_axis` already exists in the IR, and full 3D collision (BVH/SDF) arrives here |

---

## 6. Engineering standards (summary; full versions are written in S3)

### 6.1 Workflow
- **Through the MVP:** commit directly to `main`. **After the MVP:** one feature branch per feature, merged into `main` once reviewed.
- **Many small commits with descriptive messages**, for traceability, using Conventional Commits (`feat(slicing): ...`). Local commits may be amended or squashed later where that makes the history clearer.
- Per-feature loop: **spec → tests → implement → self-check → docs → independent review → fix → commit.**
- ADRs (`docs/adr/NNNN-title.md`) for every decision that would be expensive to reverse.

### 6.2 Code and docs
- Typed Python: mypy strict on `src/` and `tests/` (ADR-0007).
- **Docstring template** (Google style plus context sections, so any method can be understood after a context reset):
  ```
  Summary line.

  Context:     where this sits in the pipeline, who calls it, why it exists
  Args:        name (dtype, shape, units): meaning
  Returns:     ...
  Raises:      ...
  Algorithm:   steps in plain words; reference doc/paper if any
  Invariants:  what is guaranteed on output
  Complexity:  time/memory in terms of N vertices / M segments
  ```
- Antipatterns to avoid: Qt imports in the core, god objects (one `Slicer` class that does everything), per-vertex Python loops in hot paths, hidden global state, magic numbers without units, and catch-all `except`.
- Markdown docs: `docs/architecture/overview.md`, a **separate** `class-diagram.md` (Mermaid, regenerated or checked each stage), and `docs/algorithms/*.md` for every non-trivial algorithm.

### 6.3 Performance
- **Data types:** float64 for geometry math, float32 for GPU and bulk IR attributes, small ints for enums. Prefer vectorized over loops.
- **Initial budgets** (revisited in S20):

| Operation | Budget |
|---|---|
| Viewport frame | ≤ 16 ms |
| Import of a 10 MB STEP | ≤ 3 s |
| Slice of the test cube | ≤ 1 s |
| Planar slice of a Benchy | ≤ 10 s |
| App cold start | ≤ 3 s |

- Benchmarks live in the test suite. A regression of more than 20% fails review.

### 6.4 Security and supply chain
- **Dependency vetting checklist** (security-auditor agent): maintainer and activity, known CVEs (pip-audit/OSV), license compatibility, native binaries, transitive dependencies.
- Hash-pinned `uv.lock`; `pip-audit` in pre-commit and before every release.
- **14-day quarantine:** no package release younger than 14 days, and no pre-releases (`[tool.uv] exclude-newer`). The reusable vetting checklist is §3 of [research/dependency-survey.md](research/dependency-survey.md).
- **Treat all imported files as untrusted.** CAD parsing runs in a worker process with a timeout; mesh sizes are bounded; the template engine has no `eval`.
- No network calls without an explicit user action (relevant later for printer upload). The only exception is the update check at startup ([ADR-0028](adr/0028-check-for-updates.md)). A printer's web page loads when the user opens the Printers tab ([ADR-0029](adr/0029-printer-page-in-the-app.md)).
- Rules for files and services:
  - **Project and preset files are data.** They can never trigger command execution. Post-processing scripts are never restored from a project file and need explicit user confirmation.
  - **Any local or network API requires authentication plus Origin/Host checks**, and nothing listens by default.
  - **Printer credentials go in the OS credential store** (Windows Credential Manager), never in plain-text preset files.

### 6.5 Testing
- **Unit tests** per function.
- **Property tests** (hypothesis) for geometry: offsets shrink, layers never cross, flow is conserved.
- **Golden-file tests** for G-code.
- **Round-trip tests:** IR → G-code → reader → IR.
- **Reference oracle:** Orca's output for the same model, compared on totals and timing.
- **UI smoke tests** (pytest-qt).
- Physical prints are logged as test results.

---

## 7. Agent workflow

| Role | Model | Effort | Context | Job |
|---|---|---|---|---|
| Author (main session) | Opus 5.5 | default | full | Design, core algorithms, integration |
| **Reviewer** | **Opus 5.5** | **high** | **fresh; read-only tools** | Reviews each feature diff against the spec + conventions checklist |
| Test writer | Sonnet 5.5 | medium | spec + public API | Writes black-box tests from docstrings/specs, ideally before seeing the implementation |
| Doc writer | Sonnet 5.5 (Haiku 5.5 for mechanical syncs) | low–medium | diff + docs | Updates markdown docs and the class diagram |
| Security auditor | Sonnet 5.5 | medium | lockfile + new deps | pip-audit, license scan, dependency vetting |

**On "unbiased":** what makes a review independent is the reviewer having **no access to the author's reasoning**. It gets only the diff, the spec and the checklist, in a fresh context. Claude Code subagents can run other Claude models, but not other vendors' models.

**Outside second opinions are off by default** (owner decision, 2026-12-05). Reviews stay inside Claude Code. The owner may occasionally ask for one from another vendor's model; that is always an explicit, manual choice, never automated.

The agents are defined in `.claude/agents/*.md` during S3.

---

## 8. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| A1 mini toolhead clearance is small | Limits non-planar slope | Measure in S6. ArcLayer's A1 estimates (3 mm free nozzle height, 12 mm head radius) imply roughly 14°. The MVP tests (5°) are well within that |
| Curving interior layers (the pillar case) is unproven in prior art | The core feature may need a different field method | Numeric prototype in S14 before committing; deform-slice-undeform (option c) stays as the fallback |
| Thickness varies within a layer, so flow varies | Blobs / under-extrusion | Thickness only thins from nominal, ratio ≤ 1/r (1.67 at r = 0.6); prefer lines along contours; smooth flow changes; validate in S18 |
| Bambu firmware / file container constraints | Prints refuse to start | SD card plus plain `.gcode` first; `.gcode.3mf` packaging verified on hardware in S9/S11 |
| Fine segmentation on non-planar paths | Planner stutter | Chordal tolerance plus minimum segment length; test print at speed |
| The bed-levelling mesh adds a Z offset to every move, possibly without subdividing long moves | Non-planar Z is distorted between segment endpoints | Keep non-planar segments ≤ 1–2 mm; probe the full print footprint (research §7.3) |
| Python performance | Slow slicing / preview | Vectorize; profile; Rust kernels; GPU-side scrubbing |
| Licensing contamination (AGPL/GPL sources) | Restricts distribution | **[DECIDE]** project license before reusing any Orca/Bambu/S4 code or profiles. Log every borrowed piece in `THIRD_PARTY.md` |
| Interlocking-wall patent (ADDMAN, ~2040) | Legal exposure when distributing | Build the general wall-zone field modulation (Phase 3) and read the actual claims first. A different name or implementation doesn't change infringement; what matters is whether the printed structure or method falls within the claims. Not legal advice |
| Publishing the repo discloses the owner's own ideas | Loses the option to patent them (strictly so in no-grace-period jurisdictions such as Europe; the US has a 1-year grace period for the inventor's own disclosures) | Keep the repo private until you've decided. If any idea might be worth patenting, talk to a patent attorney and file **before** making the repo public. Not legal advice |
| Scope creep from the reach goals | MVP stalls | Reach goals only get *reserved fields* (e.g. `tool_axis`, `tool_id`) until Phase 3+ |
| OCCT crashes on bad files | App crash | Worker-process import with a timeout |

---

## 9. Open decisions

**Open**
**Owner to-do list**
- [x] Centre all test models on the midplane/origin (done 2026-12-05; all surfaces span x/y −10…10 mm).
- [x] Finalise `wave_surface` (relief lowered) and `collision_surface_test` (a 20° V valley).
- [x] Run the 10-minute viewport hands-on test (passed 2026-12-05) ([checklist](research/viewport-risk-check.md#10-minute-hands-on-checklist-owner)).
- [ ] Make a logo/icon for Anticline (sketching in Inkscape).
- [x] Caliper measurements of the A1 mini toolhead for S6: relief angle 12° at the 0.4 mm nozzle, measured with a goniometer (2026-12-05). The cone start radius (0.2 mm) is an assumption, to re-measure if it matters.
- [ ] Later: a full, accurate CAD model of the A1 mini print head (graphics now; possibly a finer clearance model after the MVP).
- [ ] Connect a projector as a second display and test the floating panel across displays with different scaling (S4 mixed-DPI check).
- [x] *(Optional)* A1 mini CAD: the owner made two heavily modified STEP files from the Bambu A1 mini model (2026-12-05): the print head, and a 10 %-scale copy in case the full-size toolhead is far too large when first placed (S6).
- [x] Licence of `3d_models/`: the test models are CC BY 4.0; the A1 mini print-head CAD (derived from a vendor model) is not in the repository (2026-12-19).

**Resolved (2026-12-19)**
- **Patents: defensive publication** (owner). Fin supports, the blending modes and the rest of the layer-field method are published openly with the public repository instead of being patented. In the US the inventor's own disclosure leaves one year to file (to about 2027-12-19); most other countries have no grace period. Not legal advice.
- **Contributions:** an individual CLA ([CLA.md](../CLA.md), Harmony HA-CLA-I with the any-licence option, New York law), signed through CLA Assistant, so a second licence stays possible.
- **Test models** in `3d_models/` are CC BY 4.0.

**Resolved (2026-12-04 / 05)**
- **Name: Anticline**, the geology term for rock layers folded upward. The Python package is `anticline`, which was free on PyPI as of 2026-12-05.
- Commits go straight to `main` through the MVP, then to feature branches merged into `main`. Many small, descriptive commits.
- Layer height is the maximum vertical gap in a layer, capped by the nozzle; the rest of the layer modulates down from it (§4.3).
- `ctypes` is fine for vendor C APIs later ([ADR-0001](adr/0001-language-and-core-stack.md)). The project gets a Python API, CLI and, later, a public API (§4.1).
- A1 mini defaults come from Bambu Studio's system profiles.
- License: **AGPL-3.0-or-later**, original code first, every borrowed piece logged in `THIRD_PARTY.md` ([ADR-0002](adr/0002-license.md)).
- Rotations: Rx/Ry/Rz about the fixed bed axes, applied X → Y → Z ([ADR-0004](adr/0004-coordinates-units-rotations.md)).
- Native code: none planned. Everything stays in Python, which the owner can review. Rust/PyO3 only if profiling proves it strictly necessary ([ADR-0001](adr/0001-language-and-core-stack.md)).
- Reviews stay inside Claude Code. Outside second opinions happen only by explicit owner choice.
- Layers are labels only. The display has no traditional layer slicing; the layer-field concept is accepted.
- Blending is whole-layer (walls, infill and skin all follow the field). Ambitious scope accepted.
- Anchors get an after-mode: `blend_to_neutral` or `continue` (tentative; the modes are set in [ADR-0010](adr/0010-blending-strategy.md) §4 once it is accepted).
- The orientation cube tests landing, import, the viewport, and placement (translation plus three rotations).
- Stack: Python 3.13 + numpy, `uv` + `.venv`, Rust/PyO3 kernels later.
- Viewport: `pygfx`, chosen from prior art, with a short risk check in S1 (§3.3).
- MVP printer: A1 mini only. MVP output: a G-code file. Sending and monitoring come later.
- Installed size is not a constraint; responsiveness is.
- Interlocking walls: a general wall-zone field modulation, first feature after the MVP.
- Repo housekeeping is done: branch renamed to `main`, `.gitignore` added (ignores `~$*` lock files), models moved to `3d_models/`, duplicate STEP removed by the owner. `.SLDPRT` sources are tracked (they're small).

---

## 10. Research sources consulted for this draft

- Bambu forum: [printing plain G-code on A1/A1 mini](https://forum.bambulab.com/t/gcode-into-bambu-a1/215096), [AMS requires .gcode.3mf](https://forum.bambulab.com/t/ams-with-gcode/73494), [A1 mini firmware history](https://wiki.bambulab.com/en/a1-mini/manual/a1-mini-firmware-release-history)
- [S4_Slicer (GPL-3.0)](https://github.com/jyjblrd/S4_Slicer) · [CurviSlicer open-source release](https://mfx.loria.fr/software/2020/03/23/curvislicer.html) · [PancakeSlicer coverage](https://www.tomshardware.com/3d-printing/3d-printing-developer-creates-self-hostable-non-planar-printing-slicer-pancakeslicer-makes-non-planar-3d-printing-accessible-potentially-leading-to-rapid-community-development) · [Non-planar printing wiki](https://github.com/3D-Printing-Discord/wiki/wiki/Non-Planar-Printing)
- [cadquery-ocp on PyPI](https://pypi.org/project/cadquery-ocp) · [cadquery-ocp-novtk on PyPI](https://pypi.org/project/cadquery-ocp-novtk/)
- Brick layers: [Hackaday: post-processor](https://hackaday.com/2025/01/23/brick-layer-post-processor-promising-stronger-3d-prints-now-available), [Hackaday: patents](https://hackaday.com/2024/11/09/brick-layers-the-promise-of-stronger-3d-prints-and-why-we-cannot-have-nice-things), [Fabbaloo: patent status](https://www.fabbaloo.com/?p=229784)
