# Bambu Lab P1S and H2D machine profiles: what Anticline needs

Researched 2026-12-06 for PLAN phase 5 (rest of the Bambu lineup) and the single-nozzle first step of phase 6 (multi-tool). Nothing here is implemented. Everything marked **(unverified)** is inference, memory, or a single secondary source. Everything else cites a primary source.

Companion to [bambu-a1-mini.md](bambu-a1-mini.md) (same method, same source pin) and [../machine/a1-mini-clearance.md](../machine/a1-mini-clearance.md) (the cone model).

## 0. Source pin and conventions

- **[BS]** = `bambulab/BambuStudio` (https://github.com/bambulab/BambuStudio), AGPL-3.0, **tag `v02.09.02.62`** (the same tag as the A1 mini research). All paths are under `resources/profiles/BBL/`. Raw base: `https://raw.githubusercontent.com/bambulab/BambuStudio/v02.09.02.62/resources/profiles/BBL/`. Blob SHAs come from the GitHub git-trees API at that tag.
- **[WIKI]** = Bambu Wiki. `wiki.bambulab.com` and `bambulab.com` refuse automated fetches (HTTP 402/403), and I did not work around that. Wiki and store claims below come from **search-result snippets**, so treat them as second-hand until the owner confirms them on the spec sheet.
- **[3DPI]** = https://3dprintingindustry.com/news/bambu-labs-new-h2d-3d-printer-technical-specifications-and-pricing-237763/ (secondary article, fetched).
- Files used (git blob SHA at the tag):

| File | Blob SHA |
|---|---|
| `machine/Bambu Lab P1S.json` (machine_model) | `461235d93507371a9aa9e9f66a45c6a18c472345` |
| `machine/Bambu Lab P1S 0.4 nozzle.json` | `1b2d359ccf99266441b6dfa50735bf8cde8e3972` |
| `machine/Bambu Lab P1S 0.4 nozzle template machine_start_gcode.json` | `a2e2f7d370c5292fab4ae591e5e858cb6cd18b06` |
| `machine/Bambu Lab P1S 0.4 nozzle template machine_end_gcode.json` | `1dc913592e0db6d455157d8dcd117f087d06db40` |
| `machine/Bambu Lab P1S 0.4 nozzle template layer_change_gcode.json` | `5ace00ae02843c2d60bc138dc8119d65552efa05` |
| `machine/fdm_bbl_3dp_001_common.json`, `machine/fdm_machine_common.json` | `7257c1b9...`, `fe3e7090...` |
| `machine/Bambu Lab H2D.json` (machine_model) | `cf40f5f93de6c30f8c4174c618ddb2cd3c9f45f1` |
| `machine/Bambu Lab H2D 0.4 nozzle.json` | `dd4b1721b5ccb48d8e62a2b14030c0f780fd4313` |
| `machine/fdm_bbl_3dp_002_common.json` (H2D base) | `b31a895cafa4d432fbc96d7b80f8b1eda8ede80e` |
| `machine/Bambu Lab H2D 0.4 nozzle template machine_start_gcode.json` | `1564c95c1871918f298fd129fb15eb7275a7cacb` |
| `machine/Bambu Lab H2D 0.4 nozzle template machine_end_gcode.json` | `f191f9ea484f50e0d0be514373316e6fe56a28be` |
| `machine/Bambu Lab H2D 0.4 nozzle template layer_change_gcode.json` | `7916a42ad99fb662efc9dca5936113853d400510` |
| `machine/Bambu Lab H2D 0.4 nozzle template change_filament_gcode.json` | `b095e721c959af24f98f1a68d111f1f13b2d0137` |
| `filament/Generic PLA.json` (P1S), `filament/Generic PLA @BBL H2D.json`, `filament/fdm_filament_pla.json` | `ed6d69aa...`, `92d1d6d5...`, `0b409e55...` |

- The tag also holds an **H2D Pro** (`Bambu Lab H2D Pro*.json`, listed as `upward_compatible_machine` of the H2D) and newer models (H2S, H2C, P2S, X2D, A2L, H3C, P3C). Out of scope here, but the H2D profile structure is shared with them, so a good H2D design carries over.
- Every P1S/H2D profile value below was read from JSON text on GitHub. No third-party code was downloaded or run.

## 1. Build volume, bed origin, printable area, exclusions

### 1.1 P1S

| Item | Value | Source |
|---|---|---|
| `printable_area` | `0x0, 256x0, 256x256, 0x256` (256 x 256 mm, origin front-left, +Y to the back) | [BS] `fdm_bbl_3dp_001_common` |
| `printable_height` | **250** mm (profile) | [BS] `fdm_machine_common` |
| Marketing build volume | 256 x 256 x 256 mm | search snippet of Bambu's product page and wiki; **(unverified)** here |
| `bed_exclude_area` | `0x0, 18x0, 18x28, 0x28`: a **18 x 28 mm box at the front-left corner** | [BS] P1S leaf (overrides the base's larger X1-style cut-outs) |
| `best_object_pos` / `default_wipe_tower_pos` | `0.5x0.5` / `0.644x0.977` (inherited defaults) | [BS] `fdm_machine_common` |
| Structure | `printer_structure: corexy` (toolhead XY, **bed moves in Z**) | [BS] `fdm_machine_common` |
| `retract_lift_below` | 249 mm | [BS] P1S leaf |

**Discrepancy to settle:** the profile says 250 mm tall, the product says 256 mm. The end G-code also clamps Z at 250 (`G1 Z250`, `G1 Z248`). Use 250 (the slicer's number) unless the owner measures more. This is a question for the owner (section 9).

**Things on the bed or around it that G-code uses** (read from the start template, [BS] P1S start):

- **Purge/load line on the plate**: after levelling the nozzle draws a line at **Y 1.0 to 11.0, X 18 to 240, Z 0.2** (`G1 X18.0 Y1.0 Z0.8`, `G0 X240 E15`, `G0 Y11 E0.700`, `G0 X18 E15`...). Unlike the A1 mini, whose load line is at Y -2.5 off the bed, **the P1S line lies inside the 256 mm bed**. A part placed in Y < ~12 mm would be printed on top of it. Anticline needs a keep-out for the line, or a purge line elsewhere.
- **Nozzle wipe and Z-touch strip at the back**: moves to `X60..100, Y245..265` ("wipe mouth"), then `G0 X128 Y261 Z-1.5`, `X124..131, Y259.5..262.5` at `Z-1.01` (the nozzle drops **below the bed's Z=0** onto an exposed steel strip behind the plate). So **Y reaches about 265 mm**, outside the printable area. These are the "purge and wiper area" the owner asked about. It is outside the bed, so it is not a keep-out for parts. It does bound the machine's travel (section 2).
- Flush/shake path along `X 65..165`, `Y 245/265` (garbage shake above the purge chute) **(unverified: chute position is inferred from the coordinates)**.
- `G1 X230 Y15` is used as a "soft place to home" parking spot (X, Y on the plate's front right).

### 1.2 H2D

| Item | Value | Source |
|---|---|---|
| `printable_area` | `0x0, 350x0, 350x320, 0x320` (**350 x 320 mm** total) | [BS] H2D leaf |
| `printable_height` | **325** mm | [BS] `fdm_bbl_3dp_002_common` |
| `extruder_printable_area` | **left** `0x0,325x0,325x320,0x320`; **right** `25x0,350x0,350x320,25x320` | [BS] H2D leaf |
| `extruder_printable_height` | left **320**, right **325** mm | [BS] `fdm_bbl_3dp_002_common` |
| Both-nozzle (shared) area | 300 x 320 mm (x 25..325) | wiki snippet; also follows from the two areas above |
| Single-nozzle area | 325 x 320 x 325 mm | [3DPI]; consistent with the profile |
| `bed_exclude_area` | `[]` | [BS] `fdm_bbl_3dp_002_common` |
| `wrapping_exclude_area` | `145x310, 256x310, 256x326, 145x326` | [BS] H2D leaf; use unverified (see below) |
| `best_object_pos` | `0.3x0.5` | [BS] `fdm_bbl_3dp_002_common` |
| `extruder_height_gap` | **5** mm | [BS] H2D leaf |
| Structure | `corexy` (inherited), bed moves in Z | [BS] `fdm_machine_common` |

Reading it:

- The **left nozzle cannot reach the last 25 mm on the right (x > 325)** and the **right nozzle cannot reach the first 25 mm on the left (x < 25)**. Both lists are in the same G-code frame. So G-code X/Y are bed coordinates of the *active* nozzle, and the firmware applies the nozzle offset. **(inferred, not stated in the profile)** This means a single-nozzle toolpath needs no offset maths in Anticline.
- The 25 mm figure is the X distance between the two nozzles' reach limits, so it is probably the nozzle X separation. **(unverified; the profile's `extruder_offset` is `0x0` for both and the real offset is calibrated on the printer, see 6.2)**
- Wiki (via search snippet): the dead zone is 25 mm on each outer side, a model placed there can only be printed by the nozzle that reaches it, and the left nozzle's maximum height is 320 mm vs 325 mm for the right.
- `wrapping_exclude_area` overlaps the **rear 10 mm strip (y 310..320) of the bed for x 145..256**. It belongs to the nozzle "wrapping detection" feature (a `wrapping_detection_gcode` template exists). **(unverified: what Bambu Studio does with it. It may keep parts out of that strip, or only mark where a check happens.)** Treat as a candidate keep-out and ask.
- The start G-code parks and purges in a **rear/right trash-can and wiper area**: `G150.3` ("move to garbage can"), `G150.1` ("wipe mouth"), `G1 X270 Y-0.5` + `G28.140` (pre-extrude z position), nozzle load line `G1 X250 -> X290 E10` at Y -0.5 (a **front-edge line at Y = -0.5, off the plate**, ending past x=290 on the right), `G1 Y295 / Y265`. The exact trash and wipe box coordinates are inside firmware macros (`G150.x`), **not in the profile**. **(unverified)**

## 2. Kinematics and motion limits

Each limit in the profile is an array with Normal first, then Silent, repeated per extruder variant. Normal values are shown. A1 mini values are from [bambu-a1-mini.md](bambu-a1-mini.md) section 1.3 (the model's `bambu_a1_mini.json`).

| Limit | A1 mini | P1S | H2D |
|---|---|---|---|
| Kinematics | bed-slinger (bed moves Y; toolhead X and Z) | **corexy** (toolhead X/Y, **bed Z**) | **corexy**, bed Z |
| `machine_max_speed_x/y` mm/s | 500 | 500 (Silent 200) | **1000** (all variants, 14 values the same) |
| `machine_max_speed_z` mm/s | **30** | **20** | **30** |
| `machine_max_speed_e` mm/s | 30 | 30 | **50** |
| `machine_max_acceleration_x/y` mm/s^2 | 20000 | 20000 | 20000 |
| `machine_max_acceleration_z` mm/s^2 | **1500** | **500** | **500** |
| `machine_max_acceleration_e` | 5000 | 5000 | 5000 |
| `machine_max_acceleration_extruding / retracting / travel` | 20000 / 5000 / 9000 | 20000 / 5000 / 9000 | 20000 / 5000 / 9000 |
| `machine_max_jerk_x/y` mm/s | 9 | 9 | 9 |
| `machine_max_jerk_z` | 5 | **3** | **3** |
| `machine_max_jerk_e` | 3 | 2.5 | 2.5 |
| `machine_min_extruding_rate / travel_rate` | 0 | 0 | 0 |
| `min/max_layer_height` mm | 0.08 / 0.28 | 0.08 / 0.28 | 0.08 / 0.28 (all inherited) |

Sources: [BS] P1S leaf, `fdm_bbl_3dp_001_common`, `fdm_bbl_3dp_002_common`, H2D leaf. The H2D spec figures (1000 mm/s toolhead, 20,000 mm/s^2) match [3DPI]. The P1S figures (500 mm/s, 20 m/s^2) match search snippets of Bambu's page and retailers.

**Axis travel limits are not in the profiles.** The A1 mini file's `travel_min/max` came from its G-code. Use the same method here, all **(unverified until the owner checks the soft limits)**:

- P1S: G-code uses X from about 18 (load line) to 256 and **Y from about -3 to 265** (wipe strip), Z from about -1.5 (steel strip) to 250.
- H2D: nozzle X range extends to about 290 on the right for the load line (`G1 X290`), Y from -0.5 to **320 (and Y320 used in the tool change)**, Z to 320 (end G-code clamps `G1 Z320`).

**What the bed-Z axis changes for Anticline:**

- The slope speed cap in `toolpath.safety.capped_feeds` is `z_limit / sin(angle)`. On a 11.5 deg slope the cap is **20 / 0.199 = about 100 mm/s on the P1S**, **about 150 mm/s on the H2D**, and 150 mm/s on the A1 mini (30 mm/s). The P1S is clearly the slowest, and it applies to a steep climb, not to a 5 deg roof.
- Z acceleration is **500 mm/s^2** on both (A1 mini 1500). Along an 11.5 deg climb that allows only about 500 / 0.199 = 2500 mm/s^2 along the path, against 20,000 in X/Y. **(derived by me, not a Bambu number; the post-processor does not model it today.)** If the printer's planner enforces per-axis limits this can slow steep non-planar moves a lot. Open item: confirm whether the firmware planner caps per axis or only the vector (it is Marlin-derived, **(unverified)**).
- Because the **bed** carries the part in Z, a tall part's inertia is in Z, not the gantry. Lowering the bed is how Z-hop works (`G380 S2 Z30`: "lower the hotbed", from the start template comment). Anticline's toolpath is in the bed frame, so the maths is unchanged. Only limits and homing code differ.
- The P1S has an unusual position for the nozzle during homing: it touches the steel strip at the **back (Y~261)**, so the bed Z=0 is calibrated there and then the plate offset is applied (`G29.1 Z-0.04` for a textured PEI plate, P1S start; A1 mini `-0.02`; H2D `-0.02` for 0.4 mm, `-0.01` for 0.2 mm).

## 3. Toolhead geometry for non-planar printing

**No official source gives a clearance cone or relief angle.** The owner's rule is that caliper and goniometer measurements are final ([a1-mini-clearance.md](../machine/a1-mini-clearance.md)). What the profiles do give is a coarse envelope (used for "print by object" mode), so use them only as placeholders.

| Profile key | A1 mini | P1S | H2D |
|---|---|---|---|
| `nozzle_height` ("nozzle tip below the heater block") mm | 4.76 | **4.2** | **4** (inherited default, not set for H2D) |
| `nozzle_volume` mm^3 | 92 | 107 | 130 (left Std) to 148 (right) |
| `extruder_clearance_radius` mm | 57 | **57** | **49** |
| `extruder_clearance_max_radius` mm | 73 | **68** | **96** |
| `extruder_clearance_height_to_rod` mm | 25 | **34** (default, see below) | **47.4** |
| `extruder_clearance_dist_to_rod` mm | 56.5 | **33** (default) | **50** |
| `extruder_clearance_height_to_lid` mm | 180 | 90 | 201 |
| `fan_direction` | not set | `left` | `left` (meaning **unverified**) |

- P1S `height_to_rod` and `dist_to_rod` come from the generic `fdm_machine_common` (34 and 33) and are **not overridden** for the P1S, so they are probably not P1S measurements. Low confidence. H2D values are set in its own leaf, so they are more likely real.
- Default `nozzle_height` for the A1 mini was a Bambu key and matched the owner's reading. For the P1S, 4.2 mm is set in its leaf. The H2D leaf does not set it, so 4 mm is the generic default. **(low confidence)**
- Search found **no published tip-to-heatsink or duct-shape figure** for either printer (also no non-planar printing report). All sources only give hotend max temperature and nozzle sizes.
- The P1S and H2D have a **large part-cooling duct on one side of the hotend** and a heatsink fan; the A1 mini cone (one angle, axisymmetric) may not describe them. **(unverified; from the products' general shape, not a source)** Directional clearance may be needed (section 8).
- **H2D idle-nozzle clearance (derived, unverified):** the profile says the two nozzles differ in height by **5 mm** (`extruder_height_gap: 5`), and the wiki (search snippet) says "the ideal height difference between the left and right nozzles is 5 mm, so when switching nozzles, the heatbed will rise/fall 5 mm". So the idle nozzle's tip is about 5 mm above the active tip, and about 25 mm away in X. Its body is therefore a toolhead obstacle at 25 mm to the side, 5 mm up: a slope of atan(5/25) = **about 11.3 deg** toward that side already touches it. That is the same size as the A1 mini limit, so it matters. Needs a caliper check of both nozzle tips.

### What the owner should measure (calipers/goniometer, per printer, 0.4 mm nozzle)

For each printer, with the same method as the A1 mini:

1. **Relief angle**: goniometer against a flat surface, as the nozzle touches it, rotating the head to 4 directions (front, back, left, right). Record each. The duct side will probably be steepest.
2. **Cone start radius** (the nozzle tip flat, mm).
3. **Tip to lowest part of the hotend/duct/sensor** (mm), and where it is (X, Y offset from the nozzle axis).
4. **Tip to the gantry/rod underside** (mm) and the horizontal distance to its far edge (mm), to replace the inherited 34 / 33 for the P1S.
5. P1S: **tip height above the bed at Z=0** is not needed. The steel-strip Z-touch means nozzle height above plate is calibrated by the machine.
6. H2D: **each nozzle's tip height difference** (should be about 5 mm), X separation between tips (about 25 mm), and the idle nozzle's lowest-point radius.
7. H2D left vs right toolhead: same hotend body? (probably symmetric; **unverified**)
8. **Plate thickness and plate type** actually in use (the textured plate trim differs).

## 4. Hot end, nozzles, flow, chamber

| Item | P1S | H2D | Source |
|---|---|---|---|
| Nozzle diameters | 0.2, 0.4, 0.6, 0.8 mm | 0.2, 0.4, 0.6, 0.8 mm | [BS] machine_model `nozzle_diameter` |
| Included nozzle | 0.4 mm stainless steel | 0.4 mm hardened steel | search snippets; [3DPI] |
| Max hot-end temp | **300 deg C** | **350 deg C** | search snippet of Bambu's pages (P1S); store snippet and [3DPI] (H2D). Not a profile key. |
| Max bed temp | **100 deg C** | **120 deg C** | wiki unboxing snippet (P1S); [3DPI] (H2D) |
| Chamber | **enclosed, passive** (plastic and glass); no chamber heater, chamber fan on `M106 P3` | **enclosed, active heating up to 65 deg C**; chamber `M141`, wait `M191` | snippet; [3DPI] and Bambu buying-guide snippet; H2D start G-code |
| Generic PLA nozzle temp | 220 deg C | 220 deg C | [BS] `fdm_filament_pla`, `Generic PLA @BBL H2D` |
| **Generic PLA max volumetric flow** | **12 mm^3/s** | **12 mm^3/s** | [BS] `Generic PLA.json` -> `fdm_filament_pla`; `Generic PLA @BBL H2D` |
| Hot-end flow capability | **(unverified)** | 40 mm^3/s standard, 65 mm^3/s high-flow | [3DPI] for H2D (secondary); P1S not found |
| Extruder variants | Direct Drive Standard, Direct Drive High Flow | per side: Standard, High Flow, E3D High Flow (+ TPU High Flow on the right) | [BS] leaf `printer_extruder_variant` |
| Retraction | 0.8 mm at 30 mm/s, Z-hop 0.4 mm | same | [BS] leaf |

Notes:

- Generic PLA is **conservatively tuned** per Bambu ("Generic" description in `Generic PLA @base`); 12 mm^3/s is the same as the A1 mini's. Bambu's own PLA profiles go higher; Anticline's default stays at generic PLA (owner scope).
- Plate temperatures for generic PLA are 55 deg C (textured, hot plate) and 35 deg C (cool plate) from `fdm_filament_pla`; the P1S/H2D plate lists differ from the A1 mini (see 7.2).
- Chamber facts matter for **G-code**: the H2D start branches on `overall_chamber_temperature >= 40` (airduct heating vs cooling mode). For PLA, **leave the chamber unheated** (the cooling branch sets the chamber autocooling `M142 ...` and runs `M191 S0`, a wait for the chamber to cool down first). On the P1S, PLA over 45 deg C bed temp turns on the chamber fan `M106 P3 S180` to prevent jamming.

## 5. G-code from Bambu Studio

Fetched from the tag listed in section 0. The Anticline templates are mustache-like (`{...}` expressions, `[...]` placeholders), the same syntax as Bambu's. See `src/anticline/post/template.py` and `GcodeTemplates` in `src/anticline/post/bambu.py`, which loads `start.gcode`, `end.gcode`, `layer_change.gcode` from `post/builtin/<machine_id>/`.

### 5.1 Layer change (all three the same, apart from a comment)

```
; layer num/total_layer_count: {layer_num+1}/[total_layer_count]
; update layer progress
M73 L{layer_num+1}
M991 S0 P{layer_num} ;notify layer change
```

The H2D file adds a first comment line, `;======== H2D 20250710 layer_change ========`. **No change needed from the A1 mini's `layer_change.gcode`.** (Anticline already has this file.)

### 5.2 P1S start (about 200 lines of G-code, [BS] P1S start, dated 20251031)

Order of sections, with how each compares to the A1 mini's start:

| # | P1S section | Differs from A1 mini |
|---|---|---|
| 1 | `M104 S75`, `M710 A1 S255` (turn on hot-bed and MC-board fans), `M290 X40 Y40 Z2.666` (reset **(unverified: probably babystep)**) | New. `M710` is P1S-only **(unverified)** |
| 2 | Reset: `G380 S2 Z30`, `G380 S2 Z-25` (lower the bed away from the nozzle), `M17` motor currents (`X1.2 Y1.2 Z0.75`), `M960 S5 P1` logo lamp, `M220/M221 S100`, `M73.2 R1.0`, **`M221 X0 Y0 Z0` (turn off soft endstop)**, `G29.1 Z+0.0`, `M204 S10000` | A1 mini uses **`M211 X0 Y0 Z0`** for the soft endstop; P1S uses **`M221 X0 Y0 Z0`** and `M221 S` / `M221 R` to push/pop it. M221 is the Marlin flow command. Bambu's variant takes axes. **(unverified whether on purpose)** Also different motor currents |
| 3 | Bed heat: `M140`, `M190 S[bed_temperature_initial_layer_single]` (wait); for PLA with bed > 45: `M106 P3 S180`; `M106 P2 S100` | A1 mini heats the bed *after* the wipe and has no chamber fan |
| 4 | Nozzle heat and **flush**: `G28 X`, `G1 X60`, `G1 Y245/Y265`, AMS switch (`M620 ... A`), `M109`, `G1 E50` twice at F200 (a **100 mm purge**), cool to temp-20, wiping/shaking moves `X65..165` | **A1 mini has no purge**; P1S purges into the rear chute. Uses `flush_volumetric_speeds`, `flush_temperatures` |
| 5 | **Wipe nozzle** on the steel strip: `G28 Z P0 T300` at (135, 253), `G0 X128 Y261 Z-1.5`, 7 passes at Z-1.01 (Y259.5 to 262.5), arcs `G2 I0.5 J0`, `M109 S140` | Same idea as the A1 mini's brush and steel-circle wipe, **different place** (back strip vs A1 mini's Y175-185) |
| 6 | Bed levelling: `M1002 judge_flag g29_before_print_flag`, `G29 A X.. Y.. I.. J..`, `M500` (saves data), then `G28` if not levelled | Same G29 box form as the A1 mini (`G29 A1 ...` on the A1 mini) |
| 7 | "mech mode fast check": `M970.3 Q1 A7 B30 C80 H15 K0`, `M974 Q1 S2 P0` (resonance sweep for input shaping) | Different parameters from the A1 mini's `M970 ...` |
| 8 | **Nozzle load line** at Y1..11, X18..240 (see 1.1), then `G29.1 Z-0.04` for Textured PEI | A1 mini draws a short line at Y-2.5; trim is -0.02 |
| 9 | Fans off: `M106 S0`, `M106 P2 S0`, `M106 P3 S0`, `M975 S1` | Same as A1 mini |

Also: **no start sound** in the P1S start.

### 5.3 P1S end ([BS] P1S end, dated 20230428)

```
M400 / G92 E0 / G1 E-0.8 F1800   (retract)
G1 Z{max_layer_z + 0.5} F900     (small lift: the BED lowers)
G1 X65 Y245 F12000 / G1 Y265 F3000     (park at the back, twice)
M140 S0, M106 S0, M106 P2 S0, M106 P3 S0
G1 X100 F12000 ; wipe
[AMS retract: M620 S255 ... T255 ... M621 S255]
M104 S0
[timelapse block]   M622.1 S1 / M1002 judge_flag timelapse_record_flag / M622 J1 ... M623
M400 / M17 S / M17 Z0.4
{if (max_layer_z + 100.0) < 250}  G1 Z{max_layer_z+100} F600 / G1 Z{max_layer_z+98}
{else} G1 Z250 F600 / G1 Z248 {endif}      (bed lowers a lot)
M400 P100 / M17 R
M220 S100 / M201.2 K1.0 / M73.2 R1.0 / M1002 set_gcode_claim_speed_level : 0
M17 X0.8 Y0.8 Z0.5 ; lower motor current to 45% power
```

Differences from the A1 mini end: the A1 mini goes to `X-13` off the bed's left side and ends with `M18 X Y Z`; the P1S **parks at the back (Y265)**, **drops the bed by up to 100 mm** (Z limit 250), **leaves motors energised at low current** (`M17 X0.8 Y0.8 Z0.5`, no `M18`) and has **no "turn off clog detect" `G392`** line. **There is no end-of-print sound (`M1006`) in the P1S profile** (grep count 0). The A1 mini's tune is played through the stepper motors ([../../src/anticline/post/tune.py](../../src/anticline/post/tune.py)). Whether the P1S can play `M1006` notes is **unverified**; X1-era firmware does have `M1006` ([OBA] community notes), so a P1S tune is possible but untested. Ask the owner whether they want one, and test it on the printer.

### 5.4 H2D start (about 400 lines, [BS] H2D start, dated 20261120)

Everything is built around two nozzles, an AMS, and a lot of built-in checks. Order of sections:

| # | Section | Notes |
|---|---|---|
| 1 | `M993 A0 B0 C0` (nozzle camera detection off), `M960 S10 P1` (ext fan LED) | New |
| 2 | **Start sound** (`M17`, `M400 S1`, `M1006 S1`, 6 notes, `M1006 W`) | A1 mini start sound exists too (trimmed by us) |
| 3 | Reset: `M204 S10000`, `M630 S0 P0`, `M17 D`, `M960 S5 P1`, `M220/M221 S100`, `M73.2`, `G29.1 Z+0.0`, `M983.1 M1`, `M901 D4`, `M481 S0` (cutter position comp), `G28.140 D0`, `M9714 A0` | New commands, firmware-specific |
| 4 | `M620 M` (enable remap), avoid end stop: `G380 S2 Z42`, `G380 S2 Z-12` | `Z42` (A1 mini `Z30`) |
| 5 | **Airduct/chamber mode**: `M145 P0/P1`, `M106 P2/P3`, `M191`, `M142 P1 R.. S.. T.. ...` (chamber autocooling by filament), `M145.2` | Not on A1 mini or P1S |
| 6 | Heat: `M104 S140 A`, `M140 S`, chamber `M141` if wanted | `T`/`A` options for nozzle id |
| 7 | **First homing**: `G28 X T300`, `G150.1 F18000` (wipe mouth), `G150.3` (garbage can), `M972 S24/S26/S35/S41` (foreign-object and trash-can anti-collision checks), `G380 S2 Z30`, `G1 X175 Y160`, `G28 Z P0 T250` | Many camera/lidar checks |
| 8 | Detection: `M972 S19/S31/S34` (plate presence, camera dirty, plate offset), `T1001 O0`, `M972 S14` (nozzle type), `G151 P.. M` (plug the nozzle), `G3811 Z{max_print_z}` (bed underside check if print z >= 145) | |
| 9 | **Filament switch**: `M620.10 A0/A1 F.. H.. T.. P.. S1`, `M620.11 ...`, `M628`, `M620 S[initial_no_support_filament_id]A H[initial_no_support_hotend]`, `T[id] H[hotend]`, `M621` | AMS and hotend-id variables |
| 10 | Auto extrude calibration `M983.3 F.. A..` (flow, from `filament_max_volumetric_speed/2.4`), then purge `G1 E45 F..` and `G150.2`, `G150.1` | |
| 11 | **Wipe**: `G150 T{nozzle_temperature_initial_layer}` | one macro replaces the A1 mini's wipe moves |
| 12 | Bed levelling `G29.20 A3`, `G29 A1 O X.. Y.. I.. J.. R` | `R` and `O` options new |
| 13 | **Z offset calibration `G383 O0 M2 T140`**, `G39.1` (cal nozzle wrapped detection pos), `G28.140 S0` | |
| 14 | Mech sweep: `T1000`, `M970.3 Q1 A5 K0 O1`, `M970.3 Q0 ...`, `M970.2 Q2 K0 W38 Z0.01`, `M975 S1` | |
| 15 | **XY nozzle-offset calibration**: `M1012.5`, `M620.17 T0 S.. L..`, `G383 O1 T.. L..`, `G383.3 ...` | Both nozzles are calibrated against each other at each start |
| 16 | Switch again, heat to print temps, fans, `G29.1 Z-0.02` (textured, 0.4 mm), `G150.1`, `M983.4 S1`, `G29.2 S1`, `G29.7 S1` | |
| 17 | **Load line**: `G1 X270 Y-0.5`, `G28.14 R0`, `G1 X250`, `M500 D1`, `G1 E5`, `G1 X290 E10`, `G3 Z0.4 I1.217 J0 P1` | Off-plate (front-right) |
| 18 | `M993 A1 B1 C1`, `M1015.3`, `M1015.4` (air-printing detect: **on for PLA/PETG**), `M620.6`, `M620 Q1`, `M211 Z1`, `G29.99` | |

Key point: the H2D start is **filament-aware** (type, AMS ids, hotend ids, flush volumes, chamber temp) and uses many `[bracket]` variables that have no Anticline equivalent today (full list in section 8).

### 5.5 H2D end ([BS] H2D end, dated 2026/07/29)

Same shape as the A1 mini end plus: `M1003 S0`, `M73 P100 R0`, `G392 S0`, `M993 A0 B0 C0`, `M211 Z1`, **`G150.3` (timelapse/park at the garbage can)**, `G1 Z{max_layer_z + 10}`, `M141 S0` (chamber off), `M140 S0`, fans off incl. `M106 P9 S0` (toolhead cooling fan), AMS pull-back of **both** nozzles (`M620 S65535 / T65535 / G150.2 / M621 S65535` and `S65279`), `G150.3`, `M104 S0 T0` and `M104 S0 T1` (**each nozzle off**), motor-current lift, a bed drop of `max_layer_z + 100 - max_layer_z/2` (clamped to **Z320**), `M1015.4 S0 K0`, then **air purification**: `M622 J1` -> `M145 P1`, `M106 P6 S255`, `M400 S180` (3 minutes) or `M622 J2` -> `M145 P0`, `M106 P3 S127`, `M400 S180`.

Air-purification applies only if the printer's air filter is on (flag-gated). The end tune follows (copied verbatim, [BS] H2D end, **for reference only; log in THIRD_PARTY.md if committed**):

```
;=====printer finish  sound=========
M17
M400 S1
M1006 S1
M1006 A53 B10 L99 C53 D10 M99 E53 F10 N99
M1006 A57 B10 L99 C57 D10 M99 E57 F10 N99
M1006 A0 B15 L0 C0 D15 M0 E0 F15 N0
M1006 A53 B10 L99 C53 D10 M99 E53 F10 N99
M1006 A57 B10 L99 C57 D10 M99 E57 F10 N99
M1006 A0 B15 L0 C0 D15 M0 E0 F15 N0
M1006 A48 B10 L99 C48 D10 M99 E48 F10 N99
M1006 A0 B15 L0 C0 D15 M0 E0 F15 N0
M1006 A60 B10 L99 C60 D10 M99 E60 F10 N99
M1006 W
;=====printer finish  sound=========
M400
M18
```

This is a **speaker/buzzer tune** with A,C,E channels, notes 48 to 60 (the A1 mini uses 37 to 49, and its notes run on the steppers). The structure (`M17`, `M400 S1`, `M1006 S1`, notes, `M1006 W`, `M400`, `M18`) is the same wrapper `tune.py` already writes. The H2D tune uses note numbers and an `L99/M99/N99` volume of 99 (A1 mini 100). The existing `tune.py` notation (`notes/duration`, up to three notes) fits it. **Whether the H2D plays `M1006` through a speaker or the motors is unverified.** Because notes up to 60 appear, `MAX_NOTE` 127 in `tune.py` is enough.

### 5.6 H2D change filament (the tool-change sequence), [BS] H2D `change_filament_gcode`, dated 20261120

Phase 6 will need this. Single-nozzle printing does not (no change). Sequence, in order:

1. `M993 A2 B2 C2` / `M993 A0 B0 C0` (save and disable nozzle camera detection), `M1015.4 S0/S1 K0` (air-printing detect off).
2. `M620 S[next_filament_id]A H[next_hotend]` (AMS action for the next filament and hotend), `M1002 gcode_claim_action : 4`, `M204 S9000`.
3. `G1 Z{max_layer_z + 3.0} F1200` **lift (the bed lowers) by 3 mm** over the highest layer; `M400`; `M106 P1 S0`, `M106 P2 S0`.
4. `M620.10 A0 ...` (old filament flush settings) and `M620.10 A1 ...` (new): feed rate `flush_volumetric_speeds / 2.4053 * 60 * 0.8`, `L[flush_length]`, `H` nozzle diameter, `T` flush temp, `P` filament temp.
5. `M620.11 P.. I[current] B[current_hotend] E-{retraction_distance_when_cut}` (retract-when-cut), `M620.11 K..` (retraction when extruder changes), `M620.15 C..` (cooling before the tower).
6. `M628 S1`, `M620.11 S1 L0 I.. B.. R10 D8 E-{retraction_distances_when_cut}` (cut length 10 mm on H2D; 18 mm in the base), `M629`.
7. **`T[next_filament_id] H[next_hotend]`** performs the nozzle/filament change in firmware.
8. `SYNC T{...}`: waits for the flush length and for temperature change (`hotend_cooling_rate`, `hotend_heating_rate` per extruder: 2 and 3.6 deg C/s in the profile).
9. `M620.10 R{new_extruder_retracted_length}`, `M628 S0`, `M629`, `M400`, (prime tower interface `G150.1`, `M620.13 W0 L.. T.. R0.0`).
10. `M983.3 F.. A.. R..` (flow compensation), then move away: `G1 Y320 F30000`, `G1 X{wipe_avoid_pos_x}` if wipe avoiding the perimeter, **`G1 Y295`, `G1 Y265 F18000`**, `G1 Z{max_layer_z + 3.0} F3000`, `M204 S[...]` (initial-layer or default acceleration).
11. `M621 S[next_filament_id]A`, power-loss resume branch repeats the move, then `M993 A3 B3 C3`, `M1015.3`/`M1015.4` (clog and air-printing detect by filament), `M620.6`, `M620 Q{toolchange_count + 1}`, `M1002 gcode_claim_action : 0`.

Per-tool-change times in the profile: `machine_switch_extruder_time` = **5.6 s**, `machine_load_filament_time` 26 s, `machine_unload_filament_time` 26 s (H2D leaf and base).

Other H2D keys that matter for tool changes: `master_extruder_id: 2`, `physical_extruder_map: [1, 0]` (base; meaning **unverified**), `extruder_max_nozzle_count: [1, 1]`, `retract_length_toolchange: 2`, `deretract_speed_extruder_change: 15`, `enable_pre_heating: 1`, `hotend_heating_rate: 3.6`, `hotend_cooling_rate: 2`, `nozzle_flush_dataset: [1,2,2,1,2,2,2]`.

## 6. H2D specifics

### 6.1 Two nozzles and per-nozzle reach

- Two hotends: **left** (extruder id 1) and **right** (extruder id 2), the right one being the "master" (`master_extruder_id: 2`).
- `filament_map` uses 1 = left, 2 = right in the start G-code (`filament_map[...] % 2` picks the `T` index for `M104`). **(inference from the templates)**
- Reach: left x in [0, 325], y in [0, 320], z up to 320; right x in [25, 350], y in [0, 320], z up to 325 ([BS] leaf, section 1.2). Shared area x in [25, 325] (300 mm).
- Tip height: the two tips differ by 5 mm (`extruder_height_gap`), and the bed moves by 5 mm when the active nozzle changes (wiki snippet). **It is not known which nozzle is the lower one at rest. (unverified)**
- Per-nozzle XY offset is **calibrated by the printer at every print** (`G383 O1`, `G383.3`, `M1012.5`) and stored in firmware. The profile's `extruder_offset` is `0x0` for both (inherited). So Anticline should not try to know the offset in the machine config, only the reach (and 25 mm as an approximation for clearance checks).
- Different nozzle diameters in one print are possible in some Bambu Studio versions **(unverified; forum thread titles only)**. Out of scope.

### 6.2 Single-nozzle H2D printing (what it needs)

What is needed to print one PLA part with one nozzle, with no tool changes:

- **Machine config**: kinematics corexy; build volume **325 x 320 x 320** (left) or **325 x 320 x 325** (right) for a single nozzle (with an x range, see below); axis limits from section 2; bed 120 deg C; PLA nozzle 220 deg C.
- **Pick one nozzle.** The right nozzle is the master, and covers x in [25, 350] with 325 mm of height, so it is the likely default. It needs a **per-toolhead reachable x range** (the build volume alone is not enough: a part at x in [0, 25) cannot be printed with the right nozzle).
- **Templates** that run correctly with one filament: trimmed start with the filament id and hotend id fixed to the chosen nozzle (`T[id] H[hotend]` and `M620 S.. A H..`), the `G150`/`G383` calibrations kept (the printer needs them), no flush tower, `M104 S0 T0`/`T1` in the end.
- **Filament source**: AMS or external spool? In the templates, the unload tail uses `T65535` and `T65279` (0xFFFF and 0xFEFF). External spool handling is **unverified** and needs a test on the owner's printer (open question).
- **Clearance**: the idle nozzle is a second toolhead body 25 mm away and 5 mm higher (section 3). The A1 mini cone model has one nozzle. A second obstacle is needed for the H2D even in single-nozzle mode.
- **Non-planar interplay with firmware checks**: the H2D start enables "air printing detect" (`M1015.4 S1 K1`) for PLA (detects extrusion in air by the extruder motor load) and the bed-underside check (`G3811`), foreign-object detection, and nozzle camera detection (`M993`). Non-planar printing may trigger them. Which ones, and how to disable them, is **unverified** and needs a test print. (The A1 mini template already turns clog detect off with `G392 S0`.)
- **The firmware owns the nozzle offset**: G-code X/Y is the active nozzle's bed position (inferred, section 1.2), so toolpaths need no offset.

### 6.3 Full dual-nozzle printing (Phase 6)

Needs everything above plus: a **per-tool IR** (`tool_id` is already reserved in the toolpath, ADR-0005), a toolchange emitter with the sequence in 5.6, per-tool reach and clearance maps (PLAN phase 6), flush/prime-tower maths (`flush_length`, `flush_volumetric_speeds`), per-nozzle temperature and wait rules, the shared 300 mm area logic, and cooling/heating-rate timing (`machine_switch_extruder_time`). Out of scope for this research beyond the list.

## 7. Plates and other machine facts

### 7.1 Per-model data

| Item | P1S | H2D |
|---|---|---|
| `model_id` | `C12` | `O1D` |
| `default_bed_type` | Textured PEI Plate | Textured PEI Plate |
| `not_support_bed_type` | 3D Effect Plate | Cool Plate; 3D Effect Plate |
| `bed_model` | `bbl-3dp-X1.stl` | `bbl-3dp-H2D.stl` |
| `family` | `BBL-3DP` | `BBL-3DP` |
| `printer_variant` | 0.4 | 0.4 |
| Default print profile | `0.20mm Standard @BBL X1C` | `0.20mm Standard @BBL H2D` |
| `setting_id` | `GM014` | `GM033` |

### 7.2 Plates

Anticline's A1 mini lists `textured_pei` and `smooth_pei` (High Temp). The P1S supports **Cool, Engineering, High Temp (smooth PEI) and Textured PEI**; the H2D supports **Engineering, High Temp, Textured PEI** (`not_support_bed_type` removes only Cool and 3D Effect). **The H2D list is a deduction from the exclusion list, not a stated list. (unverified)** Anticline's `BED_TYPE_NAMES` in `post/bambu.py` and the Z-trim logic (`curr_bed_type == "Textured PEI Plate"`) may need extending to Cool/Engineering if those are offered. The owner decides which plates to expose.

## 8. What Anticline needs

Existing fields cover most of it. Gaps, in priority order.

### 8.1 New machine config files (no code)

- `src/anticline/machine/builtin/machine_configs/bambu_p1s.json` (id `bambu_p1s`)
- `src/anticline/machine/builtin/machine_configs/bambu_h2d.json` (id `bambu_h2d`)
- an entry for each in `anticline_config.json`.
- G-code folders `post/builtin/bambu_p1s/` and `post/builtin/bambu_h2d/` with `start.gcode`, `end.gcode`, `layer_change.gcode` and `reference/` copies (same layout as the A1 mini).

### 8.2 Values for `MachineConfig` (existing fields)

| Field | P1S | H2D |
|---|---|---|
| `kinematics` | `corexy` | `corexy` |
| `build_volume` | 256 x 256 x **250** (ask: 256?) | 350 x 320 x 325 total; single-nozzle X range handled by 8.3 |
| `bed.max_temp_c` | 100 | 120 |
| `axes` x, y | speed 500, accel 20000, jerk 9; travel about [18, 256] / [-3, 265] **(unverified)** | speed 1000, accel 20000, jerk 9; travel unknown |
| `axes` z | speed **20**, accel **500**, jerk **3**; travel [0, 250] | speed **30**, accel **500**, jerk **3**; travel [0, 325] |
| `axes` e | speed 30, accel 5000, jerk 2.5 | speed 50, accel 5000, jerk 2.5 |
| `toolheads[0].nozzle_diameter_mm` | 0.4 | 0.4 |
| `toolheads[0].nozzle_height_mm` | 4.2 | 4 (low confidence) |
| `toolheads[0].max_nozzle_temp_c` | 300 | 350 |
| `toolheads[0].clearance` | radius 57, height_to_rod 34, dist_to_rod 33 (placeholders; **measure**); `relief_angle_deg` = None until measured | radius 49, height_to_rod 47.4, dist_to_rod 50; `relief_angle_deg` None until measured |
| `layer_height` | 0.08 / 0.28 | 0.08 / 0.28 |
| `plates` | textured_pei, smooth_pei, cool, engineering (owner decides) | textured_pei, smooth_pei, engineering (owner decides) |
| `keepouts` | **front-left box `[0,0,0]..[18,28,250]`**; purge-line strip `[18,0,0]..[240,12,250]` if the line stays on the plate | maybe rear strip `[145,310,0]..[256,320,325]` (**unverified**) |
| `post_processor.dialect` | `bambu_marlin` | `bambu_marlin` |

A caution: `KeepOut` boxes are for "no move may enter" (`configfile.py` checks min < max). The P1S front-left box and purge strip are fine. The H2D reach limit is **not** a box a toolpath must avoid (it depends on which nozzle prints), so the keep-out type is the wrong tool for it.

### 8.3 New or changed `MachineConfig` fields

1. **Per-toolhead reachable area** (and height) on `ExtruderToolhead`, e.g. `reach_min_mm`/`reach_max_mm` `(x, y, z)` or a polygon like Bambu's `extruder_printable_area`. Needed for the H2D (left 0..325, right 25..350). Optional, default None = the whole build volume. Adding a field to a frozen struct is backwards compatible, so no schema bump (a bump is needed only for the `type` tagged union change that ADR-0008 notes).
2. **Toolhead selection data**: a `tool_index` / Bambu `hotend_id` (left 1, right 2) so the start template can emit `T.. H..` and `M104 .. T`. Could live in `extensions` first.
3. **Chamber**: `chamber` block (`max_temp_c`, `heated`) so templates and the UI know the H2D can heat it, and the PLA path knows to leave it off. P1S: passive, `heated: false`.
4. **Directional clearance**: the cone assumes one `relief_angle_deg` around the nozzle axis. The P1S/H2D duct and the H2D's idle nozzle are not axisymmetric (sections 3 and 6.1). Options: a list of `(azimuth_deg, relief_angle_deg)` samples, or a second obstacle (a box: offset x/y/z, size) next to the cone. Needs an ADR (and `ClearanceCone`/`machine.clearance` changes). **Not needed for the P1S start**: a conservative single angle (the steepest case) works first.
5. **Z-axis acceleration limit along slopes**: check whether `capped_feeds` should also limit acceleration (500 mm/s^2 Z on P1S/H2D vs 1500 on the A1 mini). See section 2. It might be a post-processor change only (`M204` per layer).
6. **`Kinematics`**: `COREXY` exists already. `PostProcessorSpec.dialect` is a one-value `Literal["bambu_marlin"]`. The P1S and H2D can use the same dialect, but see 8.4.

### 8.4 Template and post-processor work

- `GcodeTemplates.builtin(machine_id)` already loads by machine id, so new folders work without code.
- `_template_variables` in `post/bambu.py` hard-codes the A1 mini set. The P1S start needs also: `bed_temperature[initial_extruder]` and `bed_temperature_initial_layer[initial_extruder]` (tuples), `flush_volumetric_speeds`, `flush_temperatures`, plus `initial_no_support_extruder` (already there). If we trim the AMS and flush lines (as the A1 mini start was trimmed) the P1S needs very little new. **Decision for the owner:** keep the 100 mm flush? The flush needs `flush_volumetric_speeds` and a rear chute; a manual-spool user may want it.
- The H2D start needs the dual-nozzle names: `initial_no_support_filament_id`, `initial_no_support_hotend`, `initial_no_support_nozzle_id`, `filament_map`, `nozzle_diameter_at_nozzle_id`, `overall_chamber_temperature`, `min_vitrification_temperature`, `has_tpu_in_first_layer`, `first_non_support_filaments`, `first_filaments`, `is_all_bbl_filament`, `cooling_filter_enabled`, `max_print_z`, `long_retraction_when_ec`, `retraction_distance_when_ec`, `retraction_distances_when_cut`. A trimmed start that fixes the single nozzle in the template text cuts this to a handful.
- **End template**: a P1S end with `{if (max_layer_z + 100.0) < 250}` fits the existing template engine (same constructs as the A1 mini end).
- **Tune**: the existing `end_tune` setting can be written into the P1S and H2D ends if the machine can play it. Flag per machine (`supports_tune`) or just test.
- **THIRD_PARTY.md**: log every borrowed template and number in the same commit (see section 10).
- `post/bambu.py` docstrings call it "Bambu Lab (A1 mini) G-code", so they need updating when a second machine lands.

### 8.5 Tests

A machine-config round trip for each file (as for the A1 mini), a start/end template render test for each, a bed-bounds test that rejects a toolpath on the P1S front-left box, and (H2D) a reach test once per-toolhead reach exists. All values are from this document, so each test must cite its source.

## 9. Open questions for the owner

1. **Which nozzle on the H2D for single-nozzle printing?** Right (master, 325 mm tall, x 25..350) seems best. Left reaches x 0..325 and 320 mm tall.
2. **P1S height: 250 mm (profile and end G-code) or 256 mm (marketing)?** Do you have the printer, and can you jog Z up to measure the real limit?
3. **Do you own a P1S, an H2D, both, or neither right now?** First prints, air-print tests (PLAN S11) and every measurement in section 3 need the real machine. With an H2D: AMS 2 Pro or external spool? (The start/end G-code depends on it.)
4. **Measurements** in section 3: relief angle at 4 directions per printer, tip-to-duct heights, H2D tip-height difference and X separation. Should the cone model get a directional angle (8.3, item 4), or is the steepest-angle shortcut fine for the first P1S release?
5. **P1S purge line:** keep Bambu's line on the plate (then keep parts out of Y < 12 mm, X 18..240), or draw it outside the bed or skip it?
6. **Flush purge:** the P1S flushes 100 mm of filament into a rear chute before wiping. Keep it, or trim it like the A1 mini start?
7. **Plates:** which should we list for the P1S and H2D (Cool, Engineering, Textured, High Temp)?
8. **Firmware checks on the H2D** (air-printing detect, nozzle-camera detection, bed-underside check, foreign-object detection): disable them in our start G-code, or test a print first to see if they trip? Same question for the P1S (nothing similar found, only `M412 S1` filament runout detection).
9. **End tune:** want one on the P1S (not in Bambu's profile) and the H2D (the H2D has a sound block)? It needs a test print.
10. **Order of work:** P1S first (single nozzle, shares most with the A1 mini), then the H2D single-nozzle, then phase 6 dual-nozzle? **Confirm.**
11. **THIRD_PARTY.md** needs a row per file used (list in section 10). OK to add the reference copies under `post/builtin/bambu_p1s/reference` and `bambu_h2d/reference` as for the A1 mini?

## 10. Licensing

- **Bambu Studio is AGPL-3.0** ([BS] `LICENSE` at the tag; the A1 mini research found the GitHub license API returns SPDX `AGPL-3.0`). Anticline is AGPL-3.0-or-later. Combining AGPL-3.0-only text into an AGPL-3.0-or-later project is allowed, with the combined work distributed under AGPL-3.0 and the original notices kept. **(I am not a lawyer; the owner decides. ADR-0002 sets "original code first".)**
- **Machine numbers** (build volume, speeds, accelerations, nozzle sizes, clearance values, layer limits) are facts about the printer and are logged as "numeric values only" exactly as the A1 mini row in `THIRD_PARTY.md` does. One new row per printer: P1S and H2D, files and blob SHAs from section 0.
- **G-code template text** is expressive text. Copying it verbatim, trimmed as the A1 mini start/end were, is fine under AGPL with a `THIRD_PARTY.md` row and the "anticline:" header comments that mark what was removed (the same form as `post/builtin/bambu_a1_mini/start.gcode`). Verbatim reference copies go in `post/builtin/<id>/reference/`. Writing our own minimal P1S start (home, heat, level, load line) from the command meanings avoids copying, but then we lose Bambu's tuned, firmware-specific sequences (`M970.3`, `G29.1`, `M975`), whose meaning is only known from Bambu's files and community notes. Recommendation: **adapt and log**, as for the A1 mini.
- **This document** quotes a short G-code excerpt (the H2D end tune, about 12 lines) and a layer-change snippet. Per the log policy, add the row (below) in the same commit that adds this file.
- Suggested `THIRD_PARTY.md` rows (not yet added):
  - P1S machine values, numeric only: `machine/Bambu Lab P1S 0.4 nozzle.json`, `Bambu Lab P1S.json`, `fdm_bbl_3dp_001_common.json`, `fdm_machine_common.json` @ `v02.09.02.62` -> `src/anticline/machine/builtin/machine_configs/bambu_p1s.json`.
  - H2D machine values, numeric only: `Bambu Lab H2D 0.4 nozzle.json`, `Bambu Lab H2D.json`, `fdm_bbl_3dp_002_common.json`, `fdm_machine_common.json` @ same tag -> `bambu_h2d.json`.
  - P1S and H2D G-code templates (start, end, layer change, change filament), verbatim reference, plus trimmed versions -> `post/builtin/bambu_p1s/` and `bambu_h2d/`.
  - This research doc's quoted excerpt (`docs/research/p1s-h2d-profiles.md`).
- Bambu's wiki and product text is not under AGPL. Only facts were taken from it (not copied). Cite them, do not paste them.
- Bambu's **terms for firmware commands** (undocumented `M`/`G` codes) are **unverified**. The A1 mini work already uses them, so no new risk was found.

## 11. Sources

- BambuStudio at tag `v02.09.02.62` (https://github.com/bambulab/BambuStudio/tree/v02.09.02.62/resources/profiles/BBL), all machine, filament and template files in section 0.
- GitHub trees API for blob SHAs: https://api.github.com/repos/bambulab/BambuStudio/git/trees/v02.09.02.62?recursive=1
- Last change to `Bambu Lab H2D 0.4 nozzle.json` on GitHub: commit `60de3db116db4a0bca54ec1f53073a95a1966a9a`, 2026-10-31 (history API).
- H2D specs, secondary: https://3dprintingindustry.com/news/bambu-labs-new-h2d-3d-printer-technical-specifications-and-pricing-237763/
- Search snippets only (pages refused fetch): https://wiki.bambulab.com/en/h2/manual/printable-range-for-dual-nozzles, https://wiki.bambulab.com/en/h2/manual/nozzle-offset-calibration, https://eu.store.bambulab.com/products/h2d, https://bambulab.com/en-gb/p1, https://wiki.bambulab.com/en/p1/manual/unboxing-p1s, https://bambulab.com/cs/support/buying-guide
- Community G-code notes (not official), as in the A1 mini research: https://github.com/Doridian/OpenBambuAPI/blob/main/gcode.md
