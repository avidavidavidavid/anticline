# Supportless overhang toolpaths: wave and arc overhangs (2026-12-07)

> **Update 2026-12-07:** the owner saved the paper (PDF and a text copy) in `docs/research/` (gitignored, copyright; read the text copy first). The sections marked unverified for lack of access can now be checked against it. Owner decisions on §11 are in PLAN.md (2026-12-07 notes).


Purpose: input for the planned "overhangs" feature (PLAN §9 lists "research wave overhangs and arc overhangs for supportless printing") and, briefly, for the later support features and the "thin-wall supports" ADR. Scope: what exists, how it works, whether it fits layer fields, a minimal first version, licences.

How to read the evidence. Sources that were read are linked. The paper itself could not be read: ScienceDirect and the SSRN page returned HTTP 403, so the algorithm below comes from the forks' own docs, the dataset page and press coverage. Anything not seen in a fetched page is marked **unverified**. Some web search results were summaries, and those are labelled "search summary". Anything I derived myself is labelled **our estimate** or **our assumption**.

## 1. Summary

- **Wave overhangs** are very recent (2026). The paper is by Andersons, Sanchez and Vaneker (University of Twente). Two open-source slicer forks implement them, and both are AGPL-3.0.
- The method grows rings outward from the supported edge by repeated 2D offsets. This is easy to write ourselves with the polygon offset we already have (manifold3d/Clipper2).
- It prints at **2 mm/s** with **100 % fan**. A 400 mm² wave floor costs about 10 min (**our estimate**, section 3.4).
- It works on small and medium unsupported regions in PLA. It warps on large spans (more than "a few cm").
- It fits Anticline well. Layers are height functions, so "unsupported" is the same XY polygon test as on flat layers, and wave rings are just 2D polylines lifted onto the layer surface.
- The real work is in four places:
  - the bead model (a round bead, not a squashed one);
  - the post-processor (fan, retract, dwell);
  - travel and collision around fragile beads;
  - a floor-layer rule above the waves.
- **No code needs porting.** The algorithm is a few dozen lines of polygon offsetting.

## 2. Where the test model comes from

a sideways-Benchy wave-overhang model is almost certainly the model behind **gallery submission #233** on the WaveOverhangs community site.

Evidence, all from [waveoverhangs.com/gallery/233](https://waveoverhangs.com/gallery/233):
- Author `mcmurdo42`. Date 2026-08-28.
- Bambu Lab P1S, PLA, WaveOverhangs 0.4.0 on OrcaSlicer 2.4.0-dev.
- Title is a "sideways Benchy". The author "modified the model to remove floating overhangs so it would work with wave overhangs".
- Result, rating "Good": thin short overhangs did not turn out well, and the large overhang "did rather well". Still being optimised.
- Settings:
  - 0.2 mm layers, 0.4 mm nozzle, 220 °C nozzle, 55 °C bed.
  - 1 wave perimeter, 0.35 mm line spacing, 0.15 mm³/mm flow, 2 mm/s wave speed, 100 % fan.
  - 3 wall loops, 3 top and bottom layers, 15 % crosshatch infill, supports disabled.
- The gallery page lists no STL link, so the file's provenance (whether the uploaded file is the same one) is **unverified**. The file name matches the "waveoverhangs-<id>-<title>" pattern.

What the file contains, measured locally (my own check, nothing sent anywhere):
- Bounding box 61.0 × 51.0 × 68.0 mm, origin at the corner. The mesh is **not watertight** (43 340 triangles). It will need the importer's repair path.
- About **797 mm²** of exactly horizontal downward faces above the bed (normal z < −0.99). Two levels dominate: **457 mm² at z = 10.0 mm** and **213 mm² at z = 46.6 mm**.
- About 1 889 mm² faces down at more than 30° from vertical (normal z < −0.5).
- So it is a good test: it has large 90° floors (the "large overhang" the author liked) plus smaller ones. It exercises wave-over-wave stacking and the thin-overhang failure case.

The paper's own test files are in the [Mendeley dataset](https://data.mendeley.com/datasets/xhw8xkjyc2/2) (DOI 10.17632/xhw8xkjyc2.2, CC BY 4.0, 2026-05-18): mono-layer samples with G-code and 3D-scan deviation CSVs, multilayer STL/3MF samples, Orca-fork project files, caliper data, and a Grasshopper script (Huygens' principle, Pufferfish plug-in). Its G-code was made for an A1 mini ("a1m start routine.gcode"), which is **our target printer**. That is the best calibration source. File sizes and exact names are unverified because the page's file list did not render.

## 3. Wave overhangs

### 3.1 Provenance

| Item | Detail | Source |
|---|---|---|
| Paper | "Wave-inspired path-planning strategy for support-free horizontal overhangs in FDM", Janis A. Andersons, Salomé Sanchez, Tom Vaneker. *Additive Manufacturing Letters*, 2026 (July issue per press). ScienceDirect pii S277236902600040X. A pre-print is on SSRN, DOI 10.2139/ssrn.6640458 | [3Dnatives](https://www.3dnatives.com/en/support-free-3d-printing-research-15062026/), [fork README](https://github.com/dennisklappe/OrcaSlicer-WaveOverhangs) |
| Data | Mendeley, CC BY 4.0, University of Twente | [Mendeley](https://data.mendeley.com/datasets/xhw8xkjyc2/2) |
| PrusaSlicer fork | `stmcculloch/PrusaSlicer-WaveOverhangs`, by Steven McCulloch (the arc-overhang author). AGPL-3.0 (LICENSE file seen). README says the algorithm was "developed and tested by" the three authors | [repo](https://github.com/stmcculloch/PrusaSlicer-WaveOverhangs) |
| OrcaSlicer fork | `dennisklappe/OrcaSlicer-WaveOverhangs`, alpha, AGPL-3.0, 619 stars, based on McCulloch's Prusa port. Releases for Linux, Windows, macOS. Gallery at waveoverhangs.com | [repo](https://github.com/dennisklappe/OrcaSlicer-WaveOverhangs), [site](https://waveoverhangs.com/) |
| Press | Hackaday 2026-04-28 and 2026-08-16, Voxelmatters, 3Dnatives | [HD 1](https://hackaday.com/2026/04/28/new-slicer-enables-horizontal-overhangs-without-support/), [HD 2](https://hackaday.com/2026/08/16/more-on-wave-overhangs-for-3d-printing/), [VM](https://www.voxelmatters.com/wave-based-toolpaths-enable-support-free-horizontal-overhangs-in-extrusion-3d-printing/) |

Dates differ a little between sources (the journal is "July"; the Mendeley data is May 2026; the first press is April). Not resolved.

### 3.2 Algorithm (from the Orca fork's `docs/ALGORITHMS.md`, not from the paper)

Source file named by the fork: `src/libslic3r/WaveOverhangs/WaveOverhangs.cpp`, entry `WaveOverhangs::generate()` ([ALGORITHMS.md](https://raw.githubusercontent.com/dennisklappe/OrcaSlicer-WaveOverhangs/main/docs/ALGORITHMS.md)).

1. **Overhang detection** reuses the slicer's own overhang classification (Orca's "Detect overhang wall", not an angle threshold). Any perimeter classified as overhang is a candidate. A mild overhang gets waves only on its protruding lip.
2. **Seed.** A thin band along the boundary between supported area (the lower slice) and the overhang, expanded by `seed_expansion` (value not given).
3. **Cover region.** `wave_cover_polygons` is the area where fronts may live. `trim_boundary` is the cover shrunk by line_width/2, so beads stay off the outer wall.
4. **Propagation loop.** `next_shape = offset(current_shape, spacing) ∩ cover`.
   - Stop if `next_shape` is empty.
   - Stop if its area grows by less than `min_new_area`.
   - Otherwise clip the outline to `trim_boundary`, simplify it, reconnect the fragments, push them on a stack of fronts, and continue.
5. **Narrow-region splitting.** Where the region has a neck narrower than `minimum_width` (0.7 mm default), waves are split so each part is its own wave group.
6. **Pattern modes** decide how fronts are joined: Smart, Monotonic or ZigZag. No detail is given.
7. **Corner reinforcement** uses a tighter spacing (0.18 mm) at sharp vertices (angle threshold 90°). The details are in the settings page only.
8. **Floor layers.** 2 solid layers directly above a wave region (optional Hilbert-curve fill, speed ramp back to normal over N layers).
9. Each front is emitted as an `ExtrusionPath` with a **fixed flow in mm³/mm**. Layer height does not matter because the line hangs in air.

This is a wavefront by repeated offset (a discrete Huygens/eikonal construction). It is not a distance field. Each ring is the boundary of the offset region, so the ring spacing is the Euclidean distance to the supported edge, taken inside the allowed region. Diffraction around holes and corners comes for free, because the offset of a non-convex region rounds around obstacles.

The paper's Grasshopper script models "wavefronts using Huygens' principle" ([Mendeley](https://data.mendeley.com/datasets/xhw8xkjyc2/2)). The Orca fork's README also mentions "pluggable algorithms (Andersons + Kaiser LaSO)"; **unverified**, not described in the fetched docs.

### 3.3 Settings that matter (Orca fork defaults)

From [WAVE_OVERHANG_SETTINGS.md](https://raw.githubusercontent.com/dennisklappe/OrcaSlicer-WaveOverhangs/main/docs/WAVE_OVERHANG_SETTINGS.md) and gallery #233. Tuned for a 0.4 mm nozzle and PLA.

| Setting | Default | Note |
|---|---|---|
| Line spacing | 0.35 mm | Distance between rings. Below the 0.4 mm nozzle, so rings overlap and fuse |
| Flow | 0.15 mm³/mm | Fixed, not tied to layer height. Scale by (nozzle/0.4)² for other nozzles. A round bead of this area has diameter 0.437 mm (**our arithmetic**) |
| Speed | 2.0 mm/s (useful 1.5 to 2.5) | Perimeters keep normal wall speed. Travel inside wave regions 40 mm/s |
| Fan | 100 % | Part fan during waves. Aux fan inherits |
| Dwell | `min_wave_time`, `min_layer_time`: off | Optional time for each ring to set |
| End retract | 0 (normal retraction) | Optional forced retract at each wave line end |
| Perimeter overlap | 0.1 mm | How far the outer ring is pushed toward the perimeter |
| Min wave width | 0.7 mm | Necks narrower than this are split |
| Floor layers | 2 | Solid layers above the waves |
| Wave perimeters / outer perimeters | 1 | Wall loops kept next to the wave region (exact order of walls vs waves is **unverified**) |

The fork also has a "wave-aware support" option: supports are generated only where waves cannot cover the overhang.

Arc overhangs use similar numbers: 195 °C PLA, fans full, about 5 mm/s in the original README, 2 to 5 mm/s in CNC Kitchen's tests ([README](https://github.com/stmcculloch/arc-overhang), [CNC Kitchen](https://www.cnckitchen.com/blog/arc-overhangs-a-new-way-of-printing-without-supports)).

### 3.4 What it costs (press numbers, plus our estimates)

- Paper example: **72 % longer print** than the same part with supports, mostly from 2 mm/s. **39 % less material** ([Voxelmatters](https://www.voxelmatters.com/wave-based-toolpaths-enable-support-free-horizontal-overhangs-in-extrusion-3d-printing/)).
- Sag vs arc paths on the hardest sample: standard deviation of surface deviation **down 49 to 66 %**, maximum sag **down 30 to 48 %**. Wave samples had no coverage gaps, arc samples did (same source). Absolute sag values (mm) are **not published in the press**. They are in the paper and the dataset's deviation CSVs.
- Dimensional deviation "comparable to conventionally supported parts" and "some thermal warping near overhang edges" ([3Dnatives](https://www.3dnatives.com/en/support-free-3d-printing-research-15062026/)).
- **Our estimate** of time: a 20 × 20 mm floor is 400 mm². At 0.35 mm spacing that is about 1 140 mm of path. At 2 mm/s that is about 570 s, roughly **9.5 min per wave layer**. The volume rate is only 0.3 mm³/s, far below the 12 mm³/s PLA limit, so speed is set by cooling, not flow.

### 3.5 Where it works and where it fails

Works (sources: fork docs, gallery, Hackaday):
- Small and medium unsupported regions, up to 90° (horizontal).
- Corners and holes (the wavefront diffracts round them).
- Gentle overhangs, where waves cover only the lip.
- Stacked wave floors, as in the Benchy.

Fails or is limited:
- **Large spans.** Above "a few cm" the fork advises normal supports. Warping grows with span ([LIMITATIONS.md](https://raw.githubusercontent.com/dennisklappe/OrcaSlicer-WaveOverhangs/main/docs/LIMITATIONS.md)). Three causes are named: thermal contraction gradient, shape-memory relaxation when a later layer reheats the beads, and nozzle pressure pushing the first tracks down so later tracks sit higher. The first 1 to 3 layers above the wave floor do most of the pulling.
- **Thin, short overhangs** (gallery #233) print poorly.
- **Materials.** PLA only in practice. PETG, ABS and PC are "likely to fail". The paper tested PLA only and says limits across materials are untested.
- **Hackaday 2026-08-16:** works well "only for very simple cases". This is the article's view, not data.
- Alpha status. Most of ~40 settings are untested together. No presets.
- Not covered anywhere I found: printing wave floors on a sloped layer, and a wave region directly beside a tall wall of the same layer (nozzle body). Both matter to us.

## 4. Arc overhangs (the predecessor)

- Steven McCulloch, Python, GPL-3.0, 483 stars, last update noted February 2023 (author stopped development because the community took over). [repo](https://github.com/stmcculloch/arc-overhang). The README's licence statement was read from a fetched summary, so check the LICENSE file before relying on it.
- **Algorithm:**
  1. Pick the longest supported edge.
  2. Draw the largest arc whose centre lies on that edge and that stays inside the polygon.
  3. Recurse: arcs on arcs, until an arc is below half a line width.
  4. Depth-first recursion (the author suggests breadth-first would be more reliable).
- **Results.** CNC Kitchen printed PLA on a Voron: arcs stay "almost perfectly level". The bottom surface is not smooth. Warping appears after the upper layers cool. Speed had to drop to 2 to 5 mm/s. It was a proof of concept with hand-pasted G-code.
- **Forks.** Nicolai Wachenschwan's PrusaSlicer post-processing version, and [Kelsch's Orca port](https://github.com/Kelsch/arc-overhang-orcaslicer-integration) (a post-processing script that replaces "Bridge Infill" regions with arcs; licence not stated in what I could read, **unverified**). That README reports arcs are "extruded thick, adding roughly 0.1 to 0.5 mm to layer height", warping above, bending of long overhangs, and no z-hop.

### Arc vs wave

| Aspect | Arc | Wave |
|---|---|---|
| Construction | Circles centred on the supported edge, recursive | Offsets of the whole region, one front at a time |
| Complex shapes | Needs branching and corner handling; gaps | Handles corners and holes by construction; no gaps in the paper's samples |
| Surface | A dimple at each arc centre (Hackaday) | Smoother; fronts are continuous |
| Speed | 2 to 5 mm/s | 2 mm/s (conservative; upper limit not characterised) |
| Sag (paper) | baseline | 30 to 48 % lower maximum sag |
| Implementation | Python, shapely, post-processing | In-slicer (C++), offset based |
| Licence of reference code | GPL-3.0 | AGPL-3.0 |

Both have the same weakness: the bead is laid in air and needs the neighbour ring to hold it, so cooling and speed set the limit.

## 5. Related approaches

| Approach | What it does | Relevance |
|---|---|---|
| **PrusaSlicer 2.6 "Extra perimeters on overhangs" (experimental)** | Finds overhang areas that bridges cannot be anchored to and fills them with extra perimeter paths anchored to the previous perimeter ([2.6 alpha2 announcement](https://forum.prusa3d.com/forum/prusaslicer/prusaslicer-2-6-0-alpha2-is-out), search summary) | A cheap "perimeter ladder" version of the same idea. The Prusa wave fork replaces it |
| **PrusaSlicer 2.6 dynamic overhang speed** | Speed from how much a bead overlaps the lower layer. Four control points (overlap % to speed), linear interpolation, plus fan curves ([release post](https://blog.prusa3d.com/prusaslicer-2-6-is-here-organic-supports-text-embossing-new-cut-tool-and-more_79322/)) | A good model for our own per-vertex "overlap with the layer below" attribute. Also used for walls on gentle overhangs |
| **Orca "Detect overhang wall"** | Overhang as % of line width, speed changes, 100 % overhang uses bridge settings. Also "reverse on even" and "extra perimeters on overhangs" ([wiki](https://www.orcaslicer.com/wiki/print_settings/quality/quality_settings_overhangs)) | Same family. Wave overhangs plug into this detection |
| **Orca "Make overhang printable"** | Changes the **geometry**: adds conical material under overhangs steeper than a max angle (45 to 60° suggested; 90° = off, 0° = all conical) ([wiki](https://www.orcaslicer.com/wiki/print_settings/quality/quality_settings_overhangs)) | Not a toolpath method, since it adds material. Could be offered as a separate geometry option |
| **Conical slicing** (RotBot and others) | Tilts layers into cones so overhangs become printable, needs nozzle clearance or extra axes ([CNC Kitchen](https://www.cnckitchen.com/blog/arc-overhangs-a-new-way-of-printing-without-supports)). ArcLayer's conical mode quotes 55 to 60° overhangs ([repo](https://github.com/giwrgosgeo97/arclayer); see [nonplanar-prior-art.md](nonplanar-prior-art.md)) | Directly relevant, because it is a field choice. A conical field makes a 60° overhang printable. Waves handle what remains. They are complementary |
| **Hornus et al.** (self-supporting cavity carving), QuickCurve slope sweep | Slope-limit sweep so surfaces are self-supporting | Already in our reading list ([nonplanar-prior-art.md](nonplanar-prior-art.md)) |
| **2026: "Automated topography slicing for support-free 3-axis FDM"** | Deform / inverse-map G-code pipeline; overhang angles "approaching 90°" without supports and without extra axes ([Springer](https://link.springer.com/article/10.1007/s00170-026-18768-1), search summary only; the page needs a login redirect and the preprint on [Research Square](https://www.researchsquare.com/article/rs-9354022/v1) returned only section titles) | **Unverified.** Closest published non-planar answer to our goal. Worth the owner reading the abstract |
| **2026: "High-quality support-free printing of overhanging structures based on continuous layer-height variation within the same layer in FDM"** | Self-supporting inclined surfaces on a 3-axis machine through variable layer height inside one layer ([ScienceDirect S2950431725001030](https://www.sciencedirect.com/science/article/pii/S2950431725001030), 403, search summary only) | **Unverified.** Same idea as our per-vertex `height` field |
| Non-planar construction printing | Cementitious material reached 70° unsupported against a 45° planar limit (search summary of a ResearchGate paper) | **Unverified.** Different material, shows the trend |
| Support generation for curved layers (Zhang et al., arXiv 2302.05510, 2023) | Skeleton-based support as an implicit solid; support-free when the print direction is inside the cone defined by the normal and the self-supporting angle ([arXiv](https://arxiv.org/abs/2302.05510)) | Multi-axis, robot arm. The "cone around the normal" criterion generalises our "overhang relative to the layer" question |

No other wave-like supportless toolpath method turned up for 2024 to 2026 beyond the above. Searches were limited and web-search summaries were used for several items, so coverage is not exhaustive.

## 6. Fit with Anticline

### 6.1 Detection on iso-surface layers

Our layers are height functions z = S_k(x, y) (PLAN §2). Each layer's printed footprint is the part's cross-section with S_k, projected onto XY. That makes the planar test work unchanged:

```
unsupported_k  =  footprint_k  −  offset(footprint_{k-1}, reach_k)
```

- **Which angle?** Gravity. Sag and drooping are vertical, and the nozzle works in Z. With slopes limited to 11.5° (the measured cone), the layer normal and gravity differ by less than 11.5°. The XY footprint difference is the right definition. A surface that is horizontal in the world is simply the case where footprints do not overlap at all.
- **Reach per layer.** The usual rule is: if the lateral step between layers is less than t·cot(θ) with t the local layer thickness, the overhang is supported by the layer below. With θ = 45° that is `reach = t(x,y)`. Use the local t from the field (it varies, t_min ≤ t ≤ h). Because layers are not flat, take `reach` as a spatial field, or use its minimum, which is the conservative choice (**our assumption**).
- **A small slope correction.** For slopes up to 11.5°, arc length along the surface differs from XY distance by less than 2 % (cos 11.5° = 0.98). Ignore it in v1.
- **What "supported" means.** The lower footprint includes earlier wave floors (a floor that has just been printed supports the next layer).
- **Detect on the field, not the mesh.** `model.overhangs` (45° rule on triangles) stays useful for warnings and the UI overlay. The slicer decision should use footprints, as above. It matches what the planner already does for top, bottom and bridge classification (`slicing/planner.py:_classify`).

### 6.2 Where the paths go

Toolpath IR (PLAN §4.3, `toolpath/ir.py`): a wave front is an open polyline. Per vertex:

| Field | Value for waves |
|---|---|
| `pos` | (x, y, S_k(x, y)), subdivided to the usual chordal tolerance. Z follows the layer surface across the air gap too (the field is defined over the whole XY domain; check that `slicing/extension.py` covers areas outside the lower footprint) |
| `width` | bead diameter d = 0.44 mm (from 0.15 mm³/mm) |
| `height` | **also d.** Using the stadium formula `h(w − h(1 − π/4))` with h = w gives `π/4·d²`, the round-bead area. So the existing flow code `toolpath/flow.py` needs no change |
| `feed` | 2 mm/s (setting) |
| `feature` | **new enum member** `WAVE_OVERHANG` (append only: IR values are frozen; `BRIDGE = 7` is the last used) |
| `region_id` | one id per connected wave region, so the post-processor can add dwell, retract and fan commands per region |

Planner (`slicing/planner.py`): the per-island pipeline is walls → shell regions (`solid, top, bottom, bridge` from `_classify`) → fills (`_fills`). Add an `overhang` region set to `_classify` and a new step before `_fills`:

1. Walls stay as they are: the existing wall loops follow the outline of the footprint, as in the fork.
2. Subtract the wave region from the infill and bridge regions, so waves replace bridges and sparse fill there.
3. Generate fronts into the wave region (section 7).
4. Above the wave region, mark the next N layers (default 2) as solid skin via the same mechanism as bottom shells, so the first layers over air are solid.

Two things differ from the flat case:
- **Fan.** The IR has no fan field. Add per-feature fan overrides in the post-processor (as `post/bambu.py` already does for feeds), not in the IR.
- **Retractions.** Hundreds of short open lines need a retraction rule (retract only if the connecting travel exceeds a limit). Zigzag and Smart patterns connect fronts to reduce this.

### 6.3 What changes on a curved layer

- Fronts are computed in XY and lifted to S_k, so the geometry code is the flat-layer code. The lift is the same as for walls.
- Ring spacing is measured in XY. It is smaller along the surface by under 2 %. No change.
- The bead is round and hangs below the layer's nominal bottom. The Kelsch README says arcs add 0.1 to 0.5 mm (**secondhand**). We must decide where the wave floor sits relative to S_k and S_{k−1}: the round bead (d ≈ 0.44 mm) is thicker than a 0.2 mm layer, so the layer above it must lift. A rule: place the wave bead centre at S_k − t/2, as for a normal bead, and let the floor layers above compensate. This needs a print test. **Highest-risk geometric question.**
- In the air region the local thickness t(x, y) from the field has no material below it. Only the vertical position matters.
- A downhill slope in the growth direction helps (the front moves to lower Z, so it is a milder overhang than gravity suggests). Uphill hurts: the nozzle's flat tip can drag over the last ring (nozzle smear estimate in PLAN §2.1: 10 to 15° is the limit for good top skins). Within 11.5° this is probably fine. It is not verified.

### 6.4 Collision gate and travel

- **Cone clearance gate** (`sim/collision.py`, 12° relief, 11.5° layer-slope limit): wave rings are printed at z = S_k like any extrusion, so the same check applies. Two new cases: (1) the nozzle works in air next to already-printed higher material of the **same** layer (walls). The gate only checks earlier layers, which is the planar convention. Probably fine. (2) Later layers above the wave floor are checked against the deposited heightfield, so `sim/heightfield.py:deposit` must deposit wave beads with their true thickness (d, not t).
- **Travel** (`slicing/planner.py:_travel`): lifts to the deposition heightfield maximum plus a clearance. Fresh wave beads are fragile and lie 0.2 to 0.4 mm lower than they would otherwise. Rule for v1: never travel across a wave region at low height. Lift to the maximum (existing rule) or keep travel inside the supported area. Wave-to-wave connections with the zigzag pattern avoid travel altogether.
- **Cooling-time aware ordering.** The nozzle should leave a wave region as soon as the last ring is laid and print something else (a distant island), or dwell. The IR is one ordered sequence, so ordering by region is possible, but v1 should start with an explicit dwell.

### 6.5 Minimal first version (proposal)

Print one horizontal wave floor on flat layers first. Planar is a special case of the field, so this isolates the toolpath problem from the non-planar one.

1. Detection by footprint difference (6.1), `reach = t`.
2. Fronts by repeated offset with the cover and trim rules (3.2 steps 2 to 5), one pattern (Monotonic or ZigZag), no corner reinforcement.
3. New `Feature.WAVE_OVERHANG`, width = height = d, feed 2 mm/s, fan 100 % per feature in `post/bambu.py`.
4. Two solid floor layers.
5. Test on a simple tab (a 10 × 10 × 2 mm cantilever from a pillar), then the Benchy file.
6. Then repeat on a sloped layer (the 5° roof piece).

The wave tests should come before any spike on arcs. Arcs add nothing the wave method lacks, and need recursion and branching code.

### 6.6 Risks to spike first (in order)

1. **Print success on the A1 mini.** PLA, 100 % fan, 2 mm/s, 0.35 mm spacing. The A1 mini fan duct strength is unknown (**unverified**). Use the dataset's A1 mini G-code as a baseline.
2. **Bead height and the floor Z offset** (6.3).
3. **Warping on spans above a few cm.** Needs a size limit (default: fall back to a warning and a normal bridge when the region is wider than a threshold) and the "first 1 to 3 layers above" slow-down rule.
4. **Thin or short overhangs** (the #233 failure): need a minimum area and width rule.
5. **Sloped layers** (6.3).
6. **Retraction and stringing** between hundreds of lines. The preview and estimate must handle many short moves (`estimate_print`).
7. **Collision** between the nozzle cone and walls beside the wave region (6.4).

## 7. Sketch of the front generator (our own design)

Inputs: wave region W (polygons), supported region P (lower footprint, polygons), spacing s, line width d, trim distance d/2.

```
cover   = W
trim    = offset(cover, -d/2)
current = offset(P, +seed) ∩ cover            # the seed band
fronts  = []
loop:
    next = offset(current, +s) ∩ cover
    if next empty or area(next) − area(current) < min_new_area: break
    fronts.append(boundary(next) ∩ trim)        # open polylines, clipped
    current = next
```

- Needs only polygon offset, intersection and boundary extraction. `manifold3d.CrossSection` (Clipper2) provides these and is in the stack.
- Cost is tiny: a 20 mm span has about 57 rings.
- Ordering and joining (monotonic: always from the supported side, one direction per ring) is a separate small problem.
- Open question on the maths: the paper's exact rule for the seed band and for how the first ring is anchored to the supported edge. The fork's doc does not give `seed_expansion`. The Mendeley Grasshopper script and CC BY dataset can settle this.

## 8. Supports (brief)

Owner order: normal supports, then tree supports, then "thin-wall" supports (separate ADR, later release).

### 8.1 What exists

| | Normal (grid / snug / "normal") | Tree / organic |
|---|---|---|
| Idea | Extrude the overhang footprint straight down to the bed (or the part) | Branches grow from the overhang points toward the bed and merge |
| Cura | Normal and tree, tree since 2018 (search summary, low confidence) | Tree supports in CuraEngine |
| PrusaSlicer 2.6 | Grid, snug | "Organic supports": circular branches, minimal contact, optional double walls. Credited to Thomas Rahm's improved Cura tree supports ([release post](https://blog.prusa3d.com/prusaslicer-2-6-is-here-organic-supports-text-embossing-new-cut-tool-and-more_79322/)) |
| Orca / Bambu | Normal (auto), snug | Tree Organic (default), Tree Slim, Tree Strong, **Tree Hybrid** (tree branches plus normal support under large flat areas; Bambu chooses automatically) (search summaries: [Polyfab3D](https://www.polyfab3d.fr/ressources/?p=14166), [Bambu forum](https://forum.bambulab.com/t/bambu-studio-tree-support/16849)) |

Overhang threshold convention differs: Bambu, Orca and Prusa measure from horizontal, Cura from vertical (search summary).

### 8.2 What is hard with non-planar layers

1. **Support is a volume under the part's underside.** If layers are iso-surfaces of L, support layers should be the same iso-surfaces (one field for part and support) so the interface layers follow the part's underside. This is natural for a blended field where the underside is an anchor. It is wrong for a flat field with a curved underside, where the interface layers would be cut obliquely by the part.
2. **Z gap and XY gap** are defined in world units but our layers are not horizontal. The vertical gap Δz is the IR's `height` convention, so a vertical gap (e.g. 0.2 mm) is consistent. The XY gap is still world-space.
3. **Tree-branch slope** is a per-layer XY step in the planar algorithms (Δxy ≤ t·tan θ_branch). With variable t(x, y) the limit varies across the layer. Tree algorithms work on a stack of 2D regions per layer, which is still what we have, so they port in principle. They need the per-layer thickness field instead of a constant. **Our assumption**, not tested.
4. **Collision.** Support columns are part of the deposition heightfield H. The 12° cone clearance and the slope limit must hold around them, and branch slopes must leave nozzle clearance for later layers.
5. **Interaction with waves.** The Orca fork already puts supports only "where waves cannot cover". For Anticline this means a coverage test (span limit, section 6.6) before any support is placed. Waves can also grow from a support's top (see 8.3).
6. **Removal.** Support-contact surfaces on a curved underside are curved too.

### 8.3 Pointers for the thin-wall support ADR (input only)

- Idea: support walls about 2/3 of the nozzle diameter wide (about 0.27 mm for a 0.4 nozzle, **our arithmetic**), topped by wave overhangs growing outward, so the interface stays small and the part sits on thin walls like hand-designed CAD supports.
- Prior art found: nothing that matches directly. Orca "Tree Slim" and Prusa organic supports use thin circular branches. Prusa adds double walls to trees where needed. A 2023 arXiv paper builds supports from a skeleton as an implicit solid, which suggests the same idea for thin walls ([Zhang et al.](https://arxiv.org/abs/2302.05510)). No source I read describes sub-nozzle-width support walls. A search for "thin wall support" returned no slicer feature (search summary).
- From memory, not read this session (**unverified**): Vanek et al. "Clever Support" (2014), Dumas et al. "Bridging the Gap" (scaffolds, 2014), Schmidt and Umetani "Branching Support Structures" (2014). Worth checking before the ADR.
- Constraint from this research: a 0.27 mm wall is narrower than the 0.4 mm nozzle line width. A line below the nozzle width needs reduced flow and probably a narrower bead height-to-width ratio (our `width` attribute can express it). The wave overhang growing outward from the wall top is the same front generator with a very thin seed band. So waves should be built first and made reusable for supports.

## 9. Licences

| Project | Licence | Read and reimplement | Port code |
|---|---|---|---|
| Wave paper (Andersons, Sanchez, Vaneker) | Journal copyright (open-access status **unverified**); data CC BY 4.0 | **Yes.** Ideas and algorithms are not copyrightable. Cite the paper. Patents: **not searched** | n/a |
| Mendeley dataset | CC BY 4.0 | Yes, with attribution (file names, G-code, scans) | Not code. Cite if we ship any of it |
| Orca WaveOverhangs fork | AGPL-3.0 (README) | Yes | Possible, but would need a `THIRD_PARTY.md` entry in the same commit. AGPL-3.0 into a project licensed AGPL-3.0-or-later is allowed. Whether Orca files say "or later" is **unverified**. The combined work would then be effectively AGPL-3.0 |
| McCulloch PrusaSlicer-WaveOverhangs | AGPL-3.0 (LICENSE file seen) | Yes | Same as above |
| McCulloch arc-overhang | GPL-3.0 (README, fetched summary) | Yes | Possible with logging. GPLv3 into AGPLv3 is allowed (GPL §13), as noted in [nonplanar-prior-art.md](nonplanar-prior-art.md) |
| Kelsch Orca arc integration | Not stated in what I read | Yes (read ideas) | **No**, until the licence is known |
| PrusaSlicer, OrcaSlicer, Bambu Studio, Cura tree supports | AGPL-3.0 (Prusa, Orca, Bambu confirmed in search summaries; CuraEngine **unverified**) | Yes | Possible with logging. Tree support code is large and tied to libslic3r types, so an original implementation is more practical |
| 2026 non-planar papers | Not read | Read abstract; method by reimplementation | n/a |

**Recommendation on licences:** reimplement. The wavefront is a short, standard offset loop. Nothing needs to be copied. Writing it from the description in the fork's `docs/ALGORITHMS.md` and the paper means no `THIRD_PARTY.md` entry for the wave generator. If we port the fork's pattern-ordering code later, log it. I did not copy any code into the repo.

## 10. Recommendation

1. **Build wave overhangs first, on flat layers, as the base feature, then on curved layers.** Everything reduces to polygon offsets, a new feature type and post-processor commands. Detection by footprint difference works unchanged on iso-surface layers.
2. **Skip arc overhangs.** Waves are better on the same measures (coverage, sag, complex shapes), and code for arcs would be extra.
3. **Read the paper and the Mendeley data before coding.** Get exact values: seed band, how the first ring anchors, bead height, sag in mm, fan and temperature on an A1 mini. Use the dataset's A1 mini G-code as a calibration baseline (CC BY 4.0, cite it).
4. **Do two print spikes before the full feature.** (a) A flat cantilever with hand-written wave G-code at 2 mm/s, 100 % fan, to check the A1 mini can do it. (b) The same on the 5° sloped layer, to check 6.3.
5. **Keep supports separate and later.** Make the front generator reusable, since thin-wall supports need it. Decide support layers = same field before the support ADR.
6. **Offer "conical field / max overhang angle"** as a separate, later option. It trades geometry for printability, so it complements waves.

## 11. Open decisions for the owner

1. **Scope of v1:** flat layers only (proposed), or flat plus the sloped layer from the start?
2. **Span limit:** what to do for regions wider than a few cm. Warn only, fall back to the existing bridge, or refuse?
3. **Bead height model:** round bead (height = width = 0.44 mm, proposed) or the squashed bead plus an offset? Needs a test print to decide.
4. **Patterns:** start with one (Monotonic or ZigZag, proposed) or all three?
5. **Fan and dwell** as per-feature post-processor settings (proposed), or add `fan` to the IR (breaks the frozen format)?
6. **Test prints:** approve the two spikes in section 10.4, and the use of the Benchy file as the first full test. It is not watertight, so also decide how to repair it on import.
7. **Reading access:** the paper and the two 2026 non-planar papers are behind paywalls or 403s. Can the owner download them (the Mendeley data is open)?
8. **Licence of any ported code:** confirm the policy "reimplement, log anything ported" for the AGPL forks.
9. **Order:** supports (normal, then tree) after waves, and the thin-wall ADR after both (as requested), or should the thin-wall ADR be drafted earlier since it shares the front generator?
10. **Material scope:** PLA only (as the sources), or allow other filaments with a warning?

## Sources

- Wave overhangs: [waveoverhangs.com](https://waveoverhangs.com/) · [gallery #233](https://waveoverhangs.com/gallery/233) · [OrcaSlicer-WaveOverhangs](https://github.com/dennisklappe/OrcaSlicer-WaveOverhangs) (docs: [ALGORITHMS](https://raw.githubusercontent.com/dennisklappe/OrcaSlicer-WaveOverhangs/main/docs/ALGORITHMS.md), [LIMITATIONS](https://raw.githubusercontent.com/dennisklappe/OrcaSlicer-WaveOverhangs/main/docs/LIMITATIONS.md), [SETTINGS](https://raw.githubusercontent.com/dennisklappe/OrcaSlicer-WaveOverhangs/main/docs/WAVE_OVERHANG_SETTINGS.md)) · [PrusaSlicer-WaveOverhangs](https://github.com/stmcculloch/PrusaSlicer-WaveOverhangs) · [Mendeley data](https://data.mendeley.com/datasets/xhw8xkjyc2/2) · [3Dnatives](https://www.3dnatives.com/en/support-free-3d-printing-research-15062026/) · [Voxelmatters](https://www.voxelmatters.com/wave-based-toolpaths-enable-support-free-horizontal-overhangs-in-extrusion-3d-printing/) · Hackaday ([2026-04-28](https://hackaday.com/2026/04/28/new-slicer-enables-horizontal-overhangs-without-support/), [2026-08-16](https://hackaday.com/2026/08/16/more-on-wave-overhangs-for-3d-printing/)). Paper (not readable): [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S277236902600040X), SSRN 10.2139/ssrn.6640458.
- Arc overhangs: [stmcculloch/arc-overhang](https://github.com/stmcculloch/arc-overhang) · [CNC Kitchen](https://www.cnckitchen.com/blog/arc-overhangs-a-new-way-of-printing-without-supports) · [Kelsch Orca port](https://github.com/Kelsch/arc-overhang-orcaslicer-integration)
- Related: [Orca overhang wiki](https://www.orcaslicer.com/wiki/print_settings/quality/quality_settings_overhangs) · [PrusaSlicer 2.6 release](https://blog.prusa3d.com/prusaslicer-2-6-is-here-organic-supports-text-embossing-new-cut-tool-and-more_79322/) · [arXiv 2302.05510](https://arxiv.org/abs/2302.05510) · [Springer topography slicing](https://link.springer.com/article/10.1007/s00170-026-18768-1) · [ScienceDirect layer-height variation](https://www.sciencedirect.com/science/article/pii/S2950431725001030)
- Project docs: [PLAN.md](../PLAN.md) §2, §4.3, §4.4 · [nonplanar-prior-art.md](nonplanar-prior-art.md) · [slicer-architecture-reference.md](slicer-architecture-reference.md) §3.1, §4.1, §7

## 12. Corrections from the paper (2026-12-07)

The paper is now read (saved locally, gitignored). Where it disagrees with the summary above, the paper wins. Paper section numbers are given where known.

- The seed is user-supplied; the paper gives no automatic seed-band width or anchoring rule (corrects §3.2 step 2 and §7). The only offset it states is a 0.2 mm boundary offset, half the 0.35 mm track (paper §2.2).
- The bead is a teardrop with an equivalent area w*h*k = 0.35*0.4*1.05 = 0.147 mm², not a round 0.44 mm bead (corrects §6.2 and §6.5 item 3) (paper §2.3).
- Nozzle temperature is 200 °C, not 195 °C (corrects §3.3 and §6.5) (paper §3.1–3.2, Table A.3).
- The paper establishes no maximum span (corrects §3.5 and §6.6 item 3) (paper §5).
- The monolayer tests used a 0.4 mm layer height; bead height versus layer height for a 0.2 mm field is not addressed (corrects §6.3).
