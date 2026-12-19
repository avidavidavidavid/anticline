# Bambu Lab A1 mini (0.4 mm, Generic PLA): machine, G-code, delivery research

Researched 2026-12-05 for plan stages S6, S9, S10. Everything marked **(unverified)** is inference, a guess, or a single anecdotal report. Everything else cites a primary source.

## 0. Source pin and conventions

- Repo: `bambulab/BambuStudio` (https://github.com/bambulab/BambuStudio), license AGPL-3.0 (`LICENSE` at the tag; GitHub license API returns SPDX `AGPL-3.0`).
- Pinned ref used for every file below: **tag `v02.09.02.62`, commit `23a33758933e712c6041e1f8f135f7d6b50004aa`** (commit date 2026-11-24, the latest release tag when fetched). Raw base: `https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/`.
- Source abbreviations used in citations:
  - **[BS]** = BambuStudio source/profile at the pinned tag (file paths given inline).
  - **[OBA]** = community G-code notes, https://github.com/Doridian/OpenBambuAPI/blob/main/gcode.md (not official; the author says parts are guesses).
  - **[FORUM-666]** = https://forum.bambulab.com/t/bambu-lab-x1-specific-g-code/666 (community, X1-era; author says "at your own risk").
  - **[WIKI-FW]** = Bambu wiki A1 mini firmware release history, https://wiki.bambulab.com/en/a1-mini/manual/a1-mini-firmware-release-history (official; the fetch tool got HTTP 402, a plain `curl` with a browser User-Agent worked).
- Profile files fetched (all under `resources/profiles/BBL/`):

| File | git blob SHA |
|---|---|
| `machine/Bambu Lab A1 mini 0.4 nozzle.json` | `178a998c6fe824068423286c95e5384ca14f0a5f` |
| `machine/Bambu Lab A1 mini.json` (machine_model) | `f1cc34a91fce60f713cc967a6412585ee611969f` |
| `machine/fdm_bbl_3dp_001_common.json` | `7257c1b91928775b3303ad2526a52ef463eefb8c` |
| `machine/fdm_machine_common.json` | `fe3e7090d5dabaa099d3b13620fbd3cd255664a0` |
| `filament/Generic PLA @BBL A1M.json`, `filament/Generic PLA @base.json`, `filament/fdm_filament_pla.json`, `filament/fdm_filament_common.json` | not recorded (tag + path suffice) |
| `process/0.20mm Standard @BBL A1M.json`, `process/fdm_process_single_0.20.json`, `process/fdm_process_common.json` | not recorded |
| five `machine/Bambu Lab A1 mini 0.4 nozzle template *.json` | listed in the provenance header above each template in section 2 |

## 1. Machine profile

### 1.1 Inheritance chain

`Bambu Lab A1 mini 0.4 nozzle` (setting_id `GM020`) -> `fdm_bbl_3dp_001_common` -> `fdm_machine_common`. The leaf also lists five `include` entries (the template files in section 2) that supply `machine_start_gcode`, `machine_end_gcode`, `layer_change_gcode`, `time_lapse_gcode`, `change_filament_gcode`. The machine_model file `Bambu Lab A1 mini.json` sets `model_id: N1`, `bed_model: bbl-3dp-A1M.stl`, `default_bed_type: Textured PEI Plate`, `not_support_bed_type: Cool Plate;Engineering Plate;3D Effect Plate`, `family: BBL-3DP`. [BS]

Note: `fdm_bbl_3dp_001_common` is the X1/P1-style base (256x256, corexy values). It also carries its own `machine_end_gcode`, `layer_change_gcode`, `time_lapse_gcode`, `change_filament_gcode` (X1-style, parks at Y265). These are NOT what the A1 mini uses: the leaf's `include` templates replace them (precedence rule **unverified** in code, but the base-class end G-code parking at X65 Y245/Y265 would be outside the A1 mini 180 mm bed, so the includes must win). Do not copy values from the base's G-code blocks.

### 1.2 Resolved values (leaf overrides, then 001_common, then fdm_machine_common)

| Item | Value | Defined in |
|---|---|---|
| gcode_flavor | `marlin` (UI label "Marlin(legacy)"; only other option is klipper) | fdm_machine_common; label from `src/libslic3r/PrintConfig.cpp` |
| printer_structure | `i3` (bed-slinger; Y is the moving bed) | leaf |
| nozzle_diameter | `0.4` | leaf |
| printable_area | `0x0, 180x0, 180x180, 0x180` (180 x 180 mm, origin front-left) | leaf |
| printable_height | `180` | leaf |
| bed_exclude_area | `[]` (empty; the base's 28x28 front-left cut-out is overridden away) | leaf |
| best_object_pos | `0.7x0.5` | leaf |
| default_wipe_tower_pos | `0.0x1.0` | leaf |
| head_wrap_detect_zone | `156x152, 180x152, 180x180, 156x180` (rear-right corner box used by clog/head-wrap detect templates) | leaf |
| extruder_type | Direct Drive | 001_common |
| nozzle_volume | `92` (mm^3) | leaf |
| nozzle_height | `4.76` ("The height of nozzle tip", PrintConfig.cpp) | leaf |
| grab_length | `17.4` | leaf |
| auxiliary_fan | `0` (no aux fan on A1 mini) | leaf |
| extruder_clearance_radius | `57` | 001_common |
| extruder_clearance_max_radius | `73` ("Max clearance radius around extruder... by-object printing") | leaf |
| extruder_clearance_height_to_rod | `25` ("Distance of the nozzle tip to the lower rod") | leaf |
| extruder_clearance_dist_to_rod | `56.5` ("Horizontal distance of the nozzle tip to the rod's farther edge") | leaf |
| extruder_clearance_height_to_lid | `180` (no lid on the A1 mini, equals printable height) | leaf |
| max hot-end temperature (not a profile key) | 300 °C, used as `max_nozzle_temp_c` in the built-in machine config | Bambu spec sheet, confirmed by the owner 2026-12-05 (bambulab.com refuses automated fetches) |
| max heatbed temperature (not a profile key) | 80 °C | Bambu spec sheet, confirmed by the owner 2026-12-05 |

### 1.3 Machine limits

Each limit is a 2-element array: index 0 = Normal mode, index 1 = Silent mode ([BS], Print config convention; the processor builds separate Normal/Stealth estimators, `GCodeProcessor.cpp` lines ~1694-1697).

| Limit | Normal | Silent | Defined in |
|---|---|---|---|
| machine_max_speed_x / y (mm/s) | 500 | 200 | 001_common |
| machine_max_speed_z (mm/s) | **30** | 30 | leaf (base was 20) |
| machine_max_speed_e (mm/s) | 30 | 30 | 001_common |
| machine_max_acceleration_x / y (mm/s^2) | 20000 | 20000 | 001_common |
| machine_max_acceleration_z (mm/s^2) | **1500** | 1500 | leaf (base was 500/200) |
| machine_max_acceleration_e | 5000 | 5000 | 001_common |
| machine_max_acceleration_extruding | 20000 | 20000 | 001_common |
| machine_max_acceleration_retracting | 5000 | 5000 | 001_common |
| machine_max_acceleration_travel | 9000 | 9000 | 001_common |
| machine_max_jerk_x / y (mm/s) | 9 | 9 | 001_common |
| machine_max_jerk_z | **5** | 5 | leaf (base was 3) |
| machine_max_jerk_e | **3** | 3 | leaf (base was 2.5) |
| machine_min_extruding_rate / travel_rate | 0 | 0 | 001_common |
| retract_lift_below ("Z hop upper boundary") | 179 | | leaf |
| min_layer_height / max_layer_height | 0.08 / 0.28 mm | | fdm_machine_common (not overridden in the chain) |

**Supported plates** (machine_model `Bambu Lab A1 mini.json`): `default_bed_type` Textured PEI Plate; `not_support_bed_type` Cool Plate, Engineering Plate, 3D Effect Plate. That leaves **Textured PEI Plate** and **High Temp Plate** (smooth PEI). Anticline ids: `textured_pei`, `smooth_pei`.

**Axis travel** (not a profile key, **unverified**): the built-in machine config uses X −13.5..180, Y −4..185, Z 0..180 mm. These are the smallest ranges that contain every *absolute* move in the §2 templates (`G1 X-13.5`, `G0 X90 Y-4`, `G1 Y185`, `G0 X85 Y185`). Relative moves (`G91` then `X-30`) start from positions the templates do not fix, so the real travel may be larger. Measure on the printer before S10 uses these for bed-limit checks.

Process-level defaults that feed the templates ([BS] `process/0.20mm Standard @BBL A1M.json`, `fdm_process_single_0.20.json`, `fdm_process_common.json`): `default_acceleration` 6000, `travel_speed` 700, `enable_arc_fitting` 1 (the slicer emits G2/G3), `resolution` 0.012 mm (default in PrintConfig.cpp is 0.01), `initial_layer_print_height` 0.2, `initial_layer_speed` 50, `outer_wall_speed` 200, `inner_wall_speed` 300, `sparse_infill_speed` 270, `initial_layer_acceleration` is a placeholder in templates (value not extracted; **unverified**, look in `fdm_process_single_common.json` if needed).

These are slicer-side limits used for time estimation and planning. Whether the firmware enforces the same numbers is **unverified**.

### 1.4 Retraction defaults (machine level)

From 001_common (A1 mini leaf does not override): `retraction_length` 0.8 mm, `retraction_speed` 30 mm/s, `deretraction_speed` 30, `retraction_minimum_travel` 1 mm, `retract_before_wipe` 0%, `retract_when_changing_layer` 1 (fdm_machine_common), `wipe` 1, `wipe_distance` 2 mm, `retract_restart_extra` 0, `retract_lift_above` 0, `z_hop` 0.4 mm, `z_hop_types` Auto Lift (spiral-style lift), `retract_length_toolchange` 2, `enable_long_retraction_when_cut` 2, `retraction_distances_when_cut` 18. Filament profiles for Generic PLA leave all `filament_retract*` at `nil` (inherit machine). [BS]

## 2. Verbatim G-code templates

All five come from the A1 mini 0.4 nozzle `template *.json` files named in each header. The A1 mini leaf profile does **not** define `before_layer_change_gcode` anywhere in its chain, so it is empty: the config default is `""` (`src/libslic3r/PrintConfig.cpp` line 2147-2154, at the tag). `machine_pause_gcode` is only in `fdm_bbl_3dp_001_common.json` (`M400 U1`) and is inherited by the A1 mini leaf. Other per-filament G-code (`filament_start_gcode`/`filament_end_gcode`) is in section 5.

Size warning: `machine_start_gcode` is roughly 11 KB and contains calibration, nozzle wiping with the hotend pressing the bed (G380), build plate detection, flow-dynamics calibration, and AMS purge. It is firmware-specific; see section 7 for a recommended minimal replacement.

### 2.1 machine_start_gcode

#### `machine_start_gcode`

- Repo: `bambulab/BambuStudio` (https://github.com/bambulab/BambuStudio)
- File: `resources/profiles/BBL/machine/Bambu Lab A1 mini 0.4 nozzle template machine_start_gcode.json`
- Tag: `v02.09.02.62` (commit `23a33758933e712c6041e1f8f135f7d6b50004aa`, 2026-11-24); git blob `25ca405e25e87f38fac556ba814e44796b332927`
- Raw URL: https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/resources/profiles/BBL/machine/Bambu%20Lab%20A1%20mini%200.4%20nozzle%20template%20machine_start_gcode.json
- License: AGPL-3.0 (repo `LICENSE`; GitHub API reports SPDX `AGPL-3.0`)
- Extraction: the value of the JSON key `machine_start_gcode`, JSON-unescaped, otherwise unmodified.

```gcode
;===== machine: A1 mini =========================
;===== date: 20260513 ==================

;===== start to heat heatbead&hotend==========
M1002 gcode_claim_action : 2
M1002 set_filament_type:{filament_type[initial_no_support_extruder]}
M104 S170
M140 S[bed_temperature_initial_layer_single]
G392 S0 ;turn off clog detect
M9833.2
;=====start printer sound ===================
M17
M400 S1
M1006 S1
M1006 A0 B0 L100 C37 D10 M100 E37 F10 N100
M1006 A0 B0 L100 C41 D10 M100 E41 F10 N100
M1006 A0 B0 L100 C44 D10 M100 E44 F10 N100
M1006 A0 B10 L100 C0 D10 M100 E0 F10 N100
M1006 A43 B10 L100 C39 D10 M100 E46 F10 N100
M1006 A0 B0 L100 C0 D10 M100 E0 F10 N100
M1006 A0 B0 L100 C39 D10 M100 E43 F10 N100
M1006 A0 B0 L100 C0 D10 M100 E0 F10 N100
M1006 A0 B0 L100 C41 D10 M100 E41 F10 N100
M1006 A0 B0 L100 C44 D10 M100 E44 F10 N100
M1006 A0 B0 L100 C49 D10 M100 E49 F10 N100
M1006 A0 B0 L100 C0 D10 M100 E0 F10 N100
M1006 A44 B10 L100 C39 D10 M100 E48 F10 N100
M1006 A0 B0 L100 C0 D10 M100 E0 F10 N100
M1006 A0 B0 L100 C39 D10 M100 E44 F10 N100
M1006 A0 B0 L100 C0 D10 M100 E0 F10 N100
M1006 A43 B10 L100 C39 D10 M100 E46 F10 N100
M1006 W
M18
;=====avoid end stop =================
G91
G380 S2 Z30 F1200
G380 S3 Z-20 F1200
G1 Z5 F1200
G90

;===== reset machine status =================
M204 S6000

M630 S0 P0
G91
M17 Z0.3 ; lower the z-motor current

G90
M17 X0.7 Y0.9 Z0.5 ; reset motor current to default
M960 S5 P1 ; turn on logo lamp
G90
M83
M220 S100 ;Reset Feedrate
M221 S100 ;Reset Flowrate
M73.2   R1.0 ;Reset left time magnitude
;====== cog noise reduction=================
M982.2 S1 ; turn on cog noise reduction

;===== prepare print temperature and material ==========
M400
M18
M109 S100 H170
M104 S170
M400
M17
M400
G28 X

M211 X0 Y0 Z0 ;turn off soft endstop ; turn off soft endstop to prevent protential logic problem

M975 S1 ; turn on

G1 X0.0 F30000
G1 X-13.5 F3000

M620 M ;enable remap
M620 S[initial_no_support_extruder]A   ; switch material if AMS exist
    G392 S0 ;turn on clog detect
    M1002 gcode_claim_action : 4
    M400
    M1002 set_filament_type:UNKNOWN
    M109 S[nozzle_temperature_initial_layer]
{if (filament_type[initial_no_support_extruder] == "PLA") && (nozzle_diameter != 0.2)}
    M104 S220
{else}
    M104 S250
{endif}
    M400
    T[initial_no_support_extruder]
    G1 X-13.5 F3000
    M400
{if (filament_type[initial_no_support_extruder] == "PLA") && (nozzle_diameter != 0.2)}
    M620.1 E F{flush_volumetric_speeds[initial_no_support_extruder]/2.4053*60} T220
    M109 S220 ;set nozzle to common flush temp
{else}
    M620.1 E F{flush_volumetric_speeds[initial_no_support_extruder]/2.4053*60} T{flush_temperatures[initial_no_support_extruder]}
    M109 S250 ;set nozzle to common flush temp
{endif}
    M106 P1 S0
    G92 E0
    G1 E50 F200
    M400
    M1002 set_filament_type:{filament_type[initial_no_support_extruder]}
{if (filament_type[initial_no_support_extruder] == "PLA") && (nozzle_diameter != 0.2)}
    M104 S220
{else}
    M104 S{flush_temperatures[initial_no_support_extruder]}
{endif}
    G92 E0
    G1 E50 F{flush_volumetric_speeds[initial_no_support_extruder]/2.4053*60}
    M400
    M106 P1 S178
    G92 E0
    G1 E5 F{flush_volumetric_speeds[initial_no_support_extruder]/2.4053*60}
    M109 S{nozzle_temperature_initial_layer[initial_no_support_extruder]-20} ; drop nozzle temp, make filament shink a bit
    M104 S{nozzle_temperature_initial_layer[initial_no_support_extruder]-40}
    G92 E0
    G1 E-0.5 F300

    G1 X0 F30000
    G1 X-13.5 F3000
    G1 X0 F30000 ;wipe and shake
    G1 X-13.5 F3000
    G1 X0 F12000 ;wipe and shake
    G1 X0 F30000
    G1 X-13.5 F3000
    M109 S{nozzle_temperature_initial_layer[initial_no_support_extruder]-40}
    G392 S0 ;turn off clog detect
M621 S[initial_no_support_extruder]A

M400
M106 P1 S0
;===== prepare print temperature and material end =====


;===== mech mode fast check============================
M1002 gcode_claim_action : 3
G0 X25 Y175 F20000 ; find a soft place to home
;M104 S0
G28 Z P0 T300; home z with low precision,permit 300deg temperature
G29.2 S0 ; turn off ABL
M104 S170

; build plate detect
M1002 judge_flag build_plate_detect_flag
M622 S1
  G39.4
  M400
M623

G1 Z5 F3000
G1 X90 Y-1 F30000
M400 P200
M970.3 Q1 A7 K0 O2
M974 Q1 S2 P0

G1 X90 Y0 Z5 F30000
M400 P200
M970 Q0 A10 B50 C90 H15 K0 M20 O3
M974 Q0 S2 P0

M975 S1
G1 F30000
G1 X-1 Y10
G28 X ; re-home XY

;===== wipe nozzle ===============================
M1002 gcode_claim_action : 14
M975 S1

M104 S170 ; set temp down to heatbed acceptable
M106 S255 ; turn on fan (G28 has turn off fan)
M211 S; push soft endstop status
M211 X0 Y0 Z0 ;turn off Z axis endstop

M83
G1 E-1 F500
G90
M83

M109 S170
M104 S140
G0 X90 Y-4 F30000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X91 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X92 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X93 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X94 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X95 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X96 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X97 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X98 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X99 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X99 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X99 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X99 F10000
G380 S3 Z-5 F1200
G1 Z2 F1200
G1 X99 F10000
G380 S3 Z-5 F1200

G1 Z5 F30000
;;;;;;;;;;;;;;;;;;;;;;;;;;;;;;
G1 X25 Y175 F30000.1 ;Brush material
G1 Z0.2 F30000.1
G1 Y185
G91
G1 X-30 F30000
G1 Y-2
G1 X27
G1 Y1.5
G1 X-28
G1 Y-2
G1 X30
G1 Y1.5
G1 X-30
G90
M83

G1 Z5 F3000
G0 X50 Y175 F20000 ; find a soft place to home
G28 Z P0 T300; home z with low precision, permit 300deg temperature
G29.2 S0 ; turn off ABL

G0 X85 Y185 F10000 ;move to exposed steel surface and stop the nozzle
G0 Z-1.01 F10000
G91

G2 I1 J0 X2 Y0 F2000.1
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5
G2 I1 J0 X2
G2 I-0.75 J0 X-1.5

G90
G1 Z5 F30000
G1 X25 Y175 F30000.1 ;Brush material
G1 Z0.2 F30000.1
G1 Y185
G91
G1 X-30 F30000
G1 Y-2
G1 X27
G1 Y1.5
G1 X-28
G1 Y-2
G1 X30
G1 Y1.5
G1 X-30
G90
M83

G1 Z5
G0 X55 Y175 F20000 ; find a soft place to home
G28 Z P0 T300; home z with low precision, permit 300deg temperature
G29.2 S0 ; turn off ABL

G1 Z10
G1 X85 Y185
G1 Z-1.01
G1 X95
G1 X90

M211 R; pop softend status

M106 S0 ; turn off fan , too noisy
;===== wipe nozzle end ================================


;===== wait heatbed  ====================
M1002 gcode_claim_action:54
M104 S0
M190 S[bed_temperature_initial_layer_single];set bed temp
M109 S140

G1 Z5 F3000
G29.2 S1
G1 X10 Y10 F20000

;===== bed leveling ==================================
;M1002 set_flag g29_before_print_flag=1
M1002 judge_flag g29_before_print_flag
M622 J1
    M1002 gcode_claim_action : 1
    G29 A1 X{first_layer_print_min[0]} Y{first_layer_print_min[1]} I{first_layer_print_size[0]} J{first_layer_print_size[1]}
    M400
    M500 ; save cali data
M623
;===== bed leveling end ================================

;===== home after wipe mouth============================
M1002 judge_flag g29_before_print_flag
M622 J0

    M1002 gcode_claim_action : 13
    G28 T145

M623

;===== home after wipe mouth end =======================

M975 S1 ; turn on vibration supression
;===== nozzle load line ===============================
M975 S1
G90
M83
T1000

G1 X-13.5 Y0 Z10 F10000
G1 E1.2 F500
M400
M1002 set_filament_type:UNKNOWN
M109 S{nozzle_temperature[initial_extruder]}
M400

M412 S1 ;    ===turn on  filament runout detection===
M400 P10

G392 S0 ;turn on clog detect

M620.3 W1; === turn on filament tangle detection===
M400 S2

M1002 set_filament_type:{filament_type[initial_no_support_extruder]}
;M1002 set_flag extrude_cali_flag=1
M1002 judge_flag extrude_cali_flag
M622 J1
    M1002 gcode_claim_action : 8
    
    M400
    M900 K0.0 L1000.0 M1.0
    G90
    M83
    G0 X68 Y-4 F30000
    G0 Z0.3 F18000 ;Move to start position
    M400
    G0 X88 E10  F{outer_wall_volumetric_speed/(24/20)    * 60}
    G0 X93 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)/4     * 60}
    G0 X98 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)     * 60}
    G0 X103 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)/4     * 60}
    G0 X108 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)     * 60}
    G0 X113 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)/4     * 60}
    G0 Y0 Z0 F20000
    M400
    
    G1 X-13.5 Y0 Z10 F10000
    M400
    
    G1 E10 F{outer_wall_volumetric_speed/2.4*60}
    M983 F{outer_wall_volumetric_speed/2.4} A0.3 H[nozzle_diameter]; cali dynamic extrusion compensation
    M106 P1 S178
    M400 S7
    G1 X0 F18000
    G1 X-13.5 F3000
    G1 X0 F18000 ;wipe and shake
    G1 X-13.5 F3000
    G1 X0 F12000 ;wipe and shake
    G1 X-13.5 F3000
    M400
    M106 P1 S0

    M1002 judge_last_extrude_cali_success
    M622 J0
        M983 F{outer_wall_volumetric_speed/2.4} A0.3 H[nozzle_diameter]; cali dynamic extrusion compensation
        M106 P1 S178
        M400 S7
        G1 X0 F18000
        G1 X-13.5 F3000
        G1 X0 F18000 ;wipe and shake
        G1 X-13.5 F3000
        G1 X0 F12000 ;wipe and shake
        M400
        M106 P1 S0
    M623
    
    G1 X-13.5 F3000
    M400
    M984 A0.1 E1 S1 F{outer_wall_volumetric_speed/2.4} H[nozzle_diameter]
    M106 P1 S178
    M400 S7
    G1 X0 F18000
    G1 X-13.5 F3000
    G1 X0 F18000 ;wipe and shake
    G1 X-13.5 F3000
    G1 X0 F12000 ;wipe and shake
    G1 X-13.5 F3000
    M400
    M106 P1 S0

M623 ; end of "draw extrinsic para cali paint"

;===== extrude cali test ===============================
M104 S{nozzle_temperature_initial_layer[initial_extruder]}
G90
M83
G0 X68 Y-2.5 F30000
G0 Z0.3 F18000 ;Move to start position
G0 X88 E10  F{outer_wall_volumetric_speed/(24/20)    * 60}
G0 X93 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)/4     * 60}
G0 X98 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)     * 60}
G0 X103 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)/4     * 60}
G0 X108 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)     * 60}
G0 X113 E.3742  F{outer_wall_volumetric_speed/(0.3*0.5)/4     * 60}
G0 X115 Z0 F20000
G0 Z5
M400

;========turn off light and wait extrude temperature =============
M1002 gcode_claim_action : 0

M400 ; wait all motion done before implement the emprical L parameters

;===== for Textured PEI Plate , lower the nozzle as the nozzle was touching topmost of the texture when homing ==
;curr_bed_type={curr_bed_type}
{if curr_bed_type=="Textured PEI Plate"}
G29.1 Z{-0.02} ; for Textured PEI Plate
{endif}

M960 S1 P0 ; turn off laser
M960 S2 P0 ; turn off laser
M106 S0 ; turn off fan
M106 P2 S0 ; turn off big fan
M106 P3 S0 ; turn off chamber fan

M975 S1 ; turn on mech mode supression
G90
M83
T1000

M211 X0 Y0 Z0 ;turn off soft endstop
M1007 S1



```

### 2.2 machine_end_gcode

#### `machine_end_gcode`

- Repo: `bambulab/BambuStudio` (https://github.com/bambulab/BambuStudio)
- File: `resources/profiles/BBL/machine/Bambu Lab A1 mini 0.4 nozzle template machine_end_gcode.json`
- Tag: `v02.09.02.62` (commit `23a33758933e712c6041e1f8f135f7d6b50004aa`, 2026-11-24); git blob `d16f13b29234011dd19272235de71cf673a353ed`
- Raw URL: https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/resources/profiles/BBL/machine/Bambu%20Lab%20A1%20mini%200.4%20nozzle%20template%20machine_end_gcode.json
- License: AGPL-3.0 (repo `LICENSE`; GitHub API reports SPDX `AGPL-3.0`)
- Extraction: the value of the JSON key `machine_end_gcode`, JSON-unescaped, otherwise unmodified.

```gcode
;===== date: 20260513 =====================
;turn off nozzle clog detect
G392 S0

M400 ; wait for buffer to clear
G92 E0 ; zero the extruder
G90
G1 Z{max_layer_z + 0.4} F900 ; lower z a little
G1 X0 Y{first_layer_center_no_wipe_tower[1]} F18000 ; move to safe pos
G1 X-13.0 F3000 ; move to safe pos
{if !spiral_mode && print_sequence != "by object"}
M1002 judge_flag timelapse_record_flag
M622 J1
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M400 P100
M971 S11 C11 O0
M991 S0 P-1 ;end timelapse at safe pos
M623
{endif}

M140 S0 ; turn off bed
M106 S0 ; turn off fan
M106 P2 S0 ; turn off remote part cooling fan
M106 P3 S0 ; turn off chamber cooling fan

;G1 X27 F15000 ; wipe

; pull back filament to AMS
M620 S255
G1 X181 F12000
T255
G1 X0 F18000
G1 X-13.0 F3000
G1 X0 F18000 ; wipe
M621 S255

M104 S0 ; turn off hotend

M400 ; wait all motion done
M17 S
M17 Z0.4 ; lower z motor current to reduce impact if there is something in the bottom
{if (max_layer_z + 100.0) < 180}
    G1 Z{max_layer_z + 100.0} F600
    G1 Z{max_layer_z +98.0}
{else}
    G1 Z180 F600
    G1 Z180
{endif}
M400 P100
M17 R ; restore z current

G90
G1 X-13 Y180 F3600

G91
G1 Z-1 F600
G90
M83

M220 S100  ; Reset feedrate magnitude
M201.2 K1.0 ; Reset acc magnitude
M73.2   R1.0 ;Reset left time magnitude
M1002 set_gcode_claim_speed_level : 0

;=====printer finish  sound=========
M17
M400 S1
M1006 S1
M1006 A0 B20 L100 C37 D20 M100 E42 F20 N100
M1006 A0 B10 L100 C44 D10 M100 E44 F10 N100
M1006 A0 B10 L100 C46 D10 M100 E46 F10 N100
M1006 A44 B20 L100 C39 D20 M100 E48 F20 N100
M1006 A0 B10 L100 C44 D10 M100 E44 F10 N100
M1006 A0 B10 L100 C0 D10 M100 E0 F10 N100
M1006 A0 B10 L100 C39 D10 M100 E39 F10 N100
M1006 A0 B10 L100 C0 D10 M100 E0 F10 N100
M1006 A0 B10 L100 C44 D10 M100 E44 F10 N100
M1006 A0 B10 L100 C0 D10 M100 E0 F10 N100
M1006 A0 B10 L100 C39 D10 M100 E39 F10 N100
M1006 A0 B10 L100 C0 D10 M100 E0 F10 N100
M1006 A44 B10 L100 C0 D10 M100 E48 F10 N100
M1006 A0 B10 L100 C0 D10 M100 E0 F10 N100
M1006 A44 B20 L100 C41 D20 M100 E49 F20 N100
M1006 A0 B20 L100 C0 D20 M100 E0 F20 N100
M1006 A0 B20 L100 C37 D20 M100 E37 F20 N100
M1006 W
;=====printer finish  sound=========
M400 S1
M18 X Y Z
```

### 2.3 layer_change_gcode

#### `layer_change_gcode`

- Repo: `bambulab/BambuStudio` (https://github.com/bambulab/BambuStudio)
- File: `resources/profiles/BBL/machine/Bambu Lab A1 mini 0.4 nozzle template layer_change_gcode.json`
- Tag: `v02.09.02.62` (commit `23a33758933e712c6041e1f8f135f7d6b50004aa`, 2026-11-24); git blob `1d6b752aad11ef06e8dc6cc7ff592c21aef6fd00`
- Raw URL: https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/resources/profiles/BBL/machine/Bambu%20Lab%20A1%20mini%200.4%20nozzle%20template%20layer_change_gcode.json
- License: AGPL-3.0 (repo `LICENSE`; GitHub API reports SPDX `AGPL-3.0`)
- Extraction: the value of the JSON key `layer_change_gcode`, JSON-unescaped, otherwise unmodified.

```gcode
; layer num/total_layer_count: {layer_num+1}/[total_layer_count]
; update layer progress
M73 L{layer_num+1}
M991 S0 P{layer_num} ;notify layer change
```

Where it is emitted (`src/libslic3r/GCode.cpp` lines ~5015-5130 at the tag): per layer the slicer writes `; CHANGE_LAYER`, `; Z_HEIGHT: <print_z>`, `; LAYER_HEIGHT: <h>`, then `before_layer_change_gcode` (if non-empty, with `layer_num`, `layer_z`, `max_layer_z` available), then the Z move, then `layer_change_gcode`.

### 2.4 before_layer_change_gcode

Not set by any file in the A1 mini 0.4 chain. Effective value is the empty string (PrintConfig.cpp default). No verbatim template exists.

### 2.5 time_lapse_gcode

#### `time_lapse_gcode`

- Repo: `bambulab/BambuStudio` (https://github.com/bambulab/BambuStudio)
- File: `resources/profiles/BBL/machine/Bambu Lab A1 mini 0.4 nozzle template time_lapse_gcode.json`
- Tag: `v02.09.02.62` (commit `23a33758933e712c6041e1f8f135f7d6b50004aa`, 2026-11-24); git blob `46db57ae207f1925beedb15c0b04cfcbc6fa714f`
- Raw URL: https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/resources/profiles/BBL/machine/Bambu%20Lab%20A1%20mini%200.4%20nozzle%20template%20time_lapse_gcode.json
- License: AGPL-3.0 (repo `LICENSE`; GitHub API reports SPDX `AGPL-3.0`)
- Extraction: the value of the JSON key `time_lapse_gcode`, JSON-unescaped, otherwise unmodified.

```gcode
;===================== date: 20250206 =====================
{if !spiral_mode && print_sequence != "by object"}
; don't support timelapse gcode in spiral_mode and by object sequence for I3 structure printer
; SKIPPABLE_START
; SKIPTYPE: timelapse
M622.1 S1 ; for prev firmware, default turned on
M1002 judge_flag timelapse_record_flag
M622 J1
G92 E0
G1 Z{max_layer_z + 0.4}
G1 X0 Y{first_layer_center_no_wipe_tower[1]} F18000 ; move to safe pos
G1 X-13.0 F3000 ; move to safe pos
M400
M1004 S5 P1  ; external shutter
M400 P300
M971 S11 C11 O0
G92 E0
G1 X0 F18000
M623

; SKIPTYPE: head_wrap_detect
M622.1 S1
M1002 judge_flag g39_3rd_layer_detect_flag
M622 J1
    ; enable nozzle clog detect at 3rd layer
    {if layer_num == 2}
      M400
      G90
      M83
      M204 S5000
      G0 Z2 F4000
      G0 X187 Y178 F20000
      G39 S1 X187 Y178
      G0 Z2 F4000
    {endif}


    M622.1 S1
    M1002 judge_flag g39_detection_flag
    M622 J1
      {if !in_head_wrap_detect_zone}
        M622.1 S0
        M1002 judge_flag g39_mass_exceed_flag
        M622 J1
        {if layer_num > 2}
            G392 S0
            M400
            G90
            M83
            M204 S5000
            G0 Z{max_layer_z + 0.4} F4000
            G39.3 S1
            G0 Z{max_layer_z + 0.4} F4000
            G392 S0
          {endif}
        M623
    {endif}
    M623
M623
; SKIPPABLE_END
{endif}


```

### 2.6 change_filament_gcode

This is an AMS-lite toolchange sequence. A single-filament MVP print never executes it. It is included for completeness and because it shows the full placeholder vocabulary.

#### `change_filament_gcode`

- Repo: `bambulab/BambuStudio` (https://github.com/bambulab/BambuStudio)
- File: `resources/profiles/BBL/machine/Bambu Lab A1 mini 0.4 nozzle template change_filament_gcode.json`
- Tag: `v02.09.02.62` (commit `23a33758933e712c6041e1f8f135f7d6b50004aa`, 2026-11-24); git blob `304cffd6100bfdfd2631fd1bfbadc4901dc8a1d1`
- Raw URL: https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/resources/profiles/BBL/machine/Bambu%20Lab%20A1%20mini%200.4%20nozzle%20template%20change_filament_gcode.json
- License: AGPL-3.0 (repo `LICENSE`; GitHub API reports SPDX `AGPL-3.0`)
- Extraction: the value of the JSON key `change_filament_gcode`, JSON-unescaped, otherwise unmodified.

```gcode
;===== A1mini 20251031 =====
G392 S0
M1007 S0
M620 S[next_extruder]A
M204 S9000
G1 Z{max_layer_z + 3.0} F1200

M400
M106 P1 S0
M106 P2 S0
{if old_filament_temp > 142 && next_extruder < 255}
M104 S[old_filament_temp]
{endif}

G1 X180 F18000

{if long_retractions_when_cut[previous_extruder]}
M620.11 S1 I[previous_extruder] E-{retraction_distances_when_cut[previous_extruder]} F1200
{else}
M620.11 S0
{endif}
M400

M620.1 E F{flush_volumetric_speeds[previous_extruder]/2.4053*60} T{flush_temperatures[previous_extruder]}
M620.10 A0 F{flush_volumetric_speeds[previous_extruder]/2.4053*60}
T[next_extruder]
M620.1 E F{flush_volumetric_speeds[next_extruder]/2.4053*60} T{flush_temperatures[next_extruder]}
M620.10 A1 F{flush_volumetric_speeds[next_extruder]/2.4053*60} L[flush_length] H[nozzle_diameter] T{flush_temperatures[next_extruder]}

G1 Y90 F9000

{if next_extruder < 255}

{if long_retractions_when_cut[previous_extruder]}
M620.11 S1 I[previous_extruder] E{retraction_distances_when_cut[previous_extruder]} F{flush_volumetric_speeds[previous_extruder]/2.4053*60}
M628 S1
G92 E0
G1 E{retraction_distances_when_cut[previous_extruder]} F{flush_volumetric_speeds[previous_extruder]/2.4053*60}
M400
M629 S1
{else}
M620.11 S0
{endif}

M400
G92 E0
M628 S0

{if flush_length_1 > 1}
; FLUSH_START
; always use highest temperature to flush
M400
M1002 set_filament_type:UNKNOWN
M109 S[flush_temperatures[next_extruder]]
M106 P1 S60
{if flush_length_1 > 23.7}
G1 E23.7 F{flush_volumetric_speeds[previous_extruder]/2.4053*60} ; do not need pulsatile flushing for start part
G1 E{(flush_length_1 - 23.7) * 0.02} F50
G1 E{(flush_length_1 - 23.7) * 0.23} F{flush_volumetric_speeds[previous_extruder]/2.4053*60}
G1 E{(flush_length_1 - 23.7) * 0.02} F50
G1 E{(flush_length_1 - 23.7) * 0.23} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{(flush_length_1 - 23.7) * 0.02} F50
G1 E{(flush_length_1 - 23.7) * 0.23} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{(flush_length_1 - 23.7) * 0.02} F50
G1 E{(flush_length_1 - 23.7) * 0.23} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
{else}
G1 E{flush_length_1} F{flush_volumetric_speeds[previous_extruder]/2.4053*60}
{endif}
; FLUSH_END
G1 E-[old_retract_length_toolchange] F1800
G1 E[old_retract_length_toolchange] F300
M400
M1002 set_filament_type:{filament_type[next_extruder]}
{endif}

{if flush_length_1 > 45 && flush_length_2 > 1}
; WIPE
M400
M106 P1 S178
M400 S3
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
M400
M106 P1 S0
{endif}

{if flush_length_2 > 1}
M106 P1 S60
; FLUSH_START
G1 E{flush_length_2 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_2 * 0.02} F50
G1 E{flush_length_2 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_2 * 0.02} F50
G1 E{flush_length_2 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_2 * 0.02} F50
G1 E{flush_length_2 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_2 * 0.02} F50
G1 E{flush_length_2 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_2 * 0.02} F50
; FLUSH_END
G1 E-[new_retract_length_toolchange] F1800
G1 E[new_retract_length_toolchange] F300
{endif}

{if flush_length_2 > 45 && flush_length_3 > 1}
; WIPE
M400
M106 P1 S178
M400 S3
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
M400
M106 P1 S0
{endif}

{if flush_length_3 > 1}
M106 P1 S60
; FLUSH_START
G1 E{flush_length_3 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_3 * 0.02} F50
G1 E{flush_length_3 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_3 * 0.02} F50
G1 E{flush_length_3 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_3 * 0.02} F50
G1 E{flush_length_3 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_3 * 0.02} F50
G1 E{flush_length_3 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_3 * 0.02} F50
; FLUSH_END
G1 E-[new_retract_length_toolchange] F1800
G1 E[new_retract_length_toolchange] F300
{endif}

{if flush_length_3 > 45 && flush_length_4 > 1}
; WIPE
M400
M106 P1 S178
M400 S3
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
M400
M106 P1 S0
{endif}

{if flush_length_4 > 1}
M106 P1 S60
; FLUSH_START
G1 E{flush_length_4 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_4 * 0.02} F50
G1 E{flush_length_4 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_4 * 0.02} F50
G1 E{flush_length_4 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_4 * 0.02} F50
G1 E{flush_length_4 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_4 * 0.02} F50
G1 E{flush_length_4 * 0.18} F{flush_volumetric_speeds[next_extruder]/2.4053*60}
G1 E{flush_length_4 * 0.02} F50
; FLUSH_END
{endif}

M629

M400
M106 P1 S60
M109 S[new_filament_temp]
G1 E5 F{flush_volumetric_speeds[next_extruder]/2.4053*60} ;Compensate for filament spillage during waiting temperature
M400
G92 E0
G1 E-[new_retract_length_toolchange] F1800
M400
M106 P1 S178
M400 S3
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
G1 X-3.5 F18000
G1 X-13.5 F3000
M400
G1 Z{max_layer_z + 3.0} F3000
M106 P1 S0
{if layer_z <= (initial_layer_print_height + 0.001)}
M204 S[initial_layer_acceleration]
{else}
M204 S[default_acceleration]
{endif}
{else}
G1 X[x_after_toolchange] Y[y_after_toolchange] Z[z_after_toolchange] F12000
{endif}

M622.1 S0
M9833 F{outer_wall_volumetric_speed/2.4} A0.3 ; cali dynamic extrusion compensation
M1002 judge_flag filament_need_cali_flag
M622 J1
  G92 E0
  G1 E-[new_retract_length_toolchange] F1800
  M400
  
  M106 P1 S178
  M400 S7
  G1 X0 F18000
  G1 X-13.5 F3000
  G1 X0 F18000 ;wipe and shake
  G1 X-13.5 F3000
  G1 X0 F12000 ;wipe and shake
  G1 X-13.5 F3000
  G1 X0 F12000 ;wipe and shake
  M400
  M106 P1 S0 
M623

M621 S[next_extruder]A
G392 S0

M1007 S1
```

### 2.7 Other templates present in the chain (not reproduced verbatim)

- `machine_pause_gcode` = `M400 U1` (fdm_bbl_3dp_001_common.json, blob `7257c1b9...`). [BS]
- `fdm_machine_common.json` has generic `machine_start_gcode` / `machine_end_gcode` (a Marlin-style template referencing `G29`, `M109 S205`, `print_end`) that are shadowed by the includes; irrelevant for this printer. `time_lapse_gcode`, `wrapping_detection_gcode`, `change_filament_gcode` are empty there. [BS]
- `template_custom_gcode`, `printing_by_object_gcode`, `before_layer_change_gcode`: not set (defaults). **(unverified: not exhaustively checked for every key in PrintConfig.cpp; only the keys above were checked)**.

## 3. Placeholder syntax and what the template engine must support

Parser source: `src/libslic3r/PlaceholderParser.cpp` at the tag (a Boost.Spirit grammar, lines ~1225-1440). Observed in the A1 mini templates (extracted by regex from the five templates above).

### 3.1 Syntax forms

1. **Legacy bracket expansion** `[name]` or `[vec[index]]`: replaced by the variable's string form. Example: `M140 S[bed_temperature_initial_layer_single]`, `M620 S[next_extruder]A`. Grammar: `identifier ']'` or `identifier '[' identifier ']'` (the index must itself be an identifier, i.e. a variable such as `previous_extruder`, not a literal). Plain text outside `{}`/`[]` is copied verbatim; `[` and `{` always start a macro.
2. **Brace expression** `{expr}`: evaluates a numeric/string expression and inserts the result. Example: `G1 Z{max_layer_z + 0.4} F900`, `{layer_num+1}`.
3. **Conditional blocks** `{if cond}` ... `{elsif cond}` ... `{else}` ... `{endif}`, with arbitrary text (including newlines and nested `{}`/`[]`) between. Conditions are boolean expressions. Blocks nest (the A1 mini start G-code nests `{if}` inside text blocks; the time-lapse template nests `{if}` three deep).
4. **Comments** are not stripped: `;` comments pass through into the G-code (and `{...}` inside a comment is still evaluated, e.g. `;curr_bed_type={curr_bed_type}`).

### 3.2 Expression features

- Arithmetic: `+ - * / %`, unary `-` `+`, parentheses.
- Comparison: `== != <> < > <= >=`; string equality via `==` against a double-quoted literal (`curr_bed_type=="Textured PEI Plate"`, `print_sequence != "by object"`, `filament_type[...] == "PLA"`). Regex match operators `=~` and `!~` exist in the grammar (unused in these templates).
- Logic: `&&`/`and`, `||`/`or`, `!`/`not`, ternary `c ? a : b`.
- Functions available in the grammar (unused by the A1 mini templates except where noted): `min`, `max`, `int`, `round`, `floor`, `ceil`, `digits`, `zdigits`, `random`, `filament_change`.
- Literals: decimal numbers (`23.7`, `.3742`, `0.02`), double-quoted strings, `true`/`false`.
- Indexing: `name[index]` where index is an integer expression or variable (e.g. `filament_type[initial_no_support_extruder]`, `nozzle_temperature_initial_layer[initial_no_support_extruder]-20`, `flush_volumetric_speeds[previous_extruder]/2.4053*60`).
- Bare vector variable without index (e.g. `nozzle_diameter != 0.2`, `[nozzle_diameter]`): appears to use element 0 / the current extruder; exact rule **unverified**.
- Number formatting: numeric results are printed in the parser's default double format (not documented in the templates; `digits(value, ndigits, decimals)` exists for fixed formatting). Exact default format **unverified**.

### 3.3 Minimal subset our engine needs (to run the A1 mini templates as-is)

`[var]`, `[vec[idxvar]]`, `{expr}`, `{if}/{elsif}/{else}/{endif}`, `+ - * /`, parentheses, comparisons (numeric and string), `&& ||`, `!`, indexing with identifier or integer, double-quoted string literals, numeric literals with leading `.`. The minimal core for the MVP templates in section 7 is `[var]`, `{expr}` with `+ - * /`, and `{if}...{else}...{endif}`.

### 3.4 Placeholders seen in the five A1 mini templates

Meaning is from the placeholder's definition site in `GCode.cpp` where cited, otherwise inferred from the name (**unverified** where marked). Where there is no definition-line citation the variable is one of the print/printer/filament config keys exposed automatically.

| Placeholder | Meaning | Source |
|---|---|---|
| `bed_temperature_initial_layer_single` | first-layer bed target for the initial extruder and current bed type, integer deg C | set at `GCode.cpp` ~3097 |
| `layer_num` | zero-based layer index; templates use `layer_num+1` for 1-based | `GCode.cpp` ~5043-5046 (`m_layer_index + 1` is passed as `layer_num` to the before-layer hook; the layer-change hook is built similarly, exact base **unverified**) |
| `total_layer_count` | total layers | `GCode.cpp` ~2977 |
| `layer_z` | current layer's `print_z` | `GCode.cpp` ~5046 |
| `max_layer_z` | highest layer Z printed so far | `GCode.cpp` ~5047 |
| `initial_layer_print_height` | first-layer height | `GCode.cpp` ~2801 |
| `first_layer_print_min` / `first_layer_print_size` / `first_layer_center_no_wipe_tower` | `[x,y]` vectors: first-layer bounding-box min corner, size, and center; used to scope ABL mesh and park position | `GCode.cpp` ~3005-3070 |
| `initial_extruder`, `initial_no_support_extruder` | zero-based id of first used / first non-support filament (always 0 for us) | `GCode.cpp` ~2928, ~2947 |
| `previous_extruder`, `next_extruder` | toolchange ids (255 = unload to nothing) | filament change context (**unverified** definition line) |
| `filament_type[i]` | string, e.g. `"PLA"` | filament config |
| `nozzle_diameter` | 0.4 | printer config |
| `nozzle_temperature[i]`, `nozzle_temperature_initial_layer[i]` | filament nozzle temps (220 for Generic PLA) | filament config |
| `outer_wall_volumetric_speed` | outer wall volumetric speed in mm^3/s used by flow-cal lines | `GCode.cpp` ~3148 |
| `curr_bed_type` | string, e.g. `"Textured PEI Plate"` | plate config (3mf `curr_bed_type`) |
| `spiral_mode`, `print_sequence` | vase mode flag, `"by layer"`/`"by object"` | print config |
| `in_head_wrap_detect_zone` | bool: first layer overlaps the rear-right detect zone | `GCode.cpp` ~3052 |
| `flush_length`, `flush_length_1..4`, `flush_temperatures[i]`, `flush_volumetric_speeds[i]` | purge/flush lengths and rates for AMS toolchange | multi-material flush config |
| `old_filament_temp`, `new_filament_temp`, `old_retract_length_toolchange`, `new_retract_length_toolchange`, `toolchange_count` | toolchange context | `GCode.cpp` ~1022-1032 |
| `long_retractions_when_cut[i]`, `retraction_distances_when_cut[i]` | printer config for long retract on cut | machine config |
| `initial_layer_acceleration`, `default_acceleration` | process config | process config |
| `x_after_toolchange`, `y_after_toolchange`, `z_after_toolchange` | position to return to after a toolchange | toolchange context (**unverified**) |
| `timelapse_type` (in 001_common base only) | 0 = without wipe tower, 1 = with | print/plate config |

For a single-filament plain-G-code export, our engine needs only: `bed_temperature_initial_layer_single`, `nozzle_temperature_initial_layer`, `layer_num`, `total_layer_count`, `max_layer_z`, `first_layer_print_min`, `first_layer_print_size`, `first_layer_center_no_wipe_tower`, `curr_bed_type`, `outer_wall_volumetric_speed` (only for the flow-cal block we recommend dropping).

## 4. Bambu-specific G/M-codes in these templates

Legend: **[T]** = meaning from the template's own comment, **[OBA]** / **[F666]** = community notes (see section 0), **[BS]** = Bambu Studio source behaviour, **(unverified)** = guess. No official Bambu G-code reference exists that I could find; Bambu's wiki does not publish firmware G-code docs (**unverified: absence not exhaustively searched**).

| Code | Meaning | Source |
|---|---|---|
| `M1002 gcode_claim_action : N` | Show status message on the printer screen / app (e.g. 1 = auto bed levelling, 2 = heatbed preheating, 4 = changing filament, 54 etc.). Cosmetic. | [OBA], [F666] |
| `M1002 set_filament_type:X` | Tell firmware the filament type (PLA, UNKNOWN...) for UI/limits. | [OBA] (probable) |
| `M1002 judge_flag NAME` + `M622 J1/J0` ... `M623` | Conditional block: `judge_flag` latches a boolean (user's checkbox at print start: `timelapse_record_flag`, `g29_before_print_flag`, `extrude_cali_flag`, `build_plate_detect_flag`, `filament_need_cali_flag`, `g39_*`); `M622 J1` runs the body if true, `J0` if false; `M623` ends. **Consequence for plain G-code: flags come from the print job (3mf/app/screen); from a bare SD file the values are unknown to us (unverified).** | [OBA] |
| `M622.1 S0/S1` | Unclear flag toggling; `S1` comment "for prev firmware, default turned on" | [T], [OBA] |
| `M1002 set_gcode_claim_speed_level : 0` | Reset the speed-level claim (screen speed mode: silent/standard/sport/ludicrous). | name only; **(unverified)** |
| `M620 S<n>A` ... `M621 S<n>A` | AMS filament-change branch; skipped if "Enable AMS" is off. `M620 S255` ... `T255` ... `M621 S255` = unload to AMS at end. `M620 M` = enable tray remap. | [OBA] |
| `M620.1 E F.. T..`, `M620.3 W1`, `M620.10`, `M620.11`, `M628/M629` | AMS feed/flush parameters, tangle detection on, long-retract-on-cut, protect blocks. Not needed for single filament. | [OBA] (partial), **(unverified)** for M628/M629 |
| `T<n>` | Tool change = AMS load/unload orchestration (`T255` unload; `T1000` appears twice in start G-code before printing, purpose unknown). Do not emit. | [OBA] |
| `M624 <base64 ids>` / `M625` | Object-skip block markers wrapping each object when >1 object is labelled (written by slicer, not in templates). Consumed by firmware to skip objects. | [BS] `GCode.cpp` ~4861-4864, 5749-5911 |
| `M73 P<pct> R<min>` | Progress percent and remaining minutes; written by the slicer's time estimator (first line: `M73 P0 R<total>`; last: `M73 P100 R0`). Mask from `GCodeProcessor.cpp` ~1694. `M73 C<n>` = stop-time lines; `M73 Q../S..`/`D..` = Silent-mode equivalents; `M73 E<n>` = remaining filament changes. | [BS] |
| `M73 L<n>` | Current layer number (template: `M73 L{layer_num+1}` under "update layer progress"). | [T] |
| `M73.2 R1.0` | Reset the "left time magnitude" (time estimate scaling used by speed levels). | [T], [OBA] |
| `M991 S0 P<n>` | "notify layer change" (used for timelapse/spaghetti detection); `P-1` ends timelapse. | [T], [OBA] |
| `M971 S11 C10 O0` | Timelapse photo (camera trigger). `M1004 S5 P1` external shutter. | [OBA] ("Take photo") |
| `M106 P1 / P2 / P3 S0-255` | Fan select by `P`: 1 = part cooling, 2 = aux fan (not present on A1 mini, `auxiliary_fan 0`), 3 = chamber fan (also not present on A1 mini; the filament start G-code still emits `M106 P3`, harmlessly). Plain `M106 S..` = part cooling. | [OBA], [F666]; A1 mini absence of aux/chamber from `auxiliary_fan: 0` in profile; effect of the extra commands on an A1 mini **(unverified)** |
| `M975 S1` | Turn on vibration suppression (input shaping). Emitted repeatedly in start G-code. | [T], [OBA] |
| `M982.2 S1` | "turn on cog noise reduction" (motor noise cancellation). | [T] |
| `M400` | Wait for moves to finish. `M400 S<s>` sleep seconds, `M400 P<ms>` sleep ms, `M400 U1` pause for user. | [OBA], [F666] |
| `M109 S<t> H<t2>`, `M190 S`, `M104`, `M140` | Standard heating. `M109 S100 H170`: `H` is a Bambu extra (**unverified**, possibly a higher "wait-until" bound). `M190 R` not used here. | [T] |
| `M204 S<acc>` | Set print acceleration (standard Marlin). Templates set 6000 at start, `default_acceleration`/`initial_layer_acceleration` at toolchange. | [BS] |
| `M201.2 K1.0` | Reset acceleration magnitude (screen speed scaling). | [T] |
| `M220 S100`, `M221 S100` | Feedrate % / flow % reset. | [F666] |
| `M17 [X Y Z]<amps>` | Set stepper current (`M17 Z0.4`, `M17 X0.7 Y0.9 Z0.5`); `M17 S` save, `M17 R` restore. `M18 [X Y Z]` disable steppers. | [F666], [T] |
| `M211 X0 Y0 Z0`, `M211 S`, `M211 R` | Soft endstops: `X0 Y0 Z0` turns them off; `S` push state; `R` restore. The start G-code ends with `M211 X0 Y0 Z0`, i.e. soft endstops are left **off** during the print. | [T], [F666] (Marlin semantics) |
| `G28 [X|Z P0 T300]` | Home. `G28 Z P0 T300` = home Z with low precision, permitting up to 300 deg temperature. `G28 T145` home with a temperature cap. | [T], [OBA] |
| `G29 A1 X.. Y.. I.. J..` | Auto bed levelling (probing) over the box starting at X,Y with size I,J (here the first-layer bounding box). Followed by `M500` to save. Not Marlin's G29. | [T], [OBA] |
| `G29.1 Z<v>` | Z trim/offset (here -0.02 for Textured PEI). | [F666], [T] |
| `G29.2 S0/S1` | Disable/enable bed-level compensation (ABL). | [T], [F666] |
| `G39.4` | Build-plate detection. | [OBA] |
| `G39 S1 X Y`, `G39.3 S1` | Nozzle clog/head-wrap detection probes. | **(unverified)** from template context |
| `G380 S2/S3 Z<d> F..` | Bambu "move until contact" variant; used in nozzle-wiping and end-stop avoidance. | [OBA] (guess), [T] |
| `G392 S0/S1` | Clog-detect toggle (comments contradict each other). | [OBA] |
| `M900 K<v> L<v> M<v>` | Pressure/linear advance K (here reset to 0 before flow-calibration). | [F666] |
| `M983`, `M984`, `M9833`, `M9833.2` | Dynamic-flow ("extrusion compensation") calibration. | [T] ("cali dynamic extrusion compensation") |
| `M960 S<n> P0/1` | Lights / lasers (S5 = logo lamp, S1/S2 calibration lasers). | [F666] |
| `M970/M974/M976/M977/M630/M1006/M1007/M412/M620.x` | Vibration-sweep calibration, sound (M1006 plays notes), first-layer scan, runout detect (`M412 S1`). Not needed. | partly [OBA]; others **(unverified)** |
| `M1003 S0/S1` | Power-loss recovery off/on (not in these templates). | [OBA] |

## 5. Generic PLA filament profile (A1 mini)

Chain: `Generic PLA @BBL A1M` (`setting_id GFSL99_02`, compatible with A1 mini 0.4/0.6/0.8) -> `Generic PLA @base` (`filament_id GFL99`) -> `fdm_filament_pla` -> `fdm_filament_common`. All under `resources/profiles/BBL/filament/` at tag `v02.09.02.62`. [BS]

| Setting | Value | Defined in |
|---|---|---|
| nozzle_temperature / initial layer | 220 / 220 | fdm_filament_pla |
| nozzle_temperature_range low/high | 190 / 240 | fdm_filament_common |
| hot_plate_temp (smooth PEI) / initial layer | **60 / 60** | A1M leaf |
| textured_plate_temp / initial layer | **65 / 65** (default bed on A1 mini is Textured PEI) | A1M leaf |
| cool_plate / eng_plate / effect_plate | 35 / 55 / 55 (A1 mini does not support cool/eng plates) | fdm_filament_pla |
| filament_flow_ratio | **0.98** | Generic PLA @base |
| filament_max_volumetric_speed | **12** mm^3/s | fdm_filament_pla |
| filament_diameter / density | 1.75 mm / 1.24 g/cm^3 | common / pla |
| fan_min_speed / fan_max_speed | **60 / 80** % | A1M leaf |
| fan_cooling_layer_time | 80 s | A1M leaf |
| close_fan_the_first_x_layers | 1 (fan off on first layer) | fdm_filament_pla |
| overhang_fan_speed / threshold | 100 % / 50% | common / pla |
| slow_down_for_layer_cooling / slow_down_layer_time / slow_down_min_speed | 1 / 8 s / 20 mm/s | @base / pla |
| reduce_fan_stop_start_freq | 1 | fdm_filament_pla |
| additional_cooling_fan_speed (aux) | 70 (irrelevant: no aux fan) | fdm_filament_pla |
| filament_retraction_* , z_hop | `nil` (use machine values, section 1.4) | common |
| temperature_vitrification | 45 | fdm_filament_pla |
| filament_start_gcode (Generic PLA @base) | `; filament start gcode` + chamber-fan `M106 P3 S255` / `S180` depending on bed temp > 45 / > 35, with comment `;Prevent PLA from jamming` | Generic PLA @base |
| filament_end_gcode | `; filament end gcode` (common adds `M106 P3 S0`; pla overrides with a comment only) | fdm_filament_pla |
| description | "The generic presets are conservatively tuned for compatibility with a wider range of filaments." | Generic PLA @base |

Pressure advance: **no K value is present in any of these filament files** (searched the four files; there is no `pressure_advance` / `filament_pressure_advance` key). The start G-code sets `M900 K0.0 L1000.0 M1.0` inside the flow-calibration branch then runs `M983/M984/M9833` dynamic-flow calibration. So PA is auto-calibrated per print by the printer, or comes from calibration data stored on the printer; stored-value behaviour is **unverified**. For a plain G-code that skips the calibration, whatever K the firmware currently holds applies, unless the file sets `M900 K<v>` explicitly (**unverified: effect on firmware-stored value**).

## 6. File delivery

### 6.1 `.gcode.3mf` contents (from the writer)

Source: `src/libslic3r/Format/bbs_3mf.cpp` at the tag (constants at lines 156-193; writer at ~7000-7270, slice_info writer at ~9120-9400).

It is a ZIP (OPC) package:

- `[Content_Types].xml`, `_rels/.rels`
- `3D/3dmodel.model`, `3D/_rels/3dmodel.model.rels`
- `Metadata/plate_1.gcode` (G-code, one per plate: `plate_N.gcode`)
- `Metadata/plate_1.gcode.md5` (uppercase hex MD5 of the G-code, 32 chars, no newline, written from `MD5_Init/Update/Final`; lines ~7229-7255)
- `Metadata/slice_info.config` (XML: `X-BBL-Client-Type`/`X-BBL-Client-Version` header items; per plate `index`, `printer_model_id`, `nozzle_diameters`, `timelapse_type`, `prediction` (seconds), `weight` (g), `outside`, `support_used`, `label_object_enabled`, objects with `identify_id`/`name`/`skipped`, per-filament entries (id, type, color, used_m, used_g, tray_info_idx) and warnings)
- `Metadata/model_settings.config` (+ `Metadata/_rels/model_settings.config.rels`): per-object/plate settings
- `Metadata/project_settings.config` (full JSON project config), `Metadata/print_profile.config`
- thumbnails: `Metadata/plate_1.png`, `plate_1_small.png`, `plate_no_light_1.png`, `top_1.png`, `pick_1.png`, `Metadata/bbl_thumbnail.png`, and `Auxiliaries/.thumbnails/thumbnail_small.png`, `thumbnail_middle.png`, `thumbnail_3mf.png`
- optional: `Metadata/custom_gcode_per_layer.xml`, `layer_heights_profile.txt`, `filament_sequence.json`, `cut_information.xml`, `assembly_*.json`, etc.

### 6.2 Which parts the firmware requires

No official specification. Evidence:

- **`slice_info.config` filament list matters** for AMS use: a forum user reports that if it does not list all used filaments the printer will not change filament and can heat to 250 C and stall. Anecdotal, A1 mini and X1C, May 2024. https://forum.bambulab.com/t/using-ams-when-exporting-and-printing-gcode-files-not-3mf/61668
- **md5 mismatch**: the same thread's author says that in testing the printer ignored a mismatched `.md5` after editing `plate_1.gcode` inside the archive. A third-party tool (bambuuzle) states the opposite (hash must match); neither is official. So md5 enforcement is **unverified / contradictory**. When we build a 3mf, write the correct md5 anyway (cheap, matches Studio).
- **Printer model check**: firmware 01.01.02.00 (2023-11-02) added "printer model verification of 3mf files when printing from SD cards" (needs Studio 1.8.0+); files sliced for X1/P1 are rejected on the A1 mini, and the printer model in the 3mf must be A1 mini. [WIKI-FW] The model id comes from `printer_model_id` in `slice_info.config` and the project settings (`printer_model` / `N1`), which one would expect the firmware to read (**unverified which key**).
- **Replacing G-code inside a Studio-exported 3mf** (zip-swap `Metadata/plate_1.gcode`) is a common community workaround that allows remote send and the AMS dialog: https://forum.bambulab.com/t/how-to-remotely-print-custom-g-code-with-bambu-studio/80649 (anecdotal, 2024-2026 posts).
- Generating a 3mf from scratch (no Studio template) is not documented anywhere I found; the safest route for the best-effort export is "take a valid A1 mini `.gcode.3mf` exported by Studio for a trivial model and swap `plate_1.gcode` + `plate_1.gcode.md5`, keeping `slice_info.config` consistent" (**unverified**, matches the community workaround).

### 6.3 Plain `.gcode` from SD card on the A1 mini

- **Works officially in some form**: firmware 01.08.00.00 (2026-04-14) release notes list "G-code File Printing Experience Update: G-code file printing now defaults to single-color printing using the external spool holder." [WIKI-FW] Also 01.01.02.00: "Gcode files will not be verified" (no printer-model check for bare .gcode), and 01.07.02.00 / earlier lists "When printing from a local SD card, nozzle diameter verification is temporarily not supported" while 01.08.00.00 adds automatic nozzle diameter and hardness verification before print. [WIKI-FW]
- **Limitations reported (anecdotal, forum users, A1 mini and X1C, Feb-May 2024)**: selecting a bare `.gcode` on the printer shows no "Use AMS" option; AMS-related lines appear to be ignored, so a single-spool run with external filament is the realistic mode. https://forum.bambulab.com/t/using-ams-when-exporting-and-printing-gcode-files-not-3mf/61668
- **Studio side**: a plain `.gcode` dragged into Studio's preview opens only the G-code viewer; several users report it can still be sent to the printer's storage and started from the device screen (2025-2026 posts), others report it cannot be sent (Studio 2.5.0.66, 2026-06). Inconsistent, version-dependent. https://forum.bambulab.com/t/how-to-remotely-print-custom-g-code-with-bambu-studio/80649
- **One user's failure report** ("press PRINT, ran in background, then 'print finished' minutes later") is a single unanswered post and could be a bad file: https://forum.bambulab.com/t/gcode-into-bambu-a1/215096
- No official statement was found on required header blocks, required start G-code, or file naming for SD printing. Plan for: file in the SD card root or a folder, name ending `.gcode`, test with a tiny air print first (**unverified**).
- Missing for plain G-code (inferred, **unverified**): thumbnail on the printer screen, accurate progress/time unless we write `M73`, object skipping, flow-dynamics/flag-controlled blocks (`M622 J1` blocks run or not depending on flags the job never set).

### 6.4 Header blocks Bambu Studio writes

Source: `src/libslic3r/GCode.cpp` lines 2595-2790 at the tag.

```
; HEADER_BLOCK_START
; BambuStudio 02.09.02.62 ... (header_slic3r_generated)
; model printing time: <..>; total estimated time: <..>
; total layer number: <n>
; total filament length [mm] : ...
; total filament volume [cm^3] : ...
; total filament weight [g] : ...
; model label id: ...            (only with 2+ objects)
; object max height: ...         (only with 2+ objects)
; filament_density: ...
; filament_diameter: ...
; max_z_height: <z>
; filament: 1
; support_material_on_wipe_tower: 0
; Legal and Compliance Notice
; ... (long regional-use paragraph)
; HEADER_BLOCK_END

; CONFIG_BLOCK_START
; accel_to_decel_enable = 1       (full config, "; key = value", one per line)
; ...
; CONFIG_BLOCK_END

; EXECUTABLE_BLOCK_START
;<first-line M73 placeholder>  -> "M73 P0 R<min>"
<machine_start_gcode ...>
; MACHINE_START_GCODE_END
... printing: ; CHANGE_LAYER / ; Z_HEIGHT: / ; LAYER_HEIGHT: / ; FEATURE: <role> / ; LINE_WIDTH: ...
; MACHINE_END_GCODE_START
<machine_end_gcode ...>
M73 P100 R0
; EXECUTABLE_BLOCK_END
```

(The block order and the quoted `total layer number` line are exact from the code; the filament-used lines are written by `format_filament_used_info` with the labels `total filament weight [g]`, `total filament volume [cm^3]`, `total filament length [mm]`, and their exact punctuation here is approximate. Tag texts are from the code's format strings and the reserved-tag table in `src/libslic3r/GCode/GCodeProcessor.cpp` lines 50-70: `FEATURE:`, `LAYER_HEIGHT:`, `LINE_WIDTH:`, `CHANGE_LAYER`, `WIPE_START/END`, `MACHINE_START_GCODE_END`, `MACHINE_END_GCODE_START`, ...; custom tags `FLUSH_START/END`, `SKIPPABLE_START/END`, `SKIPTYPE:`.)

Does the firmware depend on them? Evidence is thin:

- [OBA] states "At least some of comment lines at the beginning of the file are necessary for functioning of the print ... Without some or most of these, the printer will hang with 'Unzip' shown on the screen." Context (which file type, which printer, how tested) is not given; treat as an **unverified warning**.
- I found no report of a successful print from G-code that lacks these blocks, and no report of a failure caused by their absence on an A1 mini, so the dependency is neither proven nor disproven. **Unverified either way; the safe plan is to emit all three block markers** (cheap, harmless): `; HEADER_BLOCK_START` ... `; HEADER_BLOCK_END`, `; CONFIG_BLOCK_START` ... `; CONFIG_BLOCK_END`, `; EXECUTABLE_BLOCK_START` ... `; EXECUTABLE_BLOCK_END`, with a small CONFIG_BLOCK.
- Legal notice: the header's last lines include a "Legal and Compliance Notice" that says modifying G-code or files and "altering any identifiers or authorizations, including those embodied in G-code" may implicate regulatory and third-party-rights requirements. We should not copy that paragraph into our own output, and we should not fake any Bambu identifiers/authorizations (not legal advice).

## 7. Gotchas relevant to non-planar printing

1. **Z limits are modest**: A1 mini profile max Z speed **30 mm/s**, Z acceleration **1500 mm/s^2**, Z jerk 5 (section 1.3). Continuous Z modulation at high XY speed needs Z rates well below 30 mm/s; as a rule of thumb the required Z speed is `v_xy * slope`, so slope limits are `30/v_xy` (e.g. at 200 mm/s XY, slope <= 0.15). Whether the firmware really enforces these (clamps vs error) is **unverified**; no source documents Z behaviour of the A1 mini planner.
2. **Combined XY+Z moves**: the Bambu firmware is Marlin-derived (profile `gcode_flavor: marlin`), so G1 moves with X, Y, Z and E together should be planned as one move (**unverified for Bambu's customised firmware**; no source documents it).
3. **ABL mesh coverage and persistence**: the start G-code probes only the first-layer bounding box: `G29 A1 X{first_layer_print_min[0]} Y{first_layer_print_min[1]} I{first_layer_print_size[0]} J{first_layer_print_size[1]}` followed by `M500` (source: the template above and `GCode.cpp` ~3005-3025). Forum reports (anecdotal): disabling levelling with G-code does not disable the already-stored mesh, mesh is retained across power cycles, and there is no taper with height. https://forum.bambulab.com/t/disabling-bed-leveling-doesnt-actually-disable-mesh-compensation/122003 . If this is right, the stored mesh offset is added to every Z including non-planar Z for the XY in range; behaviour outside the probed box and whether long segments are subdivided (as Klipper does) are **unverified**. For non-planar toolpaths we should treat the mesh as an additive Z(x,y) that may not be subdivided, so emit short segments (<=1-2 mm) and probe the full print footprint.
4. **No documented segment-rate or planner-buffer limits**. The only slicer-side hints: `resolution` 0.012 mm path simplification and `enable_arc_fitting 1` (the printer accepts G2/G3 from Studio, so arcs are supported; `GCodeProcessor` also handles G2/G3). Planner buffer depth, max lines/sec over SD, and `M204`/jerk handling under dense tiny segments are **unverified: needs an empirical test print (stage S9/S10)**.
5. **Soft endstops are turned off at the end of the start G-code** (`M211 X0 Y0 Z0`) and the template wipes the nozzle with Z at -1.01 and purges at X-13.5 and X181, outside the 0-180 bed. Therefore the firmware will not clamp out-of-bed or below-bed moves in the print; our slicer must validate all printing moves against `printable_area`, `printable_height` and keep Z >= 0. [T]
6. **Mechanics**: bed-slinger (`printer_structure i3`): Y is the bed, so non-planar parts that load the bed mass at 20000 mm/s^2 Y acceleration may shift; Bambu's own slicer limits Y acceleration by printed mass (`mass_load_limited_machine_acceleration`, `GCode.cpp`; disabled here since `machine_max_printed_mass = 0`). Use `M204 S<accel>` explicitly per feature in our G-code (Studio uses 6000 default for the 0.20 Standard profile) and consider lower accel for tall/tilting parts.
7. **Nozzle/head clearance**: `nozzle_height` 4.76 mm (tip), `extruder_clearance_height_to_rod` 25 mm, `radius 57`, `max_radius 73`, `dist_to_rod 56.5`. For steep non-planar surfaces the nozzle body (and fan duct, which is wider) can collide with already-printed geometry at slopes steeper than the cone angle; these numbers are the only documented envelope. The cone half-angle is not given (**unverified**).
8. **Speed/accel scaling by the printer UI**: `M220`, `M201.2`, `M73.2` in start/end G-code reset the screen speed mode (standard/sport/etc.). If the user changes speed mode during a print, firmware rescales feedrate and acceleration (anecdote: "140% speed in Sport mode" in [WIKI-FW] 01.01.03.00). Our G-code should emit `M220 S100` and `M201.2 K1.0` at start.
9. **Z-hop**: Studio's default 0.4 mm Auto Lift; `retract_lift_below 179` keeps lifts under the 180 mm ceiling; replicate when travelling over non-planar parts, or travel at Z of local max + margin.
10. **Spiral/vase mode, `print_sequence`**: `{if !spiral_mode && print_sequence != "by object"}` gate the timelapse block; irrelevant for custom G-code.

## 8. Recommendations (for the plan, not decisions)

- **S6 (profile)**: encode 180 x 180 x 180 mm, empty exclusion, limits from section 1.3, Generic PLA @BBL A1M values from section 5 as data with this report's provenance headers; keep purge/wipe coordinates (X-13.5 ... X181) as explicit "outside bed, start/end G-code only" in the profile.
- **S9 (G-code template engine)**: implement `[var]`, `[vec[var]]`, `{expr}`, `{if/elsif/else/endif}`, `+ - * /`, comparisons, `&& || !`, string equality. That is enough to run the verbatim `layer_change_gcode`, `machine_end_gcode` and the `{if}` blocks of start. Skip functions other than maybe `min/max/int/round`.
- **S10 (start/end)**: do NOT use the 11 KB verbatim `machine_start_gcode` as the MVP default. It runs flow calibration, plate detection, bed probing and AMS/flag-dependent blocks whose behaviour from a bare SD file is unverified. Option: a trimmed start (`G28`, `M190`/`M109`, `G29 A1 ...`, `M500`, purge line, `M975 S1`, `M220/M221/M201.2/M73.2` resets) plus the verbatim `machine_end_gcode` minus the AMS `M620 S255/T255/M621` block, timelapse block, and sound; keep the verbatim templates in the repo as a reference preset. Needs a first-air-print test before any real print.
- Always write the three block markers and a small CONFIG_BLOCK, `M73 P R` and `M73 L` lines.
- `.gcode.3mf` export stays best-effort; reuse a Studio-exported 3mf as a template (zip-swap), update `plate_1.gcode.md5`.
