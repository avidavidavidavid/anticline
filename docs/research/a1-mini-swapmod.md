# A1 mini swap mod: projects, G-code and a layout for Anticline

Purpose: what G-code an A1 mini automatic plate swapper needs, so Anticline can prepend/append it. Read 2026-12-12. Status: research only, nothing tested.

## Summary
1. The most common mod is **SwapMod** (Swap Systems, Kickstarter 2024). Its G-code is **not public**: it is injected by their closed Swaplist web app, so there is nothing to quote or copy.
2. The best public G-code is for the clone **Chitu PlateCycler C1M**: `Maerc-art/Chitu-Plateswap-Gcode` (**no licence**, so described here, not quoted) and MIT-licensed `cmalcantara/BambuQueue`.
3. The mods are purely mechanical. The end G-code drives the print head and bed through a fixed choreography at Z about 175 to 186 mm and Y about -5 to 186.5 mm. All constants are hardware-specific.
4. Many prints in a row means one `.swap.3mf` queue file (Swaplist) or one job per plate in Bambuddy/SimplyPrint. No mod has a hardware "done" signal. Printer state over MQTT/LAN is the handshake.
5. Proposed Anticline layout is in section 5 (**untested**). The owner's exact mod, plates and magazine geometry must be confirmed first.

## 1. Projects
| Project | Maker / link | Version | Hardware licence | G-code licence |
|---|---|---|---|---|
| SwapMod A1m Kit and STL edition (A1 mini; STL also for A2L) | Swap Systems, [product](https://swap-systems.com/product/swapmod/), [STL guide](https://swap-systems.com/stl/), Kickstarter "swapmod" by daistes ([forum thread](https://forum.bambulab.com/t/multi-plate-automation-for-a1-mini/79481), started 2024-06-05) | No version number published; changelog page exists ([link](https://swap-systems.com/category/updates-swapmod-stl-edition/)). Magazine about 15 plates, 10 recommended ([product page](https://swap-systems.com/product/swapmod/)); the STL guide says 8 unmodified | Proprietary: no resale, no sharing or modifying of digital files, reverse engineering banned ([terms](https://swap-systems.com/terms/license/)) | None published. G-code comes from the Swaplist app ([swaplist.app](https://swaplist.app/swaplist-kit-app.html), "Licensed from Swap-Systems") |
| Chitu PlateCycler C1M (A1 mini) and C1 (A1) | Chitu Systems, [product](https://www.chitusystems.com/products/chitu-systems-platecycler-c1m-for-bambu-lab-a1-mini) (page returned HTTP 429, not read). Hackaday calls the C1M "effectively a clone of the original swapmod A1m kit", USD 79, 4 extra plates ([Hackaday 2026-01-16](https://hackaday.com/2026/01/16/testing-a-continuous-printing-mod-for-the-bambu-lab-a1-mini)) | Not stated | Not stated (**unverified**) | See below |
| `Maerc-art/Chitu-Plateswap-Gcode` | [repo](https://github.com/Maerc-art/Chitu-Plateswap-Gcode), commit `b8330f6` (2026-02-24) | n/a | n/a | **No licence file**, so all rights reserved. Described, not quoted |
| `cmalcantara/BambuQueue` | [repo](https://github.com/cmalcantara/BambuQueue), commit `d6054e8` (2026-11-10), file `bambuddy_queue/release.gcode` | n/a | n/a | MIT. But its swap motion matches Maerc-art's step for step, so the origin is probably derived (**unverified**). Treat as non-clean |
| `he11ok/autoprint-for-A1mini` | [repo](https://github.com/he11ok/autoprint-for-A1mini), commit `e8760f4` (2026-10-12): a saved copy of the Swaplist page | n/a | n/a | No licence |
| Other (not read) | Innocube3D Swapmod (full A1, [SimplyPrint](https://simplyprint.io/integrations/innocube3d-swapmod.md)), MakerWorld 925870 "Auto build-plate changer for A1 mini" (HTTP 403, unread; described by a search result as unfinished beta), Infinity Flow "A1-mini Bed Swap Kit 2.0" (page truncated, unread) | | | |

Most common: SwapMod (original) and its Chitu clone. SimplyPrint, Bambuddy and the Bambu forum all treat both as first-class. Which one the owner bought is **unknown**. Ask first, because the G-code differs per mechanism.

## 2. Start and end G-code
### 2.1 No public SwapMod G-code
SwapMod's Swaplist app turns sliced single-plate files into one `.swap.3mf` and inserts the swap G-code itself. The app lets you set a loop count, a wait before the swap in minutes, and "keep last plate in place" ([page source, e8760f4](https://github.com/he11ok/autoprint-for-A1mini/blob/e8760f4c6874b77e39d67cb20fc8b7508d62de4c/autoprint.html)). SimplyPrint generates SwapMod clearing G-code and shows it in its G-code editor ([help](https://help.simplyprint.io/en/article/the-swapmod-clearing-method-for-autoprint-3d7tc3/)), but the text is not published. SwapMod G-code cannot go into Anticline without the vendor's permission.

### 2.2 Chitu PlateCycler G-code (Maerc-art `b8330f6`, described step by step)
**Start G-code.** It is Bambu's stock A1 mini start with these changes. All aim to avoid "unhooking the bed" (repo README), because the mod's hooks sit at the rear of the Y travel:
- Homing and mech-check XY position moved from X25 Y175 to X10 Y5 (Z-home point near the front).
- Build-plate detection (G39.4) commented out. Hackaday notes detection would otherwise stop printing on the bare magnetic bed.
- The nozzle brush at Y175 to 185 is commented out. The nozzle wipe and Z-home spots move from Y175 to 185 to Y-3 to 5 (front).
- The mech-mode vibration check at X90 Y-1 (M970/M974) is commented out.
- Our own start already removed the plate detection and sound, so the remaining delta for us is the **XY positions** (home X10 Y5; wipe Y-3 to 5; no rear brush).

**End G-code.** Bambu's stock end block unchanged (timelapse, filament pull-back, sound, `M18 X Y Z`), then a block titled "Plate Swap Time!!" appended after it. In order:
1. Move the toolhead to X-10, then Z to 175 mm (near the A1 mini's 180 mm top).
2. Move the bed to the front (Y-5), then to the rear (Y186.5, F2000), a small back-off to Y182, and Z up to 186.
3. Move X to 180 (toolhead far right, F5000). Y to 120 at F500: the toolhead pushes the plate-release lever.
4. Return to Y-4, Z175, X-15. Then a series of Y strokes (145, 115, 25, 85, 180) at F500 to F10000. This is the plate sliding off the bed into the magazine and the fresh plate sliding on.
5. X-10, three dwells of 500 ms (`GF P500`), Y186.5 at F200, Y3 then Y-5 at F200 (final seating), Y10, then Z100 Y186 and Y150, last dwell 1 s.

Constants: Z 175/186 mm (above the 180 mm soft limit, which the start disabled with `M211 X0 Y0 Z0`; see section 3), Y -5 to 186.5 mm, X -15 to 180 mm, feeds 200 to 10000 mm/min. All are mechanism geometry.

BambuQueue's `release.gcode` (`d6054e8`, line 764 on) is the same motion preceded by a reduced end block: hotend off, `M17 Z0.4` low-current Z, and Z 172 then 170 with the last move deliberately driving into the top. It also shows the `{if (max_layer_z + 100.0) < 180}` Z-up logic is replaced by a fixed value for an empty bed.

### 2.3 Where it goes relative to Bambu's G-code
- Start: the swap-specific edits **replace** XY positions inside the stock start (no separate prefix block for Chitu). Bambuddy injects user snippets: start text is **prepended** to the plate's G-code, end text is **appended**, before `; EXECUTABLE_BLOCK_END` ([BambuQueue README](https://github.com/cmalcantara/BambuQueue/blob/d6054e8854590576ba7e10b72d5dd6b98d9f7519/README.md); Bambuddy [`test_gcode_injection.py`](https://github.com/maziggy/bambuddy/blob/main/backend/tests/unit/test_gcode_injection.py), 2026-12-12).
- End: after the stock end block, including its `M18 X Y Z`. The swap moves then run with motors released and **no re-home**. Whether Bambu firmware keeps position after `M18` is **unverified**.

## 3. Safety
Derived from the G-code above and the printer's geometry. The A1 mini is a bed slinger (Y moves the bed; build volume 180 mm cubed, Bambu spec, **unverified here**).
- **Z with a part on the plate.** The swap runs with the part on the plate at Z 175 to 186 mm. The part must be removed by the mechanism (it is not). Anything taller than the Z clearance, or a part hanging over the plate edge, will hit the nozzle or the lever as the bed slides to Y186.5. Maximum part height is **not documented** by any source read. The mod's own limit (magazine slot and plate stack) is the real bound.
- **Release from the plate.** The mod pulls the plate, not the part. The part must stay on the plate and clear the magazine. Warped or stringing parts jam the mechanism. The Swap Systems STL guide warns ejected plates can jam the unit and recommends a collecting box below printer level ([guide](https://swap-systems.com/stl/)).
- **Bed temperature at eject.** The stock end G-code only does `M140 S0` (bed off), with no wait. SimplyPrint waits for a temperature **or** a time you choose ([help](https://help.simplyprint.io/en/article/the-swapmod-clearing-method-for-autoprint-3d7tc3/)), Swaplist has "wait before swap (minutes)". No source gives a number. Hot PLA (about 60 °C) deforms on the PEI plate and may stay stuck. A reasonable target is below the filament glass transition: **our guess, not sourced**.
- **Homing and soft limits.** The start turns soft endstops off (`M211 X0 Y0 Z0`) and the end drives Z into the top limit at low motor current (`M17 Z0.4`). The swap moves beyond Z180 only work because of that. Do not run swap moves from a different G-code context without both.
- **Wrong XY homing.** Homing or wiping at the rear (Y175 to 185) with a mod fitted can unhook or hit the hooks. The Chitu start fixes that.
- **Purge and wipe.** Wipe and nozzle brush at the rear can collide with the mod. Chitu moves the wipe to the front (Y-3 to 5) where the bed's steel wipe area is. Stock purge line and extrusion calibration at X68 to 115 Y-2.5 are unchanged and sit on the new plate, so the plate must be seated.
- **Failure and abort.** An aborted print never reaches the swap block, so the next job would start on a plate still holding the failed part. BambuQueue queues a dedicated release job behind a stopped print for that case, and Bambuddy's `require_plate_clear` should stay off for unattended runs (BambuQueue README).
- **Unattended prints.** Any crash or jam at the swap leaves the printer unsupervised. The first runs must be watched, with the mod power-free.

## 4. Multiple prints and "done" signalling
- **Single queue file.** Swaplist builds one `.swap.3mf` from several plates, with a loop count over the whole queue and per-plate repeat. Files are sent over FTP, Bambu Connect, Bambu Farm Manager or SD card ([STL guide](https://swap-systems.com/stl/)).
- **One job per plate.** SimplyPrint AutoPrint (SwapMod cycle-dependent, max plate count default 3: [SimplyPrint](https://simplyprint.io/features/autoprint/swapmod)) and Bambuddy (AGPL-3.0, v1.4.0 published 2026-12-11) queue jobs and inject the swap end snippet per job ([Bambuddy README](https://github.com/maziggy/bambuddy), read 2026-12-12). Bambuddy lists SwapMod, Farmloop, AutoClear and Printflow snippets as supported **models** but the snippet text lives in the user's settings, not in the repo (code tree searched: no snippet file found).
- **Done signal.** The Chitu is described as purely mechanical (Hackaday: lever switch triggered by a bed movement; Hackster: "no electronics", **unverified**, page returned 403). So nothing signals "done" from the mod. For an external robot the usable signals are the printer's MQTT/LAN state (`gcode_state` FINISH, **unverified here**), or a G-code marker we emit: a `M400` then `M1006` sound, or an `M117`/`M1002` message. A dedicated handshake needs a defined hardware channel (none exists on the A1 mini's header that we verified). Design this later.

## 5. Proposed Anticline layout (UNTESTED)
Principle: the printer settings get three editable text sections (start, end, end-handshake) plus a few numeric settings. Our templates already support `[var]` and `{expr}`. All swap constants become settings so nothing hardware-specific lives in the built-in template. Because no licensed swap G-code exists to copy, the built-in swap block should be written by the owner from his own mod's measured geometry, not copied.

Settings (names are proposals): `swap_enabled` (bool), `swap_cool_temp_c` (default 30 °C, **guess**), `swap_cool_wait_s` (fallback timeout), `swap_eject_z_mm`, `swap_eject_y_front_mm`, `swap_eject_y_rear_mm`, `swap_eject_feed_mm_min`, `swap_part_max_height_mm` (a slicer-side check, not G-code), `swap_keep_last_plate` (bool).

Start (stock trimmed start, with these differences when `swap_enabled`):
```
; --- swap-mod start prefix (UNTESTED) ---
{if swap_enabled}
; homing and wipe at the FRONT so the rear plate hooks are not hit
; replace: G0 X25 Y175  ->  G0 X10 Y5   (mech check / Z-home spots)
; replace: wipe passes at Y-4..Y185 -> front-only; drop the rear brush
{endif}
<existing start.gcode>
```
End (existing end.gcode unchanged, swap block appended after `M18 X Y Z`):
```
<existing end.gcode>
{if swap_enabled}
; --- swap-mod eject (UNTESTED; fill from the owner's mod) ---
M400
M190 R{swap_cool_temp_c}      ; wait for bed to cool to swap_cool_temp_c. M190 R semantics on Bambu: UNVERIFIED
; Z up, bed to rear, toolhead pushes release lever, plate slides, seat new plate, park
; moves: {swap_eject_z_mm}, {swap_eject_y_front_mm}, {swap_eject_y_rear_mm}, F{swap_eject_feed_mm_min}
{endif}
```
End handshake (separate section, runs last, after the swap):
```
; --- end handshake (UNTESTED, hardware undefined) ---
M400
; e.g. sound/message marker, or a pin/MQTT-visible state for the external robot
```
Open for later: whether to re-home after `M18` (an `M17` plus `G28` may be safer than moving unhomed), and whether a stopped or failed print should still run the swap, as BambuQueue does.

## Open questions
1. Which mod does the owner have (SwapMod kit, STL, or Chitu C1M)?
2. Get permission from Swap Systems, or measure and write our own motion. Any copy of the unlicensed Maerc-art file would break the licence. Record the provenance in `THIRD_PARTY.md` if anything is used.
3. Max part height, cool-down temperature and the position-after-`M18` behaviour are not in any source read.

## Sources (all read 2026-12-12)
- https://swap-systems.com/product/swapmod/ , https://swap-systems.com/stl/ , https://swap-systems.com/terms/license/
- https://simplyprint.io/features/autoprint/swapmod , https://help.simplyprint.io/en/article/the-swapmod-clearing-method-for-autoprint-3d7tc3/
- https://forum.bambulab.com/t/multi-plate-automation-for-a1-mini/79481
- https://hackaday.com/2026/01/16/testing-a-continuous-printing-mod-for-the-bambu-lab-a1-mini
- https://github.com/Maerc-art/Chitu-Plateswap-Gcode (`b8330f6`), https://github.com/cmalcantara/BambuQueue (`d6054e8`, MIT), https://github.com/he11ok/autoprint-for-A1mini (`e8760f4`), https://github.com/maziggy/bambuddy (v1.4.0, AGPL-3.0)
