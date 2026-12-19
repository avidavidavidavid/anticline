# S14 blending strategy: research notes

**Purpose:** feed the S14 discussion and ADR. Eight questions, each with a recommendation for the MVP. Builds on [nonplanar-prior-art.md](nonplanar-prior-art.md) and arclayer-trial.md (unpublished notes) (§14 lessons are not repeated). Design research only.
**Date:** 2026-12-05. **Method:** read the CurviSlicer, Ahlers et al., Song et al. (anti-aliasing) and Lund (Design 2024) PDFs as extracted text, the QuickCurve HTML, and Klipper/Marlin docs. Where a source did not give a fact it is marked **unverified**. Numbers marked "calc" are my own arithmetic (assumptions stated), not from a source.

## Summary of recommendations

| # | Question | MVP recommendation | Confidence |
|---|---|---|---|
| 1 | QuickCurve slope sweep | Implement the slope limit as a **cone max-filter** (grey dilation with a cone) on a height grid, O(grid). But anchors are fixed and must be landed exactly, so for the MVP use it as a **validator** (report, don't alter). Per-column blending of a flat base to an in-limit anchor can't exceed the anchor's slope. | High on the algorithm; the paper omits formulas for H_max |
| 2 | CurviSlicer thickness bounds | Bounds are linear constraints on the vertical stretch, `1 ≤ ∂z h ≤ δmax/δmin`. For (a), thickness is **sized, not clamped**: choose N per blend zone so `N·t_min ≤ D(x,y) ≤ N·h` for every column. A clamp-and-reproject post-pass is not needed with both ends fixed; keep it only as a feasibility check. | High |
| 3 | Eased w(k) | Keep **linear k/N for the MVP**. Easing never changes the cross-column thickness ratio (it is D_max/D_min in every layer). It only moves where each column's thin and thick layers sit, and it costs more layers (calc: 11 → 15 → 25). Make `w(k)` a pluggable function so S15 can try a mild blend later. No published evidence found. | Medium (calc, no prior art) |
| 4 | Flow along varying thickness | E = stadium area of the **true gap** × width, per chord, chords ≤ 1 mm, split at a few % gap change. **Do not compensate pressure advance in the slicer**; let firmware K act on the per-chord E rates. Optional: slow down where thickness changes (Song et al.). | Medium; A1 mini firmware behaviour **unverified** |
| 5 | Line direction | Infill/skin along **level sets of the gap** (for a flat base these are the anchor's contour lines): constant thickness and constant flow per line. Walls follow the outline and will cross contours, so they need per-chord E regardless. Offer a "gradient" skin option for later tests. | Medium (reasoned; sources mixed) |
| 6 | Top-skin finish on a slope | No published stock-nozzle limit found; keep the PLAN's 10–15° estimate as **unverified** and the hard 11.5° toolhead limit. Plan one measured print (ramps at 5°, 8°, 11.5°). No ironing in the MVP. | Low (no data) |
| 7 | Walls | Every surveyed slicer builds perimeters as **ordinary 2D offsets in a flat slicing space** (or a planar layer) and maps the points to the curved layer by a vertical shift. Do the same: 2D offsets per layer outline, z from the layer field, E from the true gap. | High |
| 8 | 2D smoothing | **Not needed for the MVP.** With whole-part anchors, per-column interpolation is defined everywhere. Keep only light grid resampling. Biharmonic stays on the shelf for partial anchors (§2.3). | High |

## 1. QuickCurve: how the slope sweep works

Source: Ottonello, Hugron, Parmiggiani, Lefebvre, "QuickCurve: revisiting slightly non-planar 3D printing", 2024, [arXiv:2406.03966v1](https://arxiv.org/html/2406.03966v1).

**Representation.** One height field h(i,j) over a 2D grid is the slicing surface S. Layers are its contours at successive altitudes. The authors "typically use 50 µm" for the discretization step. The text doesn't say whether that is the x,y spacing or the altitude step (**unverified**; the context suggests x,y).

**Step 1: least squares.** Target regions Θ (top surfaces below a target slope θ_target) are copied into h up to one free offset `z_c` per connected component: `h(i,j) = z_c + Θ(i,j) − Θ(c0)`. Free cells are pushed to slope at `H_target` (≈ grid step × tan θ_target; the paper does not write the formula, **unverified**). All equations form one sparse linear least-squares problem (Eigen), 8-neighbour coupling, no tetrahedral mesh.

**Step 2: sweep (the slope guarantee).** The least-squares result can break θ_max, "mainly when θ_target is close to θ_max". The paper "sweeps the surface from top to bottom, visiting all altitudes in descending order", updating

```
S_h(p) = max over δ in [-1,1]^2 of ( S_{h+Δ}(p+δ) − H_max ,  S_{h+Δ}(p) )
```

with H_max the allowed height difference between neighbours (presumably grid step × tan θ_max; not written out, **unverified**). The idea is credited to Hornus et al.'s cavity-carving work. Result: every neighbour pair differs by at most H_max, so a conical nozzle model never gouges. The paper notes the extruder body is ignored, so θ_max should be reduced in practice. The experiments give θ_target = 27° but no θ_max value (**unverified**). Printer: delta with an extra-clearance nozzle, 0.4 mm.

**Implementation on a height grid (my reading; the equivalence is mine, not stated in the paper).** Repeating "max of neighbours minus H_max" until nothing changes computes

```
z'(p) = max_q ( z(q) − tanθ · |p − q| )          # grey dilation by a cone
```

the lowest surface at or above z with slope ≤ θ. Options:

| Method | Cost | Note |
|---|---|---|
| Two raster passes (forward, backward), `z'(p) = max(z(p), z'(nbr) − tanθ·step·dist)` | O(G), G = grid cells | Chamfer weights make the limit slightly angle-dependent (axis vs diagonal). Use exact √2 on diagonals and a safety margin. |
| `scipy.ndimage.grey_dilation` with a cone footprint | O(G·K²), K = footprint width in cells | Exact for the discretised cone; K = reach/step. |
| Literal altitude sweep | O(G × altitude steps) | Equal to the paper; wasteful. |

**What it costs.** The paper reports one solve plus the sweep and says QuickCurve is much faster than CurviSlicer (their table, laptop CPU; the table layout was unreadable in my extraction, so no per-model numbers are quoted). Our grid-only version costs a few passes over G cells: milliseconds to tens of ms for a 1000 × 1000 grid (calc, **unverified** timing).

**Fit with our rules.**
- The sweep only **raises** the surface. Anchors must be landed exactly (S12/S13), so it must not touch them.
- With a flat base and one anchor, `S_k = z0 + w(k)(T − z0)` gives `|∇S_k| = w|∇T| ≤ |∇T|`. If the anchor is within 11.5° (checked at S13), no layer can exceed it. The same holds for any convex combination of in-limit anchors, because w depends only on k.
- A repair sweep becomes useful only when the blend field varies sideways (partial anchors, post-MVP).
- It does not replace the real collision check against the printed height map (PLAN §4.4): the cone limit is a per-surface proxy.

**Recommendation.** MVP: assert max slope per layer surface (the S15 invariant) and fail with a clear message. Write the cone filter now only if the pillar prototype shows a violation. Keep the two-pass version as the planned implementation.

## 2. CurviSlicer thickness bounds

Source: Etienne, Ray, Panozzo, Hornus, Wang, Martínez, McMains, Alexa, Wyvill, Lefebvre, "CurviSlicer: slightly curved slicing for 3-axis printers", ACM TOG 38(4), art. 81, 2019 ([PDF](https://cims.nyu.edu/gcl/papers/2019-CurviSlicer.pdf)). Read as extracted text, so the symbols below are my reading of garbled equations.

- **Bounds.** δmin and δmax are the allowed deposition thicknesses. The model is deformed by a mapping M_h that only moves vertices in z, then sliced at uniform thickness δmax. A vertical stretch of 1 gives local thickness δmax; a stretch of δmax/δmin gives δmin. So per inner tetrahedron the thickness constraint is `1 ≤ ∂z h ≤ δmax/δmin` (**the lower bound reads as 1 in the extracted text**, matching the construction).
- **Where the bounds come from.**
  - Max: rule of thumb within [0.1d, 0.75d] for nozzle diameter d (0.04–0.3 mm for 0.4 mm).
  - Min: about 0.1 mm for DIY printers, 0.05 mm or less on well-calibrated ones.
  - Their prints: UM2, 0.8 mm nozzle, 0.1–0.6 mm (ratio 1/6).
- **Slope.** A second linear constraint per tetrahedron bounds the horizontal gradient of h by tan θmax times the vertical gradient, i.e. a cone on ∇h. Example: θmax = 30°.
- **How it's enforced.** Both are linear inequalities on the per-vertex heights h, so each iteration is one QP over the whole tet mesh. The identity map is always feasible. The paper reports the ratio δmax/δmin trades freedom against slice count: a ratio near 1 leaves little freedom (Fig. 12).
- **Flow.** Mapping toolpaths back uses the local gradient of h to get the thickness and adjust "material flow", and speed is adjusted "to maintain a constant extrusion rate". The paper lists "abrupt flow variations" as a defect source.
- **Other thickness evidence.** Song et al. ([arXiv:1609.03032](https://arxiv.org/abs/1609.03032), 2017) measured feasible deposition between **0.05 mm and about 1.1 w** (w = nozzle width, 0.4 and 0.8 mm tested). Our t_min = 0.12 mm and h = 0.2 mm are well inside this.

**Is a clamp-then-reproject pass reasonable for the MVP?** With the blend of strategy (a) both ends of each column are fixed: S_0 = z0 (or the lower anchor) and S_N = the anchor. The per-layer gaps must sum to D(x,y) = upper − lower. A feasible set of gaps exists iff `N·t_min ≤ D ≤ N·h`, and uniform gaps `D/N` achieve it. So:

1. A clamp can't fix infeasible columns (the sum is fixed), and clamping feasible ones changes nothing for uniform gaps.
2. The right tool is **sizing**: pick N and z0 from the D range (the existing formula `N = ceil(ΔT/(h − t_min))`, generalised to two anchors by taking D_max and D_min over the footprint). If D_max/D_min > 1/r, the zone must be longer (or the anchors are rejected with a message).
3. A clamp-and-reproject loop is the alternating-projection method for convex constraints (thickness bounds and slope bounds are both linear in S). It converges to a feasible point when one exists (standard convex-feasibility result; no source fetched here). It would be the right post-pass if the blend ever becomes free at one end, or when sideways smoothing is added. Not for the MVP.
4. Mode `continue` is stacked at nominal h, so gaps equal h by construction. The things to check there are the "stays inside the part" and "top skin" rules, not thickness.

**Recommendation.** MVP: size N per zone from the D range; assert `t_min ≤ S_{k+1} − S_k ≤ h` as the invariant; no clamp pass.

## 3. Eased blend weights w(k)

**Evidence found.**
- **ArcLayer** uses a smoothstep ramp in z with parallel copies above it (trial (unpublished notes) §9, §14). Its stack does not land on the anchor and has a 0.130 mm mid-ramp minimum gap. That is the only practical precedent in the survey. It is a ramp along z in bent space, not per-column interpolation.
- **QuickCurve, CurviSlicer, Ahlers, Song:** no eased weights. Thickness is left free within bounds.
- **No published study** compared linear and eased layer weights (searched; nothing found).
- Conclusion: the case for easing is a design argument, not evidence.

**What easing does and doesn't do (calc, 1D per column).** In (a), `S_k = z0 + w(k/N)·D(x,y)`. The gap of layer k at a column is `D·(w_{k+1} − w_k)`.
- The ratio of gaps between two columns in the same layer is `D_max/D_min` for **any** w. Easing cannot make layers more uniform across the part. Only a larger D (a taller blend zone) does.
- The slope of layer k is `w_k·|∇T|`. The last layer is the anchor itself whatever w is; easing lowers the slope of layers *before* it (w(N−1) closer to 1 means nearer the anchor's slope, not lower).
- Easing makes the **per-column** gaps uneven: with `w = u²(3−2u)` the first and last gap tend to zero. Gaps must stay ≥ t_min, so the first and last layers set the limit.

Calc for the roof (h = 0.2, r = 0.6 so t_min = 0.12, ΔT = 0.875; mixed weight `w = (1−α)u + α·smoothstep(u)`; N is the smallest that keeps all gaps in [t_min, h]; z0 is not forced to a planar boundary here):

| Weight | N | D_max (mm) | w(N−1) | D_max/D_min |
|---|---|---|---|---|
| linear (α = 0) | 11 | 2.20 | 0.909 | 1.66 |
| α = 0.1 | 15 | 2.86 | 0.939 | 1.44 |
| α = 0.2 | 25 | 4.55 | 0.967 | 1.24 |
| α ≥ 0.3, smoothstep, cosine | none feasible with t_min = 0.12 | | | |

Reading: the "cross-column" uniformity improves only because the zone gets 2× taller. The cost is 14 more layers (about 2.3× the time for the zone) for a roof that is 5°.

**Trade-offs.** Eased: a smoother approach to the anchor and gentler thickness change between consecutive layers in a column, but taller zones and a hard limit on α from t_min. Linear: shortest zone, constant per-column gap, ratio 1/r at worst.

**Recommendation.** MVP: linear. Define `w: [0,1] → [0,1]` as a configurable function (default identity) with `w(0)=0, w(1)=1`, monotone, and `min w' ≥ t_min·N/D_min` as a validity rule. Revisit in S15 only if a print shows poor top-skin bonding. The ArcLayer-style "last layers parallel to the anchor" goal is better served by a **different blend**: nominal-h parallel copies near the anchor (anchor − j·h) over a ramp from flat below. That is the `continue`-style stack turned upside down, and is worth one line in the ADR as an option, not an MVP item.

## 4. Flow with varying thickness along a line

**What others do.**
- **ArcLayer:** E = flow × stadium area(true local thickness, width) × length / filament area, per chord, thickness from the gradient at the chord's top (trial (unpublished notes) §11). Matches its own model to 0.25% but deviates from the true gap by a median 3% and up to 46% (different definitions; see §14 there).
- **Ahlers et al.** ([CASE 2019](https://tams-www.informatik.uni-hamburg.de/publications/2019/case_ahlers_2019.pdf)): extrusion per line = length × flow factor × `m`, with `m = cos(arctan(Δz/length))`. They move layers by a vertical shift only, so the true gap shrinks as the slope rises (`gap = h·cosθ`), and `m` compensates. Equal to the "true gap" idea for a constant shift.
- **CurviSlicer:** thickness from the local gradient of h; flow and speed adjusted for a "constant extrusion rate" (that is, constant volumetric rate); abrupt variations noted as a defect source.
- **Song et al.** (anti-aliasing, 2017): flow reduced where toolpaths overlap, and **speed reduced** as thickness changes: `F = F_ini + (|Δ1−Δ2|/h)(F_min − F_ini)` with F_ini = 20 and F_min = 13 mm/s. They found it "provides a more regular extrusion".
- **QuickCurve:** describes only an E attribute per vertex; no flow model (**unverified** beyond the HTML).

**Pressure advance.**
- Klipper models extrusion as `pa_position = nominal_position + K · nominal_velocity`, then smooths over `pressure_advance_smooth_time` ([Kinematics](https://www.klipper3d.org/Kinematics.html)). A changing flow rate within a line is handled naturally: the offset follows the extruder velocity, which is exactly what the pressure in the nozzle does.
- Marlin Linear Advance: "pressure correction is driven by changes in extrusion speed, scaled by K" ([Marlin docs](https://marlinfw.org/docs/features/lin_advance.html)). The page lists **variable-width paths as a future improvement** ("we need to deplete pressure during acceleration"). So changes of flow at constant XY speed between blocks are not well documented for Marlin (**unverified** whether current Marlin handles it).
- Bambu calls it flow dynamics and sets K with `M900 K<v> L<v> M<v>` ([bambu-a1-mini.md](bambu-a1-mini.md), the G-code command table and the start G-code); the printer auto-calibrates K per print and stores up to 30 values per the [Bambu wiki](https://wiki.bambulab.com/en/software/bambu-studio/calibration_pa) (search summary only, page not read in full). A1 mini firmware is closed: how it treats an E-rate change inside a run of G1 moves is **unverified**.

**Size of the effect (calc).** 0.4 mm nozzle, width 0.45 mm, PLA 1.75 mm filament (area 2.405 mm²), 50 mm/s, roof gap 0.12 → 0.20 mm over a 10 mm line:
- Stadium area 0.051 → 0.081 mm², so Q = 2.55 → 4.07 mm³/s and filament speed 1.06 → 1.69 mm/s.
- With an assumed K = 0.05 s (typical order for direct-drive PLA; **unverified for this machine**) the pressure term changes by K·Δv = 0.03 mm of filament (0.076 mm³), about 10% of the line's volume. Not negligible, but PA models exactly this, and the change is spread over the line.
- With chords of ≤ 1 mm and gap changes ≤ 3–5% per chord, each E step is small and the firmware sees a staircase of rates, which PA smooths.

**Recommendation (MVP).**
1. Per chord, `E = flow × t_eff × (w − t_eff(1−π/4)) × length / A_filament`, with `t_eff` the mean true gap over the chord (gap to the layer below sampled at ≥ 3 points).
2. Split chords where the gap changes by > 3% (PLAN lesson); cap length 1 mm on curved layers.
3. Emit constant feedrate within the chord; keep the volumetric limit per chord (the A1 mini's max flow applies to the thickest chord).
4. Don't compensate PA in the slicer (we don't know K; the printer owns it).
5. Option (post-first-print): Song-style slow-down on chords with large gap change, as a setting off by default.
6. Verification print: a single line up a slope that thins 0.20 → 0.12 mm; measure width at both ends. This also answers the open **unverified** firmware question.

## 5. Line direction

**Evidence.**
- **Physics argument (mine).** For a flat base, gap `D·Δw` depends only on D = T − z0, so it is constant along the anchor's contour lines. A line along a contour has constant thickness, constant z, constant flow, and a nozzle tip that stays level to the surface along the line. A line up the slope has Z motion and changing flow.
- **QuickCurve:** for top surfaces it offers paths along max or min principal curvature with π/4 phase shift per layer. Max curvature "avoids the staircase across path width", min curvature gives a better transition to planar regions. Orientation is optimised on every layer, which the authors say is wasteful.
- **CurviSlicer** (§5.4, §6): the visible quality of tops depends on the fill direction relative to the slope, and the authors want fill "aligned with the slope direction".
- **Ahlers et al.:** extrusions **along the inclination** reduce stair-stepping; a nozzle moving up or down the slope squishes or expands the bead depending on direction (their Fig. 4 text; the figure's wording of "perpendicular to the inclination" is ambiguous in the extracted text, so I treat it as the up/down case, **unverified**).
- **Lund (Design 2024), DoE on a 3-axis nozzle with a 30° tip:** surface fill angle 0° was second most important after tip shape and "smaller is better" (reference direction for the angle not given, **unverified**).

**The two goals pull opposite ways.** Contour-aligned lines give constant flow, but adjacent lines sit at different heights (a step of ≈ w·tanθ between neighbours: 0.42 mm at 5° gives 0.037 mm; at 11.5°, 0.085 mm; calc). Slope-aligned lines give a smooth cross-section, but a flow change along each line and nozzle-tip squish.

**Recommendation (MVP).**
- Interior and infill lines: along contours (constant thickness). Practical form: one angle per layer region, chosen perpendicular to the area-weighted mean gradient of D. Exact for planes (angled_surface, the roof); a rough fit for the wave. Full direction fields are post-MVP.
- Walls follow the outline and cross contours; per-chord E (§4) covers it.
- Top skin: contour-aligned by default; add a setting `skin_direction = contour | gradient` and compare on the first print (§6).
- For a two-anchor zone (pillar), the contour lines of D = upper − lower and of S_k differ. Use D (flow), since z motion within a line is cheap.

## 6. Top-skin finishing on a sloped anchor

**Data found.**
- Ahlers et al.: stair-stepping threshold `θ_th = arctan(layer height / extrusion width)`; for 0.2/0.45 that is **24°**, above our toolhead limit, so the toolhead binds first. Nozzle-orifice effect is noted but "we forgo a detailed analysis": no numbers (CASE 2019).
- Lund (Design 2024, [doi:10.1017/pds.2024.175](https://doi.org/10.1017/pds.2024.175)): 32-sample DoE; test artifact with curved surfaces up to 45° slope; the **30° tip angle** (flat tip 1 mm → 0.6 mm) was the largest factor in reducing surface defects; 220 °C slightly better; layer height and acceleration minor. Quality was counted as defects, not as a slope-vs-quality curve.
- QuickCurve: gouging limits the angle with "satisfactory quality"; no number.
- ArcLayer's own estimate of 55–60° is for its head model, not top quality (prior-art doc).
- **No measured stock-nozzle top-quality limit found.** Our 10–15° (PLAN §2.1: r_f·tanθ with r_f = 0.5 mm gives 0.10 mm at 11.5°, half a layer) stays an **unverified** estimate.

**Ironing on non-planar tops.** "Non-planar ironing" (ISAM 2024; script [github.com/etinaude/Non-planar-ironing](https://github.com/etinaude/Non-planar-ironing), per [Hackaday 2024-09-15](https://hackaday.com/2024/09/15/non-planar-ironing-makes-smooth-prints)) post-processes the last layer(s) of a planar print. No slope limits or flow details are given in the article (**unverified**). OrcaSlicer's Z contouring (`zaa_*`, [wiki](https://www.orcaslicer.com/wiki/print_settings/quality/quality_settings_z_contouring)) adjusts top-surface Z only, and walls are never raised (prior-art doc).

**Recommendation (MVP).**
- Land the last layer on the anchor; the top solid layers follow the field. No ironing.
- Make the first physical test a ramp test: 5°, 8°, 11.5° ramps on the roof piece geometry, 3 top layers each, contour vs gradient fill. Record in `docs/test-prints/`.
- Record in the ADR that the 11.5° limit is a clearance limit, not a finish limit; add a softer `top_skin_max_slope` setting (default = clearance limit) so the finish limit can be lowered after the print.

## 7. Walls following the surface

| Slicer | How perimeters are made | Source |
|---|---|---|
| CurviSlicer | Deform the part (z-only map), slice with a standard slicer (so perimeters are ordinary 2D offsets), resample paths at the nozzle diameter, apply M⁻¹. Points on the slice top are shifted down by δmax/2, mapped, and shifted back by the local thickness. | CurviSlicer §4.5 |
| Ahlers/Wasser (Slic3r fork) | Nonplanar regions are moved to a floating planar layer, filled and offset by the standard planar code (perimeters offset by half a width), then each point is projected vertically onto the surface mesh. Shells are "shifted vertically along z and not along the facet normals", so the true gap shrinks as the surface steepens, corrected by `m` (§4). | Ahlers et al. §IV |
| QuickCurve | Slices the displaced height field; contours are then treated as flat. Perimeters not described (**unverified**). | arXiv HTML |
| ArcLayer | z-only height transform with monotonic inverse: XY polygons identical in both spaces, standard perimeter generator, then inverse map; long chords and per-chord E (trial (unpublished notes) §11, §14). | trial |
| S3 / S4 | Deform, slice, undeform; same family. Details **unverified** (prior-art doc). | prior art |

**Common pattern.** Walls are 2D offsets of the layer outline in a flat space, lifted by the layer field. XY is unchanged by a z-only map, so no wall ever shifts sideways. The cost is wall thickness in the true normal direction on slopes, which is the cosine effect the Ahlers `m` factor compensates (and which our true-gap E handles).

**Recommendation (MVP).** Same as ADR-0005 already implies: per-layer 2D region → offsets in XY → z from `S_k(x,y)` → chord split → E from the true gap. For sloped walls (anchor meets a vertical outer wall) there is no extra rule; vertical walls stay vertical because the map is z-only. Check in the S15 exit print that outer walls near the roof edge close the gap (the lesson of ArcLayer's −12% wall under-extrusion).

## 8. 2D smoothing for the horizontal blend field

**Needed when?** Smoothing resolves the blend where an anchor covers only part of a layer's footprint (§2.3: post-MVP). Biharmonic or harmonic solves on a grid with scipy.sparse are the same family as QuickCurve's Poisson-like system; harmonic is C0 at the anchor edge and biharmonic is smoother (prior-art doc). **Not verified here with new sources.**

**With whole-part anchors (owner decision 2026-12-05):**
- Every column in the footprint has a defined lower and upper anchor height, so the per-column interpolation is a closed form. There is no sideways information to infer.
- The anchor may extend beyond the part; only the footprint is sampled.
- w depends on k only, so slope of layers is a convex combination of anchor slopes.

**Remaining small needs, none of them a solve:**
1. Resample each anchor to a grid (bilinear, grid step ≤ 0.5 mm) without filters that move the surface (ArcLayer's max filter lesson).
2. Slope sanity: assert the invariant (§1).
3. Anchors that are faces of the part: where a face edge ends inside the footprint it breaks "spans the whole part"; reject, as S13 already does.
4. `blend_to_neutral` is a **vertical** ramp (sized by the closed-form `R = 1.5·D/(1/r − 1)` of the trial), not a horizontal field.

**Recommendation.** Don't implement smoothing for the MVP. Keep the `LayerField` interface as is. Add one sentence to the ADR: partial anchors need an extra horizontal field and a repair sweep (§1), and both are designed to slot in behind the same interface.

## Open questions for the discussion

1. Accept "validate, don't repair" for slope in the MVP (§1)? It matches the S13 failing-anchor behaviour.
2. Accept "size, don't clamp" for thickness (§2)? Consequence: two-anchor zones need D_max/D_min ≤ 1/r or a longer zone.
3. Is r = 0.6 fixed? CurviSlicer used 1/6 and Song reports 0.05 mm feasible. A smaller r shortens every zone; only prints can say whether it's wise.
4. Does the S15 print include the ramp test (§6) and the single-line variable-thickness test (§4)?

## Sources

- QuickCurve: Ottonello, Hugron, Parmiggiani, Lefebvre, 2024. https://arxiv.org/html/2406.03966v1
- CurviSlicer: Etienne et al., ACM TOG 38(4), 2019. https://cims.nyu.edu/gcl/papers/2019-CurviSlicer.pdf
- Anti-aliasing for fused filament deposition: Song, Ray, Sokolov, Lefebvre, 2017. https://arxiv.org/abs/1609.03032
- 3D Printing of Nonplanar Layers for Smooth Surface Generation: Ahlers, Wasserfall, Hendrich, Zhang, CASE 2019. https://tams-www.informatik.uni-hamburg.de/publications/2019/case_ahlers_2019.pdf
- Design and evaluation of non-planar material extrusion on a 3-axis printer: Bengtsson, Nordin, Tavcar, Design 2024. https://doi.org/10.1017/pds.2024.175
- Klipper kinematics (pressure advance): https://www.klipper3d.org/Kinematics.html and https://www.klipper3d.org/Pressure_Advance.html
- Marlin Linear Advance: https://marlinfw.org/docs/features/lin_advance.html
- Bambu Studio flow dynamics (search summary only): https://wiki.bambulab.com/en/software/bambu-studio/calibration_pa
- Non-planar ironing: https://hackaday.com/2024/09/15/non-planar-ironing-makes-smooth-prints
- OrcaSlicer Z contouring: https://www.orcaslicer.com/wiki/print_settings/quality/quality_settings_z_contouring
- Project docs: [PLAN.md](../PLAN.md) §2, §4.3, S14; arclayer-trial.md (unpublished notes); [nonplanar-prior-art.md](nonplanar-prior-art.md); [a1-mini-clearance.md](../machine/a1-mini-clearance.md); [bambu-a1-mini.md](bambu-a1-mini.md)
