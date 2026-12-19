"""Settings: definitions, the built-in catalog, preset layering and preset files.

Context:
    The headless source of truth for every user-facing setting (PLAN S4). Built-in
    definitions and defaults are Python (``catalog``); presets are JSON files layered
    machine -> filament -> process -> project -> object (``presets``, ``files``).
    The UI generates the settings panel from this package; it never hand-builds a
    widget per setting.
"""

from anticline.settings.catalog import BUILTIN_CATALOG, BUILTIN_SETTINGS, Catalog
from anticline.settings.files import (
    MAX_PRESET_BYTES,
    SettingsFileError,
    decode_preset,
    encode_preset,
    load_preset,
    save_preset,
)
from anticline.settings.presets import (
    ALLOWED_SCOPES,
    MAX_KEY_CHARS,
    PRESET_SCHEMA_VERSION,
    LayerKind,
    Preset,
    ResolvedSettings,
    flatten,
    resolve,
    validate_preset,
    validate_values,
)
from anticline.settings.schema import (
    Group,
    Scope,
    SettingDef,
    SettingError,
    SettingValue,
    render_value,
)

__all__ = [
    "ALLOWED_SCOPES",
    "BUILTIN_CATALOG",
    "BUILTIN_SETTINGS",
    "MAX_KEY_CHARS",
    "MAX_PRESET_BYTES",
    "PRESET_SCHEMA_VERSION",
    "Catalog",
    "Group",
    "LayerKind",
    "Preset",
    "ResolvedSettings",
    "Scope",
    "SettingDef",
    "SettingError",
    "SettingValue",
    "SettingsFileError",
    "decode_preset",
    "encode_preset",
    "flatten",
    "load_preset",
    "render_value",
    "resolve",
    "save_preset",
    "validate_preset",
    "validate_values",
]
