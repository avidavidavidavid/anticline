"""Cost of many branch solids: build, union, subtract part, cut along the field (throwaway)."""
import time, numpy as np, manifold3d as m3d
from common import *
from anticline.slicing.geometry import Solid, GeometryError
from anticline.slicing import planner as P
from spike import XY_GAP

def cyl(a, b, r):
    d = b - a; L = np.linalg.norm(d); z = d / L
    x = np.cross(z, [1, 0, 0] if abs(z[0]) < .9 else [0, 1, 0]); x /= np.linalg.norm(x); y = np.cross(z, x)
    M = np.column_stack([x, y, z, a])
    return m3d.Manifold.cylinder(L, r, r, 12).transform(M)

def branches(n, rng, region, r=0.6):
    parts = []
    for _ in range(n):
        tip = np.array([rng.uniform(region[0], region[1]), rng.uniform(region[2], region[3]), 4.7])
        foot = tip + [rng.uniform(-3, 3), rng.uniform(-3, 3), 0]; foot[2] = 0
        mid = (tip + foot) / 2 + [rng.uniform(-1, 1), rng.uniform(-1, 1), 0]
        pts = [foot, mid, tip]
        for a, b in zip(pts, pts[1:]): parts.append(cyl(a, b, r))
        for p in pts: parts.append(m3d.Manifold.sphere(r, 8).translate(p))
    return parts

def run(n, region, label):
    s, lim = machine_settings(); part = part_body()
    rng = np.random.default_rng(1)
    pm = Solid.from_bodies([part]).manifold
    grown = pm.minkowski_sum(m3d.Manifold.cylinder(1e-3, XY_GAP, XY_GAP, 24, True))
    bent = P._solid([part]); stack = P._part_stack(part, [anchor_body(6.0)], bent, s, lim)
    z0, z1 = stack.zone_range; layers = stack.field.layers(10.0)
    t0 = time.perf_counter(); parts = branches(n, rng, region); t1 = time.perf_counter()
    u = m3d.Manifold.batch_boolean(parts, m3d.OpType.Add); u.volume(); t2 = time.perf_counter()
    sup = Solid(u - grown); sup.volume; t3 = time.perf_counter()
    sb = sup.trimmed(z0, z1).refined(P.CURVED_REFINE_MM); sb.volume; t4 = time.perf_counter()
    try:
        for L in layers:
            P._cut(P._Job(sb if (L.top_z > z0 and L.top_z - L.thickness < z1) or not L.planar else sup, L), s)
        err = ""
    except Exception as e:
        err = f"  -> {type(e).__name__}: {str(e)[:80]}"
    t5 = time.perf_counter()
    tri = len(sb.manifold.to_mesh().tri_verts)
    print(f"{label}: n={n} primitives={len(parts)} tris(refined)={tri} | primitives {t1-t0:.2f}s union {t2-t1:.2f}s minus part {t3-t2:.2f}s trim+refine {t4-t3:.2f}s cut 58 layers {t5-t4:.2f}s{err}")

if __name__ == "__main__":
    inside = (85.5, 94.5, 93.0, 97.2)
    for n in (20, 100, 400): run(n, inside, "inside shadow")
    run(100, (80.0, 100.0, 88.0, 102.0), "leaning past footprint")
