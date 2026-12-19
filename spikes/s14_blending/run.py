"""S14 blending prototype (throwaway). Run: uv run python spikes/s14_blending/run.py [--dx 0.1]

Per-column interpolation between a flat base and a height-function anchor T(x, y), with the
sizing rule of PLAN 2.1, eased weights, blend back to flat, stacked copies, a slope-limiting
sweep and a thickness clamp check. numpy/scipy only; reads src/ read-only (tessellate_step).
"""

from __future__ import annotations

import argparse
import math
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
H, R = 0.2, 0.6
TMIN = max(0.0, R * H)  # profile minimum assumed below r*h
LIMIT_DEG = 11.5
PILLAR = 20.0
EPS = 1e-9

Wfn = Callable[[np.ndarray], np.ndarray]


def lin(u: np.ndarray) -> np.ndarray:
    return u


def smooth(u: np.ndarray) -> np.ndarray:
    return u * u * (3 - 2 * u)


def mix(a: float) -> Wfn:
    return lambda u: (1 - a) * u + a * smooth(u)


WEIGHTS: dict[str, Wfn] = {
    "linear": lin,
    "smoothstep": smooth,
    "mix25": mix(0.25),
    "mix50": mix(0.5),
}


# ---------------------------------------------------------------- grids and anchors
class Grid:
    def __init__(self, lx: float, ly: float, dx: float) -> None:
        self.dx = dx
        self.x = np.linspace(0, lx, round(lx / dx) + 1)
        self.y = np.linspace(0, ly, round(ly / dx) + 1)
        self.X, self.Y = np.meshgrid(self.x, self.y)
        wx = np.full(self.x.size, dx)
        wx[[0, -1]] /= 2
        wy = np.full(self.y.size, dx)
        wy[[0, -1]] /= 2
        self.area = np.outer(wy, wx)  # trapezoid cell area per node

    def mean(self, a: np.ndarray) -> float:
        return float((a * self.area).sum() / self.area.sum())


def slope_deg(g: Grid, s: np.ndarray) -> float:
    gy, gx = np.gradient(s, g.dx)
    return float(np.degrees(np.arctan(np.hypot(gx, gy).max())))


def raster(g: Grid, verts: np.ndarray, faces: np.ndarray, x0: float, y0: float) -> np.ndarray:
    """Max-z height field of a triangle mesh on the grid (node sampling, barycentric)."""
    t = np.full(g.X.shape, -np.inf)
    for f in faces:
        a, b, c = verts[f] - [x0, y0, 0]
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-12:
            continue  # vertical face
        i0 = max(0, int(np.floor(min(a[1], b[1], c[1]) / g.dx)))
        i1 = min(g.y.size - 1, int(np.ceil(max(a[1], b[1], c[1]) / g.dx)))
        j0 = max(0, int(np.floor(min(a[0], b[0], c[0]) / g.dx)))
        j1 = min(g.x.size - 1, int(np.ceil(max(a[0], b[0], c[0]) / g.dx)))
        X, Y = g.X[i0 : i1 + 1, j0 : j1 + 1], g.Y[i0 : i1 + 1, j0 : j1 + 1]
        l1 = ((b[1] - c[1]) * (X - c[0]) + (c[0] - b[0]) * (Y - c[1])) / den
        l2 = ((c[1] - a[1]) * (X - c[0]) + (a[0] - c[0]) * (Y - c[1])) / den
        l3 = 1 - l1 - l2
        ok = (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
        z = l1 * a[2] + l2 * b[2] + l3 * c[2]
        sub = t[i0 : i1 + 1, j0 : j1 + 1]
        sub[ok] = np.maximum(sub[ok], z[ok])
    if np.isinf(t).any():
        raise RuntimeError("raster left holes")
    return t


def load_mesh(name: str) -> tuple[np.ndarray, np.ndarray]:
    from anticline.io.step_mesh import tessellate_step

    m = tessellate_step(ROOT / "3d_models" / f"{name}.STEP", linear_deflection_mm=0.01)
    return np.asarray(m.vertices, dtype=float), np.asarray(m.faces)


# ---------------------------------------------------------------- sizing (PLAN 2.1)
def size_below(
    tmin_: float, tmax_: float, w: Wfn, n0: int, nmax: int = 400
) -> tuple[int, float] | None:
    """Smallest N (>= n0) and boundary-aligned z0 so every column thickness is in [TMIN, H]."""
    for n in range(n0, nmax + 1):
        dw = np.diff(w(np.arange(n + 1) / n))
        if dw.min() <= 0:
            continue
        lo = tmax_ - H / dw.max()
        hi = tmin_ - TMIN / dw.min()
        z0 = max(H, H * math.ceil(lo / H - EPS))
        if z0 <= hi + EPS:
            return n, z0
    return None


def size_above(
    tmin_: float, tmax_: float, w: Wfn, m0: int, mmax: int = 400
) -> tuple[int, float] | None:
    """Smallest M and boundary-aligned flat level Z1 for a blend T -> Z1."""
    for m in range(m0, mmax + 1):
        dw = np.diff(w(np.arange(m + 1) / m))
        if dw.min() <= 0:
            continue
        hi = tmin_ + H / dw.max()
        lo = tmax_ + TMIN / dw.min()
        z1 = H * math.ceil(lo / H - EPS)
        if z1 <= hi + EPS:
            return m, z1
    return None


def n_start(dt: float) -> int:
    return max(1, math.ceil(dt / (H - TMIN) - EPS))


# ---------------------------------------------------------------- evaluation
def evaluate(g: Grid, base: np.ndarray, target: np.ndarray, w: Wfn, n: int) -> dict[str, float]:
    """Layers S_k = base + w(k/n) (target - base). Returns thickness/slope/landing/volume stats."""
    ws = w(np.arange(n + 1) / n)
    prev = base + ws[0] * (target - base)
    tmn, tmx, ratio, slope, vol = math.inf, -math.inf, 0.0, 0.0, 0.0
    clamp_cells, clamp_max = 0, 0.0
    for k in range(1, n + 1):
        s = base + ws[k] * (target - base)
        th = np.abs(s - prev)
        tmn, tmx = min(tmn, th.min()), max(tmx, th.max())
        ratio = max(ratio, th.max() / th.min()) if th.min() > 0 else math.inf
        slope = max(slope, slope_deg(g, s))
        vol += float((th * g.area).sum())
        bad = (th < TMIN - 1e-7) | (th > H + 1e-7)
        clamp_cells += int(bad.sum())
        clamp_max = max(clamp_max, float(np.maximum(TMIN - th, th - H).max()))
        prev = s
    expect = float((np.abs(target - base) * g.area).sum())
    return {
        "tmin": tmn, "tmax": tmx, "ratio": ratio, "slope": slope,
        "land": float(np.abs(prev - target).max()),
        "vol_rel": abs(vol - expect) / expect,
        "clamp_cells": clamp_cells, "clamp_max": clamp_max,
    }  # fmt: skip


def row(label: str, n: int | str, z: float | str, ev: dict[str, float], t: float) -> str:
    zs = f"{z:7.3f}" if not isinstance(z, str) else f"{z:>7}"
    return (
        f"{label:<11}|{n!s:>4}|{zs}|{ev['tmin']:7.4f}|{ev['tmax']:7.4f}|{ev['ratio']:6.3f}|"
        f"{ev['slope']:6.2f}|{ev['land']:8.1e}|{ev['vol_rel']:8.1e}|"
        f"{ev['clamp_cells']:7d}|{ev['clamp_max']:7.4f}|{t * 1000:6.0f}"
    )


HDR = (
    "weight     |   N |   z0/Z1| t_min  | t_max  | t-rat | slope | |S_N-T| | vol err|"
    " clamped| clampMx| ms\n" + "-" * 118
)


def part_a(name: str, g: Grid, t: np.ndarray, out: list[str]) -> dict[str, tuple[int, float]]:
    tmn, tmx = float(t.min()), float(t.max())
    n0 = n_start(tmx - tmn)
    out.append(
        f"\n## (a) {name}: T in [{tmn:.4f}, {tmx:.4f}] dT={tmx - tmn:.4f}, "
        f"slope(T)={slope_deg(g, t):.2f} deg, formula N={n0}, "
        f"ideal z0=Tmax-N*h={tmx - n0 * H:.4f}, grid {t.shape[1]}x{t.shape[0]}"
    )
    out.append(HDR)
    sizes: dict[str, tuple[int, float]] = {}
    ref: tuple[int, float] | None = None
    for wn, w in WEIGHTS.items():
        t0 = time.perf_counter()
        sz = size_below(tmn, tmx, w, n0)
        label, note = wn, ""
        if sz is None:
            sz = ref if ref is not None else (n0, tmx - n0 * H)
            label, note = wn + "*", " (*infeasible: linear sizing forced)"
        else:
            sizes[wn] = sz
            ref = ref or sz
        ev = evaluate(g, np.full_like(t, sz[1]), t, w, sz[0])
        out.append(row(label, sz[0], sz[1], ev, time.perf_counter() - t0) + note)
    return sizes


def part_b(name: str, g: Grid, t: np.ndarray, sizes: dict[str, tuple[int, float]], out: list[str]) -> None:
    tmn, tmx = float(t.min()), float(t.max())
    m0 = n_start(tmx - tmn)
    out.append(f"\n## (b1) {name}: blend_to_neutral, T -> flat Z1 (pillar top {PILLAR})")
    out.append(HDR)
    for wn in ("linear", "mix25"):
        t0 = time.perf_counter()
        sz = size_above(tmn, tmx, WEIGHTS[wn], m0)
        if sz is None:
            out.append(f"{wn:<11}| infeasible")
            continue
        ev = evaluate(g, np.full_like(t, sz[1]), t, WEIGHTS[wn], sz[0])
        below = sizes.get(wn)
        extra = f" DOES NOT FIT: Z1 {sz[1]:.1f} > {PILLAR}" if sz[1] > PILLAR else ""
        if below and not extra:
            nl = below[1] / H
            extra = (
                f" flat-below {nl:.0f} + blend {below[0]} + anchor + blend {sz[0]} "
                f"-> flat from {sz[1]:.2f}, {round((PILLAR - sz[1]) / H)} flat layers to top"
            )
        out.append(row(wn, sz[0], sz[1], ev, time.perf_counter() - t0) + extra)

    # continue: stack copies T + j*h
    t0 = time.perf_counter()
    jmax = int(np.floor((PILLAR - tmn) / H + EPS))
    j_first = math.floor((PILLAR - tmx) / H) + 1  # first j where the highest column leaves
    j_all = math.floor((PILLAR - tmn) / H) + 1  # first j where the whole layer is gone
    rem = PILLAR - (t + np.floor((PILLAR - t) / H + EPS) * H)  # thickness of the cut last layer
    rem = np.where(rem < EPS, H, rem)
    a = g.area
    f = lambda m: float((a * m).sum() / a.sum())  # noqa: E731
    inb = f(rem >= TMIN)
    split = f((rem < TMIN) & (rem >= 2 * TMIN - H - EPS))
    drop = f(rem < 2 * TMIN - H - EPS)
    zs = [t.max() + j * H for j in range(0, 1)]
    out.append(f"\n## (b2) {name}: continue, stacked copies S_j = T + j*h")
    out.append(
        f"- x,y footprint unchanged (vertical shifts); z stays in [{t.min():.3f}, {PILLAR}] "
        f"until cut by the top plane; first layer to leave the part: j={j_first} "
        f"(T_max + j*h = {zs[0] + j_first * H:.3f}); last partially present: j={j_all - 1}; "
        f"layers above the anchor: {jmax}-{jmax + 1} depending on column; wedge layers "
        f"(partially cut) = {j_all - j_first}"
    )
    out.append(
        f"- cut last layer thickness r in (0, h]: r >= t_min: {inb * 100:.1f}% of area; "
        f"t_min > r >= 2 t_min - h ({2 * TMIN - H:.2f}; split with previous layer): {split * 100:.1f}%; "
        f"r < {2 * TMIN - H:.2f} (must merge/drop, previous layer would exceed h): {drop * 100:.1f}%"
    )
    # whole-height fade: blend_to_neutral with Z1 = pillar top
    m = math.ceil((PILLAR - tmn) / H - EPS)
    ev = evaluate(g, np.full_like(t, PILLAR), t, lin, m)
    out.append(f"- alternative 'fade-to-top': linear blend T -> flat {PILLAR} over M={m} layers:")
    out.append(HDR)
    out.append(row("fade-top", m, PILLAR, ev, time.perf_counter() - t0))


# ---------------------------------------------------------------- (c) sweep
def cone_envelope(s: np.ndarray, dx: float, lim: float) -> np.ndarray:
    """Largest Lipschitz(tan lim) function <= s : min_q s(q) + L |p - q| (exact, on grid nodes)."""
    spread = float(s.max() - s.min())
    rad = int(math.ceil(spread / (math.tan(math.radians(lim)) * dx))) + 1
    ax = np.arange(-rad, rad + 1)
    d = np.hypot(*np.meshgrid(ax, ax)) * dx
    fp = d <= rad * dx
    struct = -math.tan(math.radians(lim)) * d
    return ndimage.grey_erosion(s, footprint=fp, structure=struct, mode="constant", cval=np.inf)


def part_c(label: str, deg: float, g: Grid, out: list[str]) -> None:
    t0 = time.perf_counter()
    t = 10.0 + math.tan(math.radians(deg)) * np.abs(g.Y - g.y.mean())
    t = t - g.mean(t) + 10.0
    tmn, tmx = float(t.min()), float(t.max())
    n = n_start(tmx - tmn)
    z0 = max(H, H * math.ceil((tmx - n * H) / H - EPS))
    base = np.full_like(t, z0)
    ws = np.arange(n + 1) / n
    layers = [z0 + ws[k] * (t - z0) for k in range(n + 1)]
    s = [None] * (n + 1)
    s[n] = cone_envelope(layers[n], g.dx, LIMIT_DEG)
    for k in range(n - 1, -1, -1):
        s[k] = cone_envelope(np.minimum(layers[k], s[k + 1] - TMIN), g.dx, LIMIT_DEG)
    th = np.array([s[k + 1] - s[k] for k in range(n)])
    pre = max(slope_deg(g, x) for x in layers)
    post = max(slope_deg(g, x) for x in s)
    gap = t - s[n]
    # "unprintable" = the part of the blend zone between the anchor and the limited top layer
    vol_gap = float((gap * g.area).sum())
    n_over = int((th > H + 1e-7).sum())
    out.append(f"\n## (c) sweep on {label}: T in [{tmn:.3f}, {tmx:.3f}], grid dx={g.dx}")
    out.append(
        f"- sizing N={n}, z0={z0:.2f}; before sweep: max layer slope {pre:.2f} deg; after: {post:.2f} deg "
        f"(limit {LIMIT_DEG})"
    )
    out.append(
        f"- after sweep: thickness [{th.min():.4f}, {th.max():.4f}] (h={H}); cells with t > h: "
        f"{n_over} of {th.size}; max |S_N - T| = {gap.max():.3f} mm at mean {g.mean(gap):.3f}; "
        f"anchor-minus-top-layer volume {vol_gap:.1f} mm3 (cannot be printed by layers)"
    )
    out.append(f"- run time {(time.perf_counter() - t0) * 1000:.0f} ms")


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dx", type=float, default=0.1)
    ap.add_argument("--sweep-dx", type=float, default=0.5)
    args = ap.parse_args()
    out: list[str] = [f"h={H} r={R} t_min={TMIN:.3f} limit={LIMIT_DEG} deg dx={args.dx}"]

    # roof (analytic) + cross-check against the tessellated STEP
    g = Grid(10, 10, args.dx)
    t_roof = 4.125 + 0.0875 * g.Y
    sizes = part_a("roof (analytic)", g, t_roof, out)
    print("\n".join(out))
    out.clear()

    # raster validation on angled_surface (checks the rasteriser, not the physics)
    t0 = time.perf_counter()
    g20 = Grid(20, 20, args.dx)
    v, f = load_mesh("angled_surface")
    t_ang_r = raster(g20, v, f, -10, -10)
    t_ang = 10.0 + 0.087488664 * (g20.Y - 10)
    out.append(
        f"\n[check] raster(angled_surface) vs analytic: max err {np.abs(t_ang_r - t_ang - (t_ang_r.mean() - t_ang.mean())).max():.2e}"
        f" mm, raster {1000 * (time.perf_counter() - t0):.0f} ms"
    )
    t_ang = t_ang - g20.mean(t_ang) + 10.0
    s_ang = part_a("pillar + angled_surface (mean z 10)", g20, t_ang, out)
    part_b("angled_surface", g20, t_ang, s_ang, out)

    t0 = time.perf_counter()
    v, f = load_mesh("wave_surface")
    t_w = raster(g20, v, f, -10, -10)
    t_w = t_w - g20.mean(t_w) + 10.0
    out.append(f"\n[wave] raster {1000 * (time.perf_counter() - t0):.0f} ms")
    s_w = part_a("pillar + wave_surface (mean z 10)", g20, t_w, out)
    part_b("wave_surface", g20, t_w, s_w, out)

    gs = Grid(20, 20, args.sweep_dx)
    v, f = load_mesh("collision_surface_test")
    t_c = raster(gs, v, f, -10, -10)
    out.append(
        f"\n[check] collision_surface_test raster: T range {t_c.min():.3f}..{t_c.max():.3f}, "
        f"slope {slope_deg(gs, t_c):.2f} deg (nodes on the V crease)"
    )
    part_c("collision_surface_test V (20 deg, analytic)", 20.0, gs, out)
    part_c("synthetic V 14 deg", 14.0, gs, out)
    part_c("synthetic V 12 deg", 12.0, gs, out)
    print("\n".join(out))


if __name__ == "__main__":
    main()
