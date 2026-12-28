"""Bug reports as GitHub issues, and issues as untrusted data (ADR-0022).

Context:
    A drop-in module: standard library only, relative imports only, no Qt. Copy this
    folder into another project unchanged. See ``README.md`` for the threat model
    and examples.

    * Producer: ``redact`` -> ``sanitize`` -> ``build_draft`` -> ``issue_url`` ->
      ``open_issue``. The program never talks to GitHub and holds no token.
    * Intake: ``gate`` (or ``gate_trusted``, ADR-0026) -> ``render_for_agent`` (and
      ``scan_flags``) decide whether an
      agent may work on an issue and show it to the agent as fenced data.

    The intake names are imported lazily (module ``__getattr__``) so that
    ``python -m <package>.issue_report.intake`` does not import the module twice.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .issue import (
    FIELD_ENV,
    FIELD_LOG,
    FIELD_WHAT,
    MAX_URL_CHARS,
    BugReport,
    IssueDraft,
    IssueTarget,
    build_draft,
    issue_url,
)
from .opener import is_issue_url, open_issue
from .redact import RedactionRules, machine_rules, redact
from .sanitize import (
    break_fences,
    clean_text,
    clean_title,
    code_block,
    escape_html_comments,
    strip_invisible,
)

if TYPE_CHECKING:
    from .intake import GateResult, gate, gate_trusted, main, render_for_agent, scan_flags

_INTAKE_NAMES = frozenset(
    {"GateResult", "gate", "gate_trusted", "main", "render_for_agent", "scan_flags"}
)

__all__ = [
    "FIELD_ENV",
    "FIELD_LOG",
    "FIELD_WHAT",
    "MAX_URL_CHARS",
    "BugReport",
    "GateResult",
    "IssueDraft",
    "IssueTarget",
    "RedactionRules",
    "break_fences",
    "build_draft",
    "clean_text",
    "clean_title",
    "code_block",
    "escape_html_comments",
    "gate",
    "gate_trusted",
    "is_issue_url",
    "issue_url",
    "machine_rules",
    "main",
    "open_issue",
    "redact",
    "render_for_agent",
    "scan_flags",
    "strip_invisible",
]


def __getattr__(name: str) -> object:
    """Import the intake names on first use (see the module docstring)."""
    if name in _INTAKE_NAMES:
        from . import intake

        return getattr(intake, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Include the lazily imported names."""
    return sorted(set(globals()) | _INTAKE_NAMES)
