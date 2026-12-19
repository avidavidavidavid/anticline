"""Q2 extra: at what fin spacing s does wave_band start to leave fallback? (rect, parallel fins)

Run:  uv run --no-sync python spikes/fin_supports/spacing_break.py
Two fins (or one) far from every edge, so only the spacing between them matters.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import numpy as np
import fins as F
import waves_seed as W
from anticline.slicing import waves

OUT = Path("out/spikes/fin_supports")
sh = F.Shape("strip", [(0, 0), (40, 0), (40, 40), (0, 40)], [])   # no supported edge: fins only
rows = ["two fins at y = 20 +- s/2 across a 40 x 40 island, waves span 5.0; fallback strip between them",
        f"{'s mm':>6} {'half s':>7} {'fallback mm2':>12} {'uncovered gap mm (fallback / 40)':>34}"]
for s in (6, 8, 9, 9.5, 10, 10.2, 10.4, 10.6, 11, 12):
    fins = [np.array([[0.5, 20 - s / 2], [39.5, 20 - s / 2]]), np.array([[0.5, 20 + s / 2], [39.5, 20 + s / 2]])]
    band, ov, _ = W.run(sh, fins, 0)
    # margins outside the two fins are always lost to the edges; subtract nothing, report between-fin loss only
    mid = F.poly([(0, 20 - s / 2), (40, 20 - s / 2), (40, 20 + s / 2), (40, 20 + s / 2 ), (0, 20 + s / 2)])
    from anticline.slicing.geometry import Region
    loss = Region(band.fallback.cross_section ^ mid.cross_section).area
    rows.append(f"{s:6.1f} {s/2:7.2f} {band.fallback.area:12.2f} {loss/40:34.2f}")
text = "\n".join(rows)
(OUT / "spacing_break.txt").write_text(text)
print(text)
