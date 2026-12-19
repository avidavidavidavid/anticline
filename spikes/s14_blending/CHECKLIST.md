# S14 blending prototype: owner checklist

Run from the repo root. Results are in docs/research/s14-blending-prototype.md.

- [ ] `uv run python -I spikes/s14_blending/run.py` finishes in under 30 s and prints sections (a), (b1), (b2), (c).
- [ ] Roof, linear row: N = 11, z0 = 2.800, t_min 0.120 (+/- 0.001), t_max 0.2000, |S_N - T| < 0.01, slope 5.00.
- [ ] Every linear and fade-top row has `clamped` = 0 (the clamp never changes a correct interpolation).
- [ ] Smoothstep rows are marked `*` and show t_min < 0.12 or t_max > 0.2 (eased weights break the bounds).
- [ ] `[check] raster(angled_surface)` error is below 1e-6 mm.
- [ ] Sweep sections: "after" max slope is 11.50 deg and the anchor gap is nonzero for the 20 and 14 deg V.
- [ ] `uv run python -I spikes/s14_blending/run.py --dx 0.2 --sweep-dx 0.25` gives the same N, z0 and slopes.
- [ ] `git status` shows nothing changed in src/ or tests/.
