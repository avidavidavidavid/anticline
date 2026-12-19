"""The end-of-print tune: a short jingle played by the printer's buzzer (Bambu ``M1006``).

Context:
    Owner request (2026-12-06): Bambu's own end G-code plays a tune when a print
    finishes; ours was trimmed out in S9. This puts one back, set by the
    ``end_tune`` machine setting.

    The built-in default is an original chest-style fanfare: a quick rising major
    chord, then a held top chord. Any tune can be typed into the setting (for
    example in a personal preset); copyrighted melodies are not shipped in the repo.

    **Notation:** steps separated by spaces, each ``notes/duration``. ``notes`` is
    one to three note numbers joined by ``+`` (played together); 0 is a rest.
    Note numbers are Bambu's (its jingles use roughly 37 to 49, a semitone apart),
    and the duration is in Bambu's units (its jingles use 10 and 20). Example:
    ``37/7 41/7 44/7 49+44+41/28``.

    **Security:** presets are untrusted (conventions). The setting is matched
    against ``TUNE_PATTERN`` (digits, ``+``, ``/`` and single spaces, length
    capped), then parsed to integers with range checks. Only ``M1006`` lines built
    from those integers are written, so a preset can never inject G-code here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

DEFAULT_END_TUNE: Final = "37/7 41/7 44/7 49+44+41/28"
"""An original chest-style fanfare: rising C-E-G, then a held C major chord."""
MAX_STEPS: Final = 64
"""Longest tune, steps."""
MAX_NOTE: Final = 127
"""Highest note number accepted."""
MAX_DURATION: Final = 200
"""Longest step, in Bambu's duration units."""
VOLUME: Final = 100
"""Buzzer volume for every note (Bambu's jingles use 100)."""
_N: Final = "[0-9]{1,3}"  # ASCII digits only (\d would also match other scripts' digits)
TUNE_PATTERN: Final = rf"^$|^{_N}(\+{_N}){{0,2}}/{_N}( {_N}(\+{_N}){{0,2}}/{_N}){{0,63}}$"
"""Accepted ``end_tune`` text: empty (no tune) or up to 64 steps, ASCII digits only."""


class TuneError(ValueError):
    """A tune can't be played; ``str()`` says why."""


@dataclass(frozen=True, slots=True)
class TuneStep:
    """One step of a tune: up to three notes held together for a duration.

    Attributes:
        notes: Note numbers (0 = rest), one to three.
        duration: Length in Bambu's units.
    """

    notes: tuple[int, ...]
    duration: int


def parse_tune(text: str) -> list[TuneStep]:
    """The steps of a tune written in the notation above; empty text gives no steps.

    Raises:
        TuneError: If the text doesn't match the notation or a number is out of
            range (note 0..127, duration 1..200, at most 64 steps).
    """
    text = text.strip()
    if not re.fullmatch(TUNE_PATTERN, text):
        raise TuneError(f"not a tune: {text[:60]!r} (expected steps like 37/7 or 44+49/20)")
    if not text:
        return []
    steps: list[TuneStep] = []
    for token in text.split(" "):
        notes_text, duration_text = token.split("/")
        notes = tuple(int(n) for n in notes_text.split("+"))
        duration = int(duration_text)
        if any(n > MAX_NOTE for n in notes):
            raise TuneError(f"note above {MAX_NOTE} in {token!r}")
        if not 1 <= duration <= MAX_DURATION:
            raise TuneError(f"duration must be 1 to {MAX_DURATION} in {token!r}")
        steps.append(TuneStep(notes, duration))
    if len(steps) > MAX_STEPS:
        raise TuneError(f"a tune has at most {MAX_STEPS} steps")
    return steps


def tune_gcode(steps: list[TuneStep]) -> list[str]:
    """``M1006`` lines that play ``steps`` (none for an empty tune).

    Each step fills Bambu's three voices (A/B/L, C/D/M, E/F/N). A single note is
    doubled on voices two and three, as Bambu's own jingles do; voice one rests.

    The A1 mini plays notes through its stepper motors, so the tune is wrapped as
    in Bambu's own end G-code (``reference/machine_end_gcode.gcode``): ``M17``
    turns the motors back on (our end template has already turned them off with
    ``M18``), ``M400 S1`` waits for the moves to finish, and the motors are turned
    off again afterwards. Without ``M17`` the printer stays silent (owner's print,
    2026-12-06).
    """
    if not steps:
        return []
    lines = ["; end-of-print tune", "M17", "M400 S1", "M1006 S1"]
    for step in steps:
        n = step.notes
        if len(n) == 1:
            voices = (0, n[0], n[0])
        elif len(n) == 2:
            voices = (n[0], n[1], 0)
        else:
            voices = (n[0], n[1], n[2])
        d = step.duration
        lines.append(
            f"M1006 A{voices[0]} B{d} L{VOLUME} C{voices[1]} D{d} M{VOLUME} "
            f"E{voices[2]} F{d} N{VOLUME}"
        )
    lines += ["M1006 W", "M400 S1", "M18 X Y Z"]
    return lines
