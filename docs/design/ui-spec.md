# Anticline UI spec (S4 / S5)

**Mockup:** [Anticline UI design canvas](https://claude.ai/artifact/FjapfeYWXPvRNr8Wom4wTG), private. It has four artboards: Prepare (interactive), all sections collapsed, Preview, and the third tab's stub (now Printers).

**Status (2026-12-05):** the owner signed off on the Prepare design (canvas v20). Preview and Printers stay rough sketches and get their own pass when their stages arrive (S8 preview, phase 5 printers).

**Purpose:** the single description of Anticline's main window. It's the brief for the Claude Design mockup and the reference for the Qt implementation. Owner decisions are recorded in [PLAN S4](../PLAN.md). Technical constraints come from [ADR-0003](../adr/0003-viewport-renderer.md) and the [overlay-panel spike](../research/overlay-panel-spike.md).

## Logo (owner artwork, 2026-12-05)
- **Application icon** (window, taskbar, later the exe): the full-colour mark (`anticline/ui/assets/app_icon.png`).
- **Top-bar logo:** the single-colour two-stripe mark (`assets/mark.png`, owner's choice after the first review), tinted to the theme's text colour because the bar is dark, with about 10 px between the mark and the name.
- **Loading indicator** (future): the three ascending bars (`assets/loading_mark.png`).

## Principles
1. **Familiar first.** Layout and wording close to Bambu Studio and OrcaSlicer, so their users are productive immediately.
2. **Viewport first.** The 3D scene fills the window. Controls float over it and collapse out of the way.
3. **Dark only.** No light theme.
4. **Sleek and quiet.** Few borders, soft elevation, one accent colour, and motion only to explain state changes (≤ 150 ms).
5. **Fast.** Nothing in the UI may drop the viewport below 60 fps.

## Window layout

```
┌───────────────────────────────────────────────────────────────────────────┐
│ ▲ Anticline   [New][Open][Save][Import]  ↶ ↷    Prepare | Preview | Printers      [Slice] [Export G-code] ⚙ │  ← top bar
├───────────────────────────────────────────────────────────────────────────┤
│ ╭────────────────────╮          [⊕ Import][✥ Move][⟳ Rotate][⤢ Scale][▭ Lay flat][⬇ Drop][🗑]    ╭───╮ │
│ │ ▾ Printer          │                    (floating plate toolbar)                         │cube│ │
│ │ ▾ Filament         │                                                                      ╰───╯ │
│ │ ▾ Process  ⌕  Adv ○│                                                                            │
│ │   Global | Objects │                     3D viewport (build plate)                             │
│ │   ▸ Quality        │                                                                            │
│ │   ▸ Walls  ...     │                                                                            │
│ │ ▾ Objects          │                                                                            │
│ │   ▸ Plate 1        │                                                                            │
│ ╰────────────────────╯                                                                            │
│  XYZ triad   [selection info card]                                    RTX 3070 · 118 fps · 8.4 ms │
└───────────────────────────────────────────────────────────────────────────┘
```

### Top bar (about 44 px, solid, darkest surface)
- **Left:** app mark + "Anticline". Then File actions (New, Open, Save, Import), **Settings** (cog icon; opens general software configuration), and Undo / Redo.
  - **Hover-expanding labels** (owner feedback, 2026-12-05): each of these buttons is icon-only at rest. On hover or keyboard focus it widens over about 220 ms (eased; owner feedback 2026-12-05: 150 ms felt jumpy) to show its name, and collapses when the pointer leaves. **A label only opens if it would not reach the tabs** (owner feedback). The verbose tooltip still appears after the usual delay.
  - The floating plate toolbar stays icon-only, so its neighbours don't shift.
- **Every button has a verbose hover description** (owner feedback, 2026-12-05): what it does, how to use it, and its shortcut. Example: "Lay flat on face: click any face of the selection to place that face down on the plate (F)".
- **Centre:** tabs **Prepare | Preview | Printers**, styled as text tabs with an accent underline on the active one. Printers is described below.
  - **The tabs are fixed at the window's horizontal centre** (owner feedback, 2026-12-05). They don't move when a hover label expands, and they sit in the same place on every workspace. The left and right groups lay out around them; a minimum window width keeps them from overlapping.
  - **Narrow windows** (owner feedback after the first hands-on, 2026-12-05, e.g. a half-screen snap): the bar degrades in steps until nothing overlaps: (1) the three tabs collapse into one "Prepare ▾" button with a workspace menu, still centred; (2) the app name hides; (3) the output button shortens its text ("Export", "Send", "Recipe").
  - **Minimum window size: 720 × 480 px** (logical). Small enough for a half-screen snap on a 1536 × 816 (250 %) display, big enough that nothing clips; the floating panel scrolls below that height.
  - The output split button reserves room on the right for its chevron (owner feedback: the text clipped it).
- **Right:** **Slice** (primary accent button) and an **output split button** (Bambu/Orca style; owner feedback):
  - The main part runs the chosen destination, and is disabled until the plate is sliced.
  - The arrow opens a menu: **Export G-code file** (MVP), **Send to printer** (phase 5).
  - The last pick becomes the button's label.
- The window keeps the native Windows title bar, in dark mode. No custom frameless chrome in the MVP: native window behaviour like snap stays intact.

### Viewport (everything below the top bar)
- Shows the build plate: the A1 mini's 180 × 180 mm textured plate with a subtle 10 mm grid, origin marker, and outline in a dim accent. Its label includes the printer name from the active machine config ("Bambu Lab A1 mini · Textured PEI plate · 180 × 180 mm") and **lies flat in the plate plane, hanging off the front edge** (about 7 mm in front of it, outside the printable area, so no model can cover it). It's a decal or texture on the bed mesh, so it turns with the plate in 3D (owner feedback).
- **The default camera is a true perspective view from the front-left at about 33° elevation.** The mockup's scene is computed from the real STEP geometry with that camera, so the orientation cube's notch and the 5° roof read correctly.
- **The overlays below are drawn by the renderer, not Qt widgets:**
  - **view cube + XYZ triad**, bottom-left, as one widget about 84 px across (owner feedback: the quick-select cube belongs with the triad, enlarged about 30%). Click a cube face for a standard view; the axes run from the cube's front-left-bottom corner in the bed frame. Face labels are **single letters lying flat on each face**: T, F, L, R, B (back), and "bot" for the bottom (owner feedback).
  - FPS/GPU text, bottom-right: small, monospace, 60% opacity
  - **toolhead orientation gizmo**, top-right (S5/S6), replacing a view cube. It shows the machine config's own toolhead model in a small overlay scene that shares the main camera's rotation, so it always matches the view. Click resets the view; drag orbits.
- **The floating plate toolbar** sits top-centre: Import, Move, Rotate, Scale, Lay flat, Drop to plate, Delete. It's an icon row in a pill-shaped translucent container, like Bambu's. *As built (S5 step 4c):* Import, **Handles**, Lay flat, Drop to plate, Delete. pygfx's transform gizmo combines move (arrows, planes), rotate (spheres) and scale (cubes, centre) handles in one widget, so one Handles toggle replaces separate Move/Rotate/Scale modes; separate modes would need a custom gizmo. The toolbar is a floating tool window like the panel (ADR-0003).
- **The selection info card** sits **bottom-right, stacked above the FPS readout** (owner feedback). It shows the object's name, dimensions (mm) and volume, and is small and translucent.
  - **Hover** a part to show its card temporarily.
  - **Click** a part to select it; the card stays until you click empty space or press Esc.
  - With nothing hovered or selected, there's no card.

### Left floating panel (the main control surface)
- **Geometry:** about 374 px wide (widened 10% from 340 px, owner feedback 2026-12-05), 12 px from the viewport's top and left edges, corner radius 12 px.
- **Look:** darker translucent surface (about 88% opacity) with a soft shadow. The 3D scene shows faintly through it.
- **Max height:** the viewport height minus margins. Content scrolls inside it.
- **Implementation:** a separate frameless top-level window (spike-proven). It hides during snap/maximise and re-places itself once the window geometry settles.
- **Sections** (each collapses to a flat title bar with a chevron; when every section is collapsed the panel is only those bars tall, and the viewport is visible and clickable below it):
  1. **Printer:** a machine dropdown (from `anticline_config.json`) with a pencil icon to edit, plus plate type (Textured PEI) and nozzle (0.4).
  2. **Filament:** a preset dropdown with a colour swatch and a pencil icon (single slot in the MVP).
  3. **Objects** (placed above Process; owner feedback, 2026-12-05): a tree list, Plate → objects → children. The list has a visible outline and sizes to its rows: at least 3 rows tall, scrolling beyond 8 (owner hands-on, 2026-12-05).
     - Object types, each with its own icon: **Part**, **Anchor surface**, **Modifier**, **Keep-out** and **Layer field** (holds layer-field modifiers such as the blend mode and wall-zone modulation).
     - Each row has a visibility eye and a "has overrides" dot.
     - **Collapsed by default in Global mode; opens when Objects mode is selected**, and closes again on returning to Global.
     - **Selecting a row** selects the object in the viewport (and the other way round), switches the panel to Objects mode, and shows **that object's editable settings** in place of the process list:
       - Parts: placement (X/Y/Z, Rx/Ry/Rz, scale) plus per-object overrides that inherit Global until changed.
       - Anchors: source, slope, toolhead slope limit, after-anchor mode.
       - Layer fields: mode, thickness range, blend layers, wall-zone modulation.
       - Keep-outs: shape, size, margin, what to avoid.
     - Per-object settings have no Quick Access pins.
  4. **Process:**
     - Preset dropdown with pencil and save icons.
     - A **Global | Objects** segmented switch. Objects shows the selected object's settings (see Objects above).
     - A header row with a **search field** (magnifier; Ctrl+F) and an **Advanced** toggle, drawn as a **sliding switch**, not a checkbox (owner feedback after the first hands-on, 2026-12-05). **Advanced is off by default.**
     - **High-level groups** (Bambu-style): **Quality**, **Strength** (walls, shells, infill), **Speed**, **Non-planar**, and Support (disabled, "coming later"). Cooling and retraction live in the filament and printer presets.
     - **Quick Access** (owner feedback, 2026-12-05): with Advanced off, the panel shows *only* Quick Access, i.e. the defaults plus your pinned settings, each under its high-level group. **Defaults:** layer height (max), wall loops, top shell layers, sparse infill density, outer wall speed, min layer ratio. Defaults can be unpinned like any setting. **There is no bulk reset in the panel** (owner feedback: too easy to wipe by accident). If a reset exists, it lives under Settings, behind a confirmation dialog.
     - **Group accordion in Advanced** (owner feedback, 2026-12-05): with Advanced on, each group header is a button with a chevron (▸ closed, ▾ open) and a dim count ("5 settings") while closed. **All groups start closed.** Opening one closes whichever group was open, and clicking the open header closes it, so at most one group is open. Quick Access (Advanced off) keeps its short groups expanded, and while a search is active every group with a match stays expanded so you can see all the hits (both confirmed by the owner).

### Setting rows
- `label …… [value][unit]`, with right-aligned numeric fields and the unit in a dim colour (mm, mm/s, °C, %).
- **Choice settings are dropdowns** (owner feedback, 2026-12-05): any setting with a fixed list of values (seam position, infill pattern, after anchor, keep-out shape, ...) shows a dropdown spanning the value and unit columns. In the settings model every text setting has `choices`, so the panel picks the widget from the setting's type: number → field, choice → dropdown, on/off → toggle.
- **Modified marker and reset** (owner feedback): when a value differs from its preset, an orange dot appears before the label and a **↺ reset button** appears beside the name. Its tooltip names the preset value ("Reset Line width to the preset value (0.42 mm)"), and one click restores that single setting. At the preset value there's no button.
- **Pin:** with Advanced on, every setting row ends in a **+** (add to Quick Access) or a filled **pin** (already in Quick Access; click to remove). Icons, not text (owner: pin, not a star). Pins persist per user in their preferences, not in presets or projects.
- **Search:** typing filters every setting, Advanced included, across all groups. Matching text is highlighted, and each result has **+** to pin it. Esc clears the search.
- **Hovering a setting's name shows a verbose description** (owner feedback): what it does, the trade-off, and typical values or the default. The cursor becomes a help pointer. The text comes from the settings schema's `help` metadata, so the UI and the docs stay in sync.
  - **Help card layout** (owner feedback, 2026-12-05): a fixed-width card (about 300 px) whose text wraps downward. A **title row** shows the setting name with its preset value dimmed on the right ("Preset 0.20 mm"; object settings show their group instead), then a **divider line**, then the verbose description. It appears after about 450 ms of hover. In Qt it's a custom tooltip window that follows the cursor and flips to stay on screen; the mockup opens it above the name so the panel's edge doesn't clip it.

### Preview tab
- **Same panel**, with these sections:
  - **Legend:** a colour-by dropdown (feature, speed, local thickness, flow), with swatches and a gradient bar.
  - **Statistics:** estimated time, filament (m, g), moves.
  - **Visibility:** toggles per feature (travel, walls, infill, …).
- **The playhead sits at the bottom centre of the viewport:**
  - A wide horizontal scrubber that **scrubs by sequence/time** (not layers), with play/pause, step forward/back and the current time.
  - A thin vertical **"show up to" slider** on the right edge (optional view). It has an **up-arrow icon, not "Z"**, and shows a percentage. It clips by **layer-field level**, so the cut follows the curved layers instead of a flat Z height (owner feedback: "Z" would mislead when layers aren't flat). Flat section planes stay a separate, later tool.
  - The toolhead ghost follows the playhead.

### Printers tab
- **The selected printer's own web page** (Fluidd or Mainsail) fills the tab ([ADR-0029](../adr/0029-printer-page-in-the-app.md)).
- **Strip above it:** printer name, address, "not encrypted" for `http`, then Reload, Open in browser and Change address.
- **Card instead of the page** while there is none: enter the address, connecting, no answer, no page for Bambu Lab printers, or WebView2 missing.
- **The address** can also be entered at the top of the printer settings (pencil).
- Later: send to printer, and status of Bambu Lab printers (FEATURES, phase 5).

## Visual language (starting tokens; Claude Design may refine them)
| Token | Value | Use |
|---|---|---|
| `bg.app` | `#0F1113` | top bar, deepest surface |
| `bg.viewport` | `#16191D` → `#0C0E10` vertical gradient | behind the plate |
| `surface.panel` | `rgba(20, 22, 26, 0.88)` | floating panel |
| `surface.raised` | `#1E2126` | inputs, rows on hover |
| `surface.overlay` | `#262A30` | menus, tooltips |
| `border.subtle` | `#2C3138` | dividers (use sparingly) |
| `text.primary` | `#E6E8EB` | |
| `text.secondary` | `#9AA3AD` | labels, units |
| `text.disabled` | `#5C636B` | |
| `accent` | `#2FB67C` | primary buttons, active tab, focus ring (green, familiar to Bambu/Orca users) |
| `accent.modified` | `#F0A030` | modified-setting dot |
| `danger` | `#E5534B` | errors, collision markers |
| `radius.panel` / `radius.control` | 12 px / 6 px | |
| `space` | 4 / 8 / 12 / 16 / 24 px | |
| `font` | Segoe UI Variable (Windows), Inter fallback; 13 px base, 11 px captions, 15 px section titles; numeric fields tabular | |
| `icons` | 1.5 px line icons (Lucide-style), 16 / 20 px | |
| `motion` | 120–150 ms ease-out for collapse, hover, tab change | |
| `scrollbar` | 8 px thin; thumb `rgba(154,163,173,0.35)`, `0.55` on hover; transparent track | every scroll area (owner feedback) |

## Out of scope for the mockup
A real 3D render (a stylised static plate is enough), G-code preview data, and menus beyond the top-level actions.

## Qt implementation notes
- Tokens become one Qt stylesheet (QSS) plus a small palette module. No colours hard-coded in widgets.
- **The floating panel is a top-level frameless translucent window** owned by the main window.
- Viewport overlays (triad, FPS, view cube, playhead ghost) are drawn in pygfx. **No Qt widgets over the canvas.** The plate toolbar and the selection card get the same overlay-window treatment as the panel.
- Settings widgets are generated from the msgspec schema metadata (label, unit, range, choices and their labels, group, Quick Access default, help); the widget type follows the value type.
