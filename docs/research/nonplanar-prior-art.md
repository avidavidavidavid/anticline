# Non-planar slicing: prior art survey (2026-12-05)

Purpose: inform stage S14 (blended layer field, `BlendedField`) and ADR-0005. Scope is 3-axis (height-function layers) first, multi-axis second.

Verification caveat: the sandbox could not extract text from PDFs (CurviSlicer, Ahlers thesis and paper, S3-Slicer, 2411.07225 and 2501.06088 were fetched as binary and not read). CurviSlicer, Ahlers and S3 details below therefore come from READMEs, project pages and the QuickCurve paper's description of them. Anything not seen in a fetched source is marked **unverified**. Repo "last commit" dates were not shown by the fetcher in any case, so activity is judged from commit counts and stars only.

## Summary table

| Work | Year | Axes | How layers are defined | Scope of curving | Code / licence | Reuse for us |
|---|---|---|---|---|---|---|
| CurviSlicer (Etienne et al., INRIA) | 2019 | 3 | Deform whole tet-meshed volume so layers become flat, slice, map back | Whole volume | C++/IceSL, AGPL-3.0 | Ideas; code is AGPL-compatible but heavy |
| QuickCurve (Ottonello et al., same group) | 2024 | 3 | One height-field slicing surface, single least-squares solve plus slope sweep | Whole part, one surface | No code seen (**unverified**) | Ideas, closest to our constraint set |
| Ahlers et al. Slic3r fork | 2018/19 | 3 | Curved top layers over flat base, collision-checked | Top surfaces only | Perl/C++, AGPL-3.0 per repo (TAMS says GPLv3) | Ideas only |
| S4_Slicer (jyjblrd) | 2025 | 4 (R-Theta) | Tet mesh, shortest path to bed gives deformation, slice in Cura, undeform | Whole volume | Python notebook, GPL-3.0 | Idea of deform/undeform; code license-compatible but 4-axis |
| S3-Slicer (Zhang, Fang, Wang) | 2022 | 5 | Quaternion field gives rotation-driven deformation; height field of deformed model is the scalar field | Whole volume | C++, BSD-3-Clause | Math reference; BSD is compatible |
| Neural Slicer (Liu et al.) | 2024 | 5 | Neural net learns deformation mapping; iso-surfaces of the field | Whole volume | Python/PyTorch, GPL-3.0 | Concept only (needs GPU) |
| PancakeSlicer (Alpaca Engineering) | c.2025 | 3 | Four non-planar modes on OrcaSlicer engine (modes not verified) | Unverified | Repo not found (**unverified**) | Nothing verifiable |
| ArcLayer (giwrgosgeo97) | 2026 | 3 | Bend model, slice flat, bend paths back; conical and follow-top modes | Whole volume ramping from flat | Python/JS, AGPL-3.0 | Closest to our goal, tested on A1; 0 stars, 14 commits |
| Z contouring / ZAA (Orca built-in, GCodeZAA, BambuStudio-ZAA) | 2016 idea, 2025 impls | 3 | Per-point Z tweak inside a flat layer | Top surfaces (Orca), any surface (GCodeZAA) | Orca AGPL; GCodeZAA GPL-3.0 | Top-skin technique and flow pitfalls |
| Shahid mixed layer Python slicer | 2024 | 3 | Non-planar layers where useful, planar elsewhere, remove non-planar volume then slice rest | Top zones | No code | Idea of region split |

## Per-project details

### CurviSlicer (SIGGRAPH 2019)
- **Approach.** Deforms the whole model volume so that top surfaces flatten and other surfaces steepen, slices the deformed model with flat layers, then maps toolpaths back. Constraints enforce optional minimum and maximum layer thickness and collision avoidance via limits on the deformation gradient. It needs a tetrahedralisation of the build volume and iterates a large least-squares solve under linear inequality constraints, which is heavy. Source: [QuickCurve related work](https://arxiv.org/html/2406.03966v1); paper bookmarks (sections "Fabrication constraints", "Objective function", "Relaxing flatness constraints", "Applying the mapping and its inverse", "Controlling the number of layers") per [NSF copy](https://par.nsf.gov/servlets/purl/10132343).
- **Math.** Per-vertex height map of a deformed tet mesh; thickness and slope are linear inequality constraints on it; solved as a QP (OSQP default, Gurobi in the paper). Exact formulas **unverified** (PDF unreadable).
- **(a) Thickness and flow.** Min/max thickness constraints are explicit. Flow compensation is not discussed in the paper text we could see. The README says flow adjustment is needed on non-delta printers and the `uncurve` options for this are "experimental" ([repo](https://github.com/mfx-inria/curvislicer)).
- **(b) Collision/slope.** Gradient constraints. README warns the carriage can still collide and needs roughly a 45 degree clearance cone of at least 5 cm above the nozzle ([repo](https://github.com/mfx-inria/curvislicer)). Numeric max slope **unverified**.
- **(c) Subdivision.** Not described in sources seen. **Unverified.**
- **(d) Top surface.** Primary goal: flatten top surfaces in the deformed space so they print as continuous skin.
- **License/lang/maturity.** AGPL-3.0, C++ on IceSL, 82 commits, research prototype, Windows/MSYS2 build only ([repo](https://github.com/mfx-inria/curvislicer)). The OSQP version may give different results than the paper's Gurobi.
- **Reuse.** AGPL-3.0 is compatible, but the code is tied to IceSL. Ideas to take: thickness bounds as constraints, the "relax flatness" idea. Failure modes: returned no result on Jet, Insole, Billinge and Link's shield in QuickCurve's tests ([QuickCurve](https://arxiv.org/html/2406.03966v1)); needs tetrahedralisation.

### QuickCurve (Ottonello, Hugron, Parmiggiani, Lefebvre, 2024)
- **Approach.** One height-field slicing surface h(i,j) on a grid with 50 micrometre discretisation of height; layers are contours of it at successive heights. Single least-squares solve (Eigen), then a top-to-bottom sweep enforces the slope limit ([arXiv HTML](https://arxiv.org/html/2406.03966v1)).
- **Math.** Variables: altitude per free cell plus one vertical offset per connected component of the target-surface map. Terms: boundary matching of free cells to fixed component heights; gradient steepening where free cells next to a target are pushed to a height difference H_target derived from theta_target; smoothness in filtered regions. Sweep: each cell is lowered to at most (neighbour height minus H_max), adapted from Hornus et al.'s self-supporting cavity carving.
- **(a)** No thickness bound or flow compensation described; toolpath vertices carry an extrusion attribute.
- **(b)** Conical nozzle model; theta_max is the collision-free limit (no numeric value given), theta_target is a user preference below it; examples use 27 degrees target. Extruder body is ignored, mitigated by lowering theta_max.
- **(c)** Not described. 2D fill is deformed onto the surface.
- **(d)** Only top surfaces curved; paths oriented along principal curvature with pi/4 phase shift per layer to stagger.
- **Practical.** Delta printer with extra-clearance nozzle, 0.4 mm, PLA. Much faster than CurviSlicer in their table (for example 19 s vs 872 s on one model).
- **Pitfalls reported.** Gouging on steep slopes; morphological filter removed a real dent when radius too large; max-curvature path orientation reduces staircasing but increases gouging.
- **Reuse.** No code link found (**unverified** whether released). It is the best match to our "layers are height functions" constraint. Re-implementable from the paper.

### Ahlers et al., Slic3r nonplanar fork (Hamburg, 2018 thesis, 2019 paper)
- **Approach.** Detects near-horizontal top areas, checks collisions, prints regions beneath them as flat layers, and generates curved layers on top of those ([TAMS page](https://tams-www.informatik.uni-hamburg.de/research/3d-printing/nonplanar_printing/)). Collision-prone surfaces are excluded, which fails when one top makes another inaccessible ([QuickCurve summary](https://arxiv.org/html/2406.03966v1)).
- **Math, max slope, extrusion handling.** Not given on the project page. **Unverified** (thesis PDF not readable). No quantitative results on the page.
- **Subdivision/top quality.** Qualitative claim of "much smoother surfaces" on a sinus test shape.
- **License/lang.** TAMS says GPLv3; the fork's repo lists AGPL-3.0 ([repo branch](https://github.com/Zip-o-mat/Slic3r/tree/nonplanar)); Slic3r base is AGPL-3.0 (consistent with the repo). Perl, README says "EXPERIMENTAL"; Ultimaker 2 oriented ([search summary of TAMS](https://tams.informatik.uni-hamburg.de/research/3d-printing/nonplanar_printing/index.php/publications/2018/MSc_Daniel_Ahlers.pdf), **unverified**).
- **Reuse.** Ideas only: flat base + curved cap, automatic collision check. It is very fast and not general (produced no curved layers for insole and jet in QuickCurve's comparison).

### S4_Slicer (Joshua Bird, 2025)
- **Approach.** Four steps: build tet mesh; compute shortest path from each tet to the bed; derive a deformation mesh that bends the model so a conventional planar slicer works (Cura); undeform the G-code ([Hackaday](https://hackaday.com/2025/04/20/non-planar-slicing-is-for-the-birds)). Name is "Simplified S3" per [search summary](https://github.com/jyjblrd/S4_Slicer); credits S3-Slicer.
- **Hardware.** 4-axis Core R-Theta printer, Benchy printed upside down. Not a 3-axis tool.
- **Maturity/license.** GPL-3.0, Jupyter notebook (`main.ipynb`), 20 commits, 986 stars, "very simple models only" on free Colab ([repo](https://github.com/jyjblrd/S4_Slicer)). Math details **unverified**.
- **Pitfalls.** Computationally heavy; a reader notes a support cylinder is needed so the extruder does not collide while rotating; ironing may be needed for finish ([Hackaday comments](https://hackaday.com/2025/04/20/non-planar-slicing-is-for-the-birds)).
- **Reuse.** Concept of deform / slice / undeform is the same family as CurviSlicer and ArcLayer. GPL-3.0 code could be copied with logging, but it targets rotation, which we do not need now.

### S3-Slicer (Zhang, Fang, Wang et al., SIGGRAPH Asia 2022)
- **Approach.** Rotation-driven optimisation: elements are rotated locally to meet support-free, strength, and surface-quality goals, assembled into a deformed model; a quaternion field is optimised in an inner loop; the height field of the deformed model is mapped back as the scalar field whose iso-surfaces are the layers ([project page](https://zhangty019.github.io/2022-12-29-S3-Slicer)).
- **(a)-(d).** Page lists no thickness, flow, slope numbers or limitations. **Unverified.** Best Paper award at SIGGRAPH Asia 2022 ([summary of sources](https://guoxinfang.github.io/S3_Slicer)).
- **Code.** [S3_DeformFDM](https://github.com/zhangty019/S3_DeformFDM): BSD-3-Clause, 40 commits, 178 stars, Windows/VS2019/Qt/Intel oneMKL; needs separate tet and stress-field pre-processing; remeshing via MeshLab; G-code is a separate project.
- **Reuse.** BSD is AGPL-compatible. Not useful for 3-axis, but the "scalar field = height of deformed model" definition is exactly our layer field L.

### Neural Slicer (Liu et al., SIGGRAPH 2024)
- **Approach.** Neural networks learn a deformation mapping defining a scalar field; iso-surfaces are layers; differentiable pipeline so losses on field gradients (print direction) target support-free printing and strength. Claims less sensitivity to initial values than S3-Slicer ([project page](https://ryantaoliu.github.io/NeuralSlicer), [arXiv](https://arxiv.org/abs/2404.15061)).
- **Code.** [NeuralSlicer](https://github.com/RyanTaoLiu/NeuralSlicer): GPL-3.0, Python/PyTorch 1.11/CUDA 11.3, C++ part via QMake, Ubuntu, 26 commits, 102 stars.
- **Reuse.** Concept only. Needs CUDA, multi-axis target. Useful future note: optimising a field directly with a differentiable loss avoids tet meshes.

### PancakeSlicer (Alpaca Engineering)
- Self-hostable, built on the OrcaSlicer engine, four non-planar modes, runs in a browser ([3DPrinting.com](https://3dprinting.com/share/alpaca-engineering-builds-pancakeslicer-a-self-hostable-slicer-for-non-planar-3d-printing/)). Tom's Hardware says it uses 3D models of printer heads to avoid collisions ([search summary](https://www.tomshardware.com/3d-printing/3d-printing-developer-creates-self-hostable-non-planar-printing-slicer-pancakeslicer-makes-non-planar-3d-printing-accessible-potentially-leading-to-rapid-community-development)).
- **Unverified:** repo URL, licence, mode names, release date, math, flow method. Treat as unusable until the repo is found. Hackaday describes the main goal as stair-step-free top surfaces ([search summary](https://hackaday.com/tag/non-planar-slicer/)).

### ArcLayer (2026, newest relevant)
- **Approach.** Bend model so layers become flat, slice with standard machinery, bend toolpaths back. Two modes: conical (overhangs of about 55-60 degrees, quoted) and "follow the top surface" (lower layers flat, upper layers bend to the top). Layers ramp flat to curved over an automatically chosen ramp height ([repo](https://github.com/giwrgosgeo97/arclayer)).
- **(a)** "Extrusion is computed for each segment from the true local layer thickness"; flow calibration prints available.
- **(b)** Slopes steeper than the head can clear are smoothed. Rule of thumb in README: tan(angle) x head_radius must stay below nozzle_free_height. Estimated values: 3.0 mm free nozzle height, 12 mm head radius, 1.2 nozzle cone slope. On collision it lowers the curve and re-slices or warns. Does not model fan ducts or travel moves.
- **License/maturity.** AGPL-3.0 (same as ours), Python plus JS UI, Windows installer, 14 commits, 0 stars; only Bambu A1 tested on hardware (the A1, not A1 mini, **unverified** for mini). Presets include 100+ printers.
- **Reuse.** Same licence, same printer family as our MVP. Most relevant to read first when implementing; check the repo for licence headers if we copy anything and log in provenance. Treat as unproven (young repo).

### Z anti-aliasing / Z contouring
- **Origin.** Song, Ray, Sokolov, Lefebvre, "Anti-aliasing for fused filament deposition" (2016/2017): local sub-layer Z changes on top layers, deviation bounded by half the layer thickness, plus path splitting/ordering to reduce nozzle gouging ([arXiv:1609.03032](https://arxiv.org/abs/1609.03032)). QuickCurve notes it needs "careful flow management as deposition thicknesses vary along each path" ([arXiv HTML](https://arxiv.org/html/2406.03966v1)).
- **OrcaSlicer built-in.** `zaa_enabled`; Z of points on eligible top-surface toolpaths varies; `zaa_min_z` sets minimum local layer height and the slicing plane for contoured layers; walls are never raised; `zaa_minimize_perimeter_height` default 35 degrees shortens top perimeters on steeper slopes. Top-facing surfaces only; downward-facing not handled ([Orca wiki](https://www.orcaslicer.com/wiki/print_settings/quality/quality_settings_z_contouring)).
- **GCodeZAA** (post-processor, Python, GPL-3.0, 104 stars, 13 commits): OrcaSlicer + Klipper + STL only; README admits flow is "not great", flow normalisation and smooth flow transitions are TODO; overlap or double extrusion and random wall artifacts possible ([repo](https://github.com/Theaninova/GCodeZAA)).
- **Lessons.** Per-point Z on top skins is cheap but flow/over-extrusion is the recurring failure. Our `height` per vertex (ADR-0005) must feed E derivation from day one.

### Other 2024-2026 items
- **Shahid, "Modeling of non-planar slicer...", arXiv 2411.07225:** mixed planar/non-planar; subtract non-planar layer volume from mesh and slice remainder planar; evaluated with Chamfer distance; no code ([arXiv](https://arxiv.org/abs/2411.07225)). Python per [search summary](https://arxiv.org/pdf/2411.07225) (unverified).
- **"Non-planar 3D Printing of Double Shells"** (arXiv 2501.06088): content **unverified** (PDF unreadable); worth a manual look for thin-shell handling ([arXiv PDF](https://arxiv.org/pdf/2501.06088)).
- **Multi-axis DLP automotive paper** (arXiv 2604.12236, 2026): resin, multi-axis; irrelevant to 3-axis FDM ([listing](https://arxiv.org/pdf/2604.12236)).
- **Teaching Tech / PrusaSlicer non-planar forks and PrusaSlicer post-processing scripts for non-planar tops:** exist ([Prusa forum](https://forum.prusa3d.com/forum/prusaslicer/nonplanar-top-surfaces-for-core-one-indx-prusaslicer-post-processing-script/)); not evaluated.
- **MaxiSlicer:** in development per Hackaday; **unverified** ([Hackaday search](https://hackaday.com/tag/non-planar-slicer/)).

## Cross-cutting findings

1. **Two families.** (i) Surface-only height field (QuickCurve, Ahlers, ZAA, ArcLayer follow-top): fast, 3-axis valid by construction. (ii) Volumetric deformation (CurviSlicer, S3, S4, Neural): general, needs tet meshes or networks, heavy.
2. **Slope limit is the binding constraint on 3 axes**, and none of the sources give a clean numeric max on stock nozzles. Usable numbers: QuickCurve target 27 degrees in demos, ArcLayer ~55-60 degrees for conical overhangs with its own head model (README estimate), CurviSlicer wants a 45 degree cone clear above the nozzle. Stock A1 mini hotend geometry is not in any source: **we must measure it**.
3. **Flow compensation is weakly solved everywhere.** Only ArcLayer states per-segment true-thickness flow; GCodeZAA, CurviSlicer's `uncurve` and QuickCurve are weak or silent.
4. **Thickness is the free variable.** Layer height varies along a path; no source gives a safe range. Thickness min/max as explicit constraints (CurviSlicer) is the principled handle.

## Recommendations for our S14 blending strategy

Constraints: height-function layers S_k(x,y), all layers blended (not just top), partial anchors, 3-axis, original-code-first.

**Compared options**

| Option | Strengths | Weaknesses (from sources) |
|---|---|---|
| (a) Per-column interpolation between stacked anchors: S(x,y,t) between anchor heights in each column | O(grid), trivially a height function if interpolation is monotone; matches ArcLayer's ramp and QuickCurve's height field | Needs anchors defined across the column; slope only controlled indirectly; discontinuities at anchor boundaries |
| (b) 2D harmonic / biharmonic smoothing for partial anchors | Same family as QuickCurve (Poisson-like least squares with fixed components; single solve, Eigen); gives smooth transitions where anchors do not cover | Needs a slope-limiting post-pass (QuickCurve sweep); harmonic is C0 at anchor edges, biharmonic gives smoother slope |
| (c) Volumetric field / deform-slice-undeform | Handles overhang and multi-axis; S3/S4/Arc show it works | Tet meshes, heavy, tuning; CurviSlicer failed on several models; not needed for pure height functions |
| (d) CurviSlicer-style optimisation | Explicit thickness and slope bounds | Heavy QP, failed to return on 4 models in QuickCurve tests; AGPL code is IceSL-bound |

**Recommendation (hybrid, staged):**
1. **S14 MVP = (a) with (b) for the horizontal field.** Define each anchor's height surface on a 2D grid (resolution about 0.5-1 mm; QuickCurve uses 50 micrometre height quantisation). Solve a biharmonic or Poisson problem in (x,y) for the "blend offset" field with anchors as Dirichlet constraints (QuickCurve's boundary-matching plus smoothness terms), then interpolate per column between the flat bed (L = z) and the anchor in a monotone way (height decays to flat over a ramp, like ArcLayer's ramp height). Keep L monotone in z so each iso-level is a height function by construction.
2. **Always follow with a QuickCurve-style slope sweep** (top-to-bottom, clamp neighbour height difference to H_max) to guarantee theta_max, because optimisers do not guarantee validity ([QuickCurve](https://arxiv.org/html/2406.03966v1)). Add a thickness clamp (min/max) from CurviSlicer's idea. Exact numeric bounds should come from our own prints.
3. **Validate collision with a parametric head model**, ArcLayer-style: tan(theta) x head_radius < nozzle_free_height, using A1 mini measurements. Report violations, do not silently alter geometry.
4. **Derive E from true local thickness per vertex**, as ArcLayer says it does and ZAA tools get wrong. Subdivide long segments so thickness (and Z) is sampled at most every ~0.5-1 mm along the path (segment length target **our assumption**, no source gives one). Slope-limit speed by volumetric rate.
5. **Defer (c) and (d).** Use the deform/slice/undeform idea only if we later need continuous internal anchors that the per-column approach cannot represent (e.g. internal anchor inside a pillar where a column has bounded blend zones above and below: (a) still works if each column is a stack of anchors, but check topology for columns that end inside the part).
6. **Test the internal curved surface in a pillar early**; no surveyed work verifies it. Only CurviSlicer's whole-volume deformation addresses interior layers, and QuickCurve explicitly curves only top surfaces. This is the novel part of our plan and the biggest unverified risk.
7. **Top skin quality:** orient top-skin infill along principal curvature (QuickCurve) or along the iso-height, and consider ZAA-style sub-layer variation for the last skin layer only, with minimum local thickness (Orca's `zaa_min_z` concept).

## Licence summary for reuse
- Compatible with AGPL-3.0-or-later, may copy with provenance log: CurviSlicer (AGPL-3.0), ArcLayer (AGPL-3.0), Slic3r-based Ahlers fork (AGPL-3.0 per repo), S3_DeformFDM (BSD-3-Clause), S4_Slicer, GCodeZAA, NeuralSlicer (GPL-3.0; GPLv3 into AGPLv3 combination is allowed, per GPL section 13; standard FSF guidance, not re-verified here).
- Unverified licence: PancakeSlicer, QuickCurve (no code), 2411.07225.
- Default stays "reimplement from the papers".

## Open items for the lead
- Read CurviSlicer paper sections 4.2-4.4, Ahlers thesis, and arXiv 2501.06088 via a PDF tool (this environment could not extract PDF text; I was denied pip install of a PDF library).
- Find PancakeSlicer repo and licence.
- Measure A1 mini nozzle clearance cone and head radius.
