# OrcaSlicer brim generation (and brims under supports)

Purpose: how OrcaSlicer builds brims, mouse ears and support bases, and how Anticline can translate it for a brim/skirt base under thin "fin" supports and a general brim feature. Researched 2026-12-12.

**Pinned source:** https://github.com/OrcaSlicer/OrcaSlicer at commit `f0d2c1ce56a3a45d449437f052629ed87a9172bf` (main, 2026-12-12), files under `src/libslic3r/`. Line numbers below refer to that commit. AGPL-3.0.

## Summary
1. Orca's brim is pure 2D clipper work on the first-layer slices: offset the island out by `brim_width`, subtract the island, then fill the ring with inward offsets one flow-spacing apart. All of it maps directly onto `Region.offset` and boolean ops.
2. Mouse ears are 24-gon discs (radius = width - gap - spacing) centred on corner vertices found by a windowed turning-angle test with a window ladder (L, 2L ... 16L), then thinned by non-max suppression. The ring is `ears minus island`.
3. Orca does **not** draw a brim around normal supports. It subtracts the support footprint from the brim area, and widens the first support layer instead (`raft_first_layer_expansion`, 2 mm). Tree supports widen each first-layer branch circle (`tree_support_brim_width`, 3 mm, or auto). For fins, "expand the first support layer by 2-3 mm, trimmed by the object" is the Orca-faithful answer.
4. Auto brim width is a heuristic (height, second moment of area, thermal length, material adhesion coefficient, max speed), capped at 18 mm. Cheap to port except the material table (**unverified**, not read).
5. Licence: same AGPL-3.0, but any translation goes in `THIRD_PARTY.md` (section 5).

## 1. Types and settings (`PrintConfig.cpp`)
| Setting | Default | Notes (PrintConfig.cpp line) |
|---|---|---|
| `brim_type` | `auto_brim` | enum: auto, brim_ears, painted, outer_only, inner_only, outer_and_inner, no_brim, leading_edge_only (belt printers) (2223-2247) |
| `brim_width` | 0 mm, range 0-100 | "distance from the model to the outermost brim line" (2174) |
| `brim_object_gap` | 0 mm, range 0-2 | gap between innermost brim line and object (2248) |
| `brim_flow_ratio` | 1, range 0-2 | multiplies flow (2258) |
| `combine_brims` | false | merges nearby brims (2276) |
| `brim_ears_max_angle` | 125 deg | 0 = no ears, ~180 = every non-straight section (2299) |
| `brim_ears_detection_length` | 1 mm | window for the turn measurement; 0 = per-vertex angle (2311) |
| `brim_ears_outer_only` | false | otherwise ears also go in holes (concave corners) (2323) |
| `brim_use_efc_outline` | false | brim follows elephant-foot-compensated outline (2269) |
| `tree_support_brim_width` | 3 mm | tree-support first-layer widening (8304) |
| `tree_support_auto_brim` | true | auto width for the above (8298) |
| `raft_first_layer_expansion` | 2.0 mm | expands first raft / normal-support layer (about 6469) |
| `skirt_distance`, `skirt_loops` | 2 mm, 1 | skirt, separate from brim (7120, 7178) |

- Brim line width: `Print::brim_flow()` (`Print.cpp:3355`) uses `initial_layer_line_width`, falling back to inner wall width, with first-layer height.
- "Brim ears" with `btEar` implies an outer brim made of ears. Unless `brim_ears_outer_only`, it also makes inner (hole) ears (`Brim.cpp:656-660`).
- Brim is first layer only: it is one `erBrim` extrusion collection at `skirt_first_layer_height` (`Brim.cpp:1065`). There is no multi-layer brim in the planar code. (Belt-printer brim is multi-layer; not relevant.)

## 2. Algorithm (`Brim.cpp`)
All in `outer_inner_brim_area` (610-908) then `makeBrimInfillImpl` (1027-1067).

### 2.1 Brim area
Per object, per first-layer island `ex_poly` (713-768); `brim_slices` is `layers().front()->lslices`, or the EFC outline (153-159, 668-670):
- Width: `brim_width` is rounded down to an even multiple of the flow spacing, `floor(w / spacing / 2) * spacing * 2` (649, 728). So the loop count is always even.
- Outer ring (733-747): `inner = offset(contour, gap, round)`; `outer = offset(inner, width, round)`; `ring = outer - inner`.
- Inner ring in holes (748-760): holes are reversed to be positive; `ring = (holes_offset(-gap) - holes_offset(-width-gap)) ∩ holes`.
- Regions where no brim is wanted (761-768, 770-771): hole clearance and island footprint go into `no_brim_area`.
- Support: first support layer footprints are added to `no_brim_area` (794-818, normal and tree).
- Other objects and bed: `brim_area -= no_brim_area` (870), and the bed edge is clipped by adding a 30 mm ring outside the printable polygon to the no-brim area (853-855). Wall/prime-tower footprints are added too (836).
- Orphan filter (876-906): a brim piece is kept only if it, grown by 2 spacings, touches an island, another piece of the same object, or another object's brim. This drops stray slivers.
- With `combine_brims` off, overlapping areas of different instances are de-duplicated: first claimant wins (1104-1110).

### 2.2 Ears
`make_brim_ears_auto` (518-545) calls `make_brim_ear_points` (373-514) per contour, then stamps a 24-gon (`POLY_SIDE_COUNT 24`, `libslic3r.h:82`) of radius `size_ear` on each point. Radius is `brim_width_mod - gap - spacing` for outer ears (741) and `brim_width - gap - spacing` for inner ears (754). The ring is `ears - island`, so each ear is a half-disc outside the corner.

`make_brim_ear_points` (this is newer than the SuperSlicer port; **unverified** whether Bambu has it):
- Threshold: a vertex qualifies if the turn exceeds `180 - brim_ears_max_angle` degrees, i.e. direction dot product below `cos((180-max)deg)` (380-381, 455).
- Convex vs concave: sign of the 2D cross product of incoming and outgoing directions; outer contours take convex, holes take concave (452).
- Windowed turn: the incoming/outgoing vectors run from the vertex to points at arc length -s and +s along the contour (445-446). Window ladder s = L, 2L, 4L ... capped at min(16L, perimeter/8) (416-425).
- Saturation: accept at the first window where the turn at 2s is not more than 1.5x the turn at s, so arcs (still turning) are rejected and sharp corners are accepted (464-475).
- Non-max suppression (481-512): repeat: pick the candidate with the smallest window, then the sharpest, drop all candidates within `min(2*max(window), perimeter/8)` of it.
- Painted ears (`make_brim_ears`, 547-607): user-placed points with a per-point radius from `ModelObject::brim_points` (`BrimEarsPoint.hpp`). Points above z=0 are skipped. Not needed for Anticline v1.

```python
def ear_points(contour: Polygon, L: float, max_angle_deg: float, outer: bool) -> list[Point]:
    cos_thr = cos(radians(180 - max_angle_deg))
    ...                                    # cum arc length, vectorised with numpy
    for s in ladder(L, perimeter):         # L, 2L, ... min(16L, P/8)
        a = p - at_arc(cum - s); b = at_arc(cum + s) - p      # numpy arrays, all vertices at once
        keep = (sign(cross(a, b)) == (1 if outer else -1)) & (dot(ua, ub) < cos_thr)
    ...                                    # saturation test, then greedy suppression
```

### 2.3 Auto width (`configBrimWidthByVolumeGroups`, 302-348)
Inputs: part height (mesh bbox Z), second moments of area Ixx/Iyy of the first-layer islands (216-300), first-layer bbox diagonal ("thermal length"), material adhesion coefficient (`MaterialType::get_adhesion_coefficient`, table not read), and the max print speed.
```
height_to_area = max(h/Ixx * bboxY, h/Iyy * bboxX) * h / 1920
width = adhesion * min( min( max(height_to_area * maxSpeed, thermalLength*8/thermalLengthRef * min(h,30)/30), 18), 1.5*thermalLength )
width = 0 if width < 5 and width < 1.5*thermalLength ; width = 18 if width > 18       (339-345)
```
Extras: tall parts (>10 mm) with a tiny contact area (area/perimeter < 1.1 mm) get +5 mm (716-722); per-island width is capped at the island's longest bbox side (724-727). `thermalLengthRef` comes from `Model::getThermalLength` (not read, **unverified**). Anticline's only target is PLA on one printer, so a constant adhesion coefficient is enough.

### 2.4 Toolpaths (`tryExPolygonOffset` 1004-1026, `makeBrimInfillImpl` 1027-1067)
1. Simplify the area (Douglas-Peucker 0.0125 mm), shrink by 0.5 spacing so loops are centrelines.
2. Loop: emit current polygons; shrink by 1.3 spacing then grow by 0.3 spacing (net 1.0 spacing; the shrink-then-grow removes slivers narrower than a line); repeat until empty (1016-1024). This yields concentric loops from the outer boundary inward.
3. `union_pt_chained_outside_in` orders the loops outer to inner (1030). Each is converted to a polyline and chained (`chain_polylines`, 1039).
4. Open polylines are flipped to reduce travel (910-924). Then `connect_brim_lines` (926-1002) joins consecutive open polylines if their end gap is at most 2 spacings and the joining segment does not cross any brim-area edge (edge grid test).
5. Output: `erBrim` extrusions with `flow.mm3_per_mm()`, width, first-layer height. Closed loops stay closed loops.

So: outside in, inside printed last, joined only where lines are open (ears and clipped areas). In G-code, brim is emitted per object before the object's first layer (**unverified**, GCode.cpp not read).

## 3. Brim and support
- **Brim never goes under support.** Support first-layer footprints go into `no_brim_area` (`Brim.cpp:794-818`); normal support uses `polygons_covered_by_spacing()`, tree support uses first-layer `lslices`.
- The reverse: normal support is trimmed by the brim (`SupportCommon.cpp:414-445` builds the brim footprint from `brim_type`/`brim_object_gap`; `:559-568` subtracts it from base, contact and interface polygons). Comment at 424: "the pattern of raft and brim are the same, thus the brim can be separated by support raft".
- **First-layer expansion instead.** For normal support, `inflate_factor_1st_layer = raft_first_layer_expansion` (2 mm) less a fine-inflate term (`SupportCommon.cpp:455`). The base is expanded in `max(5, ceil(f/width))` small steps, each time subtracting the object's first layer grown by `gap_xy_first_layer`, so it cannot leak into the part (`:540-557`). That is Orca's "brim" for supports.
- **Tree supports:** `TreeSupport.cpp:2338-2341`: at object layer 0 (no raft) each branch circle is grown by `tree_support_brim_width` (3 mm), or in auto mode `max(2, min(node.radius + dist_to_top/(scale*branch_radius)*0.5, 12) - node.radius)` mm. Walls come from `make_perimeter_and_inner_brim` (`:1459`) with the brim flow when no raft (`:1707`).
- With a raft (`raft_layers > 0`), Orca drops the first-layer special cases (`:2338` guard `m_raft_layers == 0`) and the brim goes around the raft's object-side islands only (**unverified**).

## 4. Translation plan for Anticline
Anticline `Region` has offset, booleans and `polygons()`. Mapping:

| Orca step | Anticline | Care |
|---|---|---|
| `offset_ex(x, d, jtRound)` | `region.offset(d)` round joins | Check our join type and arc tolerance (Orca uses `SCALED_RESOLUTION`); Clipper2 under it is the same family. |
| `diff_ex`, `intersection_ex` | `Region` boolean ops | Direct. |
| holes reversed / inner brim | `region.holes()` offset inward | Our Region must expose holes as separate regions, or offset with negative distance on the hole complement. |
| Loop generation (2.4 step 2) | `while not r.is_empty: loops += r.polygons(); r = r.offset(-1.3*s).offset(+0.3*s)` | Direct; the 1.3/0.3 trick is the part to keep. |
| `douglas_peucker` | `shapely`-style simplify or our own | Needed so loop counts stay small. |
| `union_pt_chained_outside_in` | sort loops by nesting depth, then nearest-point | Our own; nesting depth via containment. Plain "by loop index" ordering from the offset loop above is already outside-in per island. |
| `connect_brim_lines` | join open polylines <= 2*spacing apart if segment does not cross the area boundary | Vectorise with a segment-intersect test against area edges; an STRtree is enough, no edge grid needed. |
| Ear detection | numpy, vectorised over vertices per window rung | Per-vertex Python loops are forbidden by our code rules; the ladder has at most ~5 rungs. Suppression loop is over candidates only (few). |
| Orphan filter | `offset(piece, 2*s)` intersects island or other pieces | Direct. |

Sketch (fin support base, our case):
```python
def support_base(fin_footprints: Region, part_first_layer: Region, width: float, gap: float) -> Region:
    # Orca-style: grow the first-layer support footprint, never into the part (+ XY gap).
    forbidden = part_first_layer.offset(gap_xy_first_layer)
    grown = fin_footprints
    for _ in range(max(5, ceil(width / line_width))):      # many small steps, as SupportCommon.cpp:544-552
        grown = grown.offset(width / steps) - forbidden
    return grown

def brim_area(island: Region, width: float, gap: float, no_brim: Region) -> Region:
    w = floor(width / spacing / 2) * spacing * 2          # even number of loops
    inner = island.offset(gap)
    return (inner.offset(w) - inner) - no_brim
```
Points that need design care in Anticline:
- **Layer field:** the brim belongs to the first layer of the field (the surface where L = 0 touching the bed), not necessarily a flat z-slice. For a non-planar bottom the footprint is the projection of the first iso-surface. This is our decision, not Orca's.
- **Fins:** a thin fin has area/perimeter well below Orca's 1.1 mm adhesion threshold, so use expansion (support base, 2-3 mm) rather than the ring brim, or treat fin footprints as islands in the ordinary brim (`brim_area` with `no_brim` = part only). A fin brim should be allowed to merge with the part's brim: skip the "no brim under support" subtraction for fins.
- **Ears for fins:** ears make little sense on a 1 mm slot. Use ears only for outer part contours.
- **Ordering:** first-layer E derivation is ours (post-process), so only the ordered polylines matter.

## 5. Licence and THIRD_PARTY.md
Orca is AGPL-3.0-only-or-later compatible with Anticline's AGPL-3.0-or-later (**check the exact Orca licence header wording: unverified**). Anything translated is logged in the same commit. Source candidates, all at commit `f0d2c1ce56a3a45d449437f052629ed87a9172bf`:

| Anticline feature | Source file / function |
|---|---|
| Brim ring and no-brim clipping | `src/libslic3r/Brim.cpp`: `outer_inner_brim_area` |
| Loop generation | `Brim.cpp`: `tryExPolygonOffset` |
| Loop joining | `Brim.cpp`: `optimize_polylines_by_reversing`, `connect_brim_lines`, `makeBrimInfillImpl` |
| Ears | `Brim.cpp`: `make_brim_ear_points`, `make_brim_ears_auto` (ported in Orca from SuperSlicer `Brim.cpp` at 45d0532; Orca's own newer rewrite is `make_brim_ear_points`) |
| Auto width | `Brim.cpp`: `configBrimWidthByVolumeGroups`, `compSecondMoment` (originally Bambu Studio, "BBS" comments) |
| Support first-layer expansion | `src/libslic3r/Support/SupportCommon.cpp`: first-layer block at 540-568 |
| Tree support first-layer widening | `src/libslic3r/Support/TreeSupport.cpp:2338` |

Provenance chain: Bambu Studio (AGPL-3.0) -> Orca; ears from SuperSlicer (AGPL-3.0). Log all upstream names and the pinned commit; note that Anticline's version is a Python re-implementation of the algorithm, not a file copy.

## Open questions
- Exact `MaterialType::get_adhesion_coefficient` values for PLA and `Model::getThermalLength` (not read).
- How G-code orders brim vs skirt vs first-layer object (`GCode.cpp`, not read).
- Raft interaction (section 3 last bullet) and `raft_first_layer_expansion` exact default location (about line 6474 read, but the option name line was inferred).
- Bambu Studio `Brim.cpp` comparison not done; Orca's header says the "BBS" parts are from it.

## Sources
- https://github.com/OrcaSlicer/OrcaSlicer/tree/f0d2c1ce56a3a45d449437f052629ed87a9172bf/src/libslic3r : `Brim.cpp`, `Brim.hpp`, `PrintConfig.cpp`, `Print.cpp`, `Support/SupportCommon.cpp`, `Support/TreeSupport.cpp`, `Support/TreeSupport.hpp`, `libslic3r.h`
- Also see [tree-supports-orca-bambu.md](tree-supports-orca-bambu.md).
