"""G-code comment injection (security audit F1, SEC-026)."""

from __future__ import annotations

import msgspec
import pytest

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.post.bambu import COMMENT_MAX_CHARS, comment_text

NEWLINE_ESCAPE = (chr(92) + "n").encode()
"""JSON's escaped newline, built without a backslash literal."""


@pytest.mark.parametrize("bad", ["a\nM104 S350", "a\rG1 Z-50", "a\x00b", "tab\there", "del\x7f"])
def test_comment_text_removes_control_characters(bad: str) -> None:
    """No control character survives, so the value stays on its comment line."""
    cleaned = comment_text(bad)
    assert not any(ord(c) < 32 or ord(c) == 127 for c in cleaned)
    assert len(cleaned) == len(bad)


def test_comment_text_is_capped() -> None:
    """Long values are cut to ``COMMENT_MAX_CHARS``."""
    assert len(comment_text("x" * 5000)) == COMMENT_MAX_CHARS


def test_comment_text_keeps_ordinary_text() -> None:
    """Ordinary names pass through unchanged."""
    assert comment_text("Bambu Lab A1 mini (0.4 mm)") == "Bambu Lab A1 mini (0.4 mm)"


def test_machine_name_with_a_newline_is_refused() -> None:
    """A machine config whose name holds a newline doesn't load."""
    machine = builtin_machine_configs()["bambu_a1_mini"]
    doc = msgspec.json.encode(machine).replace(
        b'"Bambu Lab A1 mini"', b'"A1' + NEWLINE_ESCAPE + b'M104 S350"'
    )
    with pytest.raises(msgspec.ValidationError, match="name"):
        msgspec.json.decode(doc, type=MachineConfig)
