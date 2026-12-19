"""Fin layout strategies on a 2D overhang (ADR-0018 spike, throwaway).

Everything is 2D mm. A "fin set" is a list of (k, 2) polylines (centre lines).
Regions come from `anticline.slicing.geometry.Region` (manifold3d CrossSection).
"""
from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np
from scipy.spatial import Voronoi

from anticline.slicing.geometry import Region

FIN_W = 0.8          # fin thickness, mm (2 beads)
SPAN_LIMIT = 5.0     # waves.SPAN_LIMIT_MM
MARGIN = 0.20
R_DEFAULT = SPAN_LIMIT * (1.0 - MARGIN)   # 4.0 mm
GRID_STEP = 0.25     # coverage sample step, mm


# ------------------------------------------------------------------ regions
def poly(points) -> Region:
    pts = np.asarray(points, float)
    area2 = np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1])
    if area2 < 0:
        pts = pts[::-1]
    return Region.from_polygons([pts])


def union(regions) -> Region:
    regions = [r for r in regions if not r.is_empty]
    if not regions:
        return Region.empty()
    return Region(m3d.CrossSection.batch_boolean([r.cross_section for r in regions], m3d.OpType.Add))


def capsule(a, b, r) -> Region:
    """Segment a-b buffered by r (round caps)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    n = np.hypot(*d)
    if n < 1e-9:
        d, n = np.array([1.0, 0.0]), 1e-6
    nx, ny = -d[1] / n * 1e-3, d[0] / n * 1e-3
    thin = poly([a + [nx, ny], b + [nx, ny], b - [nx, ny], a - [nx, ny]])
    return thin.offset(r - 1e-3, round_joins=True)


def buffer_lines(lines, r) -> Region:
    parts = []
    for ln in lines:
        for a, b in zip(ln[:-1], ln[1:]):
            parts.append(capsule(a, b, r))
    return union(parts)


def segments(lines):
    out = []
    for ln in lines:
        for a, b in zip(ln[:-1], ln[1:]):
            out.append((np.asarray(a, float), np.asarray(b, float)))
    return out


def length(lines) -> float:
    return float(sum(np.linalg.norm(np.diff(np.asarray(l), axis=0), axis=1).sum() for l in lines))


# ------------------------------------------------------------------ distance
def dist_pts_segs(pts, segs):
    """Min distance from each point (n,2) to a set of segments."""
    best = np.full(len(pts), np.inf)
    for a, b in segs:
        ab = b - a
        L2 = float(ab @ ab)
        t = np.clip(((pts - a) @ ab) / L2, 0, 1) if L2 > 0 else np.zeros(len(pts))
        proj = a + t[:, None] * ab
        best = np.minimum(best, np.linalg.norm(pts - proj, axis=1))
    return best


def sample_grid(D: Region, step=GRID_STEP):
    P = np.vstack(D.polygons())
    lo, hi = P.min(0), P.max(0)
    xs = np.arange(lo[0] + step / 2, hi[0], step)
    ys = np.arange(lo[1] + step / 2, hi[1], step)
    g = np.stack(np.meshgrid(xs, ys), -1).reshape(-1, 2)
    return g[D.contains(g)]


def clip_line(p0, p1, region: Region, step=0.05):
    """Runs of the line p0-p1 that lie inside region, as (2,2) arrays."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    n = max(int(np.ceil(np.linalg.norm(p1 - p0) / step)), 2)
    t = np.linspace(0, 1, n + 1)
    pts = p0 + t[:, None] * (p1 - p0)
    keep = region.contains(pts)
    runs, start = [], None
    for i, k in enumerate(keep):
        if k and start is None:
            start = i
        if (not k or i == len(keep) - 1) and start is not None:
            end = i if k else i - 1
            if end > start:
                runs.append(np.array([pts[start], pts[end]]))
            start = None
    return runs


# ------------------------------------------------------------------ problem
class Shape:
    """An overhang D, its supported edges (segments) and a name."""

    def __init__(self, name, outline, edges):
        self.name = name
        self.D = poly(outline)
        self.outline = np.asarray(outline, float)
        self.edges = [(np.asarray(a, float), np.asarray(b, float)) for a, b in edges]
        self.inner = self.D.offset(-FIN_W / 2 - 0.05)    # fin bodies stay inside D
        self.pts = sample_grid(self.D)

    def edge_dist(self, pts):
        return dist_pts_segs(pts, self.edges) if self.edges else np.full(len(pts), np.inf)

    def corners(self):
        """Convex vertices of the outline (CCW) not lying on a supported edge."""
        P = self.outline
        n = len(P)
        out = []
        for i in range(n):
            a, v, b = P[i - 1], P[i], P[(i + 1) % n]
            cr = (v[0] - a[0]) * (b[1] - v[1]) - (v[1] - a[1]) * (b[0] - v[0])
            if cr <= 1e-9:
                continue                      # reflex or straight
            if self.edges and dist_pts_segs(v[None], self.edges)[0] < 1e-6:
                continue
            out.append((a, v, b))
        return out


def shapes():
    rect = Shape("rect40x30", [(0, 0), (40, 0), (40, 30), (0, 30)], [((0, 0), (40, 0))])
    ell = Shape("L", [(0, 0), (40, 0), (40, 12), (15, 12), (15, 30), (0, 30)], [((0, 0), (40, 0))])
    isl = Shape("island20", [(0, 0), (20, 0), (20, 20), (0, 20)], [])
    return [rect, ell, isl]


# ------------------------------------------------------------------ coverage
def coverage(sh: Shape, fins, R):
    d = dist_pts_segs(sh.pts, segments(fins)) if fins else np.full(len(sh.pts), np.inf)
    d = np.minimum(d, sh.edge_dist(sh.pts))
    cov = buffer_lines(fins, R) if fins else Region.empty()
    for a, b in sh.edges:
        cov = union([cov, capsule(a, b, R)])
    unc = Region(sh.D.cross_section - cov.cross_section) if not cov.is_empty else sh.D
    corners = sh.corners()
    cd = [dist_pts_segs(v[None], segments(fins))[0] if fins else np.inf for _a, v, _b in corners]
    return dict(maxd=float(d.max()), unc=float(unc.area), length=length(fins), nfins=len(fins),
                corner_max=float(max(cd)) if cd else 0.0, corners=len(cd),
                corners_met=int(sum(c <= FIN_W + 0.2 for c in cd)))


# ------------------------------------------------------------------ strategies
def _tile(lo, hi, R):
    n = max(math.ceil((hi - lo) / (2 * R) - 1e-9), 1)
    s = (hi - lo) / n
    return [lo + s * (k + 0.5) for k in range(n)]


def parallel(sh: Shape, R, angle=0):
    """(a) fins parallel to x (the supported edge), tiled at <= 2R."""
    lo_y, hi_y = sh.outline[:, 1].min(), sh.outline[:, 1].max()
    lo_y = lo_y + R if sh.edges else lo_y
    fins = []
    for y in _tile(lo_y, hi_y, R):
        fins += clip_line((-1, y), (sh.outline[:, 0].max() + 1, y), sh.inner)
    return fins


def parallel_edge(sh: Shape, R):
    """(a2) like (a) but the outermost fin sits at the free edge, so fins meet the corners."""
    lo_y, hi_y = sh.outline[:, 1].min(), sh.outline[:, 1].max()
    hi = hi_y - FIN_W / 2 - 0.12
    if sh.edges:
        n = max(math.ceil(hi / (2 * R) - 1e-9), 1)
        ys = [hi * (k + 1) / n for k in range(n)]
    else:
        lo = lo_y + FIN_W / 2 + 0.05
        n = max(math.ceil((hi - lo) / (2 * R) - 1e-9), 1) + 1
        ys = [lo + (hi - lo) * k / (n - 1) for k in range(n)]
    fins = []
    for y in ys:
        fins += clip_line((-1, y), (sh.outline[:, 0].max() + 1, y), sh.inner)
    return fins


def skeleton(sh: Shape, R):
    """(b) medial axis of D with the supported edges ignored as sources."""
    src = []
    for loop in sh.D.polygons():
        loop = np.vstack([loop, loop[:1]])
        for a, b in zip(loop[:-1], loop[1:]):
            n = max(int(np.ceil(np.linalg.norm(b - a) / 0.4)), 1)
            for t in np.arange(n) / n:
                src.append(a + t * (b - a))
    src = np.array(src)
    if sh.edges:
        src = src[sh.edge_dist(src) > 0.05]
    big = 500.0
    far = np.array([[big * math.cos(a), big * math.sin(a)] for a in np.linspace(0, 2 * math.pi, 9)[:-1]]) + src.mean(0)
    vor = Voronoi(np.vstack([src, far]))
    fins = []
    ns = len(src)
    for (i, j), rv in zip(vor.ridge_points, vor.ridge_vertices):
        if -1 in rv or i >= ns or j >= ns:
            continue
        # drop the hairs between neighbouring samples of one edge (arc test via distance)
        if np.linalg.norm(src[i] - src[j]) < 1.0:
            continue
        a, b = vor.vertices[rv[0]], vor.vertices[rv[1]]
        if np.linalg.norm(a - b) < 1e-6:
            continue
        fins += clip_line(a, b, sh.inner)
    return fins


def rib_perimeter(sh: Shape, R):
    """(c) rib inset R from the free boundary; parts near the supported edge dropped."""
    ring = sh.D.offset(-R)
    fins = []
    for loop in ring.polygons():
        loop = np.vstack([loop, loop[:1]])
        pts = []
        for a, b in zip(loop[:-1], loop[1:]):
            n = max(int(np.ceil(np.linalg.norm(b - a) / 0.2)), 1)
            pts += [a + t * (b - a) for t in np.arange(n) / n]
        pts.append(loop[-1])
        pts = np.array(pts)
        keep = sh.edge_dist(pts) > R + 0.5 if sh.edges else np.ones(len(pts), bool)
        run = []
        for p, k in zip(pts, keep):
            if k:
                run.append(p)
            elif len(run) > 1:
                fins.append(_simplify(np.array(run)))
                run = []
            else:
                run = []
        if len(run) > 1:
            fins.append(_simplify(np.array(run)))
    return fins


def _simplify(p):
    """Keep only the vertices where the direction changes."""
    keep = [0]
    for i in range(1, len(p) - 1):
        a, b = p[i] - p[keep[-1]], p[i + 1] - p[i]
        if abs(a[0] * b[1] - a[1] * b[0]) > 1e-6 * max(np.linalg.norm(a) * np.linalg.norm(b), 1e-9):
            keep.append(i)
    keep.append(len(p) - 1)
    return p[keep]


def corner_fins(sh: Shape, R):
    """(d) a fin along each free convex corner's bisector, length 2R (guess)."""
    fins = []
    for a, v, b in sh.corners():
        u1, u2 = (a - v) / np.linalg.norm(a - v), (b - v) / np.linalg.norm(b - v)
        bis = u1 + u2
        bis /= np.linalg.norm(bis)
        half = math.acos(np.clip(u1 @ u2, -1, 1)) / 2
        start = FIN_W / 2 / math.sin(half) + 0.05
        fins += clip_line(v + bis * start, v + bis * (start + 2 * R), sh.inner)
    return fins


def crossed(sh: Shape, R):
    """(e) parallel fins at 2R plus perpendicular fins at 4R (guess, the stiffeners)."""
    fins = parallel(sh, R)
    lo_x, hi_x = sh.outline[:, 0].min(), sh.outline[:, 0].max()
    ymax = sh.outline[:, 1].max() + 1
    for x in _tile(lo_x, hi_x, 2 * R):
        fins += clip_line((x, -1), (x, ymax), sh.inner)
    return fins


def crossings(fins) -> int:
    """Number of proper crossings between fin segments."""
    segs = segments(fins)
    n = 0
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            (a, b), (c, d) = segs[i], segs[j]
            r, s = b - a, d - c
            den = r[0] * s[1] - r[1] * s[0]
            if abs(den) < 1e-9:
                continue
            t = ((c - a)[0] * s[1] - (c - a)[1] * s[0]) / den
            u = ((c - a)[0] * r[1] - (c - a)[1] * r[0]) / den
            if 1e-6 < t < 1 - 1e-6 and 1e-6 < u < 1 - 1e-6:
                n += 1
    return n


def fill(sh: Shape, fins, R, max_new=40):
    """Add x-parallel fins through the farthest uncovered point until max dist <= R.

    The fin is the horizontal run (inside the fin-safe region) nearest to the point,
    trying small y shifts so a point within 0.45 mm of a free edge still gets a fin.
    Stops early if a new fin does not bring that point within R.
    """
    fins = list(fins)
    added = 0
    while added < max_new:
        d = dist_pts_segs(sh.pts, segments(fins)) if fins else np.full(len(sh.pts), np.inf)
        d = np.minimum(d, sh.edge_dist(sh.pts))
        if d.max() <= R + 1e-6:
            break
        p = sh.pts[int(np.argmax(d))]
        best, best_d = None, 1e9
        for dy in (0, 0.2, -0.2, 0.4, -0.4, 0.6, -0.6, 0.8, -0.8, 1.2, -1.2):
            for r in clip_line((p[0] - 200, p[1] + dy), (p[0] + 200, p[1] + dy), sh.inner):
                dd = dist_pts_segs(p[None], [(r[0], r[1])])[0]
                if dd < best_d - 1e-9:
                    best, best_d = r, dd
        if best is None or best_d > R:
            break
        fins.append(best)
        added += 1
    return fins, added


STRATS = {
    "a1_parallel": parallel,
    "a2_par_edge": parallel_edge,
    "b_skeleton": skeleton,
    "c_rib+inner": rib_perimeter,
    "d_corner": corner_fins,
    "e_crossed": crossed,
}
