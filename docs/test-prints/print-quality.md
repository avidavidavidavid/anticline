# Print-quality issues (S22)

Defects seen in physical prints, each recorded with its evidence so it can be fixed **one at a time** in S22 (owner, 2026-12-06). Print quality matters for the project's final deliverables, so every issue here stays open until a test print shows it fixed.

**How to work an issue:**
1. Re-read its evidence and hypotheses.
2. Check the hypothesis in the G-code before changing code.
3. Fix it on a feature branch, with tests.
4. Reprint the same coupon and record the before and after measurements here.
5. Close the issue only on the print result.

**Sources:**
- The owner's local sheet `docs/research/flow_rate_and_extrusion_tests.xlsx` (gitignored).
- Photos in `docs/test-prints/pictures of results/test coupons v2/` (local).
- The S17 G-code in `out/test-prints/` (regenerate with `uv run python -m anticline.testprints --stage s17`).
- Results: [s18-roof-and-pillar.md](s18-roof-and-pillar.md).

| ID | Issue | Seen on | Status |
|---|---|---|---|
| Q-01 | Raised lip along the top edges; a bump at the end of each top-skin line | Angled and wave pillars, roof | Open, needs tuning |
| Q-02 | Elephant's foot (first-layer flare) | All three S17 reprints | Open, needs tuning |
| Q-03 | Seam bumps stacked up one vertical corner | Both pillars | Open, needs tuning |
| Q-04 | Strings: one from the last line of the print, others at corners | All three S17 reprints | **Fixed** (`fix/end-wipe`): the v3 reprints were "incredible" (owner, 2026-12-11); no caliper numbers recorded |
| Q-05 | Fine vertical ripples (VFA) in the curved band only | Both pillars | Open, likely cause found |
| Q-06 | A faint line where the curved band starts and ends | Angled pillar, under raking light | Open, needs tuning |
| Q-07 | The roof's low edge prints 0.12 mm high | Roof (twice) | Open, needs tuning |
| Q-08 | Pressure advance isn't set by our G-code | All prints | Open, decision needed |
| Q-09 | Wave overhangs: overhang thickness, ring vs contour pattern, bead thickness | S24 wave band | Open, planned: the span held; measure these next |
| Q-10 | Support interface: gap, XY expansion and interface spacing need tuning | Grid and tree coupons, Qidi Plus 4 (ASA, then PLA, 2026-12-12) | **Fixed** by the single-direction interface: the PLA reprint breaks away cleanly (owner, 2026-12-12) |
| Q-11 | Fin supports: the underside of a 30° slope sags around the fin contacts | Fin coupon, PLA, Qidi Plus 4 (2026-12-12); A1 mini (2026-12-19) | Open: fall-line fins now run along the slope, but the surface is still ridged and sags between fins ([Q-12](#q-12-a1-mini-fin-coupons-parts-knocked-loose-on-the-sloped-overhang)) |
| Q-12 | Wave overhang on a gently sloped underside piles up material; 2 of 3 coupons knocked loose | Fin coupons, PLA, A1 mini (2026-12-19) | Open, likely cause found in the G-code; **next to fix** |

---

## S17 v3 reprint (owner, 2026-12-11)

The S17 pieces were reprinted with the end-of-print wipe (Q-04) and the agents' S22 checks. Owner: "incredible results … more than sufficient". No caliper measurements were recorded; photos and a video are in `docs/test-prints/pictures of results/test coupons v3/` (local).

The issues below stay open for later tuning, but none blocks the coworker build.

## Q-01: top-edge lip and top-skin line ends

**Seen:**
- a raised rim around the top surface of both pillars ("elephant's foot on top");
- on the angled pillar's top (`s17-Pillar-Angled-v2_top-corner_extrusion.jpg`), a bump wherever a diagonal skin line meets the wall, so the edge looks scalloped.

**G-code evidence:** the top skin (`; FEATURE: Top surface`) is separate lines, 0.53 mm apart. Each line ends at the wall and is followed by a 0.53 mm travel along the wall to the next line, at F30000, with no extrusion and no retraction (65 lines and 69 travels on the wave pillar's top layer). Every line end is a stop and a start.

**Hypotheses:**
- **(a)** Pressure builds at each line end and oozes during the short travel. That gives a bump at every turnaround, and pressure advance would affect it (Q-08).
- **(b)** The skin overlaps the inner wall too much, pushing material up at the edge.
- **(c)** The top-surface speed (108 mm/s here) is too fast for clean line ends.

**Fix candidates:**
- join neighbouring skin lines with a short extruding connector along the wall (zig-zag), as the common slicers do for top skin;
- tune the skin-to-wall overlap;
- slow the top surface;
- ironing, later.

## Q-02: elephant's foot

**Seen:** a slight flare at the bottom edge of every reprint (`s17-Pillar-Angled-v2_front-Elephants_foot_top+bottom.jpg`). The S11 cube showed none, so it may depend on the part's size or how long the first layers take.

**Cause:** the first layer is squashed (0.2 mm at a wider line, on a hot bed), so it spreads past the part's outline. We print the first layer at the full outline, with no compensation.

**Fix candidates:** a first-layer XY compensation setting that insets the first layer's outline (or the first few layers, tapering), as Bambu Studio and OrcaSlicer do ("elephant foot compensation"). Their default for the A1 mini is still to be looked up. Check that it doesn't shrink small holes and thin features to nothing.

## Q-03: seam bumps on one corner

**Seen:** a column of small bumps up one vertical corner of each pillar (front and top photos).

**Cause:** the outer wall's seam (where the loop starts and ends) is chosen "nearest" to the previous move (`slicing/paths.py`). On a box that lands on the same corner every layer, and each loop's start and end leaves a small bump there.

**Fix candidates:**
- seam placement control (aligned, rear, nearest, random), planned for Phase 4 and moved into S22;
- stop the loop a little short of its start (a seam gap);
- wipe inward at the end of the loop;
- later, a scarf seam (ramp the loop's start and end in Z and flow), which fits non-planar layers naturally.

## Q-04: stringing

**Seen:** a single string from the last line on the top of the wave pillar (`s17-wave_top-String+edges.jpg`), strings at a corner, and "more of the same string" on the roof.

**G-code evidence:** the print's last extrusion is followed directly by the end G-code:
1. `G1 Z… F900` ("lower z a little", a slow 0.4 mm lift);
2. `G1 X0 Y90 F18000`.

**There is no retraction or wipe before the end G-code**, so the nozzle leaves the part full of pressure and drags a string away. The common slicers retract (and wipe) before the end G-code.

**Fix candidates:**
- retract (and wipe) after the last extrusion, before the end G-code;
- check whether short travels at corners, which never retract because they are under the 1 mm minimum, also string. Compare with the corner strings in the photos.

**Built (2026-12-07, `fix/end-wipe`):**
- After the last extrusion, the G-code retracts (`retraction_length_mm`, 0.8 mm), then wipes back along the last printed line for `wipe_distance_mm` (2 mm, the existing Bambu-default setting, now used) at 50 mm/s.
- The wipe only retraces material that was just printed, so the export gate's checks still hold.
- The block is marked `; WIPE_START` / `; WIPE_END`, as Bambu Studio does, and our G-code reader skips it.
- A last line shorter than 2 mm wipes only its own length. The cube's last line is 0.74 mm.

**To check:**
- Reprint one S17 piece and look for the top string.
- The corner strings are still open. Tune retraction (length, minimum travel, wipe on travels) with a retraction coupon; see the calibration-coupons row in FEATURES.

## Q-05: fine vertical ripples (VFA) in the curved band

**Seen:** fine, evenly spaced vertical ripples on the side walls, **only in the curved band** (owner, 2026-12-06). Owner: "pretty close to good enough", but it should be looked at (`s17-Pillar-Angled-v2_side-VFA.jpg`, `s17-wave_back-VFA.jpg`).

**G-code evidence:** angled pillar, outer wall per layer:

| Layers | Moves per loop | Move length | Moves that change Z | Feed |
|---|---|---|---|---|
| Flat (0–31, 73–107) | 4 | 17.58 mm | 0 | 1774 mm/min |
| Curved band (32–72) | 80 | 0.80 mm | 44 | 1725 mm/min |

In the band, each wall side is split into 0.8 mm chords (chordal subdivision, chords ≤ 1 mm). Each chord has its own Z and its own extrusion rate (E per mm follows the varying gap). The flat layers have none of this, which matches ripples only in the band.

**Hypotheses:**
- **(a)** The extrusion rate changes at every chord. Pressure advance reacts at each one, giving a small flow ripple at the chord spacing (0.8 mm).
- **(b)** Z moves in tiny steps (0.003–0.066 mm per chord, written to 0.001 mm), so the Z motor moves in bursts.
- **(c)** The motion planner slows a little at each joint that involves Z, because Z has lower acceleration and jerk limits.

**How to tell:**
- Measure the ripple spacing: about 0.8 mm points at the chords.
- Check which sides have them. Only the two sides along the tilt (where Z and flow change) points at (a)–(c); all four sides points elsewhere.

**Fix candidates:**
- don't split chords where the gap changes linearly along a straight wall: the extrusion can ramp along one long move instead;
- write Z with more precision;
- smooth the flow changes between chords.

## Q-06: a line where the band starts and ends

**Seen:** on the angled pillar, a slight discontinuity at the band's edges, visible only under harsh light at an angle (owner's sheet, row 13). The photos also show a faint horizontal line across the faces.

**Hypotheses:**
- **(a)** The bead height jumps at the transition: the last flat layer is 0.2 mm, and the first blend layer thins on one side.
- **(b)** The wall's move structure changes at the same layer, from 4 long moves to 80 short ones (Q-05), so speed and pressure behave differently from that layer on.
- **(c)** The minimum-layer-time slow-down changes between flat and curved layers (1774 against 1725 mm/min).

**How to check:**
- Preview with Color: bead height at the two transitions.
- Compare where the line is with the band's first and last layers (z0 and the end of the blend).

## Q-07: the roof's low edge is 0.12 mm high

**Seen:** the roof's low edge measures 4.25 mm against 4.13 mm (+0.12; the first print gave +0.09). The high edge is right (5.02 against 5.00), and the pillars' heights are within 0.06 mm. The travel fix didn't change it, so it isn't the corner blob.

**Context:** at the low edge the roof is flat to 2.8 mm, then 11 blend layers of about 0.12 mm each (the thinnest we print). At the high edge they are 0.2 mm.

**Hypotheses:**
- **(a)** The top-edge lip (Q-01) is what the calipers rest on.
- **(b)** Thin layers are over-extruded by about 9 %. Our bead cross-section model may not fit 0.12 mm beads.
- **(c)** Thin beads pile up ahead of the nozzle and the surface rises above the nozzle's height.

**How to check:**
- Measure the low edge in the middle of the side rather than at a corner, and if possible 1–2 mm in from the edge.
- Print the S15 thinning-lines coupon (`s15_thinning_lines.gcode`, never printed) and measure bead heights.

## Q-08: pressure advance

**State:** Bambu sets pressure advance only inside its flow-calibration block, which our trimmed start G-code leaves out. Our files don't set it at all, so each print uses the value the printer saved from its last calibration. The v2 reprints were printed that way, and their corners are now within 0.05 mm of nominal.

**Options:**
- **(a)** Put Bambu's calibration step back, as the calibration toggle on the wishlist beside Slice / Export G-code.
- **(b)** A pressure-advance value per filament, written into the G-code (`M900 K… L1000 M1`, the form in Bambu's reference start G-code).
- **(c)** Keep relying on the printer's saved value (current).

**Decide:** with Q-01 and Q-03, since both are sensitive to pressure advance.

## Q-09: wave-overhang thickness, pattern and bead

**Context:** the integrated wave band printed and carried the 5 mm span (owner, 2026-12-08). Nothing below is measured yet; this is the test plan.

**Checks on the same 5 mm coupon:**
- **Overhang thickness:** the band's underside against the leg's top plane, measured at the seed ring, a middle ring and the outermost ring (the sag measurement in [s24-wave-overhang.md](s24-wave-overhang.md)).
- **Pattern, ring vs follow contour:** slice the same span with the concentric ring front and with a path that follows the overhang's contour. Compare ring fusion, sag at the tip and print time.
- **Bead thickness:** caliper the outermost and a middle ring for width and height against 0.46 × 0.40 mm, and the whole band against the 0.40 mm monolayer model.

## Q-10: support interface tuning

**Context:** the first support version stubs the interface: same material (PLA), no separate interface filament. The interface gap, XY expansion and interface line spacing will need coupon prints once supports land. Record the before/after results here.

**First coupon (2026-12-12):** the 5 mm overhang test as a grid-support coupon, ASA at 250 °C, bed 90 °C, chamber 55 °C, on the Qidi Plus 4 (`out/qidi/support_coupon_asa.gcode`). It stopped at layer 42 of 50 on the printer's filament sensor, after the overhang was done. Photos: `docs/test-prints/pictures of results/12-12-26 test overhangs/` (local).
- **The overhang printed.** Where the support broke away, the underside is flat and consistent (owner).
- **The support does not break away cleanly** (owner): the wall and the grid tops stay fused to the underside along the overhang.
- **G-code check:** the gap is right (support top 4.8 mm, empty layer, overhang from 5.0 mm). But the interface was a **crossed grid at line-width spacing**, twice the material of a solid layer (0.42 mm lines both ways at 0.42 mm). The surplus has nowhere to go but up into the 0.2 mm gap. The part's first layer over it prints as an ordinary bottom surface, not as a bridge.
- **Fixed (`fix/support-grid-45`, 2026-12-12):** the interface is one line set per layer, alternating 45° and 135°, and the support grid runs at 45° and 135° across the bed (owner).

**Reprint (2026-12-12, PLA, Qidi Plus 4):** the grid coupon (45° grid, one-direction interface) and the tree coupon (hollow, single-wall branches) printed side by side in one file, 24 min. Owner: "supports break away cleanly, one wall branches look good, bottom surface is excellent". No photos or measurements kept (owner: results acceptable). Note the 5 mm overhang is a mild test; harder coupons are on the owner's list.

**Candidates kept for later, if a harder part fuses:**
- reprint the same coupon (PLA on the A1 mini and ASA on the Qidi) and compare the breakaway;
- a larger interface Z distance for ASA (0.25–0.3 mm);
- an interface line spacing setting (OrcaSlicer's "top interface spacing", about 0.5 mm);
- print the part's first layer over support as a bridge (bridge flow and fan);
- keep the support wall out of the top interface layer, or a gap between the wall and the overhang edge.

## Q-12: A1 mini fin coupons, parts knocked loose on the sloped overhang

**Print (owner, reported 2026-12-19):** `out/test-prints/a1mini_fin_coupons_3_pla.gcode`, Generic PLA, textured PEI. Three copies of `3d_models/fin_support_suggested.STEP` (30 × 40 × 20 mm), placed left to right at X = 40, 90 and 140 mm:

| Coupon | Fin spacing | Support Z gap | Result |
|---|---|---|---|
| c1 (left) | 8 mm | 0 | **Came loose** during the sloped part of the overhang |
| c2 (middle) | 10 mm | 0 | Held; the owner stopped the print there |
| c3 (right) | 8 mm | 0.1 mm | **Came loose**; messy loops and a torn edge |

Photos: `pictures of results/Fall LIne Fin Results/` (local), named by coupon.

**Seen:**
- The flat part of the overhang over the fins (15 mm up) is fairly flat on c1 and c2.
- A thick, raised, blobby ridge runs along the sloped edge of the overhang on all three.
- Between the fin contacts, the underside's wave rings look even.

**G-code check (2026-12-19):** the sloped part of the underside (1–20° from flat, 16–17 mm up) adds a strip about 1 mm wide on every layer from 15.4 mm upwards. Each of those strips is printed as a **wave overhang**:
- Each wave bead is a 0.40 mm monolayer, but the next layer comes only 0.2 mm later. So successive strips overlap in height, and the material piles up into the ridge.
- The flow on those narrow strips is 0.094 E per mm, against 0.065 E per mm on the first, wide wave layer.
- The wave paths are made of very short segments, 0.07–0.10 mm on average: 48,100 moves on the first layer over the fins and 18,053 on every other layer after it. That's too many for the printer's planner, so it stutters and oozes.

**Likely cause:** the nozzle catches the piled-up ridge and knocks the part loose. This is a hypothesis; the reprint decides.

**Fix candidates (wave first, owner 2026-12-19):**
- Don't print waves on a sloped underside where each layer only adds a narrow strip. Print it as a normal overhang or bridge, or cap the bead height at the layer height when strips stack.
- Simplify the wave polylines: a minimum segment length or chordal tolerance, as the curved walls already use.
- Thinner bridge lines over the fins (owner's suggestion), like OrcaSlicer with "thick bridges" off.

**Angled 30° block with fall-line fins** (`a1mini_angled_fin_fall_line_pla.gcode`, A1 mini, PLA): the strands now follow the fall line and they bridged. The surface is still ridged and stringy, with sag lines between the fins (Q-11).

**Qidi, ASA, 3 variants, bridging layout** (`out/qidi/anticline_fin_coupons_3_asa.gcode`, completed 2026-12-15, 193 min): from the camera it looks like a failure, with heavy stringing and loose strands on the third coupon. Photos to follow once it is off the plate.

**Qidi ASA plate, owner's look (2026-12-21):** the overhang undersides were rough; the wave beads looked **too thick**. The parts were discarded before photos (the camera shot above is the only record).

**Next wave tests (owner, 2026-12-21):**
- a **minimum extrusion thickness** for wave beads (a sweep of bead height/width), and
- the **overlap** between neighbouring rings (a sweep).
- Research later: other patterns for bottom surfaces over supports might beat concentric waves (owner's suspicion).

**Decision (owner, 2026-12-19):** fix the wave overhang first. Fin supports stay available but are labelled "in development".

---

## Related S22 feature: flat top layer

Owner (2026-12-06): a setting that stops the curved stack one layer height short of the part's top, then prints one flat layer on top at the right extrusion height. It applies to **every top surface, whatever the blend mode**. It gives a flat, accurate top for quality and fit. Needs a design discussion before coding, then a coupon print. See [FEATURES.md](../FEATURES.md).
