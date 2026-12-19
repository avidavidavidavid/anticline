"""Q1: layout strategies x three shapes. Text table plus SVG pictures.

Run from the worktree root:  uv run --no-sync python spikes/fin_supports/layout.py [R_mm]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import fins as F

OUT = Path("out/spikes/fin_supports")
R = float(sys.argv[1]) if len(sys.argv) > 1 else F.R_DEFAULT


def svg_panel(sh, fins, title, ox, oy, scale=6.0):
    """One panel as SVG text (y flipped so the supported edge is at the bottom)."""
    H = sh.outline[:, 1].max()
    def P(p):
        return f"{ox + p[0] * scale:.1f},{oy + (H - p[1]) * scale:.1f}"
    s = [f'<text x="{ox}" y="{oy - 6}" font-size="11" font-family="monospace">{title}</text>']
    s.append('<polygon points="' + " ".join(P(p) for p in sh.outline) + '" fill="#eef" stroke="#448" stroke-width="1"/>')
    for a, b in sh.edges:
        s.append(f'<line x1="{P(a).split(",")[0]}" y1="{P(a).split(",")[1]}" x2="{P(b).split(",")[0]}" y2="{P(b).split(",")[1]}" stroke="#2a2" stroke-width="4"/>')
    d = F.dist_pts_segs(sh.pts, F.segments(fins)) if fins else np.full(len(sh.pts), np.inf)
    d = np.minimum(d, sh.edge_dist(sh.pts))
    for p in sh.pts[d > R + 1e-6][::3]:
        s.append(f'<circle cx="{P(p).split(",")[0]}" cy="{P(p).split(",")[1]}" r="1" fill="#e22"/>')
    for ln in fins:
        s.append('<polyline points="' + " ".join(P(p) for p in ln) + f'" fill="none" stroke="#000" stroke-width="{F.FIN_W * scale:.1f}" stroke-linecap="butt"/>')
    return "\n".join(s)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    lines = [f"R = {R:.2f} mm (reach {F.SPAN_LIMIT} mm, margin {100 * (1 - R / F.SPAN_LIMIT):.0f} %), fin {F.FIN_W} mm",
             "raw = strategy alone; +fill = plus x-parallel fins through the farthest uncovered point until max dist <= R",
             "maxd/unc: Euclidean distance to nearest fin or supported edge; uncovered area exact (Region offset)",
             "corners = free convex corners: met (a fin centre line within 1.0 mm) / total, farthest corner distance", ""]
    hdr = f"{'shape':10} {'strategy':12} {'mode':6} {'fins':>4} {'len mm':>7} {'maxd':>6} {'unc mm2':>8} {'corners':>8} {'cmax':>5} {'cross':>5}"
    lines.append(hdr)
    results = {}
    for sh in F.shapes():
        panels = []
        for name, fn in F.STRATS.items():
            raw = fn(sh, R)
            full, added = F.fill(sh, raw, R)
            for mode, fs in (("raw", raw), ("+fill", full)):
                c = F.coverage(sh, fs, R)
                results[(sh.name, name, mode)] = c
                lines.append(f"{sh.name:10} {name:12} {mode:6} {c['nfins']:4d} {c['length']:7.1f} {c['maxd']:6.2f} {c['unc']:8.1f} "
                             f"{c['corners_met']}/{c['corners']:<6} {c['corner_max']:5.1f} {F.crossings(fs):5d}")
                panels.append((f"{name} {mode} L={c['length']:.0f}", sh, fs))
        W = int(sh.outline[:, 0].max() * 6 + 30)
        Hh = int(sh.outline[:, 1].max() * 6 + 40)
        body = []
        for i, (t, s_, fs) in enumerate(panels):
            col, row = i % 2, i // 2
            body.append(svg_panel(s_, fs, t, 10 + col * W, 25 + row * Hh))
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{2 * W + 20}" height="{6 * Hh + 40}">' + "\n".join(body) + "</svg>"
        (OUT / f"layout_{sh.name}_R{R:.1f}.svg").write_text(svg)
        lines.append("")
    text = "\n".join(lines)
    (OUT / f"layout_table_R{R:.1f}.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
