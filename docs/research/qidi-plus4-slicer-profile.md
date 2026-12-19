# QIDI Plus 4 profiles in QIDI Studio: machine, default PLA process and filament

**Question:** what does QIDI's own slicer (QIDI Studio, `QIDITECH/QIDIStudio`) define for the printer "Qidi Plus4" with the 0.4 mm nozzle — bed shape, height, exclusions, nozzle and layer limits, start/end/layer-change G-code, flavour, E mode, retraction, motion limits and default PLA temperatures — and under what licence?

Researched 2026-12-11. Everything is read from JSON and C++ source text on GitHub; nothing was downloaded, built or run. Values marked **(unverified)** could not be confirmed from a primary source. Values marked **(our reading)** are my interpretation of raw data, not a statement QIDI makes.

Context read: [../PLAN.md](../PLAN.md) (§1 first-printer target, §4.3 IR and post-processing), [../FEATURES.md](../FEATURES.md) (printers table: "Qidi Plus 4 (Klipper post-processor)", phase 5) and [p1s-h2d-profiles.md](p1s-h2d-profiles.md) (same method, same kind of source pin).

---

## 0. Correction to the question's premise

Two small corrections, both useful for finding the files again:

- **There is no `resources/profiles/Qidi/` folder.** The printers are grouped by *series*. The Plus 4 is `X-Plus 4` in **`resources/profiles/X 4 Series/`**, alongside `X-Max 4`. The series manifest is `resources/profiles/X 4 Series.json` ([series manifest]).
- **QIDI Studio is a Bambu Studio fork, not literally an OrcaSlicer fork.** Its README says "QIDIStudio is based on [BambuStudio] … Thanks to Bambulab, PrusaSlicer and OrcaSlicer" ([README]). The `klipper` G-code flavour, the `"@X4"` filament naming, the settings `skeleton_infill_density`, `apply_top_surface_compensation`, `slowdown_*_height` and the `QDS`/`QDT` markers in the source show OrcaSlicer-derived code merged in, but the project's own statement of lineage is Bambu Studio. **(our reading of the README plus those identifiers)**

## 1. Source pin and conventions

| Item | Value |
|---|---|
| Repository | `QIDITECH/QIDIStudio`, https://github.com/QIDITECH/QIDIStudio |
| Licence | **AGPL-3.0** ([LICENSE] is the GNU AGPL v3 text; GitHub reports SPDX `AGPL-3.0`; README §License states it) |
| **Pin used here** | **tag `v2.07.02.73`** = commit `403b619d56147160bb883e94f95a7951245bc6d0`, dated **2026-10-19** ([commit]) |
| App version at the pin | `SLIC3R_VERSION "02.07.02.73"` in `version.inc` ([version.inc]) |
| `main` at research time | `21d47457919212b8af3f97705716c261b97be559`, 2026-11-05. **Every file cited below has an identical blob SHA on `main` and at the tag**, so the values are current |
| Last change to the Plus 4 0.4 nozzle machine file | commit `700514cfad`, 2026-10-07, "update resource" (GitHub commits API, path filter) |

All raw URLs use the pattern
`https://raw.githubusercontent.com/QIDITECH/QIDIStudio/v2.07.02.73/resources/profiles/X%204%20Series/<path>`.

### 1.1 Files used, with blob SHAs

| File (under `resources/profiles/X 4 Series/`) | Blob SHA | Size |
|---|---|---|
| `machine/Qidi X-Plus 4 0.4 nozzle.json` (the machine leaf) | `f08a29d4b259d5849ce0f185c7c0735108eec5b4` | 7777 B |
| `machine/Qidi X-Plus 4.json` (machine_model) | `5eb33df84b30eb8aacedd58101b2f67d6bc8cd88` | 1175 B |
| `machine/fdm_machine_x_common.json` (**the inherited base**) | `05790c80e643dae16776e4848297b119b3dd016d` | 4913 B |
| `process/0.20mm Standard @XPlus4.json` | `50c5bbd7a0c872efe6759caded7ab7ef1273a88f` | 544 B |
| `process/fdm_process_common.json` (inherited by every process) | `b951fe283640a9b2ba50a000cbd92634a0a4467a` | 6921 B |
| `filament/Generic PLA @Qidi X-Plus 4 0.4 nozzle.json` | `c1567f7365b0322852d9ab839b15d553c3aad228` | 280 B |
| `filament/Generic PLA.json` (name `Generic PLA@X4`) | `9423a7bc58eb87906d606a74349369da5480d4eb` | 909 B |
| `filament/QIDI PLA Basic @Qidi X-Plus 4 0.4 nozzle.json` | `8874f74f9bc630effef308fd361ec59f8406f42f` | 286 B |
| `filament/QIDI PLA Basic.json` (name `QIDI PLA Basic@X4`) | `69963296f95543a5f7928dad4b7619f74644b7fa` | 878 B |
| `filament/QIDI PLA Rapido @Qidi X-Plus 4 0.4 nozzle.json` (**QIDI's default PLA**) | `eff8eee469c97f111dcdbd79eddd8e8a8c3aef22` | 288 B |
| `filament/QIDI PLA Rapido.json` (name `QIDI PLA Rapido@X4`) | `b791ceab54c37bcb042978d6e07cf3c235c02690` | 834 B |
| `filament/fdm_filament_common.json` (inherited by every filament) | `c0b0ad5c7328a5d137df367e89d82f0e9b1d85b8` | 4020 B |

Also used: `resources/printers/QD_PLUS4.json` (`5e3f50d16450fa7763b3746f943fe0dc143001fe`, licence-independent product feature flags), `src/libslic3r/PrintConfig.cpp` (`683c48418634c3338f198a17072d53473e14ca25`), `src/libslic3r/GCodeWriter.cpp` (`a06815ef5161aef3dcfddc2729e28a25c4940848`), `src/slic3r/GUI/PartPlate.cpp` (`f3a3af69e5b67c4a50dc4e8b106d430aedb4b9d1`).

### 1.2 How the profile inherits

```
machine   X-Plus 4 0.4 nozzle        -> fdm_machine_x_common      (its only parent; the base has no "inherits")
process   0.20mm Standard @XPlus4    -> fdm_process_common
filament  Generic PLA @Qidi X-Plus 4 0.4 nozzle -> Generic PLA@X4 -> fdm_filament_common
          QIDI PLA Basic @Qidi X-Plus 4 0.4 nozzle -> QIDI PLA Basic@X4 -> fdm_filament_common
          QIDI PLA Rapido @Qidi X-Plus 4 0.4 nozzle -> QIDI PLA Rapido@X4 -> fdm_filament_common
```

Each series folder carries its **own** copy of `fdm_machine_x_common`, `fdm_process_common` and `fdm_filament_common`; the X 3, X 4 and X 5 copies have different blob SHAs. Anything a key does not set anywhere in the chain falls back to the application default in `PrintConfig.cpp`, which is how `use_relative_e_distances` is resolved (§6).

The three other nozzle variants inherit the 0.4 mm leaf and override only a few keys:

| Nozzle | `min_layer_height` | `max_layer_height` | `retraction_length` | `default_print_profile` |
|---|---|---|---|---|
| 0.2 mm | 0.04 mm | 0.14 mm | 0.4 mm | `0.10mm Standard @XPlus4 0.2 nozzle` |
| **0.4 mm** | **0.08 mm** | **0.28 mm** | **0.8 mm** | **`0.20mm Standard @XPlus4`** |
| 0.6 mm | 0.12 mm | 0.42 mm | 1.4 mm (and `retraction_minimum_travel` 3 mm) | `0.30mm Standard @XPlus4 0.6 nozzle` |
| 0.8 mm | 0.16 mm | 0.56 mm | 3 mm (and `retract_length_toolchange` 3 mm) | `0.40mm Standard @XPlus4 0.8 nozzle` |

[0.2 leaf] [0.6 leaf] [0.8 leaf]

---

## 2. Build volume, bed shape and exclusions

| Key | Value | Where set |
|---|---|---|
| `printable_area` | `["0x0","305x0","305x305","0x305"]` → a **305 x 305 mm** rectangle, origin front-left, +Y to the back | machine leaf only (the base has none) |
| `printable_height` | **280 mm** | machine leaf `"280"`, base also `"280"` |
| `bed_exclude_area` | **13 points** (list below) | machine leaf only |
| `bed_model` / `bed_texture` | `X-Plus 4_bed.stl` / `X-Plus 4_bed.svg` | machine_model |
| `default_bed_type` | `Textured PEI Plate` | machine_model |
| `not_support_bed_type` | `Engineering Plate;Supertack Plate` | machine_model |
| `image_bed_type` | `O` | machine_model |
| `model_id` | `QD_PLUS4` | machine_model |
| `printer_variant` | `0.4` | base |
| `printer_structure` | `corexy` (toolhead X/Y, **bed moves in Z**) | base |
| `printer_arch` (app-side) | `core_xy` | `resources/printers/QD_PLUS4.json` |
| `retract_lift_below` | 279 mm | machine leaf |
| `nozzle_volume` | 122 mm³ (base says 150) | machine leaf |
| `nozzle_type` | `hardened_steel` | base |
| `nozzle_diameter` (model) | `"0.4;0.2;0.6;0.8"` — the nozzle options offered | machine_model |

Sources: [leaf] `printable_area`, `printable_height`, `bed_exclude_area`, `retract_lift_below`, `nozzle_volume`; [base] `printable_height`, `printer_structure`, `nozzle_type`, `printer_variant`; [machine_model] for the model-level keys.

**The 305 x 305 x 280 mm volume is what the slicer uses.** I did not find a QIDI product page I could fetch, so I cannot confirm it against the marketing spec sheet. **(unverified against QIDI's spec; the profile is the primary source here.)**

### 2.1 `bed_exclude_area` verbatim and what it probably means

```json
["0x305", "0x302", "35x302", "35x305",
 "305x305", "305x305", "305x305", "305x20",
 "293x20", "293x0", "305x0", "305x20",
 "305x305"]
```

Read in groups of four (the only unit QIDI Studio's `PartPlate` understands — `if (index % 4 == 0)` resets a box and `if (index % 4 == 3)` pushes it), this is:

| Group | Points | Region | Reading |
|---|---|---|---|
| 1 | `0x305, 0x302, 35x302, 35x305` | x 0–35, y 302–305 → **35 x 3 mm at the rear-left** | a real keep-out strip at the rear of the plate |
| 2 | `305x305, 305x305, 305x305, 305x20` | x 305, y 20–305 → **zero width** | degenerate, no area |
| 3 | `293x20, 293x0, 305x0, 305x20` | x 293–305, y 0–20 → **12 x 20 mm at the front-right** | a real keep-out box at the front-right of the plate |
| 4 | `305x305` | single point | **incomplete — dropped** (the loop only closes a box at `index % 4 == 3`) |

**(our reading)** of groups 1–3; QIDI does not say what they are for. The likely candidates are the rear cable/Z region and a front-right wipe or calibration-line area (`resources/printers/QD_PLUS4.json` sets `has_cali_line: true`), but that is inference.

Two things are worth saying plainly: the array has **13 points, not a multiple of 4**, so it is malformed as a quad list; and the second group is degenerate. `PartPlate::calc_bounding_boxes()` therefore produces two non-trivial exclusion boxes and ignores the rest. The polygon-building path (`generate_exclude_polygon`) has a special case for exactly 4 points and otherwise treats the whole list as one polygon, so a 13-point list does not describe clean rectangles there either. **(unverified: whether the GUI or the CLI trips over this; I read the code, I did not run it.)**

For Anticline this is enough to model two keep-outs: `[0,302]..[35,305]` and `[293,0]..[305,20]`, worth an owner decision rather than silent adoption (§13).

---

## 3. Nozzle and layer-height limits (0.4 mm)

| Key | Value | Where |
|---|---|---|
| `nozzle_diameter` | `["0.4"]` mm | machine leaf |
| `min_layer_height` | **0.08 mm** | base |
| `max_layer_height` | **0.28 mm** | base |
| `printer_variant` | `0.4` | base |

The process presets offered for the 0.4 mm nozzle run from `0.08mm Extra Fine @XPlus4` to `0.28mm Extra Draft @XPlus4`, i.e. exactly the machine limits. Full list in [series manifest]: 0.08 Extra Fine, 0.08 High Quality, 0.12 Fine, 0.12 High Quality, 0.16 Optimal, 0.16 High Quality, 0.20 Standard, 0.20 Strength, 0.24 Draft, 0.28 Extra Draft.

**For Anticline's "t_min never below the printer's minimum layer height" rule** (FEATURES, layer-field row), the Plus 4 gives 0.08 mm, the same as the A1 mini, and a 0.28 mm maximum.

---

## 4. Kinematics and motion limits

All from [base] `fdm_machine_x_common`; the machine leaf does not override any of them.

| Key | Value (mm/s, mm/s²) |
|---|---|
| `machine_max_speed_x` / `_y` | **600 / 600** |
| `machine_max_speed_z` | **20** |
| `machine_max_speed_e` | **30** |
| `machine_max_acceleration_x` / `_y` | **20 000 / 20 000** |
| `machine_max_acceleration_z` | **500** |
| `machine_max_acceleration_e` | 5000 |
| `machine_max_acceleration_extruding` | 20 000, 20 000 |
| `machine_max_acceleration_retracting` | 5000, 5000 |
| `machine_max_acceleration_travel` | 9000, 9000 |
| `machine_max_jerk_x` / `_y` / `_z` / `_e` | 9 / 9 / **4** / 4 |
| `machine_min_extruding_rate` / `_travel_rate` | 0 / 0 |

Other machine keys that matter: `machine_pause_gcode: "M0"`, `machine_load_filament_time: 35 s`, `machine_unload_filament_time: 35 s`, `machine_switch_extruder_time: 0`, `single_extruder_multi_material: 1`, `support_chamber_temp_control: 1`, `support_box_temp_control: 1`, `is_support_multi_box: 1`, `auxiliary_fan: 1`, `fan_direction: right`, `thumbnail_size: 272x272/PNG, 96x96/PNG`, `silent_mode: 0`.

Temperature ceilings are **not** in the profile — they are in `resources/printers/QD_PLUS4.json`:

| Limit | Value |
|---|---|
| `nozzle_temp_range` | 0–**375 °C** |
| `bed_temp_range` | 0–**125 °C** |
| chamber | `support_chamber: true`, `support_chamber_temp_edit: true`, `support_chamber_temp_edit_range: [0, 65]` → **0–65 °C** |
| enclosure | `printer_is_enclosed: true`, `support_chamber_fan: true`, `support_timelapse: true` |

**Consequence for non-planar work.** With a bed-in-Z corexy and `machine_max_speed_z = 20 mm/s`, Anticline's slope cap `v_xy <= v_z,max / tan θ` (PLAN §S10) gives, **(our arithmetic)**:

| Layer slope | Max XY speed |
|---|---|
| 5° | 20 / tan 5° = **229 mm/s** |
| 11.5° (the A1 mini's limit) | 20 / tan 11.5° = **98 mm/s** |
| 15° | 20 / tan 15° = **75 mm/s** |
| 20° | 20 / tan 20° = **55 mm/s** |

Z acceleration of 500 mm/s² is also much lower than the A1 mini's 1500 mm/s², so steep climbs will be planner-limited. **(our estimate; no QIDI statement about the Klipper planner's per-axis vs vector limits was found.)**

Toolhead clearance envelopes in the leaf: `extruder_clearance_max_radius: 72 mm`, `extruder_clearance_height_to_rod: 32 mm`, `extruder_clearance_height_to_lid: 135 mm`. **No relief angle or clearance cone is published anywhere in the profile**, so these are placeholders only (same situation as the P1S/H2D, see [p1s-h2d-profiles.md](p1s-h2d-profiles.md) §3).

---

## 5. Retraction and wipe

All from [base]; the leaf does not override for 0.4 mm.

| Key | Value |
|---|---|
| `retraction_length` | **0.8 mm** |
| `retraction_speed` | **30 mm/s** |
| `deretraction_speed` | 30 mm/s |
| `z_hop` | **0.4 mm** |
| `z_hop_types` | `Auto Lift` |
| `retract_when_changing_layer` | 1 |
| `retraction_minimum_travel` | 1 mm |
| `retract_before_wipe` | 0 % |
| `wipe` | 1 |
| `retract_restart_extra` / `_toolchange` | 0 / 0 |
| `retract_length_toolchange` | 2 mm |
| `enable_long_retraction_when_cut` | 2 |

Unlike Bambu's profiles, there is **no separate `retract_lift` pair**: Orca-style `z_hop` + `z_hop_types` ("Auto Lift" = hop only when the travel crosses already-printed material) replaces them. **(our reading of the key names; no QIDI documentation of "Auto Lift" was found.)**

---

## 6. E mode and G-code flavour

| Item | Value | Source |
|---|---|---|
| `gcode_flavor` | **`klipper`** | [leaf] and [base], both explicit |
| Flavour values QIDI keeps in the enum | only `marlin` and `klipper`; every other Orca flavour is commented out | `PrintConfig.cpp` |
| `use_relative_e_distances` | **not set in any QIDI profile** → application default, which QIDI Studio sets to **`true`** | `PrintConfig.cpp` |
| QIDI's tooltip for that key | "If your firmware requires relative E values, check this, otherwise leave it unchecked. **Must use relative e distance for QIDI printer**" | `PrintConfig.cpp` |
| Effect in the writer | with `true` and a Klipper/Marlin flavour, `GCodeWriter::preamble()` emits `M83 ; use relative distances for extrusion`; `reset_e()` then emits nothing instead of `G92 E0` | `GCodeWriter.cpp` |
| Practical confirmation | the profile's own start G-code contains a bare `M83`, and the layer-change block contains `G92 E0` (harmless in relative mode) | [leaf] |

So: **Klipper, relative E, 1.75 mm filament** (`filament_diameter: ["1.75"]` in [filament_common]). Upstream OrcaSlicer also defaults `use_relative_e_distances` to `true` (checked at `SoftFever/OrcaSlicer` `main`, `src/libslic3r/PrintConfig.cpp`), so this is not a QIDI change — only the tooltip is QIDI's.

---

## 7. G-code templates, verbatim

Quoted under **AGPL-3.0** (§10). Line breaks are exactly as stored in the JSON (the JSON escapes them as `\n`). `{...}` is the slicer's expression syntax, `[...]` a placeholder — Anticline's `post.template` already handles the same two forms.

### 7.1 `machine_start_gcode` — [leaf], identical in [base] except for ` EXTRUDER=[initial_no_support_extruder]`

```
PRINT_START BED=[bed_temperature_initial_layer_single] HOTEND=[nozzle_temperature_initial_layer] CHAMBER=[chamber_temperatures] EXTRUDER=[initial_no_support_extruder]
SET_PRINT_STATS_INFO TOTAL_LAYER=[total_layer_count]
M83
T[initial_tool]
M140 S[bed_temperature_initial_layer_single]
M104 S[nozzle_temperature_initial_layer]
M141 S[chamber_temperatures]
G4 P3000
G0 X{max((min(print_bed_max[0] - 12, first_layer_print_min[0] + 80) - 85), 0)} Y{max((min(print_bed_max[1] - 3, first_layer_print_min[1] + 80) - 85), 0)} Z5 F6000
G0 Z[initial_layer_print_height] F600
G1 E3 F1800
G1 X{(min(print_bed_max[0] - 12, first_layer_print_min[0] + 80))} E{85 * 0.5 * initial_layer_print_height * nozzle_diameter[0]} F3000
G1 Y{max((min(print_bed_max[1] - 3, first_layer_print_min[1] + 80) - 85), 0) + 2} E{2 * 0.5 * initial_layer_print_height * nozzle_diameter[0]} F3000
G1 X{max((min(print_bed_max[0] - 12, first_layer_print_min[0] + 80) - 85), 0)} E{85 * 0.5 * initial_layer_print_height * nozzle_diameter[0]} F3000
G1 Y{max((min(print_bed_max[1] - 3, first_layer_print_min[1] + 80) - 85), 0) + 85} E{83 * 0.5 * initial_layer_print_height * nozzle_diameter[0]} F3000
G1 X{max((min(print_bed_max[0] - 12, first_layer_print_min[0] + 80) - 85), 0) + 2} E{2 * 0.5 * initial_layer_print_height * nozzle_diameter[0]} F3000
G1 Y{max((min(print_bed_max[1] - 3, first_layer_print_min[1] + 80) - 85), 0) + 3} E{82 * 0.5 * initial_layer_print_height * nozzle_diameter[0]} F3000
G1 X{max((min(print_bed_max[0] - 12, first_layer_print_min[0] + 80) - 85), 0) + 3} Z0
G1 X{max((min(print_bed_max[0] - 12, first_layer_print_min[0] + 80) - 85), 0) + 6}
G1 Z1 F600
SET_PRINT_STATS_INFO CURRENT_LAYER=1
```

What it actually does, line by line **(our reading)**:

- `PRINT_START …` — the entire homing, bed levelling, wiping, heating and nozzle-calibration sequence is **one call into a firmware macro on the printer**. Almost nothing of QIDI's start is in the profile.
- `SET_PRINT_STATS_INFO TOTAL_LAYER=…` — Klipper's progress protocol; the host display uses it.
- `M83` then `T[initial_tool]`, `M140`/`M104`/`M141 S[chamber_temperatures]` (chamber target; 0 for PLA → heater off), `G4 P3000` (3 s dwell).
- The remaining lines draw an **85 x 85 mm rectangular purge spiral on the plate**, at `initial_layer_print_height`, positioned 85 mm to the left of and below the first layer's minimum corner, clamped to `0` and to `bed - 12 mm` on X and `bed - 3 mm` on Y. Extrusion is `85 * 0.5 * layer_height * nozzle_diameter` per side — roughly a half-stadium bead profile — so the purge is around `85*0.2*0.4*0.5 ≈ 3.4 mm³` per long side **(our arithmetic)**.
- **This line is on the plate and inside the printable area**, unlike Bambu's off-plate load line. A part placed where the spiral lands would be printed over. Anticline needs a keep-out, or its own purge placement, if it reuses this.

### 7.2 `machine_end_gcode` — [leaf]

```
DISABLE_BOX_HEATER
M141 S0
M140 S0
DISABLE_ALL_SENSOR
G1 E-3 F1800
{if max_layer_z + 3 > max_print_height}
G0 Z{max_print_height} F600
{else}
G0 Z{max_layer_z + 3} F600
{endif}
UNLOAD_FILAMENT T=[current_extruder]
G0 Y290 F12000
G0 X90 Y290 F12000
{if max_layer_z < max_print_height / 2}G1 Z{max_print_height / 2 + 10} F600{else}G1 Z{min(max_print_height, max_layer_z + 3)}{endif}
M104 S0
```

Notes: chamber heater off (`DISABLE_BOX_HEATER` macro, then `M141 S0`), bed off, sensors off, a 3 mm retract at 30 mm/s, lift by 3 mm (or to the top), **`UNLOAD_FILAMENT` pulls the filament out of the extruder at the end of every print**, park at X 90 / Y 290 (rear middle), drop the bed to `max_print_height / 2 + 10` for short prints, nozzle off. There is no part-cooling `M106 S0` and no motor-off — the macros presumably cover them. **(unverified: what `DISABLE_BOX_HEATER`, `DISABLE_ALL_SENSOR` and `UNLOAD_FILAMENT` expand to; they are not in this repository.)**

[base] differs: no `DISABLE_BOX_HEATER`, no `DISABLE_ALL_SENSOR`, no `UNLOAD_FILAMENT`, `G0 X90` without the `Y290`, and `M104 S0` placed before the Z move instead of last.

### 7.3 `layer_change_gcode` — [leaf] (timelapse-aware)

```
{if timelapse_type == 1} ; timelapse with wipe tower
G92 E0
G1 E-[retraction_length] F1800
{if layer_z + 0.4 > max_print_height}
G2 Z{max_print_height} I0.86 J0.86 P1 F20000 ; spiral lift a little
{else}
G2 Z{layer_z + 0.4} I0.86 J0.86 P1 F20000 ; spiral lift a little
{endif}
G1 Y304 F20000
G1 X95 F20000
G92 E0
M400
TIMELAPSE_TAKE_FRAME
G1 Y324 F5000
G1 E[retraction_length] F300
G1 X65 F5000
G1 Y290 F20000
{elsif timelapse_type == 0} ; timelapse without wipe tower
TIMELAPSE_TAKE_FRAME
{endif}
G92 E0
SET_PRINT_STATS_INFO CURRENT_LAYER={layer_num + 1}
```

With `timelapse_type` neither 0 nor 1 (the normal case), the whole block reduces to **`G92 E0` + `SET_PRINT_STATS_INFO CURRENT_LAYER={layer_num + 1}`**.

Two observations: the timelapse branch moves to **Y 304 and Y 324**, which is outside `printable_area` (max Y 305) — so the machine's travel envelope extends past the bed at the rear, or that branch is only safe with the bed lowered. And `G2 Z… I0.86 J0.86` is a full-circle "spiral lift" of radius 1.216 mm. **(our reading of the G2 parameters)**

[base] has just `G92 E0` + `SET_PRINT_STATS_INFO CURRENT_LAYER={layer_num + 1}`.

### 7.4 `before_layer_change_gcode`

**Empty.** [base] sets `"before_layer_change_gcode": ""` and the leaf does not override it. Nothing is emitted before a layer change.

### 7.5 `change_filament_gcode`

The leaf carries a long (~90 line) Klipper tool-change macro sequence (`TOOL_CHANGE_START`, `CUT_FILAMENT`, `UNLOAD_T`, `CLEAR_FLUSH`, `CLEAR_OOZE`, `TOOL_CHANGE_END`, with per-filament flush volumes `flush_length_1..4` and `65.5 * 0.58` style flush splits). Out of scope for a single-nozzle PLA profile, and irrelevant to Anticline until phase 6. Not quoted here; it is in [leaf] for whoever needs it.

### 7.6 What is missing from the repository

There are **no `.cfg` files and no Klipper macros anywhere in `QIDITECH/QIDIStudio`** (checked the whole tree, 9426 entries at the tag). So `PRINT_START`, `DISABLE_BOX_HEATER`, `DISABLE_ALL_SENSOR`, `UNLOAD_FILAMENT`, `CLEAR_FLUSH`, `CLEAR_OOZE`, `MOVE_TO_TRASH`, `TOOL_CHANGE_START/END` and `TIMELAPSE_TAKE_FRAME` all live in the **printer's own Klipper configuration**, which ships on the machine, not with the slicer. **(unverified: their exact bodies and argument lists; I could not find a QIDI-published copy.)**

That is the single most important structural difference from the Bambu profiles: on the A1 mini the start/end G-code *is* the sequence; on the Plus 4 the profile is mostly a **macro call plus a purge spiral**.

---

## 8. Default PLA process profile

**QIDI's default print profile for this machine is `0.20mm Standard @XPlus4`** (`default_print_profile` in [leaf]), `setting_id: GP004`, inheriting `fdm_process_common`. Values that matter (leaf first, then inherited):

| Key | Value | Where |
|---|---|---|
| `layer_height` | **0.2 mm** | process common |
| `initial_layer_print_height` | 0.2 mm | process common |
| `line_width` | 0.42 mm | process common |
| `outer_wall_line_width` / `inner_wall_line_width` | 0.42 / 0.45 mm | process common |
| `sparse_infill_line_width` / `internal_solid_infill_line_width` / `top_surface_line_width` | 0.45 / 0.42 / 0.42 mm | process common |
| `initial_layer_line_width` | 0.5 mm | process common |
| `wall_loops` | 2 | process common |
| `top_shell_layers` / `top_shell_thickness` | **5** / 1.0 mm | leaf |
| `bottom_shell_layers` / `bottom_shell_thickness` | 3 / 0 mm | process common |
| `sparse_infill_density` / `_pattern` | 15 % / `grid` | process common |
| `elefant_foot_compensation` | 0.15 mm | leaf |
| `initial_layer_speed` / `initial_layer_infill_speed` | 50 / 105 mm/s | process common |
| `outer_wall_speed` / `inner_wall_speed` | **200 / 300 mm/s** | leaf |
| `sparse_infill_speed` / `internal_solid_infill_speed` / `gap_infill_speed` | 270 / 250 / 250 mm/s | leaf |
| `top_surface_speed` / `bridge_speed` | 200 / 50 mm/s | process common |
| `travel_speed` | 500 mm/s | process common |
| `default_acceleration` | 10 000 mm/s² | process common |
| `outer_wall_acceleration` / `inner_wall_acceleration` | 3000 / 5000 mm/s² | process common |
| `initial_layer_acceleration` / `top_surface_acceleration` | 500 / 2000 mm/s² | process common |
| `travel_acceleration` | 10 000 mm/s² | process common |
| `enable_arc_fitting` | 1 | process common |
| `seam_position` | `aligned` | process common |
| `resolution` | 0.012 mm | process common |
| `print_sequence` | `by layer` | process common |
| `brim_width` / `skirt_loops` | 5 mm / 0 | process common |
| `enable_support` | 0 (tree(auto) if enabled) | process common |
| `compatible_printers` | `["X-Plus 4 0.4 nozzle"]` | leaf |

Note the process does **not** carry chamber temperature, plate temperature or volumetric flow: those are filament keys (Orca's split), and the start G-code pulls them through `[chamber_temperatures]` and `[bed_temperature_initial_layer_single]`.

---

## 9. Default PLA filaments and temperatures

QIDI's default filament for the machine is **`QIDI PLA Rapido @Qidi X-Plus 4 0.4 nozzle`** (`default_filament_profile` in [leaf]). For a generic spool the relevant profile is **`Generic PLA @Qidi X-Plus 4 0.4 nozzle`** → `Generic PLA@X4`. Resolved values for the 0.4 mm nozzle:

| Key | QIDI PLA Rapido (default) | QIDI PLA Basic | Generic PLA |
|---|---|---|---|
| `nozzle_temperature` | **210 °C** | **210 °C** | **220 °C** |
| `nozzle_temperature_initial_layer` | 210 °C | 210 °C | 220 °C |
| `nozzle_temperature_range_low/high` | 190 / 240 °C | 190 / 240 °C | 190 / 240 °C |
| `textured_plate_temp` (the default plate) | 60 °C | 60 °C | 60 °C |
| `textured_plate_temp_initial_layer` | 60 °C | 60 °C | 60 °C |
| `cool_plate_temp` / `_initial_layer` | 45 / 45 °C | 45 / 45 °C | 45 / 45 °C |
| `hot_plate_temp` / `_initial_layer` | 60 / 60 °C | 60 / 60 °C | 60 / 60 °C |
| `supertack_plate_temp` / `_initial_layer` | 45 / 45 °C | 45 / 45 °C | 45 / 45 °C |
| `chamber_temperatures` | **0** (heater off) | 0 | 0 |
| `filament_max_volumetric_speed` | **24.5 mm³/s** | **18 mm³/s** | **14 mm³/s** |
| `pressure_advance` | 0.034 | 0.038 | 0.034 |
| `filament_flow_ratio` | 0.98 | 0.98 | 0.98 |
| `filament_density` | 1.24 g/cm³ | 1.24 | 1.2 |
| `filament_diameter` | 1.75 mm | 1.75 mm | 1.75 mm |
| `fan_min_speed` / `fan_max_speed` | 100 % / 100 % | 100 / 100 | 100 / 100 |
| `fan_cooling_layer_time` / `slow_down_layer_time` | 60 s / 8 s | 60 / 8 | 60 / 8 |
| `overhang_fan_speed` / `overhang_fan_threshold` | 100 % / 50 % | 100 / 50 | 100 / 50 |
| `additional_cooling_fan_speed` | 100 % | 100 % | 100 % |
| `temperature_vitrification` | 45 °C | 45 °C | 45 °C |

Sources: leaves [Generic PLA leaf], [Basic leaf], [Rapido leaf]; parents [Generic PLA@X4], [Basic@X4], [Rapido@X4]; defaults from [filament_common].

Reading it:

- **Plate temperature for PLA on the stock plate is 60 °C**, not the 55 °C the A1 mini's Bambu profiles use. The plate-type list is Textured PEI (default), Cool, High Temp, Supertack; Engineering and Supertack are excluded by `not_support_bed_type`.
- **No chamber heating for PLA.** The machine *can* heat a chamber to 65 °C, but PLA sets `chamber_temperatures: 0`, and the start G-code passes that through as `M141 S0`.
- The **fan runs at 100 % from layer 2** (`close_fan_the_first_x_layers: 1`, min = max = 100 %). That is a high-cooling setup, which matters for non-planar layers: a fully cooled bead and a steep, previously-printed wall is exactly the combination that makes the nozzle drag.
- `filament_max_volumetric_speed` is **14 mm³/s for Generic PLA**, against Anticline's current 12 mm³/s cap. QIDI's own Rapido claims 24.5 mm³/s (the `fdm_filament_common` default, not overridden by that profile).

**(unverified)** Whether the Plus 4 firmware's `PRINT_START` expects `CHAMBER` to be a single integer (it is passed a list placeholder) — the profile passes `[chamber_temperatures]`, whose first element is used in Orca's expansion.

---

## 10. Licence and what may be reused

- **The repository is AGPL-3.0** ([LICENSE] text; GitHub licence API `spdx_id: AGPL-3.0`; README states "QIDIStudio is licensed under the GNU Affero General Public License, version 3"). It is a Bambu Studio fork, which is itself AGPL-3.0, and OrcaSlicer/PrusaSlicer/Slic3r lineage is all AGPL-3.0.
- **Reading it and writing our own implementation is fine.** Anticline is AGPL-3.0-or-later, so a derived work is licence-compatible (distribute the combined work under AGPL-3.0, keep the notices). Not legal advice; ADR-0002's "original code first" rule still applies.
- **What I took:** numeric values (facts about the printer) and four **verbatim G-code templates** (§7.1–7.4). No C++ or Python was copied out of the repository, and nothing outside those four templates is reproduced here.
- **What would have to be flagged if it were ported:** the G-code template text in §7 is expressive AGPL-3.0 text. If Anticline ships a `post/builtin/qidi_plus4/` folder built from it (verbatim reference copies, or a trimmed start/end), it needs a `THIRD_PARTY.md` row in the same commit, in the form already used for the A1 mini and P1S rows. Suggested rows (not added — this is a research note):
  - Plus 4 machine values, numeric only: `machine/Qidi X-Plus 4 0.4 nozzle.json`, `Qidi X-Plus 4.json`, `fdm_machine_x_common.json` @ `v2.07.02.73` → a future `machine_configs/qidi_plus4.json`.
  - Plus 4 G-code templates (start, end, layer change), verbatim reference plus trimmed versions → a future `post/builtin/qidi_plus4/`.
  - The quoted templates in this document.
- **Bambu Studio's provenance question is unchanged:** the QIDI profile text descends from Bambu's and Prusa's AGPL files. The A1 mini and P1S rows in `THIRD_PARTY.md` already cover the same lineage.

---

## 11. Fit with Anticline

**Layers are iso-surfaces, not planes.** Nothing in this profile assumes flat layers. The only per-layer hook is `layer_change_gcode`, and with `timelapse_type` off it is just `G92 E0` + `SET_PRINT_STATS_INFO CURRENT_LAYER={layer_num + 1}` — a monotonic counter for Klipper's progress display, which a curved-layer print can increment exactly as a flat one does. `SET_PRINT_STATS_INFO TOTAL_LAYER` likewise just needs the final layer count. **Anticline can emit these unchanged on non-planar output.** The one thing to disable is the timelapse branch, because its `G2 Z… I0.86 J0.86` spiral lift and the Y 304/324 park assume a flat, known layer top.

**Toolpaths are one ordered sequence.** The profile imposes no grouping: no per-layer heat or fan changes, no `G92` requirement mid-path (relative mode makes E insensitive to layer boundaries), no `M221`/flow fiddling between layers. A single ordered move sequence with per-move Z works as-is.

**E is computed in post-processing.** The Plus 4 wants **relative E, Klipper flavour, 1.75 mm filament, flow ratio 0.98**. Anticline's bead model (`A = h·(w − h·(1 − π/4))`, `V = L₃D·(A_i+A_{i+1})/2`, `E = V·flow_ratio/filament_area`) maps straight onto it: emit `M83` in the preamble and relative `E` per segment. Two things the current `BambuPost` does not need but a Klipper post does: `SET_PRINT_STATS_INFO` at start and per layer (the printer's display uses it), and `M141`/chamber handling.

**The first printer is still the A1 mini.** This work is phase 5 (FEATURES "Printers (open)": "Qidi Plus 4 (Klipper post-processor)"). Nothing here changes the A1 mini path; what it does is define the second `PostProcessor` dialect:

| Need | A1 mini (today) | Plus 4 |
|---|---|---|
| Dialect | `bambu_marlin` | **`klipper`** |
| E mode | Bambu's, derived per move | **relative (`M83`)** |
| Start | Bambu's trimmed template | **`PRINT_START` macro call + 85 mm purge spiral** |
| End | Bambu's trimmed template | **`DISABLE_BOX_HEATER … UNLOAD_FILAMENT`** |
| Layer change | `M73 L` + `M991` | `SET_PRINT_STATS_INFO CURRENT_LAYER` |
| Build volume | 180 x 180 x 180 mm | **305 x 305 x 280 mm** |
| Z speed / accel | 30 mm/s / 1500 mm/s² | **20 mm/s / 500 mm/s²** |
| Layer range | 0.08–0.28 mm | **0.08–0.28 mm** (same) |
| Retraction | 0.8 mm @ 30 mm/s, hop 0.4 mm | **same defaults** |
| PLA nozzle / bed | 220 °C / 55 °C (textured) | **220 °C (Generic) or 210 °C (QIDI) / 60 °C** |
| Flow cap | 12 mm³/s | **14 mm³/s (Generic PLA)** |
| Chamber | none | **0–65 °C, off for PLA** |
| Toolhead model | measured 12° cone | **nothing published — must be measured** |

Concrete consequences for the machine config and the post-processor:

1. `build_volume` 305 x 305 x 280 mm, `kinematics: COREXY`, axes speed/accel/jerk from §4, `layer_height` 0.08/0.28, `bed.max_temp_c` 125 (from the printer JSON; the profile does not state it), `toolheads[0].nozzle_diameter_mm` 0.4, `max_nozzle_temp_c` 375, `clearance.relief_angle_deg` **None until measured**.
2. Keep-outs from §2.1 (rear-left 35 x 3 mm, front-right 12 x 20 mm), **plus the purge spiral** if the start template keeps it.
3. `capped_feeds` already limits each axis to the profile maximum, so Z at 20 mm/s automatically tightens the slope cap to the numbers in §4. This is the first machine where that cap will bite on ordinary 5° roofs (229 mm/s vs the 200 mm/s outer-wall setting — close).
4. `post.template` needs no extension for the templates in §7: `{if}/{else}/{endif}`, arithmetic, `max()`, `min()`, indexing (`print_bed_max[0]`, `nozzle_diameter[0]`) are all in the existing engine. New variable names to supply: `print_bed_max`, `first_layer_print_min`, `max_print_height`, `initial_layer_print_height`, `nozzle_diameter`, `chamber_temperatures`, `initial_no_support_extruder`, `timelapse_type`, `retraction_length`, `max_layer_z`, `layer_z`, `layer_num`, `total_layer_count`.
5. Non-planar on this machine needs its own toolhead measurement before the export gate can do anything useful (same position as the P1S).

---

## 12. Recommendation

1. **Adopt the numbers, not the text.** Take build volume 305 x 305 x 280 mm, 0.08–0.28 mm layers, Klipper flavour, relative E, retraction 0.8 mm @ 30 mm/s with a 0.4 mm hop, axis limits 600/600/20 mm/s and 20 000/20 000/500 mm/s², and PLA at 60 °C textured plate. They are plain facts and match what QIDI ships.
2. **Do not build a Klipper post-processor yet.** It is phase 5; the A1 mini work and S22 print quality come first. Park the findings here.
3. **When it is built, start from the firmware macro.** QIDI's start is one `PRINT_START` call; reimplementing it from scratch means reimplementing probing, levelling, wiping and calibration, which the profile does not document. Emitting QIDI's own `PRINT_START …` line (plus our own purge) is both shorter and closer to what the printer expects — **provided the macro's argument list is confirmed on a real machine**.
4. **Treat the two real `bed_exclude_area` boxes as keep-outs and ignore the malformed entries.** Do not copy the 13-point list into our config.
5. **Only after a physical print:** measure the toolhead relief angle (goniometer, four directions) as for the A1 mini, then enable non-planar export for this machine.

---

## 13. Open decisions for the owner

1. **Start policy for the Plus 4:** emit QIDI's `PRINT_START BED=… HOTEND=… CHAMBER=… EXTRUDER=…` macro call, or write our own home/heat/level/purge sequence? The first is what the printer is tuned for; the second is what we can fully verify.
2. **Purge on the plate.** QIDI's start draws an 85 x 85 mm spiral inside the build area near the part. Keep that behaviour (and reserve the area), move it to a fixed corner, or drop it?
3. **End-of-print `UNLOAD_FILAMENT`.** QIDI unloads the filament after every print. Keep it (matches what the owner sees in QIDI Studio) or trim it (keeps the filament loaded for the next print)?
4. **`bed_exclude_area`:** adopt the rear-left 35 x 3 mm and front-right 12 x 20 mm boxes as keep-outs, or ignore the list until its purpose is known?
5. **Which PLA is Anticline's Plus 4 default:** QIDI PLA Rapido (QIDI's own default, 210 °C, 24.5 mm³/s), QIDI PLA Basic (210 °C, 18 mm³/s), or Generic PLA (220 °C, 14 mm³/s)?
6. **Flow cap:** raise Anticline's 12 mm³/s Generic PLA cap to QIDI's 14 mm³/s for this machine, or keep one global value?
7. **Chamber:** expose the 0–65 °C chamber in the UI for the Plus 4 (useful for ABS/ASA later) or keep it hidden and fixed at 0 for PLA?
8. **Non-planar metadata:** is `SET_PRINT_STATS_INFO CURRENT_LAYER` acceptable when layer heights vary across a layer? It affects only the printer's progress display, but the owner may prefer to emit it per *nominal* layer.
9. **Toolhead measurement** for the Plus 4 (relief angle, tip radius, duct height) — when? Non-planar export for this machine is blocked on it.
10. **`THIRD_PARTY.md`:** add the three suggested rows (§10) now with this document, or when a `qidi_plus4` config/post-processor actually lands?

---

## 14. Sources

All fetched 2026-12-11. `v2.07.02.73` = commit `403b619d56147160bb883e94f95a7951245bc6d0` (2026-10-19).

**QIDI Studio repository**

- [README]: https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/README.md (blob `ecf5f4a7`) — lineage and licence statement.
- [LICENSE]: https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/LICENSE (blob `0ad25db4`) — GNU AGPL v3.
- Repo metadata and licence: https://api.github.com/repos/QIDITECH/QIDIStudio (`spdx_id: AGPL-3.0`, default branch `main`).
- [commit]: https://api.github.com/repos/QIDITECH/QIDIStudio/commits/403b619d56147160bb883e94f95a7951245bc6d0 — tag commit, 2026-10-19.
- Tags: https://api.github.com/repos/QIDITECH/QIDIStudio/tags (`v2.07.02.73` is the newest).
- `main` HEAD: https://api.github.com/repos/QIDITECH/QIDIStudio/commits/main (`21d47457`, 2026-11-05).
- [version.inc]: https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/version.inc (blob not recorded; file is 632 B) — `SLIC3R_VERSION "02.07.02.73"`.
- [series manifest]: https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series.json (blob `39903f47`) — `machine_model_list`, `process_list`, `filament_list`, series version `02.07.02.73`.

**Machine**

- [leaf]: https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series/machine/Qidi%20X-Plus%204%200.4%20nozzle.json (blob `f08a29d4`, 7777 B).
- [base]: https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series/machine/fdm_machine_x_common.json (blob `05790c80`, 4913 B).
- [machine_model]: https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series/machine/Qidi%20X-Plus%204.json (blob `5eb33df8`, 1175 B).
- [0.2 leaf] https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series/machine/Qidi%20X-Plus%204%200.2%20nozzle.json (`58fb4529`)
- [0.6 leaf] https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series/machine/Qidi%20X-Plus%204%200.6%20nozzle.json (`d14a449f`)
- [0.8 leaf] https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series/machine/Qidi%20X-Plus%204%200.8%20nozzle.json (`d019ce16`)
- Product-level flags and temperature ceilings: https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/printers/QD_PLUS4.json (blob `5e3f50d1`).
- Bed mesh and texture: `resources/profiles/X 4 Series/X-Plus 4_bed.stl` (`706816af`), `X-Plus 4_bed.svg` (`b9e82859`).

**Process and filament**

- https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series/process/0.20mm%20Standard%20@XPlus4.json (blob `50c5bbd7`).
- https://github.com/QIDITECH/QIDIStudio/blob/v2.07.02.73/resources/profiles/X%204%20Series/process/fdm_process_common.json (blob `b951fe28`).
- [Generic PLA leaf] …/filament/Generic%20PLA%20@Qidi%20X-Plus%204%200.4%20nozzle.json (`c1567f73`); [Generic PLA@X4] …/filament/Generic%20PLA.json (`9423a7bc`).
- [Basic leaf] …/filament/QIDI%20PLA%20Basic%20@Qidi%20X-Plus%204%200.4%20nozzle.json (`8874f74f`); [Basic@X4] …/filament/QIDI%20PLA%20Basic.json (`69963296`).
- [Rapido leaf] …/filament/QIDI%20PLA%20Rapido%20@Qidi%20X-Plus%204%200.4%20nozzle.json (`eff8eee4`); [Rapido@X4] …/filament/QIDI%20PLA%20Rapido.json (`b791ceab`).
- [filament_common] …/filament/fdm_filament_common.json (`c0b0ad5c`).

**QIDI Studio source (behaviour, not values)**

- `src/libslic3r/PrintConfig.cpp` (blob `683c4841`): `use_relative_e_distances` default `true` and QIDI's "Must use relative e distance for QIDI printer" tooltip; `gcode_flavor` enum limited to `marlin` and `klipper`.
- `src/libslic3r/GCodeWriter.cpp` (blob `a06815ef`): `M83 ; use relative distances for extrusion` vs `M82`, and `G92 E0` only when absolute.
- `src/slic3r/GUI/PartPlate.cpp` (blob `f3a3af69`): `bed_exclude_area` consumed in groups of four (`index % 4 == 0` … `index % 4 == 3`), incomplete groups dropped.

**Comparisons**

- Upstream OrcaSlicer `src/libslic3r/PrintConfig.cpp` at `SoftFever/OrcaSlicer` `main` (fetched 2026-12-11): same `use_relative_e_distances` default of `true`, different tooltip.
- Not fetched, and therefore not used for any claim: QIDI's product page and wiki (`qidi3d.com` returned 404 for the product URL I tried; search was unavailable). **The 305 x 305 x 280 mm volume is taken from the profile alone.**
