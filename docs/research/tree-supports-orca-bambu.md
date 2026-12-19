# Tree supports in OrcaSlicer and Bambu Studio

Researched 2026-12-12 for ADR-0017 (tree supports v1) and a v2 plan. Everything below was read from source at pinned commits.

- **Orca** = [SoftFever/OrcaSlicer @ f147b6f](https://github.com/SoftFever/OrcaSlicer/tree/f147b6f76ee56e0c25b7fbc45011ee7ff02c42d5) (main HEAD on 2026-12-12; latest tag found: v2.5.3 = 40c0512).
- **Bambu** = [bambulab/BambuStudio @ 58a3638](https://github.com/bambulab/BambuStudio/tree/58a36385bf78ae1583071c22d962dd5bc1c915c7) (master HEAD on 2026-12-12).
- Paths are under `src/libslic3r/`. Files read: `Support/TreeSupport.cpp` and `.hpp` (Bambu-derived Slim/Strong/Hybrid), `Support/TreeSupport3D.cpp`, `TreeModelVolumes.cpp`, `TreeSupportCommon.hpp` (Organic), `Support/SupportCommon.cpp`, `Support/SupportParameters.hpp`, `PrintConfig.cpp`.

## Summary (answer to Q1)

1. **A default tree branch is walls only, no infill.** One outline loop per branch cross-section, with a short overlapping "anchor" tail to hide the seam; no grid inside.
2. **A second inner wall is added** when the branch is wide, leans, carries a merge or is very tall (Bambu "auto" `tree_support_wall_count = -1`; Orca "auto" `= 0`, threshold area of a 5 mm diameter circle). Values 1 and 2 force that many walls.
3. **Infill only happens in three cases:** the user picks a base pattern other than Default/Hollow; Tree Hybrid builds "normal" polygon nodes under big flat overhangs; or (Bambu only) `tree_support_wall_count = 0`, which switches to infill-only where the area is thick enough.
4. Orca Organic ignores `tree_support_with_infill` in the code I read (**unverified** that nothing reads it elsewhere); its walls come from the same wall-only path generator.
5. So the owner is right: Anticline's grid-in-branch is not what Orca or Bambu print by default.

## Our v1, for comparison

From `src/anticline/slicing/tree.py` and ADR-0017 (the worktree copy): 1.0 mm seed grid, round branches r = 0.8 mm growing +0.02 mm/layer to 2.0 mm, merge within 1.2 mm, 45 degree slope cap, bed-only, no avoidance beyond "column free of the part". Each layer is a union of discs handed to the grid-support printer, which prints wall loops plus grid infill plus a dense interface. Their closest equivalent of our pull-and-merge step is `drop_nodes` (Bambu `TreeSupport.cpp` around l.5415-6100), which uses a minimum spanning tree.

## Q1. How one branch layer is printed

### Settings and defaults (PrintConfig.cpp)

| Setting | Bambu (58a3638) | Orca (f147b6f) |
|---|---|---|
| `tree_support_wall_count` | default **-1** = auto, 0 = infill-only where thick, 1-2 forced; l.7007-7015 | default **0** = auto, 1-2 forced (min 0, max 2); l.8356-8363 |
| `tree_support_with_infill` | not present | bool, default false, "infill inside large hollows"; l.8365-8370 |
| `support_base_pattern` | default `smpDefault`; enum default/rectilinear/rectilinear-grid/honeycomb/lightning/hollow; l.6829-6866 | same list, default `smpDefault`; l.7940-7964. Tooltip: Default for tree is Hollow (no pattern); Organic's two walls only work with Hollow/Default |
| `support_base_pattern_spacing` | 2.5 mm; l.6868-6880 | 2.5 mm; l.7985-8000 |
| `support_style` default | `smsDefault`; tooltip says default is Organic (hybrid if adaptive layers or soluble interface); l.6895-6925 | `smsDefault` resolves to Organic for tree types (`SupportParameters.hpp` l.211-221) |
| `tree_support_branch_angle` | 40 deg | 40 deg (Slim/Strong/Hybrid) and `_organic` 40 deg |
| `tree_support_branch_distance` | 5 mm | 5 mm; `_organic` **1 mm** |
| `tree_support_branch_diameter` | 5 mm | 5 mm; `_organic` **2 mm** |
| `tree_support_branch_diameter_angle` | 5 deg | 5 deg |
| `tree_support_tip_diameter` | 0.8 mm | 0.8 mm |

Slim, Strong and Hybrid share these settings; I found no per-style defaults in `PrintConfig.cpp`. Bambu's actual PLA process profiles (JSON, not read) may override them: **unverified**. Orca migrates old `tree_support_wall_count = -1` to 0 and `support_base_pattern = none` to `hollow` (Orca `PrintConfig.cpp` l.10235-10238).

### Where the decision is made

Bambu base areas, `TreeSupport.cpp` l.3617-3653 (AGPL-3.0, Bambu Lab):

```cpp
bool need_infill = with_infill;
if(m_object_config->support_base_pattern==smpDefault)
    need_infill &= area_group.need_infill;
...
if (need_infill && m_support_params.base_fill_pattern != ipLightning) {
    size_t min_wall_count = wall_count == 0 ? 0 : 1;
    make_perimeter_and_infill(..., std::max(int(min_wall_count), wall_count), ...);
} else { ... tree_supports_generate_paths(...) }   // walls only
```

With the default pattern, `need_infill` is true only for areas that overlap a polygon node (`TreeSupport.cpp` l.4552: `area_groups.back().need_infill = overlaps({ expoly }, area_poly)`; `area_poly` collects `node.type == ePolygon`, l.4321-4330). Polygon nodes are created only for Tree Hybrid under `BigFlat | ThinPlate` overhangs and only if the area is at least 2 mm squared and stable (l.7047-7078). Slim and Strong therefore never infill by default. Hybrid sets the pattern to rectilinear when it was Default (l.655-657).

Orca's `TreeSupport.cpp` is the same code with small edits: `with_infill = support_pattern != smpNone && support_pattern != smpDefault` (l.689), so Orca Slim/Strong/Hybrid infill only when the user picks an explicit pattern, plus Hybrid's rectilinear default. The branch in l.1806-1820 is:

```cpp
size_t min_wall_count = wall_count == 0 && offset(poly, -scale_(support_spacing * 1.5)).empty() ? 1 : 0;
make_perimeter_and_infill(base_dst, poly, std::max(min_wall_count, wall_count), ...);
```

(Orca `TreeSupport.cpp` l.1812-1813; AGPL-3.0, derived from Bambu with Prusa headers.) In Orca, infill-only is chosen unless the area is too thin for the spacing, which is the opposite default of Bambu's auto.

### The wall-only generator: `tree_supports_generate_paths`

Bambu `Support/SupportCommon.cpp` l.546-780; Orca `Support/SupportCommon.cpp` l.642-860. Behaviour, in prose:

- It takes each island, closes tiny gaps, and prints the outline as one closed loop of support extrusion at the support flow. No infill and no inner pattern.
- The loop is opened at a seam, clipped by 0.15 line widths, and extended by an "anchor" that runs inward onto a second contour offset by one line width. The anchor length is `min(6 line widths, loop length / 12)` (l.627-631 region, l.714-730 in Bambu), so start and end of the loop overlap and the seam is bonded.
- **Double wall:** if `expoly.area() > tree_branch_diameter_double_wall_area_scaled`, a second loop 1.5 line widths inside is added and printed first, outer last (Bambu l.646-665 and the reversal at l.770-772).

Orca sets that area threshold in `SupportParameters.hpp` l.202-206 (AGPL-3.0, Prusa/Orca):

```cpp
tree_branch_diameter_double_wall_area_scaled = wall_count > 1  ? 0.1 :        // force double
                                               wall_count == 0 ? 0.25 * sqr(scaled<double>(5.0)) * M_PI : // auto: area of a 5 mm dia. circle
                                               std::numeric_limits<double>::max();               // 1 wall: never
```

For Bambu auto mode, the double wall is requested per node, not by area: `need_extra_wall` is set in `TreeSupport.cpp` l.6509-6517 when a node has more than one parent (a merge), moves more than half a line width per layer, or the branch is taller than 100 mm and within 30 mm of its top (constants at l.6463-6466). It is smoothed so every node between the first and last flagged one also gets it (l.6528-6539). An area that needs infill never gets the extra wall (l.4554).

Orca Organic goes through `SupportCommon.cpp` l.1954-1958 (Orca): when the style is `smsTreeOrganic` and the base pattern is none/default, `tree_supports_generate_paths` is called, so walls only. With another pattern it falls to `fill_expolygons_with_sheath_generate_paths`, where `with_sheath = tree_support_wall_count > 0` (`SupportParameters.hpp` l.141): infill plus a sheath of walls.

## Q2. Branch generation

**Seeding.** Bambu `generate_contact_points`, `TreeSupport.cpp` l.6860-6900: a grid of points rotated 22 degrees across the object's bounding box, pitch `max(tree_support_branch_distance, max_bridge_length / 2)`; points inside an overhang become contact nodes. Extra points are added at overhang corners (l.7090-7096, "github #2008") and one node per overhang polygon island (large flat areas get a polygon node in Hybrid). The tip radius is clamped between one extrusion width and the branch diameter (l.662-668). Organic instead samples overhang areas into "influence areas" (`sample_overhang_area`, `TreeSupport3D.cpp` l.1170, and `generate_initial_areas`, l.1322) with `tree_support_top_rate` (30 percent default) controlling how many tips.

**Moving and merging (Bambu/Orca Slim/Strong/Hybrid).** `drop_nodes` (Bambu l.5415 on). Layer by layer from the top, nodes on each layer are connected by a minimum spanning tree; a node moves toward its neighbours' average (weighted, heavy trunks barely move; l.6050-6075). Move cap per layer is `tan(branch_angle) * layer_height * max(1, wall_count)` (l.5420-5423) and per node `min(tan_angle * node->height, flare step)` (l.5433-5440). Nodes closer than the merge limit combine; the comment at l.6058-6059 says "do not merge neighbours under 5 mm" for the early layers (`DO_NOT_MOVER_UNDER_MM`, value not read). Strong skips some of the aggressive merging (`is_strong` branches at l.6146-6247).

**Moving and merging (Organic).** `create_layer_pathing` (`TreeSupport3D.cpp` l.2525) works top-down on influence areas: `increase_areas_one_layer` (l.1863) grows each area by the allowed move, then `merge_influence_areas*` (l.2175-2525) unions areas that overlap, with a merge pass forced at least every 3 mm of height. Branch centre lines are chosen afterwards (`create_nodes_from_area`, l.2768) and then smoothed against collisions (`organic_smooth_branches_avoid_collisions`, l.3109 and l.3374).

**Collision and avoidance.** `TreeModelVolumes.cpp` (Orca; Thomas Rahm's CuraEngine port, AGPL-3.0, header l.1-7). For each branch radius and layer it precomputes a *collision* area (model outline grown by `support_object_xy_distance` + radius) and an *avoidance* area propagated upward layer by layer: shrunk by the max move per layer, then unioned with that layer's collision, in steps of at most `1.9 * radius` so a branch cannot tunnel through a thin wall (l.726-742, `calculateAvoidance`, l.673). Three avoidance types exist (fast, slow, fast-safe) plus to-model variants using `calculatePlaceables` (l.776). A branch whose centre is outside the avoidance area at radius r cannot hit the model within its remaining drop. Bambu's tree has an equivalent cache (`get_collision` / `get_avoidance`, `m_ts_data`) built in `TreeSupport.cpp`; details not read (**unverified**).

**Diameter growth.**
- Bambu/Orca Slim: `calc_branch_radius` (Bambu l.3970-3985): tip = 45 degree cone of height `base_radius`, then `base + (mm_to_top - tip_height) * tan(diameter_angle)`, clamped to [tip radius, 10 mm] (`TreeSupport.hpp` l.490-492). The Slim variant doubles the tip length (l.3950-3967).
- Organic: `TreeSupportCommon.hpp` l.565-569: linear tip from `min_radius` to `branch_radius` over `tip_layers`, then `+ tan(diameter_angle) * layer_height` per layer; the base plate adds an "elephant foot" widening (`bp_radius_increase_per_layer`).

With defaults (5 deg), a branch grows about 0.0875 mm in radius per mm of descent (tan 5 deg). Ours grows 0.02 mm per layer = 0.1 mm per mm at 0.2 mm layers, which is close.

**Model versus bed.** `support_on_build_plate_only` (`PrintConfig.cpp` Orca l.7767, Bambu l.6588) sets `support_rests_on_model = !buildplate_only` (`TreeSupportCommon.hpp` l.300) in Organic and `on_buildplate_only` in Bambu's generator (l.6870). Branches end on the model only where bed avoidance fails; Organic prefers "gracious" model contacts (`set_to_model_contact_to_model_gracious`, `TreeSupport3D.cpp` l.2673) and requires `min_dtt_to_model` layers of height first (`TreeSupportCommon.hpp` l.297).

## Q3. Interface

Defaults from `PrintConfig.cpp` (identical in both unless noted):

| Setting | Default | Lines (Bambu / Orca) |
|---|---|---|
| `support_top_z_distance` | 0.2 mm | l.6612-6630 / l.7791-7808 |
| `support_bottom_z_distance` | 0.2 mm | l.6631 / l.7810 |
| `support_object_xy_distance` | 0.35 mm | l.6556 / l.7735 |
| `support_interface_top_layers` | 3 | l.6696 / l.7878 |
| `support_interface_bottom_layers` | 0 (Orca allows -1 = same as top) | l.6714 / l.7896 |
| `support_interface_spacing` | 0.5 mm (0 = solid) | l.6728 / l.7910 |
| `support_interface_pattern` | auto: rectilinear (concentric if soluble) | l.6849 / l.7965 |
| `support_interface_speed` | 80 mm/s | l.6819 / l.7930 |
| `support_base_pattern_spacing` | 2.5 mm | see Q1 |

Process profiles for Bambu A1 mini PLA (for example 2 interface layers, 0.2 Z gap) may differ from these code defaults: **unverified**, profile JSON not read.

How it is built. Bambu clamps a non-zero top Z to at least the minimum layer height (`TreeSupport.cpp` l.683-684). Interface density is `interface_flow.spacing / (spacing + flow.spacing)` (l.3470-3474), i.e. 0.5 mm gap gives about 45 percent dense lines at 0.42 mm spacing; the first roof layer (`Roof1stLayer`) uses its own filler, offset by half a line width (l.3510-3516). With interface layers on, the branch radius at the tip is forced to at least the base radius so the tip has room under the roof (l.3984-3985). Roofs are laid at the support angle + 90 degrees (l.3496-3497). Support walls around interface areas still use the sheath/loop code in Q1.

The part's first layer over support: **not found in the tree code**. Neither slicer marks it specially in the support generators. By the layer logic, `LayerRegion.cpp` detects bridges against the *model's* lower layer slices (Orca `LayerRegion.cpp` l.678-760, "voids not supported by the layer below"), so the part layer above a 0.2 mm gap is treated as unsupported and gets bridge flow and speed from the normal overhang rules. This is an inference, not a verified code path (**unverified**). Orca also documents `support_interface_not_for_body` (l.7842) and `bridge_no_support` (l.2526), neither read in detail.

## Q4. Organic versus Bambu-style tree

| | Bambu Slim / Strong / Hybrid (also in Orca `TreeSupport.cpp`) | Organic (`TreeSupport3D.cpp`) |
|---|---|---|
| Origin | Bambu's own, written for BBS, 2D polygons per layer | Thomas Rahm's CuraEngine port via PrusaSlicer, AGPL-3.0 |
| Seeds | Rotated 22 degree grid, pitch about 5 mm; points in overhangs | Sampled influence areas, branch distance 1 mm, top rate 30 percent |
| Movement | MST neighbour attraction, move cap `tan(angle) * dz` | Area-based reachability: grow an influence area by the max move, merge areas, then pick centre lines and smooth |
| Collision | Per-layer collision and avoidance in `TreeSupport.cpp` | Cached per radius/layer: collision, three avoidance types, placeable areas (`TreeModelVolumes`) |
| Cross-section | Circles unioned per layer, offset, drawn as 1-2 walls | Circles/ellipses (ovalised) per layer, clipped by collision, 1-2 walls |
| Radius | 5 mm default branch diameter, 45 degree tip | 2 mm default, linear tip, elephant-foot base |
| Branch shape | Straight segments between nodes, then smoothed (100 iterations of 3-point averaging, `TreeSupport.cpp` l.6495-6510) | Smoothed against collision (`organic_smooth_branches_avoid_collisions`) |
| Infill | Only Hybrid polygon nodes or a user base pattern | None by default; infill only if a pattern is chosen |
| Strengths | Fast; Hybrid prints solid under big flat overhangs | Smaller supports, fewer interface touches, easier to remove |

## Q5. What to copy in spirit for Anticline v2

Constraints: round branches, bed-only, a planner that receives one 2D region per layer.

1. **Print each branch as walls, not infill.** For each layer, offset the union-of-discs region inwards and print 1 loop per branch cross-section. Skip the grid infill entirely for trees. Change the tree path so the planner gets a `SupportLayer` flagged "walls only", or give the tree its own wall count and `infill=False`.
2. **Second wall rule (copy Orca's auto rule).** Use 2 walls where the merged region area exceeds the area of a circle of diameter 5 mm (about 19.6 mm squared, `SupportParameters.hpp` l.203-206), else 1. With our 2.0 mm radius cap (4 mm diameter) this would never trigger; either raise the cap or lower the threshold to roughly a 3 mm diameter circle (**our choice, untested**). Also give 2 walls to a node that has more than one parent (a merge), as Bambu does (l.6509-6517), because merge points carry the most load.
3. **Infill only where a merged area is wide.** Add grid infill only when the region still has a hole after offsetting inward by `2 * wall_count * line_width + 1.5 * infill_spacing` (copy of the Orca test `offset(poly, -spacing * 1.5).empty()`, inverted), which in practice means large flat-overhang pads. Our "large flat overhang goes to grid support" behaviour is the Hybrid idea.
4. **Seam anchor.** Open each loop at a seam, clip 0.15 line widths and overlap the end onto the start for up to 6 line widths (cap `loop length / 12`), as `tree_supports_generate_paths` does. This is cheap and removes the visible gap that single-loop branches otherwise leave.
5. **Tip and growth.** Replace "start at 0.8 mm radius" with a 45 degree cone tip that grows from the minimum extrusion radius over the first `base_radius` of height, then `tan(5 degrees)` per mm. This makes the contact small and easy to remove. Keep a minimum radius of one extrusion width.
6. **Branch spacing and slope.** Bambu uses a large point spacing (5 mm) and a 40 degree branch angle. Our 1 mm seed grid is dense; Organic uses 1 mm with a lot of merging. If branches are walls only, thin and dense trunks are fine, but expect walls to touch. Use 40 degrees as a default (our 45 is slightly steeper than either).
7. **Avoidance for later.** When we leave bed-only, copy the avoidance idea: a precomputed per-radius collision area, propagated upward by the max move per layer in steps of at most `1.9 * radius`, so branches cannot tunnel. For non-planar layers the max move per layer must use the local layer thickness, as our slope limit already does.
8. **Interface.** Keep 3 interface layers at 0.5 mm line spacing, a rectilinear pattern and a 0.2 mm top gap as the PLA starting values, with the interface first layer printed at roof-1st-layer density and the branch tip forced to base radius under it.

## Open questions

- What Bambu's shipped A1 mini PLA process profile sets for style, walls, interface layers (profile JSON not read).
- Whether the first model layer above support gets bridge flow in practice (inferred, not traced).
- Whether Orca's `tree_support_with_infill` is read anywhere (grep of the files fetched found only config registration; a code search of the full repo was not possible without an API key).
- Value of `DO_NOT_MOVER_UNDER_MM` and the Bambu collision/avoidance cache internals.

## Sources

- Orca @ f147b6f: `src/libslic3r/Support/TreeSupport.cpp`, `TreeSupport.hpp`, `TreeSupport3D.cpp`, `TreeModelVolumes.cpp`, `TreeSupportCommon.hpp`, `SupportCommon.cpp`, `SupportParameters.hpp`, `PrintConfig.cpp`, `LayerRegion.cpp` via raw.githubusercontent.com/SoftFever/OrcaSlicer/f147b6f76ee56e0c25b7fbc45011ee7ff02c42d5/src/libslic3r/...
- Bambu @ 58a3638: `src/libslic3r/Support/TreeSupport.cpp`, `TreeSupport.hpp`, `SupportCommon.cpp`, `PrintConfig.cpp` via raw.githubusercontent.com/bambulab/BambuStudio/58a36385bf78ae1583071c22d962dd5bc1c915c7/src/libslic3r/...
- Orca wiki, support settings page (tree style names only): https://github.com/SoftFever/OrcaSlicer/wiki/support_settings_support
- Licences: both repos ship AGPL-3.0 (`LICENSE.txt` for Orca; Bambu `LICENSE`). `TreeSupport3D.cpp` and friends state "AGPLv3 or higher" and credit Thomas Rahm / CuraEngine (Ultimaker, 2021). The few snippets quoted above are AGPL-3.0 and short; no code is copied into Anticline (nothing to log in THIRD_PARTY.md).
- Line numbers are from files downloaded at the pinned commits; Bambu's HEAD source is heavily edited for multi-nozzle, so some line numbers will drift on newer commits.
