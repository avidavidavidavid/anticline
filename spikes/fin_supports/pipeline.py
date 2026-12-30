"""Q3: fin solid through the real planner path (ADR-0019), flat and with angled_surface as anchor.

Run from the worktree root:
    uv run --no-sync python spikes/fin_supports/pipeline.py [anchor_z]      (default 6.0)

Approach: copy planner.slice_plate's setup (part stack, layer jobs, outlines), then call the
real planner._plan_field_supports with `grid_support_solid` replaced by a fin-solid builder
(monkeypatch inside this spike only). Everything after that (cut by the part's own layers,
layers_from_cuts with gap 0, XY distance) is the production code.
"""
from __future__ import annotations

import dataclasses
import sys
import time
import types
from pathlib import Path

import manifold3d as m3d
import numpy as np

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "supports_in_field"))
import fins as F
from common import anchor_body, machine_settings, part_body, plate  # supports_in_field/common.py
from anticline.model.project import Plate
from anticline.slicing import planner as P
from anticline.slicing.field import PlanarField
from anticline.slicing.geometry import Region, Solid
from anticline.slicing.support_solid import SupportSolid
from anticline.testprints import PLATE_TYPE

OUT = Path("out/spikes/fin_supports")
XY_GAP = 0.2


def fin_solid(part: Solid, lines, w=F.FIN_W, xy_gap=XY_GAP) -> Solid:
    """Fin centre lines thickened to w, extruded from the bed to the part's top, minus the grown part."""
    foot = F.buffer_lines(lines, w / 2)
    top = float(part.bounds()[1][2])
    column = foot.cross_section.extrude(top)
    disc = m3d.Manifold.cylinder(1e-3, max(xy_gap, 1e-4), max(xy_gap, 1e-4), 24, True)
    return Solid(column - part.manifold.minkowski_sum(disc))


def overhang_footprint(part: Solid):
    """Overhang D = footprint of the downward faces above the bed, and the supported edge."""
    from anticline.slicing.support_solid import overhang_triangles
    tris = overhang_triangles(part, 45.0)
    xy = tris[:, :, :2].reshape(-1, 2)
    lo, hi = xy.min(0), xy.max(0)
    return lo, hi, float(tris[:, :, 2].max())


def layer_z(layer, xy, which="top"):
    if layer.surface is None:
        return np.full(len(xy), layer.top_z if which == "top" else layer.top_z - layer.thickness)
    top = layer.surface.z(xy)
    return top if which == "top" else top - layer.surface.gap(xy)


def run_case(label, anchor_z, lines_fn, R, xy=XY_GAP):
    s, lim = machine_settings()
    s = dataclasses.replace(s, support_enabled=True, support_pattern="grid", support_z_gap_mm=0.0,
                            support_interface_layers=0, support_xy_distance_mm=xy, support_wall_loops=1)
    part = part_body()
    if anchor_z is None:
        pl = Plate(bodies=(part,), plate_type=PLATE_TYPE)
    else:
        pl = plate(anchor_z)
    bodies = P.printable_bodies(pl)
    solid = P._solid(bodies if anchor_z is None else [part])
    lo, hi, z_under = overhang_footprint(solid)
    # overhang D in world XY: x lo..hi, y: from the supported edge (leg edge) to the free edge
    fp = solid.section(z_under + 1.0)       # arm + leg above the underside
    ylo = float(solid.section(z_under - 0.5).polygons()[0][:, 1].max())   # leg edge below the arm
    D = F.Shape("arm", [(lo[0], ylo), (hi[0], ylo), (hi[0], hi[1]), (lo[0], hi[1])],
                [((lo[0], ylo), (hi[0], ylo))])
    lines = lines_fn(D, R)
    print(f"[{label}, xy distance {xy}] D = x {lo[0]:.2f}..{hi[0]:.2f}, y {ylo:.2f}..{hi[1]:.2f}, underside z {z_under:.2f}; "
          f"R {R}: {len(lines)} fin(s), y = {[round(float(l[0][1]), 2) for l in lines]}")
    built = fin_solid(solid, lines, xy_gap=xy)
    flo, fhi = built.bounds()
    print(f"  fin solid bounds z {flo[2]:.2f}..{fhi[2]:.2f}, volume {built.volume:.2f} mm3, "
          f"pieces {len(built.pieces())}")
    t0 = time.perf_counter()
    if anchor_z is None:
        top = float(solid.bounds()[1][2])
        layers = PlanarField(s.layer_height_mm, s.initial_layer_height_mm).layers(top)
        main = [P._Job(solid, L) for L in layers]
        for j in main:
            j.outline = P._cut(j, s)
        stack = types.SimpleNamespace(zone_range=(0.0, 0.0), bent=object(), flat=None)
    else:
        stack = P._part_stack(part, [anchor_body(anchor_z)], solid, s, lim)
        main, pieces = P._stack_jobs(solid, stack, s)
        for j in main + pieces:
            j.outline = P._cut(j, s)
    orig = P.grid_support_solid
    P.grid_support_solid = lambda _part, _thr: SupportSolid(built)
    try:
        blocked, done, _body = P._plan_field_supports(solid, stack, main, s)
    finally:
        P.grid_support_solid = orig
    dt = time.perf_counter() - t0
    layers = [j.layer for j in main]
    sup = [j.support for j in main]
    ks = [k for k, x in enumerate(sup) if x is not None]
    print(f"  layers {len(main)}, curved {sum(l.surface is not None for l in layers)}; fin layers {ks[0]}..{ks[-1]} "
          f"({len(ks)}); blocked {blocked:.2f} mm2, done={done}; cut+plan {dt:.2f} s")
    rows = [f"  {'layer':>5} {'top z (centre)':>14} {'fin area mm2':>12} {'islands':>7} {'overlap w/ part mm2':>20}"]
    xmid = np.array([[(lo[0] + hi[0]) / 2, (ylo + hi[1]) / 2]])
    overlaps = []
    for k, x in enumerate(sup):
        if x is None:
            continue
        ov = Region(x.area.cross_section ^ main[k].outline.cross_section).area
        overlaps.append(ov)
    show = sorted(set([ks[0], ks[1], ks[-3], ks[-2], ks[-1]]))
    for k in show:
        x = sup[k]
        ov = Region(x.area.cross_section ^ main[k].outline.cross_section).area
        rows.append(f"  {k:5d} {float(layer_z(layers[k], xmid)[0]):14.3f} {x.area.area:12.2f} {len(x.area.islands()):7d} {ov:20.4f}")
    print("\n".join(rows))
    print(f"  max overlap of fin region with the part's own outline on any layer: {max(overlaps):.4f} mm2")
    # columns along every fin centre line
    pts = []
    for l in lines:
        n = max(int(np.linalg.norm(l[1] - l[0]) / 0.5), 2)
        pts += [l[0] + (l[1] - l[0]) * t for t in np.linspace(0.05, 0.95, n)]
    pts = np.array(pts)
    in_sup = np.array([x.area.contains(pts) if x is not None else np.zeros(len(pts), bool) for x in sup])
    in_part = np.array([j.outline.contains(pts) for j in main])
    k_top = np.array([np.flatnonzero(in_sup[:, i]).max() for i in range(len(pts))])
    j0 = np.array([np.flatnonzero(in_part[:, i]).min() for i in range(len(pts))])
    zt = np.array([layer_z(layers[k], pts[i:i + 1])[0] for i, k in enumerate(k_top)])
    zb = np.array([layer_z(layers[j], pts[i:i + 1], "bot")[0] for i, j in enumerate(j0)])
    empty = j0 - k_top - 1
    print(f"  columns checked: {len(pts)}; empty layers between fin top and part's lowest layer: {sorted(set(empty.tolist()))}")
    print(f"  fin top (layer top z) to part layer bottom z: min {np.min(zb - zt):.3f} max {np.max(zb - zt):.3f} mm "
          f"(0 = layers touch)")
    print(f"  fin top layer index along the fin: {k_top.min()}..{k_top.max()}; part's first layer: {j0.min()}..{j0.max()}")
    return dict(ks=ks, empty=sorted(set(empty.tolist())), z=(float(np.min(zb - zt)), float(np.max(zb - zt))))


def main():
    anchor_z = float(sys.argv[1]) if len(sys.argv) > 1 else 6.0
    OUT.mkdir(parents=True, exist_ok=True)
    for R in (4.0, 1.6):
        for label, az in (("flat", None), (f"angled_surface at z={anchor_z}", anchor_z)):
            run_case(label, az, F.parallel_edge, R)
            print()
    # the zero-gap question on the curved field: the XY distance cuts the fin back on the crossing line
    run_case(f"angled_surface at z={anchor_z}", anchor_z, F.parallel_edge, 1.6, xy=0.0)


if __name__ == "__main__":
    main()
