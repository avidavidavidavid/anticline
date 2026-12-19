"""Q5: slenderness H/t and where T / "+" ribs go (prior-art rule: free fin up to H/t ~ 20).

Run:  uv run --no-sync python spikes/fin_supports/slender.py
Deflection d = 4 F H^3 / (E W t^3) (fin-supports-prior-art.md section 5); F = 0.5 N, E = 2000 MPa,
W = fin length 20 mm: all guesses. Rib rule below is a GUESS built on the H/t <= 20 rule.
"""
import math
from pathlib import Path

OUT = Path("out/spikes/fin_supports")
F_N, E, W = 0.5, 2000.0, 20.0
rows = [f"F={F_N} N, E={E:.0f} MPa, fin length W={W} mm (all guesses); free if H/t <= 20",
        "rule (guess): <=20 free; 20..40 T at both ends (I); >40 I plus '+' crossing every H/2 along the length",
        f"{'H':>4} {'t':>4} {'H/t':>6} {'defl mm':>8} {'verdict':>8} {'ribs on a 20 mm fin':>40} {'max free H (H/t=20)':>20}"]
for H in (10, 20, 40):
    for t in (0.4, 0.8, 1.2):
        r = H / t
        d = 4 * F_N * H**3 / (E * W * t**3)
        if r <= 20:
            verdict, ribs = "free", "none"
        elif r <= 40:
            verdict, ribs = "I", "T at both ends (2 ribs, rib length ~H/4 = %.1f mm)" % (H / 4)
        else:
            n = max(math.ceil(W / (H / 2)) - 1, 1)
            verdict, ribs = "I + '+'", f"T at both ends + {n} '+' at spacing H/2 = {H/2:.0f} mm"
        rows.append(f"{H:4d} {t:4.1f} {r:6.1f} {d:8.2f} {verdict:>8} {ribs:>40} {20*t:20.1f}")
text = "\n".join(rows)
(OUT / "slender.txt").write_text(text)
print(text)
