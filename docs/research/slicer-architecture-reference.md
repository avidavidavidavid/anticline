# Slicer architecture reference (libslic3r, CuraEngine, viewers) and what transfers to a field-based slicer

Date: 2026-12-05. Purpose: inform S7 (planar toolpaths + IR), S8 (preview/simulation), S19 (walls/infill).

**Source conventions.** `PS` = `https://raw.githubusercontent.com/prusa3d/PrusaSlicer/version_2.8.1/src/libslic3r/` (tag 2.8.1). `OS` = `https://raw.githubusercontent.com/SoftFever/OrcaSlicer/main/src/`. `CE` = `https://raw.githubusercontent.com/Ultimaker/CuraEngine/5.7.0/src/`. `CURA` = `https://raw.githubusercontent.com/Ultimaker/Cura/main/plugins/SimulationView/`. All code was read through web fetch only. The fetch tool summarises pages, so quoted lines are as reported by it. Items marked **(unverified)** were not confirmed in a primary source. Branch `master`/`main` raw URLs for PrusaSlicer returned 404, so tag URLs are used.

---

## 1. Pipeline structure (brief)

### libslic3r (PrusaSlicer, Orca and Bambu Studio are forks)
Work is a chain of cached, invalidatable steps per `PrintObject`. Each has a `posXxx` flag and invalidating one invalidates everything after it. Source: `PS/PrintObject.cpp`.

```
posSlice            mesh -> per-layer ExPolygons ("slices"), per region (volume/modifier config)
posPerimeters       make_perimeters(): per layer, per region; extra perimeters decided by comparing layer i with i+1
posPrepareInfill    detect_surfaces_type()      -> label each slice area stTop / stBottom(Bridge) / stInternal
                    prepare_fill_surfaces()
                    discover_vertical_shells()  -> project top/bottom solid layers through the stack
                    process_external_surfaces() -> grow/trim top/bottom/bridge areas
                    discover_horizontal_shells(), bridge_over_infill(), combine_infill()
posInfill           Layer::make_fills() per layer: group by SurfaceFillParams, call Fill* factory
posSupportMaterial  support generation
--- then Print -> GCode (GCode.cpp): per layer, order islands/regions, emit extrusions + travels
```
Key data structures: `Layer` -> `LayerRegion` -> `Surface` (ExPolygon + type + bridge angle + thickness_layers); `ExtrusionEntityCollection` / `ExtrusionPath` (a polyline with one constant `mm3_per_mm`, width, height, role); `Flow` (width, height, spacing, nozzle). Everything is 2D integer-coordinate Clipper geometry per layer; Z exists only as the layer's `print_z`.

### CuraEngine
`FffPolygonGenerator::sliceModel()` (slice into layers, apply modifiers, build `SliceMeshStorage`) then `slices2polygons()` (walls -> skin/infill areas -> support -> adhesion -> derived infill), then `FffGcodeWriter` plans each layer with `LayerPlan` (path planner, combing, retraction) and `GCodeExport` writes G-code. Source: `CE/FffPolygonGenerator.cpp`. Same shape as libslic3r: per-layer 2D polygons, walls via Arachne, skin = outline minus neighbouring layers, then a per-layer planner.

**Transfer.** Both pipelines are "slice into 2D layers, then reason with neighbouring layers by 2D booleans". Our S7 can keep this shape, with each layer a clipped surface S_k(x,y) over an XY footprint. The footprint booleans stay 2D (manifold3d `CrossSection`), and z comes from the field when emitting vertices.

---

## 2. Flow and extrusion math

### 2.1 Bead cross-section (Slic3r flow model)
Source: `PS/Flow.cpp` (fetched via summary).

The bead is a **rectangle with semicircular ends** (stadium) of width `w` and height `h`. Source comment: `Rectangle with semicircles at the ends. ~ h (w - 0.215 h)`.

```
area      A = h*(w - h) + pi*(h/2)^2 = h*(w - h*(1 - pi/4))        # mm^3 per mm of travel  (mm3_per_mm)
spacing   s = w - h*(1 - pi/4)            # centre-to-centre distance of adjacent beads, so they overlap by the rounded ends
width     w = s + h*(1 - pi/4)            # inverse
(1 - pi/4) = 0.2146
```
`Flow::rounded_rectangle_extrusion_spacing` throws `FlowErrorNegativeSpacing` if `s <= 0`, and `mm3_per_mm` throws if `<= 0`. `with_spacing(new_s)` keeps the gap and sets `w += new_s - s`, throwing if `w < h`. Layers are filled by lines at spacing `s`, so `A = h*s` plus the rounded-end area is exactly conserved in the gap.

**Bridges.** Circle of diameter `w`: `A_bridge = pi/4 * w^2`. Spacing is `d + BRIDGE_EXTRA_SPACING` (constant value not seen, **unverified**). Issue #9007 (https://github.com/prusa3d/PrusaSlicer/issues/9007) says extrusions switch to the rounded model when height exceeds width (as reported by search summary only).

**Default width.** `auto_extrusion_width`: `nozzle_d` for support, support interface and top solid infill; `1.125*nozzle_d` for everything else. Percent widths resolve against layer height (`Flow::new_from_config_width`).

### 2.2 E per segment
**PrusaSlicer** (`PS/GCode.cpp` `_extrude`, `PS/Extruder.cpp` per Orca's copy at `OS/libslic3r/Extruder.cpp`, `GCodeWriter.cpp`):
```
e_per_mm3 = filament_flow_ratio / filament_crossection          # Extruder constructor
filament_crossection = pi * (filament_diameter/2)^2             # seen in GCode.cpp stats code
e_per_mm  = e_per_mm3 * path.mm3_per_mm                         # _extrude
dE        = e_per_mm * segment_length                           # then Extruder::extrude(dE): m_E += dE
```
In relative mode (M83) the E word is `dE` and the counter resets. In absolute mode `G92 E0` resets periodically. Retract is a negative E move, tracked as `m_retracted`. Unretract emits `m_retracted + restart_extra`.

**CuraEngine** (`CE/gcodeExport.cpp`, fetched via summary):
```
mm3ToE(v)  = v / filament_area            # volumetric flavours: v
new_e      = current_e + mm3ToE(extrusion_mm3_per_mm) * diff_length
extrusion_offset = speed * extrusion_mm3_per_mm * extrusion_offset_factor   # flow compensation, capped
```
Z-hop in both slicers moves only Z and never touches E.

**Observations that matter to us.**
1. Both treat a path as having **constant mm3/mm and length measured in the segment**. libslic3r splits paths whenever the cross-section changes (`ExtrusionPath` has one `mm3_per_mm`). We have per-vertex `width`/`height`, so use a per-segment mean (or a trapezoid average): `V_seg = L_3D * 0.5*(A_i + A_{i+1})`. Then `E = V_seg / filament_area * flow_ratio`.
2. libslic3r's segment length is 2D (XY). For us it must be the 3D length of the (subdivided) polyline. That is the "flow conservation" invariant in S7.

### 2.3 First layer, bridges, speed
- **First layer.** `speed = first_layer_speed` override in `_extrude`; separate first-layer height and width settings feed `Flow`. First layer also takes priority for acceleration. (PS/GCode.cpp via summary.)
- **Bridge.** `is_bridge = layer.id() > 0 && surface.is_bridge()`. Uses `layerm.bridging_flow()`, `bridge_speed`, `bridge_acceleration`, fan-on markers `_BRIDGE_FAN_START/END`. Bridge angle is stored per surface and sorted first (`PS/Fill/Fill.cpp`).
- **Volumetric speed limit.** `cap_speed`:
```
speed = min(speed, cap / mm3_per_mm)         # cap = general max_volumetric_speed and per-filament max
F     = speed * 60                            # mm/min
```
Also a global "auto speed": `volumetric_speed = min(mm3_per_mm over all paths) * max_print_speed`, capped by `max_volumetric_speed` (`PS/GCode.cpp`, `autospeed_volumetric_limit`).
- **Orca/Cura extra:** CuraEngine's flow compensation above. Pressure advance is out of scope for the IR.

**Transfer.** The IR stores `width`, `height`, `feed`. A per-vertex post-pass: `feed_i = min(feed_i, V_max / A_i)`. Because `height` varies in blend zones, the cap now varies along a path. Make the cap a post-processing pass over the IR (as libslic3r does at emit time), then derive time from the capped feed. The viewer's "flow" colouring is `feed * A` (Cura computes `width*thickness*feedrate`).

---

## 3. Perimeters

### 3.1 Classic offset perimeters (`PS/PerimeterGenerator.cpp`, `process_classic`)
```
ext_spacing, spacing  from Flow (section 2.1)
loop 0:   offset(region, -ext_width/2)                   # outer edge sits on the model surface
loop 1:   offset(loop0, -(ext_spacing2))  where ext_spacing2 = avg(ext_spacing, spacing)  # by distance rule  (i == 1)
loop i>1: offset(loop_{i-1}, -spacing)
infill boundary: offset(last loop, -(spacing/2)) (or ext_spacing/2 if only one loop), minus infill_overlap
```
- **Thin walls / gap fill.** Regions too thin for loops are found by `offset2` collapse and filled by medial-axis polylines (`min = 0.2*perimeter_width`, `max = 2*perimeter_spacing`). Gaps = `offset(last,-0.5d) - offset(loops, 0.5d+eps)`.
- **Extra perimeters (when "extra_perimeters" on).** Add a perimeter while at least 30% of the upper layer's loop length lies in the band `[inset t, inset t+1.5*spacing]` (`PrintObject::make_perimeters`).
- **Overhang perimeters.** Each loop is intersected with `offset(lower_slices, +nozzle_d/2)`. The inside part keeps normal flow and the outside part gets role `OverhangPerimeter` with its own mm3/mm (`traverse_loops_classic`). `generate_extra_perimeters_over_overhangs` adds anchored overhang loops.

### 3.2 Arachne (variable-width walls)
Paper: Kuipers, Doubrovski, Wu, Wang, "A Framework for Adaptive Width Control of Dense Contour-Parallel Toolpaths in Fused Deposition Modeling", Computer-Aided Design 128 (2020) 102907, https://repository.tudelft.nl/file/File_3bb5dd0f-a4c4-4c67-849f-e03b386cef81 (open access, CC BY 4.0). **The PDF could not be text-extracted in this session, so the method description below comes from the source code, not the paper text.** The core is a skeletal trapezoidation (a Voronoi/medial-axis structure of the polygon), local feature size `thickness = 2*distance_to_boundary` along the medial axis, a beading strategy that maps thickness to a bead count and widths, and transition regions between bead counts.

Pipeline (`PS/Arachne/WallToolPaths.cpp::generate`, mirrors CuraEngine):
```
clean outline (offset/simplify/fix self-intersections, remove colinear 0.005)
strategy = BeadingStrategyFactory::makeStrategy(optimal widths, wall_transition_length, transition_angle,
                                                min_bead_width, min_feature_size, wall_distribution_count)
SkeletalTrapezoidation(discretisation step 0.8 mm, transition filter deviation)  -> junction lines
stitch (distance = bead_width - 1 unit) -> ExtrusionLine {junctions with width, inset_idx, is_odd, is_closed}
removeSmallLines (odd open lines shorter than half min junction width), simplify, separateOutInnerContour
```
Bead distribution (`CE/BeadingStrategy/DistributedBeadingStrategy.cpp`, `BeadingStrategy.cpp`):
```
optimal_thickness(n)       = n * optimal_width
transition_thickness(n)    = n*W + thr * W      thr = split_middle_threshold if n odd else add_middle_threshold
optimal_bead_count(t)      = floor(t/W) + [ (t - floor(t/W)*W) >= W * (n odd ? split_thr : add_thr) ]
leftover  = thickness - n * W
width_i   = W + leftover * w_i / sum(w);  w_i = max(0, 1 - (i - (n-1)/2)^2 / (r-1)^2)   # r = wall_distribution_count (>=2)
n==2: two beads of thickness/2 ; n==1: one bead of width thickness
```
Output is variable width **per junction** (width interpolated along a bead). PrusaSlicer clips Arachne lines against lower slices for overhangs and interpolates the junction width (Z in the Clipper_Z) through the clip (`clip_extrusion` in PerimeterGenerator.cpp). That is a direct precedent for our per-vertex width.

### 3.3 Ordering and nesting
- Each wall carries `inset_idx` (0 = outermost). `Arachne::PerimeterOrder::ordered_perimeter_extrusions(perimeters, external_perimeters_first)` orders by nesting and inset index.
- Classic: contours are emitted with children before parent (inner first), holes with parent first. Reversal happens when `external_perimeters_first` or brim on the first layer. "Contours are CCW, holes CW" (comment in source).
- Default in all slicers is inner-before-outer (better outer surface quality). Outer-first helps overhangs and dimensional accuracy.

### 3.4 Seam placement
PrusaSlicer 2.8 module `GCode/SeamPlacer.cpp` plus `Seams/*` (`PS/GCode/SeamPlacer.cpp`, `PS/GCode/SeamAligned.cpp`). Strategies: nearest, aligned, rear, random (fixed seed). Aligned scoring (as reported):
```
candidate score = visibility(point, raycast, 30000 samples) + angle_modifier       # lower is better
angle_modifier: a = |angle|, theta = pi/2, w = convex (1.1) or concave (0.9) modifier
                a > theta: -w;   else  -( (a/theta)*w + ((theta-a)/theta)*(a/theta) )
point_value table (enforcer 9..7, common 6..4, blocker 3..1; embedded > common > overhang)
cross-layer continuity bonus: - continuity_modifier * (max_detour - dist_to_prev_seam) / max_detour   (continuity_modifier 2.0, max_detour 1.0)
```
Visibility raycasting over the mesh determines "hidden" concave corners. "Nearest" is resolved at G-code time from the last position. Staggered inner seams offset inner loops along the path. (Constants from `SeamPlacer.cpp`; the exact visibility formula lives in `Seams/` files not read.)

**Transfer / S7.** Start simple: S7 uses 1-2 classic perimeters via `CrossSection.offset(-w/2)` and `offset(-s)`; concavity-based seam scoring can come later. For S19, Arachne needs a segment Voronoi. `scipy.spatial.Voronoi` handles points only, so this is a real cost (see section 8).

---

## 4. Infill

### 4.1 Region classification (top/bottom/internal)
`PrintObject::detect_surfaces_type` (`PS/PrintObject.cpp`, summary):
```
top      = slices_k  -  slices_{k+1}              (opened by a small offset)         -> stTop        (no upper layer: all)
bottom   = slices_k  -  slices_{k-1}                                                 -> stBottomBridge (stBottom with soluble support)  (no lower layer: all)
top      = top - bottom
internal = slices_k  - (top U bottom)                                                -> stInternal
```
`discover_vertical_shells`:
```
for layer k, for i in k+1 .. k+top_solid_layers (or until top_solid_min_thickness):  shell U= top_surfaces_i ;  holes ∩= holes_i
for i in k-1 .. k-bottom_solid_layers:                                              shell U= bottom_surfaces_i
shell = (shell ∩ internal_fill_area) ∪ ...; regularize by open/close with radius ~ infill spacing; internal_solid = internal ∩ shell
```
The first solid layer over sparse infill is converted to bridge flow (`bridge_over_infill`). CuraEngine does the same with up-skin/down-skin as boolean differences with neighbouring layers (`SkinInfillAreaComputation`).

### 4.2 Pattern generation and clipping (`Layer::make_fills`, `PS/Fill/Fill.cpp`)
- Surfaces are grouped by `SurfaceFillParams` (density, pattern, flow role, bridge angle). Solid surfaces force density 100. Bridge surfaces are processed first and subtracted from the rest. Same-params areas are unioned (`union_safety_offset_ex`).
- Sparse infill spacing uses the flow at the **nominal object layer height, not the current layer's**, "so that internal infill will be aligned over all layers".
- Angle: `_infill_direction`: base angle, `+ _layer_angle(layer_id / thickness_layers)`, `+ 90 deg`; bridge surfaces override with their bridge angle. Pattern origin = object bbox centre, so sparse lines align across layers.
- Spacing: `line_spacing = spacing / density` (for sparse). Solid spacing adjusted so an integer number of lines fits: `n = floor((width-eps)/d); d' = (width-eps)/n`, capped at +20% (`_adjust_solid_spacing`).

### 4.3 Rectilinear (`PS/Fill/FillRectilinear.cpp`)
```
rotate region by -angle; offset to the infill boundary
lines x_i = x0 + i*line_spacing ; intersect each with the polygon edges (exact rationals), classify OUTER_LOW/INNER_LOW/...
infill segments = runs between INNER_LOW..INNER_HIGH on each line
connect neighbouring lines along the contour when the link is "valid" (shorter than link_max_length, anchor rules) -> long zig-zag polylines
```
Many connectors and monotonic ordering exist for top surfaces. A vectorised version: build line set as an array, `intersection` with the region via `CrossSection`/shapely `intersection` of a MultiLineString with the polygon (one call), then chain segments.

### 4.4 Gyroid (`PS/Fill/FillGyroid.cpp`)
Not a 3D iso-surface extraction. Per layer, it builds a family of 2D curves that are the cross-section of the gyroid at height z (closed form with `asin`, uses `z_sin`, `z_cos` per layer; picks the "vertical" parametrisation when `|z_sin| <= |z_cos|` for conditioning). One period is sampled adaptively until chord deviation `< tolerance`, tiled and shifted by pi in the other axis, rotated by infill angle, clipped with `intersection_pl`, fragments `< 0.8*spacing` dropped. Period scale: `scaleFactor = spacing / density`.

**Transfer.** Gyroid is a function of true (x,y,z). We can evaluate its level set on the **actual** layer surface z = S_k(x,y) so the pattern follows the non-planar geometry and stays continuous between layers. Sample the implicit `sin x cos y + sin y cos z + sin z cos x = 0` along per-layer lines, or use marching-squares on a grid in XY with z from the field (scipy/skimage not required, numpy contour code is short).

---

## 5. Path ordering, travel and retraction

### 5.1 Ordering (`PS/ShortestPath.cpp`)
Not plain nearest neighbour:
- `chain_segments_closest_point`: NN via KD-tree, fallback only.
- `chain_segments_greedy_constrained_reversals_` and `..2_`: multi-fragment greedy. Repeatedly add the shortest endpoint-to-endpoint link that does not create a bifurcation or loop (`EquivalentChains`), with a `flip_penalty` for reversing a chain. Loops are never reversed.
- `chain_polylines`: greedy then `improve_ordering_by_two_exchanges_with_segment_flipping` (up to `min(n,100)` iterations, double-cut reconnect with 64 flip combinations).
- `ExtrusionEntityCollection` with `no_sort` preserves order (used for perimeters nesting).

CuraEngine's `LayerPlan` orders by `PathOrderOptimizer` (closest-point with seam preferences, not read in detail, **unverified**).

**Transfer.** Implement NN with `scipy.spatial.cKDTree` (rebuilt per query batch) for S7, then greedy-fragment as an upgrade. Ordering operates on island/loop/line "items" with reversible flag and entry/exit points, which is independent of Z. But for non-planar, ordering across islands within one layer must still follow the layer sequence (we keep the layer index as the major key).

### 5.2 Avoiding crossings
- PrusaSlicer `GCode/AvoidCrossingPerimeters.cpp` (summary): boundary = `inner_offset(layer.lslices, 1.5*perimeter_spacing)` minus top surfaces (offset by half spacing). Straight travel if fully inside one boundary polygon. Otherwise find all intersections of the travel with the boundary (EdgeGrid, 1 mm cells), pair entry with farthest exit on the same polygon, **walk the shorter direction along the contour** (`get_shortest_direction`), offset path by epsilon inward, then `simplify_travel` greedy shortcut removal. Detour cap `avoid_crossing_perimeters_max_detour` (percent of direct length or absolute mm); exceeding it falls back to a straight line (and wipe/retract). No visibility graph.
- CuraEngine `pathPlanning/Comb.cpp`: two boundaries (`boundary_inside_optimal_`, `boundary_inside_minimum_`), move endpoints inside (`moveInside`), crossings for inter-part travel (`findCrossingInOrMid`, `findOutside`), `max_comb_distance_ignored` skips combing for short moves, failure returns false so the caller retracts.

### 5.3 Retraction, wipe, z-hop decisions
From `PS/GCode.cpp` (`travel_to`, `needs_retraction`, `retract_and_wipe`, `travel_to_first_position`):
```
if travel_length < retract_before_travel:                no retract
elif path stays inside perimeters (avoid-crossing / comb): no retract   (only retract when route leaves the part)
else: wipe (if enabled and a wipe path exists) then retract ; z-hop lift = retract_lift if retract_lift_below/above band allows
change_layer: retract if retract_layer_change
```
Lift is 0 outside the `[retract_lift_above, retract_lift_below]` band. Ramping/spiral/slope lifts (`travel_slope`, `travel_ramping_lift`, `travel_max_lift`) exist. CuraEngine: `writeZhopStart/End`, hop applied only to Z, ended before the next extrusion. Retract amount is `to_retract = max(0, length - retracted)`, so double retraction cannot happen.

**Transfer.** The IR already has `travel` as a feature. Retract/unretract/wipe become post-processor events inserted per travel (decision uses length and `inside-part` test), so retraction E stays out of the IR. See section 7 for z-hop.

---

## 6. G-code preview rendering

### 6.1 OrcaSlicer GCodeViewer
Current Orca main (`OS/slic3r/GUI/GCodeViewer.hpp`, `.cpp`) **no longer owns the toolpath buffers**. It converts the G-code result with `libvgcode::convert(...)`, calls `m_viewer.load(std::move(data))`, and wraps a `libvgcode::Viewer` for ranges (`get_gcode_view_full_range/enabled/visible()`, `get_gcode_vertex_at(id)`), with `SequentialView` holding only the tool marker and G-code text window. The older Slic3r `TBuffer/RenderPath/IBuffer` design (per-colour index ranges, `glMultiDrawElements`) is not in the current header (**unverified, from memory; not used here**).

libvgcode internals (read from PrusaSlicer 2.8.1 `src/libvgcode/src/ViewerImpl.cpp` and `ViewerImpl.hpp`; Orca's directory `OS/libvgcode/` has the same layout, not fully read):
- **CPU model:** `m_vertices` = array of `PathVertex` {position, type, role, layer_id, extruder_id, color_id, height, width, feedrate, actual_feedrate, fan_speed, temperature, times[], weight}. A parallel `m_vertices_colors`. A bitset `m_valid_lines_bitset`: bit i = "segment i -> i+1 is drawable" (false if next point identical, move type changes, or `Seam`).
- **GPU model: no per-segment geometry.** Vertex data packed into **texture buffers**:
  - `positions`: RGBA32F per vertex (xyz + pad). Extrusion points shifted down by `0.5*height`. Padding because "some drivers don't handle GL_RGB32F texture buffers".
  - `heights_widths_angles`: RGBA32F (h, w, yaw angle from `atan2` of previous/current directions).
  - `colors`: R32F with RGB packed as `r<<16 | g<<8 | b`.
  - `enabled_segments`: R32UI list of vertex indices to draw.
  - GLES fallback: same arrays split across 2D textures.
- **Draw:** one **instanced** draw of a small segment template (`m_segment_template.render(m_enabled_segments_count)`). The vertex shader uses the instance id to look up the vertex index in `segment_index_tex`, `texelFetch`es the segment's two end vertices, and expands the template box into a beam. Options (travel markers, retractions, seams) use a second instanced pass. (Shader source not fetched; **unverified**, inferred from uniforms: `view`, `projection`, `camera position`, positions/hwa/colors/segment-index samplers.)
- **Slider = vertex-index range.** `m_view_range` holds `full`, `enabled`, `visible`. Layers slider sets `full/enabled` (layer range -> vertex range). The move slider sets `visible` via `set_view_visible_range(min,max)`. `update_enabled_entities()` rebuilds the list of enabled instances for `[visible0, visible1)` filtered by role/option visibility, uploaded to the `enabled_segments` buffer. If the end vertex is an option it extends by 1 so the option shows at the tool position. `top_layer_only_view_range` and `color_top_layer_only` grey out everything except the top layer (`DUMMY_COLOR`).
- **Colours:** `get_vertex_color()` per `view_type` (role, speed, height, width, fan, temperature, volumetric rate, tool, color print) with `ColorRange` palettes, recomputed only when view type/ranges change.
- **Direction/yaw only:** the stored angle is the in-plane yaw between consecutive segments, which implies a flat layer assumption for joins (**inference, unverified**).

### 6.2 Cura SimulationView (Python + Uranium + GLSL)
Files: `plugins/SimulationView/` = `SimulationView.py`, `SimulationPass.py`, `layers3d.shader`, `layers.shader`, `simulationview_composite.shader`, QML sliders (listing: https://github.com/Ultimaker/Cura/tree/main/plugins/SimulationView).
- **Data layout:** `LayerDataBuilder` mesh built in the backend (per layer: polygons with `lineLengths`, `lineFeedrates`, `lineWidths`, `lineThicknesses`, `types`). Per-vertex attributes: `a_vertex`, `a_normal`, `a_color` (line type), `a_material_color`, `a_line_dim` (x=width, y=thickness), `a_extruder`, `a_feedrate`, `a_line_type`, `a_prev_line_type`.
- **Shaders (`layers3d.shader`):** GLSL 4.10. Vertex shader shifts `y -= thickness/2`, picks the colour by `u_layer_view_type` (0 material, 1 line type, 2 speed, 3 thickness, 4 width, 5 flow = `width*thickness*feedrate`, each normalised by `u_min/max_*` uniforms). **Geometry shader** turns each `lines` primitive into a 4-sided tube (`triangle_strip`, `max_vertices = 40`) sized `width/2 + 0.01` by thickness, a flat ribbon for travels, plus start-marker cubes. It `return`s without emitting for hidden extruder/travel/skin/infill types or zero-length segments, so filtering costs no CPU rebuild. Fragment shader: ambient + Lambert only.
- **Slider semantics:** layer slider and path slider. `SimulationPass.render` uses `getElementCounts()` to compute index ranges: `start` = vertices of layers below min layer, `end` = vertices below current layer, `current_layer_end = end + int(path)*2`. It draws up to three batches: all layers below (lines), the current layer (range to the current path), and one partial segment via uniforms `u_last_vertex / u_next_vertex / u_last_line_ratio` (vertex shader moves `next` toward `last` by the ratio). A "shadow" shader variant dims lower layers while stepping the path.
- **Time:** `cumulative_line_duration` per layer = length/feedrate (0.1 fallback) / `SIMULATION_FACTOR=2`. `setTime` binary-searches it and calls `setPath(i + fraction)`.
- **Performance tricks:** event-driven recalculation (not per frame); caches keyed by layer id; **compatibility mode** (old GL) builds one merged mesh of only the top N layers (default 5) with brightness fade `(2 - i/solid_layers)/2`, via a cancellable `Job`; limits are recomputed only for visible line types.
- **License:** Cura is LGPL-3.0 and CuraEngine AGPL-3.0 (**from memory, verify at the repos before any copy**).

### 6.3 Implications for pygfx (S8)
1. **Sequence-indexed ranges, not layers.** libvgcode's design (vertex index range + bit per valid segment) matches ADR-0005. Cura's `layer -> element counts -> start/end` indexing is what to avoid.
2. **Do not generate one mesh per segment.** Either (a) one instanced draw of a unit box with per-instance attributes (p0, p1, w, h, colour, seq) in storage buffers or (b) Cura-style expansion in a geometry shader, which WGSL/pygfx lacks. (a) is the fit. 2 M segments x (2 vec4 + 1 vec4 + colour) ~ 100 MB float32 is acceptable. Reduce with float16/packed colour.
3. **Playhead = uniform.** Discard instances with `seq > playhead` in the vertex stage (collapse to degenerate) and draw the partial segment by interpolating `p1`, as `u_last_line_ratio` does. This gives instant scrubbing without rebuilds (matches PLAN §4.4). Rebuilding an index list on every slider change (libvgcode `update_enabled_entities`) is the fallback when filtering by feature/role.
4. **Colour mode** = a per-instance scalar + palette uniform, with ranges (min/max) computed once per mode and per visible subset (as Cura does).
5. **Orientation for non-planar:** build the beam frame from the **3D tangent** and a "up" reference (surface normal or tool axis), not a yaw angle. Segment joins at kinks need either a miter or end caps/overlap (Cura uses pointed ends).
6. Geometry convention: extrusion centre sits `0.5*height` **below** the stored z (both viewers do this). For us decide whether IR `pos` is the nozzle tip (top of bead) and mirror that offset along the surface normal.

---

## 7. What breaks for non-planar layers (and what we do)

| Area | Flat-layer assumption in the references | Field-based design |
|---|---|---|
| Layer geometry | Slice polygons at constant z; booleans between neighbouring layers are exact because layers share a plane | Footprint of layer k in XY (clip of S_k to the body). Booleans stay 2D XY; Z attached afterward. Footprints are valid to compare only because every S_k is a height function (ADR-0005). |
| Offsets / spacing | `spacing = w - h(1-pi/4)` applied to 2D offsets | Lateral distances measured along the **surface**, not XY. On slope angle theta in direction d, XY distance in the gradient direction is `s_xy = s / sqrt(1+tan^2 theta)` shorter than surface distance, so a 2D XY offset overfills uphill. Compensate by anisotropic scaling or accept the error up to a slope bound (0.02 mm chordal tolerance already in PLAN §4.3). |
| `mm3_per_mm` | constant per path; length = XY length | per-vertex `A_i = h_i*(w_i - h_i*(1 - pi/4))`; length = 3D; see section 2.2. **Define `height` = thickness along surface normal or along z?** If vertical (field spacing), true thickness is `h*cos(theta)`; pick one and test with the S7 invariant. |
| Layer thickness | one h per layer; first-layer special case | h varies per vertex = `S_{k+1}-S_k` (z-difference) so flow varies along the path; the volumetric speed cap (section 2.3) must be per-vertex. |
| Top/bottom shells | `top_solid_layers` counts layers above | Count in **field units**: exposed top = points whose field distance to the body's upper skin is `< n` layers, i.e. `L(top surface) - L(x,y,z) < n`. The 2D neighbour-layer boolean (`slices_k - slices_{k+1}`) still gives the exposed area per layer, and the stacked projection (`discover_vertical_shells`) works as long as k±i indexes are the same field. |
| Bridges / overhang | detected from layer k-1 footprint; circular bead | Same boolean test in XY, but bridging over non-planar spans needs support from below **at the surface height**; revisit when sloped bridging shows up. |
| Infill angle alternation | `layer_id` parity | Use a fractional index or rotate by `floor(L)`; keep object-bbox-centred origin so lines align over layers. |
| Sparse infill alignment | aligned by using nominal layer height flow | Likewise use a nominal flow (section 4.2). Gyroid/cubic use true (x,y,z) so they are naturally continuous. |
| Seam | align seams across layers via nearest previous seam | Same, in XY. Visibility raycast should use the real mesh. |
| Ordering | within-layer 2D TSP | unchanged, but entries/exits' z-differences are small. |
| Avoid-crossing | per-layer 2D boundaries; z-hop is constant lift above the current layer | The nozzle must clear **deposited material** of neighbouring layers where the surface rises: z-hop height = max of `H(x,y)` along the travel + clearance (heightfield from PLAN §4.4), not a constant. Travel across a part between sloped regions may need z-lift even when within perimeters. |
| Wipe/retract | purely E | unchanged. |
| Preview | slider by layer; layer height for beam size | scrub by sequence; beam frame from the 3D tangent (6.3). |
| Pressure/time model | planar accel | velocity profile along 3D path, still XY-dominated; Z axis speed limit enters. |

Prior art on non-planar slicing (names only, not read in this session): CurviSlicer (Etienne et al., SIGGRAPH 2019), S3-Slicer. **Unverified.**

---

## 8. Candidate pieces worth borrowing

Default stance is reimplementation. Anything below is small and well-defined.

| Candidate | Path (license) | Verdict |
|---|---|---|
| Flow formulas | `PS/Flow.cpp` (AGPL-3.0-or-later) | **Reimplement** (3 formulas, section 2.1). Cite in the provenance log. |
| `DistributedBeadingStrategy` weights + `getOptimalBeadCount`/transition thickness | `CE/BeadingStrategy/DistributedBeadingStrategy.cpp`, `BeadingStrategy.cpp` (AGPL-3.0-or-later, Ultimaker) | **Port when Arachne arrives**: ~40 lines, formulas in section 3.2. Cheap and exactly specified. |
| Arachne skeleton | `PS/Arachne/SkeletalTrapezoidation*.cpp` | **Do not port as-is**: depends on Boost.Polygon segment Voronoi and a half-edge structure. `scipy.spatial.Voronoi` handles points only. Options for S19+: `pyvoronoi` (Boost wrapper, license/maintenance **unverified**) or approximate by medial axis from densified boundary points + Voronoi. Start with classic offset walls plus gap fill; decide in an ADR. |
| Rectilinear connection logic | `PS/Fill/FillRectilinear.cpp` (AGPL-3.0-or-later) | **Reimplement**, simpler: clip lines with shapely/manifold, chain with greedy fragments, add connectors only for short gaps. |
| Gyroid closed-form wave | `PS/Fill/FillGyroid.cpp` (`f(x, z_sin, z_cos, vertical, flip)`, `make_one_period`) | Candidate to port the function body, since the `asin` closed form is numerically fussy. Our non-planar version may sample the implicit directly instead, so decide at S19. |
| Greedy multi-fragment ordering | `PS/ShortestPath.cpp` | Reimplement with `cKDTree`. Not worth copying (C++ templated reversal logic). |
| Avoid-crossing algorithm | `PS/GCode/AvoidCrossingPerimeters.cpp` | Reimplement the idea (walk shorter way round the boundary, simplify, detour cap) with shapely. |
| Seam scoring formula | `PS/GCode/SeamAligned.cpp` | Reimplement the angle modifier and continuity bonus; drop raycast visibility initially. |
| libvgcode shaders and templates | `src/libvgcode/src/` (PrusaSlicer/Orca; license **not confirmed**, believed AGPL-3.0-or-later) | **Do not copy**: GLSL + texture buffers; pygfx uses WGSL and storage buffers. Use as architecture reference only. |
| Cura SimulationView shaders | `CURA/layers3d.shader` (Cura LGPL-3.0, **unverified**) | Reference only: geometry-shader beams are not available in WGSL. |
| Bambu start/end G-code templates | Bambu Studio resources | Out of scope here (PLAN §9 [DECIDE] license). |

---

## Sources
- PrusaSlicer 2.8.1: `src/libslic3r/Flow.cpp`, `PerimeterGenerator.cpp`, `PrintObject.cpp`, `Layer.cpp`, `ShortestPath.cpp`, `Fill/Fill.cpp`, `Fill/FillBase.cpp`, `Fill/FillRectilinear.cpp`, `Fill/FillGyroid.cpp`, `GCode.cpp`, `GCode/SeamPlacer.cpp`, `GCode/SeamAligned.cpp`, `GCode/AvoidCrossingPerimeters.cpp`, `Arachne/WallToolPaths.cpp`, `src/libvgcode/src/ViewerImpl.cpp/.hpp` at `https://raw.githubusercontent.com/prusa3d/PrusaSlicer/version_2.8.1/`
- OrcaSlicer main: `src/libslic3r/GCodeWriter.cpp`, `src/libslic3r/Extruder.cpp`, `src/slic3r/GUI/GCodeViewer.hpp/.cpp` at `https://raw.githubusercontent.com/SoftFever/OrcaSlicer/main/`
- CuraEngine 5.7.0: `src/FffPolygonGenerator.cpp`, `src/gcodeExport.cpp`, `src/pathPlanning/Comb.cpp`, `src/BeadingStrategy/{DistributedBeadingStrategy,BeadingStrategy}.cpp`
- Cura main: `plugins/SimulationView/{SimulationView.py,SimulationPass.py,layers3d.shader}`
- Arachne paper: https://repository.tudelft.nl/file/File_3bb5dd0f-a4c4-4c67-849f-e03b386cef81 (metadata only read)
- Prusa Arachne docs: https://help.prusa3d.com/article/arachne-perimeter-generator_352769
- PrusaSlicer issue on bridge flow model: https://github.com/prusa3d/PrusaSlicer/issues/9007
