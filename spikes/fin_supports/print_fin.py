"""Q4: what does supports.support_fill give for thin fins, vs a dedicated open-path printer?

Run:  uv run --no-sync python spikes/fin_supports/print_fin.py
Fin = a 20 mm long rectangle of thickness t (flat ends), bead width 0.4 mm.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import numpy as np
import fins as F
from anticline.slicing.geometry import Region
from anticline.slicing.supports import SupportLayer, support_fill

OUT = Path("out/spikes/fin_supports")
BEAD = 0.4
L = 20.0


def plen(p):
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def open_path(n: int, length: float, bead=BEAD):
    """Dedicated printer: n parallel beads joined by U-turns into ONE open path (serpentine).

    Bead centres at (k - (n-1)/2) * bead across the fin, running between x = bead/2 and
    length - bead/2 so the outer edge of the bead sits on the fin end. Returns a (k, 2) polyline.
    """
    pts = []
    for k in range(n):
        y = (k - (n - 1) / 2) * bead
        xs = (bead / 2, length - bead / 2)
        pts += [(xs[0], y), (xs[1], y)] if k % 2 == 0 else [(xs[1], y), (xs[0], y)]
    return np.array(pts)


def covered(polys, area_region):
    """Fraction of the fin area covered by beads (buffered paths) and the bead area outside it."""
    if not polys:
        return 0.0, 0.0
    beads = F.buffer_lines(polys, BEAD / 2)
    inside = Region(beads.cross_section ^ area_region.cross_section).area
    return inside / area_region.area, (beads.area - inside)


rows = [f"fin length {L} mm, bead {BEAD} mm. support_fill(width=0.4, density 15, hollow as noted)",
        f"{'t mm':>5} {'beads':>5} {'mode':>14} {'loops':>5} {'polylines':>9} {'path mm':>8} {'starts':>6} {'covered':>8} {'bead overhang mm2':>17}"]
for t in (0.4, 0.6, 0.8, 1.2, 1.6):
    area = F.poly([(0, -t / 2), (L, -t / 2), (L, t / 2), (0, t / 2)])
    for hollow in (True, False):
        for loops in (1, 2):
            layer = SupportLayer(area, Region.empty(), area, hollow=hollow)
            grid, iface, walls = support_fill(layer, width_mm=BEAD, density_pct=15.0, wall_loops=loops)
            polys = [np.asarray(w) for w in walls] + [np.asarray(g) for g in grid] + [np.asarray(i) for i in iface]
            cov, over = covered(polys, area)
            rows.append(f"{t:5.1f} {t/BEAD:5.1f} {'hollow' if hollow else 'grid+wall':>14} {loops:5d} {len(polys):9d} "
                        f"{sum(plen(p) for p in polys):8.1f} {len(polys):6d} {cov:8.2f} {over:17.2f}")
rows += ["", "dedicated open path (serpentine, one polyline per fin per layer):",
         f"{'beads':>5} {'t mm':>5} {'path mm':>8} {'starts':>6} {'covered':>8} {'bead overhang mm2':>17}"]
for n in (1, 2, 3):
    t = n * BEAD
    area = F.poly([(0, -t / 2), (L, -t / 2), (L, t / 2), (0, t / 2)])
    p = open_path(n, L)
    cov, over = covered([p], area)
    rows.append(f"{n:5d} {t:5.1f} {plen(p):8.1f} {1:6d} {cov:8.2f} {over:17.2f}")
text = "\n".join(rows)
(OUT / "print_fin.txt").write_text(text)
print(text)
