"""Tests for the background debug log and bug reports (anticline.core.debuglog)."""

from __future__ import annotations

import datetime as dt
import io
import logging
import logging.handlers
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from anticline import __version__
from anticline.core.debuglog import (
    KEEP_RUN_LOGS,
    MAX_DESCRIPTION_CHARS,
    MAX_MESSAGE_CHARS,
    QUIET_LEVEL,
    QUIET_LOGGERS,
    RingHandler,
    SafeFormatter,
    current_ring,
    report_path,
    setup_logging,
    write_bug_report,
)

NOW = dt.datetime(2026, 12, 7, 13, 5, 9)


@pytest.fixture
def clean_root() -> Iterator[logging.Logger]:
    """Restore the root logger's handlers and level (and quiet loggers) afterwards."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    quiet = {name: logging.getLogger(name).level for name in QUIET_LOGGERS}
    yield root
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    for handler in handlers:
        if handler not in root.handlers:
            root.addHandler(handler)
    root.setLevel(level)
    for name, lvl in quiet.items():
        logging.getLogger(name).setLevel(lvl)


def _record(msg: str) -> logging.LogRecord:
    return logging.makeLogRecord({"msg": msg, "levelno": logging.DEBUG, "levelname": "DEBUG"})


def _flush(root: logging.Logger) -> None:
    for handler in root.handlers:
        handler.flush()


# --- RingHandler -------------------------------------------------------------


def test_ring_keeps_last_lines_oldest_first() -> None:
    ring = RingHandler(capacity=3)
    for i in range(5):
        ring.handle(_record(f"m{i}"))
    got = ring.lines()
    assert len(got) == 3
    assert [line.endswith(f"m{i}") for line, i in zip(got, (2, 3, 4), strict=True)] == [True] * 3


def test_ring_lines_returns_a_copy() -> None:
    ring = RingHandler(capacity=3)
    ring.handle(_record("a"))
    ring.lines().append("junk")
    assert len(ring.lines()) == 1


def test_ring_empty() -> None:
    assert RingHandler().lines() == []


# --- setup_logging -----------------------------------------------------------


def test_setup_installs_three_handlers(clean_root: logging.Logger, tmp_path: Path) -> None:
    ring = setup_logging(tmp_path)
    kinds = [type(h) for h in clean_root.handlers if getattr(h, "_anticline", False)]
    assert RingHandler in kinds
    assert logging.handlers.RotatingFileHandler in kinds
    assert logging.StreamHandler in kinds
    assert ring in clean_root.handlers


def test_setup_twice_does_not_double(clean_root: logging.Logger, tmp_path: Path) -> None:
    setup_logging(tmp_path)
    count = len(clean_root.handlers)
    ring2 = setup_logging(tmp_path)
    assert len(clean_root.handlers) == count
    assert sum(isinstance(h, RingHandler) for h in clean_root.handlers) == 1
    assert current_ring() is ring2


def test_setup_none_writes_no_file(clean_root: logging.Logger, tmp_path: Path) -> None:
    setup_logging(None)
    assert not any(isinstance(h, logging.handlers.RotatingFileHandler) for h in clean_root.handlers)
    assert list(tmp_path.iterdir()) == []


def test_setup_unwritable_dir_no_file_no_exception(
    clean_root: logging.Logger, tmp_path: Path
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    ring = setup_logging(blocker / "logs")  # a folder can't be made under a file
    assert not any(isinstance(h, logging.handlers.RotatingFileHandler) for h in clean_root.handlers)
    assert ring in clean_root.handlers


def test_debug_reaches_file_and_ring(clean_root: logging.Logger, tmp_path: Path) -> None:
    ring = setup_logging(tmp_path / "logs")
    logging.getLogger("anticline.test").debug("hello-debug-record")
    _flush(clean_root)
    (log_file,) = (tmp_path / "logs").glob("anticline-*.log")  # this run's own file
    text = log_file.read_text(encoding="utf-8")
    assert "hello-debug-record" in text
    assert any("hello-debug-record" in line for line in ring.lines())


def test_quiet_loggers_report_warnings_only(clean_root: logging.Logger, tmp_path: Path) -> None:
    """wgpu and pygfx log every texture view at INFO (617,000 lines in one session)."""
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.DEBUG)
    setup_logging(None)
    assert all(logging.getLogger(n).level == QUIET_LEVEL for n in QUIET_LOGGERS)
    assert QUIET_LEVEL >= logging.WARNING


def test_quiet_loggers_are_never_lowered(clean_root: logging.Logger) -> None:
    """A library's own stricter level stays (the bug: wgpu's WARNING became INFO)."""
    logging.getLogger("wgpu").setLevel(logging.ERROR)
    setup_logging(None)
    assert logging.getLogger("wgpu").level == logging.ERROR


def test_each_run_gets_its_own_file_and_old_runs_are_pruned(
    clean_root: logging.Logger, tmp_path: Path
) -> None:
    """A file per run (two app copies can't block each other's roll-over); only the
    newest KEEP_RUN_LOGS earlier runs are kept."""
    logs = tmp_path / "logs"
    logs.mkdir()
    for i in range(KEEP_RUN_LOGS + 5):
        old = logs / f"anticline-20260101-0000{i:02d}-1.log"
        old.write_text("old", encoding="utf-8")
        os.utime(old, (1_000_000 + i, 1_000_000 + i))
    setup_logging(logs, now=dt.datetime(2026, 12, 6, 20, 0, 0))
    files = sorted(p.name for p in logs.glob("anticline-*.log*"))
    assert len(files) == KEEP_RUN_LOGS + 1
    assert any(name.startswith(f"anticline-20261206-200000-{os.getpid()}") for name in files)


def test_newlines_in_messages_are_escaped(clean_root: logging.Logger) -> None:
    """A newline in a logged value can't forge a second log line (audit F10)."""
    ring = setup_logging(None)
    logging.getLogger("anticline.test").warning("name: %s", "part\nERROR forged line")
    line = ring.lines()[-1]
    assert "\n" not in line
    assert "forged line" in line


def test_long_messages_are_capped(clean_root: logging.Logger) -> None:
    ring = setup_logging(None)
    logging.getLogger("anticline.test").warning("x" * (MAX_MESSAGE_CHARS * 3))
    assert len(ring.lines()[-1]) < MAX_MESSAGE_CHARS + 200


# --- current_ring ------------------------------------------------------------


def test_current_ring_none_when_not_installed(clean_root: logging.Logger) -> None:
    for handler in list(clean_root.handlers):
        if isinstance(handler, RingHandler):
            clean_root.removeHandler(handler)
    assert current_ring() is None


def test_current_ring_finds_installed(clean_root: logging.Logger) -> None:
    ring = setup_logging(None)
    assert current_ring() is ring


# --- report_path / write_bug_report ------------------------------------------


def test_report_path_dated_name(tmp_path: Path) -> None:
    assert report_path(tmp_path, NOW) == tmp_path / "bug-2026-12-07_13-05-09.txt"


def test_report_path_suffixes_when_taken(tmp_path: Path) -> None:
    (tmp_path / "bug-2026-12-07_13-05-09.txt").write_text("x")
    assert report_path(tmp_path, NOW).name == "bug-2026-12-07_13-05-09-2.txt"
    (tmp_path / "bug-2026-12-07_13-05-09-2.txt").write_text("x")
    assert report_path(tmp_path, NOW).name == "bug-2026-12-07_13-05-09-3.txt"


def test_report_content(tmp_path: Path) -> None:
    path = write_bug_report(
        tmp_path / "new" / "folder",
        "  it broke  ",
        ["line one", "line two", "line three"],
        {"GPU": "test GPU", "Machine": "a1m"},
        now=NOW,
    )
    assert path.parent.is_dir()
    text = path.read_text(encoding="utf-8")
    assert f"Anticline: {__version__}" in text
    assert "Time: 2026-12-07T13:05:09" in text
    assert "System: " in text
    assert "Python: " in text
    assert "GPU: test GPU" in text
    assert "Machine: a1m" in text
    assert "Description\n-----------\nit broke\n" in text
    assert "(3 lines" in text
    assert text.index("line one") < text.index("line two") < text.index("line three")


def test_report_long_description_cut(tmp_path: Path) -> None:
    path = write_bug_report(tmp_path, "a" * (MAX_DESCRIPTION_CHARS + 500), [], now=NOW)
    text = path.read_text(encoding="utf-8")
    assert "a" * MAX_DESCRIPTION_CHARS in text
    assert "a" * (MAX_DESCRIPTION_CHARS + 1) not in text


@pytest.mark.parametrize("blank", ["", "   \n\t "])
def test_report_blank_description(tmp_path: Path, blank: str) -> None:
    text = write_bug_report(tmp_path, blank, [], now=NOW).read_text(encoding="utf-8")
    assert "(no description)" in text


def test_report_never_overwrites(tmp_path: Path) -> None:
    first = write_bug_report(tmp_path, "one", [], now=NOW)
    second = write_bug_report(tmp_path, "two", [], now=NOW)
    assert first != second
    assert "one" in first.read_text(encoding="utf-8")
    assert "two" in second.read_text(encoding="utf-8")


def test_report_utf8_lf(tmp_path: Path) -> None:
    path = write_bug_report(tmp_path, "caf\u00e9 \u2192 broken\r\nsecond", ["l\u00f6g"], now=NOW)
    raw = path.read_bytes()
    assert b"\r\n" not in raw.replace(b"\r\nsecond", b"")  # only the user's own CRLF may remain
    text = raw.decode("utf-8")
    assert "caf\u00e9 \u2192 broken" in text
    assert "l\u00f6g" in text


def test_report_lf_only_without_user_cr(tmp_path: Path) -> None:
    raw = write_bug_report(tmp_path, "x", ["y"], now=NOW).read_bytes()
    assert b"\r" not in raw


def test_report_unwritable_folder_raises(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(OSError, match=r".+"):
        write_bug_report(blocker / "sub", "x", [], now=NOW)


# ------------------------------------------------------------------ SafeFormatter (SEC-042)

ESC = chr(27)


def _safe_logger(stream: io.StringIO, name: str) -> logging.Logger:
    """A private logger writing to ``stream`` through a ``SafeFormatter``."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(SafeFormatter("%(levelname)s: %(message)s"))
    logger = logging.getLogger(name)
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    return logger


def test_safe_formatter_escapes_control_characters_in_tracebacks() -> None:
    stream = io.StringIO()
    logger = _safe_logger(stream, "anticline.test.safe_exception")
    try:
        raise RuntimeError("boom" + ESC + "[31m" + chr(13) + "cr" + chr(0) + "nul" + chr(127))
    except RuntimeError:
        logger.exception("x")
    text = stream.getvalue()
    for raw in (ESC, chr(13), chr(0), chr(127)):
        assert raw not in text
    assert "boom\\x1b[31m" in text  # the ESC is shown as an escape, not dropped
    assert "\\r" in text
    assert "\\x00" in text
    assert "\\x7f" in text
    assert text.startswith("ERROR: x\n")
    assert "Traceback (most recent call last):" in text
    assert len(text.splitlines()) >= 4  # the line breaks of the traceback stay


def test_safe_formatter_escapes_stack_info() -> None:
    stream = io.StringIO()
    logger = _safe_logger(stream, "anticline.test.safe_stack")
    logger.warning("here", stack_info=True)
    text = stream.getvalue()
    assert text.startswith("WARNING: here\n")
    assert "Stack (most recent call last):" in text
    assert ESC not in text
    # A crafted stack text is escaped line by line and keeps its line breaks.
    cleaned = SafeFormatter().formatStack("one" + ESC + "[0m\ntwo" + chr(13))
    assert cleaned == "one\\x1b[0m\ntwo\\r"


def test_safe_formatter_plain_messages_are_unchanged() -> None:
    stream = io.StringIO()
    logger = _safe_logger(stream, "anticline.test.safe_plain")
    logger.info("hello %s", "world")
    logger.warning("two\nlines" + ESC)
    assert stream.getvalue().splitlines() == ["INFO: hello world", "WARNING: two\\nlines\\x1b"]
