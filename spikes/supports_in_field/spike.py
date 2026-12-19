"""ADR-0019 spike: a grid support solid cut by the part's layer field (throwaway)."""
from __future__ import annotations
import sys, time, json
import numpy as np
import manifold3d as m3d
from common import *
from anticline.io.step_mesh import TriMesh
from anticline.slicing.geometry import Solid, Region
from anticline.slicing.field import PlanarField
from anticline.slicing import planner as P

XY_GAP = 0.35
GAP_LAYERS = 1
THRESH_DEG = 45.0
T = {}

def med(fn, n=5):
    ts = []
    for _ in range(n):
        t = time.perf_counter(); fn(); ts.append(time.perf_counter() - t)
    return sorted(ts)[n // 2]

def timed(name):
    class C:
        def __enter__(s): s.t = time.perf_counter()
        def __exit__(s, *a): T[name] = T.get(name, 0.0) + time.perf_counter() - s.t
    return C()

def overhang_faces(part: Body):
    V = part.world_vertices(); F = part.mesh.faces
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    n /= np.linalg.norm(n, axis=1)[:, None]
    down = n[:, 2] < -np.cos(np.radians(THRESH_DEG))
    off_bed = V[F][:, :, 2].max(axis=1) > 0.05
    return V[F[down & off_bed]]            # (k, 3, 3) triangles

def build_support(part: Body) -> Solid:
    tris = overhang_faces(part)
    polys = []
    for t in tris:
        p = t[:, :2]
        area2 = (p[1, 0]-p[0, 0])*(p[2, 1]-p[0, 1]) - (p[2, 0]-p[0, 0])*(p[1, 1]-p[0, 1])
        if abs(area2) < 1e-9: continue
        polys.append(p if area2 > 0 else p[::-1])
    foot = m3d.CrossSection(polys, m3d.FillRule.Positive)
    column = foot.extrude(float(tris[:, :, 2].max()))
    part_m = Solid.from_bodies([part]).manifold
    disc = m3d.Manifold.cylinder(1e-3, XY_GAP, XY_GAP, 24, True)
    grown = part_m.minkowski_sum(disc)
    return Solid(column - grown)

def support_body(sup: Solid) -> Body:
    mesh = sup.manifold.to_mesh()
    tm = TriMesh(np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3], np.asarray(mesh.tri_verts, dtype=np.int32))
    return body_from_mesh("support", "support", tm)

def underside_z(tris, xy, above):
    """Height of the part's overhang underside above each (x, y) (NaN if none)."""
    out = np.full(len(xy), np.nan)
    for t in tris:
        a, b, c = t[0, :2], t[1, :2], t[2, :2]
        d = (b[1]-c[1])*(a[0]-c[0]) + (c[0]-b[0])*(a[1]-c[1])
        if abs(d) < 1e-12: continue
        l1 = ((b[1]-c[1])*(xy[:, 0]-c[0]) + (c[0]-b[0])*(xy[:, 1]-c[1])) / d
        l2 = ((c[1]-a[1])*(xy[:, 0]-c[0]) + (a[0]-c[0])*(xy[:, 1]-c[1])) / d
        l3 = 1 - l1 - l2
        z = l1*t[0, 2] + l2*t[1, 2] + l3*t[2, 2]
        # nearest underside at or above the support top (a column may have several)
        inside = (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9) & (z >= above - 1e-6)
        better = inside & (np.isnan(out) | (z < out))
        out[better] = z[better]
    return out

def union(a, b): return b if a is None else Region(a.cross_section + b.cross_section)
def minus(a, b): return a if b is None else Region(a.cross_section - b.cross_section)

def layer_z(layer, xy, which="top"):
    if layer.surface is None:
        return np.full(len(xy), layer.top_z if which == "top" else layer.top_z - layer.thickness)
    top = layer.surface.z(xy)
    return top if which == "top" else top - layer.surface.gap(xy)

def cut_layers(part_solid_for, sup_solid_for, layers, s):
    pj, sj = [], []
    with timed("cut_part_layers"):
        for L in layers:
            pj.append(P._cut(P._Job(part_solid_for(L), L), s))
    with timed("cut_support_layers"):
        for L in layers:
            sj.append(P._cut(P._Job(sup_solid_for(L), L), s))
    return pj, sj

def gap_filter(pj, sj, n):
    """support_k = cut_k minus every part layer up to k + n (crude per-layer gap)."""
    out, cum = [], None
    with timed("gap_filter"):
        parts_cum = []
        for r in pj:
            cum = union(cum, r); parts_cum.append(cum)
        for k, r in enumerate(sj):
            j = min(k + n, len(pj) - 1)
            out.append(minus(r, parts_cum[j]))
    return out

def measure(layers, pj, sj_cut, sj_gap, tris, step=0.25):
    allsup = None
    for r in sj_gap: allsup = union(allsup, r)
    lo = np.array([84.0, 80.0]); hi = np.array([96.0, 100.0])
    g = np.stack(np.meshgrid(np.arange(lo[0]+step/2, hi[0], step), np.arange(lo[1]+step/2, hi[1], step)), -1).reshape(-1, 2)
    inside = allsup.contains(g)
    xy = g[inside]
    inn = [r.contains(xy) for r in sj_gap]
    inp = [r.contains(xy) for r in pj]
    k_top = np.array([max([k for k in range(len(layers)) if inn[k][i]], default=-1) for i in range(len(xy))])
    j0 = np.array([min([k for k in range(len(layers)) if inp[k][i]], default=-1) for i in range(len(xy))])
    ok = (k_top >= 0) & (j0 >= 0)
    xy, k_top, j0 = xy[ok], k_top[ok], j0[ok]
    ztop = np.array([layer_z(layers[k], xy[i:i+1])[0] for i, k in enumerate(k_top)])
    zpbot = np.array([layer_z(layers[j], xy[i:i+1], "bot")[0] for i, j in enumerate(j0)])
    zu = underside_z(tris, xy, ztop)
    return dict(xy=xy, k_top=k_top, j0=j0, ztop=ztop, zpbot=zpbot, zu=zu,
                gap_u=zu - ztop, gap_layers=j0 - k_top - 1, gap_p=zpbot - ztop)

def stats(a):
    return f"min {a.min():.3f} max {a.max():.3f} mean {a.mean():.3f} std {a.std():.3f}"

def main(anchor_z=6.0):
    s, lim = machine_settings()
    part = part_body(); pl = plate(anchor_z)
    tris = overhang_faces(part)
    print(f"overhang triangles: {len(tris)}, z range {tris[:,:,2].min():.2f}..{tris[:,:,2].max():.2f}")
    build_support(part)  # warm-up
    T["support_solid_build"] = med(lambda: build_support(part))
    sup = build_support(part)
    lo, hi = sup.bounds()
    print("support", lo.round(2), hi.round(2), "vol", round(sup.volume, 2))

    # baseline slice, with anchor, no support
    base = P.slice_plate(pl, s, slope_limit_deg=lim)  # warm-up
    T["slice_plate_anchored_no_support"] = med(lambda: P.slice_plate(pl, s, slope_limit_deg=lim))
    print("baseline layers", base.layer_count)

    # ---- option a: support as extra part body
    sb = support_body(sup)
    pa = Plate(bodies=(part, sb, anchor_body(anchor_z)), plate_type=PLATE_TYPE)
    try:
        ra = P.slice_plate(pa, s, slope_limit_deg=lim)
        T["slice_plate_option_a"] = med(lambda: P.slice_plate(pa, s, slope_limit_deg=lim))
        print("option a slice ok layers", ra.layer_count)
    except Exception as e:
        print("option a ERR:", e)
    parts = P.printable_bodies(pa)
    anch = P._anchored_parts(pa, parts)
    print("option a anchored parts:", [p.name for p, _ in anch])
    bent_part = P._solid([part])
    st_part = P._part_stack(part, [anchor_body(anchor_z)], bent_part, s, lim)
    print("part zone", st_part.zone_range)
    try:
        st_sup = P._part_stack(sb, [anchor_body(anchor_z)], P._solid([sb]), s, lim)
        print("support-as-part zone", st_sup.zone_range)
        lp = st_part.field.layers(10.0); ls = st_sup.field.layers(float(hi[2]))
        n = min(len(lp), len(ls)); xy = np.array([[90.0, 95.0]])
        d = [abs(layer_z(lp[i], xy)[0] - layer_z(ls[i], xy)[0]) for i in range(n)]
        print(f"option a: part layers {len(lp)}, support-as-part layers {len(ls)}; max |dz| of layer k at (90,95): {max(d):.3f}")
    except Exception as e:
        print("option a standalone stack ERR:", e)
    print("sup triangles", len(sup.manifold.to_mesh().tri_verts))

    # ---- option b: same layers (part's stack), support solid cut with them
    bent = bent_part
    stack = P._part_stack(part, [anchor_body(anchor_z)], bent, s, lim)
    top = float(bent.bounds()[1][2])
    layers = stack.field.layers(top)
    z0, z1 = stack.zone_range
    with timed("support_trim_refine"):
        sup_bent = sup.trimmed(z0, z1).refined(P.CURVED_REFINE_MM)
    def inside(L): return L.top_z > z0 + 1e-9 and L.top_z - L.thickness < z1 - 1e-9
    for _ in range(2): cut_layers(lambda L: bent, lambda L: sup, layers[:3], s)  # warm-up
    T.clear() if False else None
    pj, sj = cut_layers(lambda L: stack.bent if inside(L) or not L.planar else bent,
                        lambda L: sup_bent if inside(L) or not L.planar else sup, layers, s)
    sg = gap_filter(pj, sj, GAP_LAYERS)
    print(f"layers {len(layers)}, curved {sum(not L.planar for L in layers)}; zone {stack.zone_range}")
    print("support area per layer (cut -> after gap) around top:")
    res = measure(layers, pj, sj, sg, tris)

    # ---- flat reference
    flat = PlanarField(s.layer_height_mm, s.initial_layer_height_mm).layers(top)
    pjf, sjf = [], []
    for L in flat:
        pjf.append(P._cut(P._Job(bent, L), s)); sjf.append(P._cut(P._Job(sup, L), s))
    sgf = gap_filter(pjf, sjf, GAP_LAYERS)
    resf = measure(flat, pjf, sjf, sgf, tris)

    print(f"\n=== gap table (anchor z={anchor_z}), N={GAP_LAYERS}, {len(res['xy'])} columns / {len(resf['xy'])} flat ===")
    for name, r in (("curved field", res), ("flat layers", resf)):
        print(f"[{name}]")
        print("  support top (nozzle z) to underside, mm:  ", stats(r['gap_u']))
        print("  support top to part's lowest layer bottom:", stats(r['gap_p']))
        print("  empty layers between (j0-k_top-1):         ", sorted(set(r['gap_layers'].tolist())))
        print("  top support layer index range:            ", r['k_top'].min(), r['k_top'].max())
    # no gap filter: what N=0 would give
    print("timings s:", {k: round(v, 3) for k, v in T.items()})
    return dict(layers=layers, flat=flat, res=res, resf=resf, pj=pj, sg=sg, sj=sj, tris=tris, T=T)

if __name__ == "__main__":
    out = main(float(sys.argv[1]) if len(sys.argv) > 1 else 6.0)
    import pickle
    np.savez("../../out/spikes/supports_in_field/res.npz", **{f"c_{k}": v for k, v in out['res'].items()}, **{f"f_{k}": v for k, v in out['resf'].items()})
