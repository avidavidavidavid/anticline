"""Side-view table at x = 90 from res.npz (matplotlib is not installed)."""
import numpy as np
d = np.load("../../out/spikes/supports_in_field/res.npz")
def row(p):
    m = np.abs(d[f"{p}_xy"][:, 0] - 90.0) < 0.13; xy = d[f"{p}_xy"][m]; o = np.argsort(xy[:, 1])
    return {k: d[f"{p}_{k}"][m][o] for k in ("ztop", "zpbot", "zu", "k_top", "j0")} | {"y": xy[o, 1]}
c, f = row("c"), row("f")
print(" y     | curved: k_top  support top  part-bottom  gap_u | flat: support top  gap_u")
for i in range(0, len(c["y"]), 3):
    print(f"{c['y'][i]:6.2f} | {int(c['k_top'][i]):6d}  {c['ztop'][i]:10.3f}  {c['zpbot'][i]:10.3f}  {c['zu'][i]-c['ztop'][i]:6.3f} | {f['ztop'][i]:14.3f}  {f['zu'][i]-f['ztop'][i]:6.3f}")
