# Qidi Plus 4: machine facts and remote control (proof of concept)

**Date:** 2026-12-11. **Source:** the owner's printer, read through its Moonraker API from this PC. Values are the printer's live Klipper configuration, not a vendor datasheet. The printer's network address is kept out of the repository; it lives in the owner's local settings.

## Proof of concept: control from here (done 2026-12-11)
The printer runs **Klipper** (Qidi's fork) behind **Moonraker**. Through Moonraker's HTTP API:
1. **Read state:** `GET /server/info`, `GET /printer/info` and `GET /printer/objects/query?print_stats&toolhead&webhooks&idle_timeout`. It reported Klipper `ready`, print state `standby`, idle, and axes not homed.
2. **Camera:** `GET /server/webcams/list` lists one mjpeg-streamer camera, and `GET /webcam/?action=snapshot` gives a 640 × 480 JPEG. The snapshot showed an empty bed before homing.
3. **Command:** `POST /printer/gcode/script?script=G28` returned `{"result": "ok"}` after 41 s (the request blocks until the G-code finishes). Afterwards `homed_axes` read `xyz`, the toolhead was at X150 Y150 Z31.0, and a second snapshot showed the head over the bed centre.

**Authentication:** out of the box Moonraker trusts every private network, so any program on the network can move the printer. Turn on Moonraker's API key and keep the key in the OS credential store (Windows Credential Manager); `spikes/qidi_control/moonraker.py` makes keyed requests that way.

**Input shaping:** Qidi's `AUTOTUNE_SHAPERS` macro is **empty** on this printer, so `PRINT_START` doesn't recalibrate. `SHAPER_CALIBRATE` (`RESHAPER_CALIBRATE FREQ_START=20 FREQ_END=150`, with the on-board ADXL345) can be started remotely, with the owner's go-ahead, after a move.

## Machine facts (from `configfile.settings`)
| Item | Value |
|---|---|
| Kinematics | CoreXY |
| Travel (Klipper limits) | X −1.5 to 307, Y −2 to 325, Z −4 to 285 mm. The usable build volume is about 305 × 305 × 280 mm (Qidi's spec, **unverified**; confirm the printable area) |
| Max velocity / accel | 600 mm/s, 20,000 mm/s² (accel to decel 10,000); square-corner velocity 8 mm/s |
| Z | max 20 mm/s, 500 mm/s²; leadscrews with 4 mm rotation distance; 128 microsteps |
| Steppers X/Y | TMC2240 with sensorless (virtual) endstops, 38.82 mm rotation distance, 32 microsteps |
| Probe | `smart_effector`, offset X 25, Y 1.3 mm; 2 samples |
| Extruder | max 380 °C, min extrude 175 °C, MAX6675 thermocouple |
| Bed | max 125 °C |
| Chamber | `heater_generic chamber` (the `M141`/`M191` macros cap it at 65 °C); chamber circulation, auxiliary cooling and chamber fans |
| Input shaper | X: MZV at 48.2 Hz; Y: ZV at 38.0 Hz |
| Bed mesh | bicubic, plus KAMP (adaptive mesh) settings |

## Start and end G-code (Qidi macros)
- **`PRINT_START BED=<°C> HOTEND=<°C> CHAMBER=<°C> EXTRUDER=<n>`.** It runs input-shaper autotune, homes, sets the z-offset, heats, meshes and cleans the nozzle (52 lines). Our start G-code should call this, not duplicate it.
- **`PRINT_END`** (no parameters): heaters and fans off, z-offset saved, idle timeout reset.
- `M900 K<advance> T<smooth_time>` maps to `SET_PRESSURE_ADVANCE`. This is a clean way to set pressure advance per filament (compare Q-08).
- `M141 S` / `M191 S`: chamber temperature, set or wait.
- Other Qidi macros: `CANCEL_PRINT`, `PAUSE`/`RESUME`, `M603`/`M604`, `CLEAR_NOZZLE`, `G29`, `G31`, `G32`, `BEEP`.

## Toolhead clearance (owner measurements and a photo estimate, 2026-12-11)
- **Owner measured:** nozzle-tip flat radius (cone start) **1.5 mm**; tip to the heater block's underside **3 mm**; tip to the gantry's underside **30 mm**.
- **Photo estimate** from `docs/research/reference/qidi_plus_4/` (front close-up, using the 3 mm tip flat and the shroud width, about 67 mm, as scale):
  - Under the shroud are the black silicone sock (about 5 mm radius) and two white cooling ducts (inner edges about 6.5 mm and 7 mm from the nozzle axis). A **black cylinder** sits about 14 mm to the right and reaches roughly as low as the sock.
  - If the ducts and the cylinder bottom out about 3 mm above the tip (like the heater block), the relief angle from the tip's flat edge is about 20–30° to the front and left (ducts), but only **about 13–15° to the right** (the cylinder).
  - The back isn't visible in the photos.
- **Owner measured the ducts (2026-12-12):** the white ducts sit about **4 mm** above the nozzle tip (5 mm measured, 3 mm noted earlier; without a 1-2-3 block the reading has some cosine error, so 4 mm). That gives about **38°** to the front and left (4 mm over 6.5 − 1.5 mm). The owner gives the same height for the right-hand black cylinder (5 mm measured, 4 mm to be safe), which makes it about **17.7°** on that side, still the worst direction. The profile now uses **17°** (`measured: false`). Owner: a very low angle; these machines all need hotend modifications for non-planar work.
- **For the profile:** relief about **13°** (the worst direction), cone start 1.5 mm, heater block 3 mm, gantry 30 mm, all `measured: false` until checked. The estimate rests on perspective and on an assumed height for the ducts and the cylinder, so treat it as ±5°.
- **Hotend mods (owner's idea):**
  - The cheapest large gain is a **longer nozzle**. More tip below the lowest part raises tan(relief) roughly in proportion: 8 mm of protrusion at a 7 mm duct radius gives about 55°.
  - Reshaping ducts or the gantry is the other route.
  - Directional clearance (a non-round cone) would need a model change: an ADR when it matters.

## Fit with Anticline
- **Profile:** a `qidi_plus4` machine config with the limits above.
  - A **Klipper post-processor**: `PRINT_START`/`PRINT_END`, `M900` for pressure advance, relative E like our Bambu output.
  - Exact G-code dialect details (`M83`, `EXCLUDE_OBJECT` labels) to confirm on a test print.
  - The clearance cone is **assumed** until the owner measures the hotend (to-do in `docs/test-prints/coupons-todo.md`).
- **Printer control groundwork:**
  - upload (`POST /server/files/upload`), start (`POST /printer/print/start`) and pause/cancel;
  - status (`/printer/objects/query`, or the websocket for live updates);
  - camera snapshots for print inspection.
  - All of it from the headless core, behind a small printer-client interface (Phase 5 "send to printer").
- **Security before any of that ships**:
  - Moonraker's API key, with the key in the OS credential store (CLAUDE.md rule);
  - no project or preset file can trigger a printer command;
  - a dry-run or "confirm before motion" step for anything that moves the machine.

## ASA (QIDI Studio, commit 403b619d)
The X-Plus 4 ASA file (`QIDI ASA @Qidi X-Plus 4 0.4 nozzle.json`) sets only `pressure_advance` 0.03. Its parent `QIDI ASA@X4` is missing at that commit, so the rest comes from the X 4 series ASA base (`QIDI ASA @X-Max 4.json`):

| Setting | Value |
|---|---|
| Nozzle | 250 °C (first layer 250) |
| Bed, textured plate | 90 °C |
| Chamber | 55 °C |
| Fan | 10–35 %; off for the first 3 layers; 100 % on overhangs; auxiliary 0 |
| Layer times | `fan_cooling_layer_time` 35 s; `slow_down_layer_time` 12 s |
| Flow ratio | 0.92 |
| Max volumetric speed | 17 mm³/s |
| Density | 1.07 g/cm³ |

## The first remote print stopped at layer 42 (2026-12-11)
The ASA support coupon paused at layer 42 of 50. The Klipper log (`klippy.log`, read over Moonraker on 2026-12-12) shows the cause:
- `Heater chamber within range of 55.000`, then `Filament Sensor fila: runout event detected`, then `Exiting SD card print`.
- The sensor is `[filament_switch_sensor fila]` with `pause_on_runout = True`; its `runout_gcode` prints "Filament tangle detected". So the filament switch tripped (a tangle, a slipping spool or a false trigger), and the chamber was steady.
- The resume prompt and the cancel came afterwards from the touchscreen's recovery flow.
- **Owner's note:** when this printer does stop on temperature, the culprit is usually the **Chamber Thermal Protection Sensor** (`[temperature_sensor Chamber_Thermal_Protection_Sensor]`), which needs a firmware restart.

## The fin coupon print stopped too (2026-12-12): phantom touches
- Klipper's log shows no fault: no restart, no heater or sensor error, no pause. At file position 2,636,275 the touchscreen ran Qidi's `POWER_LOSS_RESUME`, which cancelled the running job and started `.plr/plr.gcode` with `SET_KINEMATIC_POSITION Z=15.4` (a guessed height, so the resumed print would fail).
- The touchscreen's own log (`qidi.log`) has **7,691 click events on one button** (page 56, widget 2), often more than 10 a second: phantom touches. Page 56 is very likely the power-loss "resume?" prompt. The two `RESUME_INTERRUPTED` commands after the first print's stop (2026-12-11) fit the same pattern.
- **Advice:** check and clean the screen and its ribbon cable, look for a Qidi firmware update, and turn off power-loss recovery until it's fixed. Not a slicer or G-code fault.

## Open questions for the owner
1. Printable area, purge and keep-out zones: **use Qidi's own slicer profile** (owner, 2026-12-11).
2. ~~Skip the input-shaper autotune in `PRINT_START`?~~ Not needed: the macro is empty on this printer.
