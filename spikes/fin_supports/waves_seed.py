"""Q2: wave_band with below = supported footprint + fin tops. Fallback area per strategy.

Run from the worktree root:  uv run --no-sync python spikes/fin_supports/waves_seed.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fins as F
from anticline.slicing import waves
from anticline.slicing.geometry import Region

OUT = Path("out/spikes/fin_supports")
REACH = 0.2    # planner passes the layer thickness as detect_overhang's reach


def layer_for(sh):
    """(outline of the layer, part footprint below). The part continues 10 mm under the edge."""
    if sh.edges:
        (a, b) = sh.edges[0]
        leg = F.poly([(a[0], a[1] - 10), (b[0], b[1] - 10), (b[0], b[1]), (a[0], a[1])])
        outline = F.union([sh.D, leg])
        return outline, leg
    return sh.D, Region.empty()


def run(sh, fins, R_note, span=waves.SPAN_LIMIT_MM, w=F.FIN_W):
    outline, below_part = layer_for(sh)
    overhang = waves.detect_overhang(outline, below_part, REACH)
    tops = F.buffer_lines(fins, w / 2) if fins else Region.empty()
    tops = Region(tops.cross_section ^ outline.cross_section) if not tops.is_empty else tops
    below = F.union([below_part, tops])
    t = time.perf_counter()
    band = waves.wave_band(overhang, below, outline, span_limit_mm=span)
    dt = time.perf_counter() - t
    return band, overhang, dt


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    out = ["wave_band(overhang, below=S+fin tops, outline); fin 0.8 mm; overhang = outline - S grown 0.2 mm",
           f"{'shape':10} {'strategy':12} {'R':>4} {'overhang':>9} {'fallback':>9} {'rings':>5} {'ring len':>8} {'ms':>6}"]
    for R in (4.0,):
        for sh in F.shapes():
            # reference: no fins at all (waves from the supported edge only)
            band, ov, dt = run(sh, [], R)
            out.append(f"{sh.name:10} {'no fins':12} {R:4.1f} {ov.area:9.1f} {band.fallback.area:9.2f} {len(band.lines):5d} "
                       f"{sum(l.length_mm for l in band.lines):8.0f} {dt*1000:6.0f}")
            for name, fn in F.STRATS.items():
                fins, _ = F.fill(sh, fn(sh, R), R)
                band, ov, dt = run(sh, fins, R)
                out.append(f"{sh.name:10} {name:12} {R:4.1f} {ov.area:9.1f} {band.fallback.area:9.2f} {len(band.lines):5d} "
                           f"{sum(l.length_mm for l in band.lines):8.0f} {dt*1000:6.0f}")
    # margin sweep for strategy a2 and d on the rect: how much reach can we claim?
    out += ["", "margin sweep (layout built with R = 5.0 * (1 - margin), waves keep span 5.0):",
            f"{'shape':10} {'strategy':12} {'margin':>6} {'R':>5} {'fins':>4} {'fallback mm2':>12}"]
    for sh in F.shapes():
        for name in ("a2_par_edge", "d_corner"):
            for m in (-0.2, -0.1, -0.04, 0.0, 0.1, 0.2, 0.3, 0.4):
                R = 5.0 * (1 - m)
                fins, _ = F.fill(sh, F.STRATS[name](sh, R), R)
                band, ov, _ = run(sh, fins, R)
                out.append(f"{sh.name:10} {name:12} {m*100:5.0f}% {R:5.2f} {len(fins):4d} {band.fallback.area:12.2f}")
    # layout built at R = 5.0 but waves limited to a shorter span (does the margin matter for the waves?)
    out += ["", "waves with a shorter span limit than 5.0 (layout R = 4.0):",
            f"{'shape':10} {'strategy':12} {'span':>5} {'fallback mm2':>12}"]
    for sh in F.shapes():
        fins, _ = F.fill(sh, F.STRATS["a2_par_edge"](sh, 4.0), 4.0)
        for span in (5.0, 4.0, 3.5, 3.0, 2.5):
            band, ov, _ = run(sh, fins, 4.0, span=span)
            out.append(f"{sh.name:10} {'a2_par_edge':12} {span:5.1f} {band.fallback.area:12.2f}")
    text = "\n".join(out)
    (OUT / "waves_seed.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
