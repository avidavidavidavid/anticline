"""Confetti for a user's first non-planar slice: a small, one-time celebration.

Context:
    Owner (2026-12-19): an easter egg when someone slices their first part with an
    anchor. The viewport draws the burst in its screen-space overlay (ADR-0003: no
    widgets over the canvas); this module is only the motion, plain numpy, so it can
    be tested without a GPU. The window decides when to fire it (once per install,
    remembered in the preferences) and skips it when Windows animations are off.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

COUNT: Final = 140
"""Pieces of confetti in one burst."""
DURATION_S: Final = 2.6
"""How long a burst lasts, s."""
FADE_S: Final = 0.6
"""The last part of the burst, during which the pieces fade out, s."""
GRAVITY_PX_S2: Final = 520.0
"""Downward acceleration, logical px/s²."""
PALETTE: Final = (
    (0.878, 0.478, 0.184),  # orange (the README's accent)
    (0.231, 0.510, 0.769),  # blue
    (0.169, 0.714, 0.451),  # green (the Slice button)
    (0.949, 0.788, 0.298),  # yellow
    (0.608, 0.427, 0.839),  # purple
    (0.95, 0.95, 0.95),  # white
)
"""Piece colours, RGB 0..1."""


@dataclass(frozen=True, slots=True)
class ConfettiBurst:
    """One burst: where each piece starts, how it moves and its colour.

    Coordinates are the overlay's screen space: logical px, origin at the
    bottom-left, y up.

    Attributes:
        start: Start positions, float64 (n, 2), px: spread along and just above the
            top edge.
        velocity: Initial velocities, float64 (n, 2), px/s.
        sway: Side-to-side flutter amplitude, float64 (n,), px.
        frequency: Flutter angular frequency, float64 (n,), rad/s.
        phase: Flutter phase, float64 (n,), rad.
        rgb: Colours, float32 (n, 3), 0..1.
    """

    start: NDArray[np.float64]
    velocity: NDArray[np.float64]
    sway: NDArray[np.float64]
    frequency: NDArray[np.float64]
    phase: NDArray[np.float64]
    rgb: NDArray[np.float32]

    @staticmethod
    def make(
        width: float, height: float, seed: int | None = None, count: int = COUNT
    ) -> ConfettiBurst:
        """A burst across a ``width`` × ``height`` px view, pieces starting at the top.

        Args:
            width: View width, logical px (> 0).
            height: View height, logical px (> 0).
            seed: Random seed, for repeatable tests; None for a fresh burst.
            count: Number of pieces.
        """
        rng = np.random.default_rng(seed)
        start = np.column_stack(
            [rng.uniform(0.0, width, count), height + rng.uniform(0.0, 0.25 * height, count)]
        )
        velocity = np.column_stack(
            [rng.uniform(-90.0, 90.0, count), rng.uniform(-80.0, 160.0, count)]
        )
        rgb = np.asarray(PALETTE, dtype=np.float32)[rng.integers(0, len(PALETTE), count)]
        return ConfettiBurst(
            start=start,
            velocity=velocity,
            sway=rng.uniform(8.0, 26.0, count),
            frequency=rng.uniform(4.0, 9.0, count),
            phase=rng.uniform(0.0, 2.0 * np.pi, count),
            rgb=rgb,
        )

    def positions(self, t: float) -> NDArray[np.float32]:
        """Every piece's position ``t`` seconds into the burst, float32 (n, 3), px (z = 0).

        Algorithm:
            Ballistic flight under ``GRAVITY_PX_S2`` plus a sine flutter in x.
        """
        x = (
            self.start[:, 0]
            + self.velocity[:, 0] * t
            + self.sway * np.sin(self.frequency * t + self.phase)
        )
        y = self.start[:, 1] + self.velocity[:, 1] * t - 0.5 * GRAVITY_PX_S2 * t * t
        return np.column_stack([x, y, np.zeros_like(x)]).astype(np.float32)

    def colors(self, t: float) -> NDArray[np.float32]:
        """RGBA per piece at time ``t``, float32 (n, 4): opaque, then fading to 0."""
        alpha = float(np.clip((DURATION_S - t) / FADE_S, 0.0, 1.0))
        rgba = np.empty((len(self.rgb), 4), dtype=np.float32)
        rgba[:, :3] = self.rgb
        rgba[:, 3] = alpha
        return rgba

    @staticmethod
    def done(t: float) -> bool:
        """True once the burst is over."""
        return t >= DURATION_S


def animations_enabled() -> bool:
    """False when the user turned Windows animations off ("Animation effects").

    Reads ``SPI_GETCLIENTAREAANIMATION`` on Windows; elsewhere, or if the call fails,
    assumes animations are fine.
    """
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        enabled = ctypes.c_int(1)
        spi_getclientareaanimation = 0x1042
        ok = ctypes.windll.user32.SystemParametersInfoW(
            spi_getclientareaanimation, 0, ctypes.byref(enabled), 0
        )
        return bool(enabled.value) if ok else True
    except (AttributeError, OSError):
        return True
