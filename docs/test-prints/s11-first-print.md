# S11: first physical test (air print, then the cube)

**Purpose:** the first time Anticline's G-code runs on the A1 mini. We check the start and end sequences and the motion before any filament goes through, because Bambu's start G-code turns the soft endstops off. Anticline's safety gate (`toolpath.safety`) is the only guard against a bad move.

**Status:** ready to run (2026-12-05). Fill in the results table at the bottom.

## What the files contain

- **Start:** a trimmed copy of Bambu Studio's A1 mini start G-code (`post/builtin/bambu_a1_mini/start.gcode`).
  - Every remaining line is verbatim and runs in Bambu's order.
  - **Removed:** the start-up tune, the AMS filament load/flush, tangle detection, build-plate detection, flow calibration, and the "skip levelling" branch.
  - **Kept, in this order:**
    1. Heating and homing.
    2. The vibration ("mech mode") check.
    3. Nozzle wipe and brushing.
    4. **Bed levelling over the part's footprint, always.**
    5. The purge line at the front edge.
    6. The textured-PEI Z trim.
- **Body:** the sliced part.
  - Inner walls are printed before the outer wall, with 100 % solid fill at ±45°.
  - Retraction and Z-hop are used on long travels.
  - Layers faster than 8 s are slowed for cooling.
  - The fan is off on the first layer and on after that.
- **End:** a trimmed copy of the A1 mini end G-code, without the timelapse, the AMS unload and the tune. It lifts Z by 100 mm (capped at 180 mm), parks, and turns heaters and steppers off.

## Step 1: air print (no filament)

1. In Anticline: place **only the 10 mm orientation cube**, near the middle of the plate. Use Drop to plate, then Slice plate, then the output arrow, then **Export air-print test G-code**. This raises the print by 10 mm and turns off extrusion and bed heating.
2. On the printer: **unload the filament** and check the plate is clean.
3. Copy the `.gcode` to the SD card and start it from the printer's screen.
4. Watch the start sequence, with a hand near the power switch:
   1. The nozzle heats to 170 °C. The bed stays cold.
   2. The printer homes, runs the vibration check, then wipes and brushes the nozzle at the back and the front.
   3. Bed levelling probes **only the cube's footprint** (about 10 × 10 mm around the plate centre).
   4. The purge-line motion runs along the front edge (Y ≈ −2.5); nothing comes out.
5. Then the "print" itself runs 10 mm above the plate:
   - square loops, then diagonal fill;
   - small lifts between areas;
   - at each layer change, a small lift and a move over;
   - 50 layers, rising.
6. At the end the head goes up about 100 mm, parks at the back left, and the motors switch off.

**Stop immediately** (power switch) if:
- the nozzle goes below the plate surface;
- anything scrapes;
- the head moves outside the plate during the print part;
- the printer shows an error.

## Step 2: the cube in PLA

1. Load Generic PLA. Use the textured PEI plate, cleaned.
2. Use the same cube and settings, but choose **Export G-code file** this time.
3. Print, and watch the first layer closely: lines should be squashed, touching, and not scraped.
4. Afterwards, measure the cube:
   - X, Y and Z should each be 10 mm (± 0.2);
   - check the notch at the +X/+Y/top corner is where expected;
   - check the top surface quality.

## Results

| Date | File | What happened | Problems | Next |
|---|---|---|---|---|
| 2026-12-05 | air print | Not run: the normal G-code file was started instead of the air-print one. | None: the cube printed well, so the air print was skipped. | Run the air print before the first non-planar file. |
| 2026-12-05 | 10 mm orientation cube, Generic PLA, textured PEI, default settings | **Printed successfully.** Bed levelling (footprint only) ran fine. Good first-layer adhesion. No visible elephant's foot. Owner: "looks great". | None seen. Dimensions and notch position not yet measured. | Measure X/Y/Z and check the notch when convenient. |
