"""Setting definitions: the typed description of one user-facing setting.

Context:
    Every setting Anticline exposes (layer height, wall loops, nozzle temperature, ...)
    is described once by a ``SettingDef``. The catalog (``settings.catalog``) holds the
    built-in definitions, presets (``settings.presets``) store values keyed by
    ``SettingDef.key``, and the UI generates its widgets from these definitions
    (PLAN S4: "widgets are generated from the schema, never hand-built per setting").

    A setting's value type is the type of its default: ``bool``, ``int``, ``float`` or
    ``str``. A ``str`` setting is always a choice from ``SettingDef.choices``.

Invariants:
    - ``key`` is snake_case and carries its unit where one applies (``_mm``, ``_mm_s``,
      ``_c``, ``_pct``), so stored files are unambiguous (ADR-0008 schema rules).
    - The default always passes ``SettingDef.coerce``.
"""

from __future__ import annotations

import enum
import math
import re
from dataclasses import dataclass

type SettingValue = bool | int | float | str
"""A stored setting value. JSON booleans, integers, numbers and strings map 1:1."""

MAX_TEXT_CHARS = 400
MAX_MULTILINE_CHARS = 65536
"""Longest value of a ``multiline`` text setting (start/end G-code), characters."""
"""Longest free-text setting value (pattern settings), characters."""

_KEY_RE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")


class Scope(enum.StrEnum):
    """Which preset owns a setting (ADR-0008: printer -> filament -> process layering)."""

    MACHINE = "machine"
    FILAMENT = "filament"
    PROCESS = "process"


class Group(enum.StrEnum):
    """High-level UI group of a setting. Definition order is the panel's display order."""

    QUALITY = "Quality"
    STRENGTH = "Strength"
    SUPPORT = "Support"
    ADHESION = "Adhesion"
    SPEED = "Speed"
    NON_PLANAR = "Non-planar"
    TEMPERATURE = "Temperature"
    MATERIAL = "Material"
    COOLING = "Cooling"
    RETRACTION = "Retraction"
    MACHINE_GCODE = "Machine G-code"


class SettingError(ValueError):
    """A setting value (or definition) is invalid.

    Attributes:
        json_path: Where the bad value sits in its file, e.g. ``$.values.wall_loops``.
    """

    def __init__(self, json_path: str, message: str) -> None:
        super().__init__(f"{json_path}: {message}")
        self.json_path = json_path
        self.message = message

    def __reduce__(self) -> tuple[type[SettingError], tuple[str, str]]:
        # Rebuild from both arguments so copy/pickle work (errors may cross a
        # worker-process boundary when parsing moves out of the UI process).
        return (type(self), (self.json_path, self.message))


@dataclass(frozen=True, slots=True, kw_only=True)
class SettingDef:
    """Typed definition of one setting.

    Context:
        Built-in definitions live in ``settings.catalog``. The UI reads ``label``,
        ``help``, ``unit``, ``group`` and ``quick_access``; presets and the slicer read
        ``key`` and the validated value.

    Attributes:
        key: Stable snake_case identifier used in files, with a unit suffix.
        label: Short UI name ("Layer height (max)").
        help: Verbose hover description: what it does, the trade-off, typical values.
        group: UI group.
        scope: The preset kind that owns this setting.
        default: Built-in default; its type fixes the setting's value type.
        unit: Display unit ("mm", "mm/s", "°C", "%"), empty when unitless.
        minimum: Inclusive lower bound for numeric settings, or None.
        maximum: Inclusive upper bound for numeric settings, or None.
        choices: Allowed stored values for a ``str`` setting (snake_case); empty for every
            other type.
        pattern: For a free-text ``str`` setting (no ``choices``): a regular expression
            the whole value must match (and at most ``MAX_TEXT_CHARS`` long). Presets
            are untrusted, so free text is always this strictly limited.
        choice_labels: Display labels for ``choices``, same length and order ("Blend to
            flat" for ``blend_to_flat``). Empty means the stored values are shown as-is.
        quick_access: True if the setting is pinned to Quick Access by default.
        multiline: A free-text setting edited as several lines (start and end
            G-code), up to ``MAX_MULTILINE_CHARS`` instead of ``MAX_TEXT_CHARS``.
            Needs a ``pattern``; the UI opens a text editor for it.

    Raises:
        ValueError: From ``__post_init__`` if the definition is inconsistent (bad key,
            bounds on a non-numeric setting, a default outside its bounds or choices).
    """

    key: str
    label: str
    help: str
    group: Group
    scope: Scope
    default: SettingValue
    unit: str = ""
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    choice_labels: tuple[str, ...] = ()
    quick_access: bool = False
    pattern: str = ""
    multiline: bool = False

    def __post_init__(self) -> None:
        if not _KEY_RE.match(self.key):
            raise ValueError(f"setting key {self.key!r} must be snake_case")
        if not self.label or not self.help:
            raise ValueError(f"setting {self.key!r} needs a label and help text")
        numeric = self.value_type in (int, float)
        if not numeric and (self.minimum is not None or self.maximum is not None):
            raise ValueError(f"setting {self.key!r}: bounds only apply to numeric settings")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError(
                f"setting {self.key!r}: minimum {self.minimum} > maximum {self.maximum}"
            )
        if self.value_type is str:
            if not self.choices and not self.pattern:
                raise ValueError(f"setting {self.key!r}: a text setting needs choices or a pattern")
            if self.choices and self.pattern:
                raise ValueError(f"setting {self.key!r}: choices or a pattern, not both")
        elif self.choices:
            raise ValueError(f"setting {self.key!r}: choices only apply to text settings")
        if self.multiline and (self.value_type is not str or not self.pattern):
            raise ValueError(f"setting {self.key!r}: multiline needs a free-text setting")
        if len(set(self.choices)) != len(self.choices):
            raise ValueError(f"setting {self.key!r}: duplicate choices")
        if self.choice_labels and (
            len(self.choice_labels) != len(self.choices) or not all(self.choice_labels)
        ):
            raise ValueError(
                f"setting {self.key!r}: choice_labels must give one non-empty label per choice"
            )
        self.coerce(self.default, json_path=f"<default of {self.key}>")

    @property
    def value_type(self) -> type[bool] | type[int] | type[float] | type[str]:
        """The Python type every value of this setting has after ``coerce``."""
        match self.default:
            case bool():
                return bool
            case int():
                return int
            case float():
                return float
            case str():
                return str

    def label_for(self, value: str) -> str:
        """Return the display label of one of this setting's ``choices``.

        Raises:
            KeyError: If ``value`` is not one of ``choices``.
        """
        try:
            i = self.choices.index(value)
        except ValueError:
            raise KeyError(f"{value!r} is not a choice of {self.key!r}") from None
        return self.choice_labels[i] if self.choice_labels else value

    def coerce(self, value: object, *, json_path: str = "$") -> SettingValue:
        """Validate a raw value (e.g. decoded from JSON) and return it in canonical form.

        Context:
            Called for every value read from a preset file or typed into the UI, so a
            bad value is reported once, with its location, before it reaches the slicer.

        Args:
            value: The candidate value, typically straight from ``msgspec`` decoding.
            json_path: Location to report in errors, e.g. ``$.values.wall_loops``.

        Returns:
            The value as ``value_type``. An integer given for a ``float`` setting is
            converted to ``float``; everything else is returned unchanged.

        Raises:
            SettingError: If the type is wrong, a number is not finite or is outside
                ``minimum``..``maximum``, or a text value is not one of ``choices``.

        Invariants:
            ``coerce(coerce(v)) == coerce(v)``; booleans are never accepted as numbers.
        """
        expected = self.value_type
        got = render_value(value)
        if expected is bool:
            if not isinstance(value, bool):
                raise SettingError(json_path, f"{self.label} must be true or false, got {got}")
            return value
        if expected is str and self.pattern:
            limit = MAX_MULTILINE_CHARS if self.multiline else MAX_TEXT_CHARS
            if (
                not isinstance(value, str)
                or len(value) > limit
                or not re.fullmatch(self.pattern, value)
            ):
                if self.multiline:
                    # Never echo a whole G-code text into a message or the log.
                    raise SettingError(
                        json_path,
                        f"{self.label} must be text of at most {limit} characters, "
                        "without control characters other than tabs and line breaks",
                    )
                raise SettingError(json_path, f"{self.label} has an invalid value: {got}")
            return value
        if expected is str:
            if not isinstance(value, str) or value not in self.choices:
                raise SettingError(
                    json_path, f"{self.label} must be one of {list(self.choices)}, got {got}"
                )
            return value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SettingError(json_path, f"{self.label} must be a number, got {got}")
        if expected is int:
            if not isinstance(value, int):
                raise SettingError(json_path, f"{self.label} must be a whole number, got {got}")
            number: int | float = value
        else:
            try:
                number = float(value)  # an int beyond float range raises OverflowError
            except OverflowError:
                number = math.inf
            if not math.isfinite(number):
                raise SettingError(json_path, f"{self.label} must be a finite number, got {got}")
        unit = f" {self.unit}" if self.unit else ""
        if self.minimum is not None and number < self.minimum:
            raise SettingError(
                json_path, f"{self.label} must be at least {self.minimum}{unit}, got {got}"
            )
        if self.maximum is not None and number > self.maximum:
            raise SettingError(
                json_path, f"{self.label} must be at most {self.maximum}{unit}, got {got}"
            )
        return number


RENDER_MAX_CHARS = 60
"""Longest rendering of a bad value (or key) in an error message."""


def render_value(value: object) -> str:
    """Render a (possibly hostile) value for an error message, safely and briefly.

    Context:
        Values come from untrusted preset files. ``repr`` of an int with more than
        ``sys.get_int_max_str_digits()`` digits raises ``ValueError``, and a 1 MiB
        string would flood the message, so both are summarized instead.
    """
    if isinstance(value, int) and not isinstance(value, bool) and value.bit_length() > 200:
        return f"an integer with about {int(value.bit_length() * 0.30103)} digits"
    text = repr(value)
    return text if len(text) <= RENDER_MAX_CHARS else text[: RENDER_MAX_CHARS - 3] + "..."
