# Printer machine profiles (UNTESTED)

Purpose: machine configs for popular FDM printers, so Anticline can offer them. Every one is **UNTESTED**: the numbers come from slicer profiles, and nothing was measured on a real machine. Collected 2026-12-15.

Files: `spikes/printer_profiles/<id>.json` (26 files, schema `src/anticline/machine/config.py`, all load with `load_machine_config`). Not yet copied into `src/anticline/machine/builtin/machine_configs/`. Existing built-ins (`bambu_a1_mini`, `bambu_p1s`, `qidi_plus4`) were left alone.

## Sources and pins
| Tag | What | Pin |
|---|---|---|
| ORCA | https://github.com/OrcaSlicer/OrcaSlicer, `resources/profiles/{BBL,Prusa,Snapmaker,Creality,Qidi}/machine/` (AGPL-3.0, numbers only, `inherits` chains resolved by script) | commit `35bfd268906225eca4db0d3c9f85e8cb27a89b50` |
| PS | https://github.com/prusa3d/PrusaSlicer-settings-prusa-fff, `PrusaResearch/2.5.19.ini` (Prusa's vendor bundle; it is no longer in the PrusaSlicer repo, whose `resources/profiles/` is gone at `a765244dc9b12d8c2c9927596cf2a393bf67ff04`) | commit `7c4bfbc9af1e14d30150c042578b7d6687f1472f` |
| U1 | https://www.snapmaker.com/snapmaker-u1/specs (fetched 2026-12-15) | no tag |
| BS | Bambu Studio `resources/profiles/BBL/machine/` (https://github.com/bambulab/BambuStudio) | commit `211e4497b37cabce91e8cc64bf078f20ea7ec844` is the current master; **not read**, ORCA's BBL files were used instead |

Value groups and where they came from:
- **Build volume, motion limits (normal mode, first array entry), layer height, clearance radius / height to rod / dist to rod**: ORCA for everything except Prusa, where PS was used (PS and ORCA disagree on MK4 and XL; PS wins).
- **Max nozzle and bed temperature**: only the U1 is confirmed (U1 spec page). All others are **unverified**, from memory of manufacturer spec sheets; manufacturer pages for Bambu, Prusa and Qidi returned 403/404/429 during this session.
- **Keep-outs**: ORCA `bed_exclude_area`, converted to boxes. H2D, H2C and X2D get a left strip from ORCA `extruder_printable_area[1]` (right nozzle only).
- **Clearance block**: radius, height to rod and dist to rod are slicer-profile envelope values (not the cone). `relief_angle_deg` 10, `cone_start_radius_mm` 0.3, `nozzle_height_mm` 3.0 are placeholders (3.0 is the Qidi Plus 4 measurement, the smallest known, hence conservative). Every file has `"measured": false`.

## Table
Dialect column: `bambu_marlin` / `klipper` are the only two dialects the schema accepts (`config.py:232`). "NEW" means a new dialect is needed; the JSON uses the closest one.

| id | Dialect | Volume X x Y x Z (mm) | Limits (speed mm/s, accel mm/s2) | Start/end G-code source (ORCA unless noted) | Missing |
|---|---|---|---|---|---|
| `bambu_a1` | bambu_marlin | 256 x 256 x 256 | 500, 12000 | `BBL/machine/Bambu Lab A1 0.4 nozzle template machine_start_gcode.json` (and `..._end_gcode`) | measurements; temps unverified |
| `bambu_p1p` | bambu_marlin | 256 x 256 x 250 | 500, 20000 | `Bambu Lab P1P 0.4 nozzle template machine_{start,end}_gcode.json` | measurements; load-line keep-out |
| `bambu_x1c` | bambu_marlin | 256 x 256 x 250 | 500, 20000 | `Bambu Lab X1 Carbon 0.4 nozzle template machine_{start,end}_gcode.json` | measurements; load-line keep-out |
| `bambu_x1e` | bambu_marlin | 256 x 256 x 250 | 500, 20000 | `Bambu Lab X1E 0.4 nozzle template machine_{start,end}_gcode.json` | measurements; temps unverified |
| `bambu_h2d` | bambu_marlin | 350 x 320 x 325 (25 mm left strip kept out) | 1000, 20000 | `Bambu Lab H2D 0.4 nozzle template machine_{start,end}_gcode.json` | right-nozzle-only start G-code; measurements |
| `bambu_h2s` | bambu_marlin | 340 x 320 x 340 | 1000, 20000 | `Bambu Lab H2S 0.4 nozzle template machine_{start,end}_gcode.json` | measurements; temps unverified |
| `bambu_p2s` | bambu_marlin | 256 x 256 x 256 | 1000, 20000 | `Bambu Lab P2S 0.4 nozzle template machine_{start,end}_gcode.json` | product not confirmed; temps guessed |
| `bambu_h2c` | bambu_marlin | 330 x 320 x 325 (25 mm left strip) | 1000, 20000 | `Bambu Lab H2C 0.4 nozzle template machine_{start,end}_gcode.json` | product not confirmed |
| `bambu_x2d` | bambu_marlin | 256 x 256 x 261 (20.5 mm left strip) | 1000, 20000 | `Bambu Lab X2D 0.4 nozzle template machine_{start,end}_gcode.json` | product not confirmed |
| `prusa_mk4` | NEW (Marlin 2); bambu_marlin used | 250 x 210 x 220 | 200, 2500 | PS: `[printer:*commonMK4*]` and `[printer:Original Prusa MK4 0.4 nozzle]` `start_gcode`/`end_gcode` | dialect; clearance values look MK3-era |
| `prusa_mk4s` | NEW; bambu_marlin used | 250 x 210 x 220 | 300, 4000 | PS: `[printer:Original Prusa MK4 Input Shaper 0.4 nozzle]` (line 55207) `start_gcode` | dialect |
| `prusa_mini_plus` | NEW; bambu_marlin used | 180 x 180 x 180 | 180, 2500 | PS: `[printer:Original Prusa MINI & MINI+]` (line 54230) | dialect; Input Shaper variant has other limits |
| `prusa_xl` | NEW; bambu_marlin used | 360 x 360 x 360 | 400, 5000 | PS: `[printer:*commonXL*]` (line 54388), `[printer:Original Prusa XL 0.4 nozzle]` (54524) | dialect; tool dock not modelled |
| `prusa_core_one` | NEW; bambu_marlin used | 250 x 220 x 270 | 350, 10000 | PS: `[printer:Prusa CORE One HF0.4 nozzle]` (line 55549), `[printer:Prusa CORE One 0.4 nozzle]` (55689) | dialect |
| `snapmaker_u1` | klipper (own macros; NEW variant) | 270 x 270 x 270 | 500, 20000 | `Snapmaker/machine/Snapmaker U1 (0.4 nozzle).json` (`machine_start_gcode`, `machine_end_gcode`), `fdm_U1.json`, `fdm_toolchanger.json` | 3 other toolheads, tool offsets |
| `snapmaker_j1` | NEW (Marlin 2); bambu_marlin used | 324 x 200 x 200 (12 mm right strip) | 350, 10000 | `Snapmaker/machine/fdm_idex.json` (`machine_start_gcode`) | IDEX second head; J1s not separately checked |
| `snapmaker_artisan` | NEW (Marlin 2); bambu_marlin used | 400 x 400 x 400 | 300, 5000 | `fdm_a400.json` | dual-extruder head, temps unverified |
| `snapmaker_a350` | NEW (Marlin 2); bambu_marlin used | 320 x 350 x 325 | 150, 1100 | `fdm_a350.json` | temps unverified |
| `creality_k2_plus` | klipper (Creality macros; NEW variant) | 350 x 350 x 350 | 800, 30000 | `Creality/machine/Creality K2 Plus 0.4 nozzle.json` (start G-code from Creality Print V7.0.1.4212), `fdm_creality_common.json` | see "Vanguard" below |
| `creality_k2_pro` | klipper | 300 x 300 x 300 | 800, 20000 | `Creality K2 Pro 0.4 nozzle.json` | NEW variant |
| `creality_k2` | klipper | 260 x 260 x 260 | 800, 20000 | `Creality K2 0.4 nozzle.json` | NEW variant |
| `creality_k1c` | klipper | 220 x 220 x 250 | 600, 20000 | `Creality K1C 0.4 nozzle.json` (`START_PRINT`/`END_PRINT`) | NEW variant |
| `creality_k1_max` | klipper | 300 x 300 x 300 | 800, 20000 | `Creality K1 Max (0.4 nozzle).json` | NEW variant |
| `qidi_q1_pro` | klipper | 245 x 245 x 240 | 600, 20000 | `Qidi/machine/Qidi Q1 Pro 0.4 nozzle.json` (`fdm_qidi_x3_common.json`) | measurements |
| `qidi_x_max_4` | klipper | 390 x 390 x 340 | 800, 30000 | `Qidi X-Max 4 0.4 nozzle.json` (`fdm_machine_x_common.json`) | full keep-out list; temps unverified |
| `qidi_q2` | klipper | 270 x 270 x 256 | 600, 20000 | `Qidi Q2 0.4 nozzle.json` (`fdm_q_common.json`) | firmware-version-specific end G-code |

Not included (profiles exist in ORCA, little else known): Bambu A2L and H2D Pro; Prusa MK4 MMU3 / HF variants; Qidi X-Plus 5, Q2C, X-Smart; Creality Hi and K1 SE; Snapmaker A250. Creality K3 (pre-order since 2026-10, per press reports) has no ORCA profile at the pin.

## Findings worth knowing
- **"Vanguard" Creality flagship: not identified.** Two web searches found no Creality product with that name. Candidates by flagship status: K2 Plus (350 mm, heated chamber) and the newer K3 (260 mm, four-nozzle swap, press reports only, **unverified**). Ask the owner which one he means.
- **Bambu H2D/H2C/X2D**: ORCA lists two printable areas. The profile's right nozzle cannot reach the left 20-25 mm, so the JSON keeps the full width and adds a keep-out strip.
- **Snapmaker U1** is the only machine whose temperatures were confirmed. ORCA offsets its printable area by 0.5 mm in X and 1 mm in Y; the JSON keeps those as travel maxima.
- **Klipper has no jerk.** For Creality and Qidi the `max_jerk_mm_s` field holds ORCA's number (square-corner-velocity style); the schema requires a value.
- **Prusa and Snapmaker (J1, Artisan, A350) are Marlin-based** and need a dialect the writer lacks. `bambu_marlin` emits Bambu-only commands, so these JSONs must not be exported until a dialect exists.
- ORCA's MK4 profile carries MK4S-class limits (300 mm/s, accel 4000); PS says MK4 is 200 mm/s and 2500. The JSON follows PS.

## What each needs before it is TESTED
Per machine (owner with calipers; method as for the P1S, see `docs/research/p1s-h2d-profiles.md` and the P1S file's notes):
1. **Relief angle per direction** (right, left, front, back): height of the lowest point of fan duct / hot-end housing above the nozzle tip versus its horizontal distance from the tip. The round cone uses the worst direction.
2. **Cone start radius**: flat tip radius, measured on the nozzle.
3. **Nozzle tip to heater block** (`nozzle_height_mm`), **tip to gantry** (`height_to_rod_mm`), and horizontal **tip to gantry far edge** (`dist_to_rod_mm`).
4. Switch `"measured": true` only after 1 to 3 are done. Until then the export gate refuses non-planar moves.
5. Confirm max nozzle and bed temperature from the manufacturer's page (all except the U1 are unverified).
6. Confirm real travel limits (the files use 0 to build size; the P1S and A1 mini have travel beyond the bed for purge areas and homing).

Per family, the start/end G-code template work:
- **Bambu (A1, P1P, X1C, X1E, H2S, P2S)**: adapt the P1S template; each model's ORCA `template machine_start_gcode` differs (A1 purge line, X1 lidar and flow calibration, H2/X2 nozzle camera and dual-extruder `M620`/`M621`). Add the load-line keep-out matching each start G-code. H2D/H2C/X2D need the right-nozzle-only variant (`T1`) tested on hardware.
- **Prusa**: new dialect (Marlin 2 with `M862.x` checks, `M900` linear advance, `M84`; progress via `M73`). Input-shaper models (MK4S, CORE One, XL, MINI+ IS) carry `M201` ramp tables in `before_layer_gcode`. Needs a printer to test; none is owned.
- **Snapmaker**: U1 (Klipper, tool-change macros, chamber camera) needs its own macros (`PRINT_START`-style names unconfirmed). J1, Artisan and A350 are Marlin 2 with Snapmaker-specific header comments; the 3D-printing modules are selected by the printer, not the G-code.
- **Creality**: K1 family uses `START_PRINT EXTRUDER_TEMP=... BED_TEMP=...` / `END_PRINT`; K2 family has a long start block (see the `generated by Creality_Print V7.0.1.4212` header). Close to the Qidi macro style but argument names differ.
- **Qidi (Q1 Pro, X-Max 4, Q2)**: reuse the Plus 4 template (`PRINT_START BED=... HOTEND=...`). X-Max 4 uses the long `;===== PRINT_PHASE_INIT =====` form; Q2's end G-code has a firmware-1.1.1 conditional.

## Open questions
1. Which Creality printer is "Vanguard"?
2. Add a Marlin 2 dialect now, or leave Prusa and Snapmaker (J1, Artisan, A350) out of the offered list until it exists?
3. Should the H2D right-nozzle volume be 350 wide with a keep-out (current) or 325 wide with an origin offset?
