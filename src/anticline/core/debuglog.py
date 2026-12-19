"""Background debug log and bug reports.

Context:
    Owner request (2026-12-06): a debug log runs in the background, and a Report
    bug window saves a description of the bug together with the most recent log
    lines in a dated file in a "bug reporting" folder.

    ``setup_logging`` installs three handlers on the root logger:
    - the console, at INFO, as before;
    - this run's file in ``logs/`` of the local (non-roaming) per-user folder, at
      DEBUG, rolled over once at ``LOG_FILE_BYTES``; the last ``KEEP_RUN_LOGS``
      runs are kept;
    - a ``RingHandler`` that keeps the last ``RING_RECORDS`` lines in memory for
      ``write_bug_report``.

    Chatty third-party loggers (GPU, rendering, image and mesh libraries) report
    warnings and errors only, so the debug log is about Anticline.

    Headless: no Qt here (the UI's dialog is ``anticline.ui.bug_report``).

Security:
    Everything stays on this computer: nothing is uploaded. The log and reports
    can hold file paths and preset names (they include the user name on Windows),
    so they live in the per-user folder. See the security register (SEC-025).
"""

from __future__ import annotations

import collections
import datetime as dt
import logging
import logging.handlers
import os
import platform
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from anticline import __version__

RING_RECORDS: Final = 1000
"""Log lines kept in memory and attached to a bug report."""
LOG_FILE_BYTES: Final = 2_000_000
"""Size at which a run's log file rolls over to one backup, bytes."""
KEEP_RUN_LOGS: Final = 10
"""Log files of earlier runs kept; older ones are deleted at start-up."""
MAX_MESSAGE_CHARS: Final = 4000
"""Longest log message kept (security audit F10); tracebacks come after it in full."""
MAX_DESCRIPTION_CHARS: Final = 20_000
"""Longest bug description saved; anything longer is cut."""
LOG_FORMAT: Final = "%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s"
QUIET_LEVEL: Final = logging.WARNING
"""The least a third-party logger in ``QUIET_LOGGERS`` reports. wgpu and pygfx log
every texture view and shader update at INFO, several per frame: 617,000 lines in
one session at INFO (2026-12-06)."""
QUIET_LOGGERS: Final = (
    "wgpu",
    "pygfx",
    "rendercanvas",
    "PIL",
    "trimesh",
    "OCP",
    "asyncio",
    "matplotlib",
    "numba",
)
"""Third-party loggers held at ``QUIET_LEVEL`` or above, so the debug log is about
Anticline (a library's own stricter level is never lowered)."""
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class SafeFormatter(logging.Formatter):
    """A formatter that keeps each message on its own line, capped in length.

    Context:
        Security audit F10 (SEC-035): messages quote file names and preset text,
        and a newline in one could forge further log lines in a bug report. Control
        characters in the message become their escape (a newline becomes backslash,
        n); the message is cut
        at ``MAX_MESSAGE_CHARS``. Exception tracebacks, added after the message by
        ``logging``, keep their lines, but every other control character in them is
        escaped too (SEC-042): an exception's text can quote file content, and an
        ESC sequence in it would reach a terminal or forge a line in a report.
    """

    def formatMessage(self, record: logging.LogRecord) -> str:  # noqa: N802 (logging API)
        """Escape and cap ``record.message`` before the usual formatting."""
        text = _CONTROL.sub(lambda m: repr(m.group())[1:-1], record.message)
        record.message = text[:MAX_MESSAGE_CHARS]
        return super().formatMessage(record)

    def formatException(self, ei: Any) -> str:  # noqa: N802 (logging API)
        """The usual traceback, with control characters escaped on each line."""
        return _escape_lines(super().formatException(ei))

    def formatStack(self, stack_info: str) -> str:  # noqa: N802 (logging API)
        """The usual stack text, with control characters escaped on each line."""
        return _escape_lines(super().formatStack(stack_info))


def _escape_lines(text: str) -> str:
    """Escape control characters line by line, keeping the line breaks themselves."""
    return "\n".join(
        _CONTROL.sub(lambda m: repr(m.group())[1:-1], line) for line in text.split("\n")
    )


REPORT_FOLDER: Final = "bug reporting"
"""Folder (in the per-user folder) for saved bug reports (owner's name for it)."""


class RingHandler(logging.Handler):
    """Keeps the last ``capacity`` formatted log lines in memory.

    Context:
        A bug report attaches what happened just before it. Reading the log file
        back would mix in earlier runs and depends on the disk; this buffer is the
        current run only.
    """

    def __init__(self, capacity: int = RING_RECORDS) -> None:
        super().__init__(level=logging.DEBUG)
        self._lines: collections.deque[str] = collections.deque(maxlen=capacity)
        self.setFormatter(SafeFormatter(LOG_FORMAT))

    def emit(self, record: logging.LogRecord) -> None:
        """Format ``record`` and keep it (oldest lines drop off)."""
        try:
            self._lines.append(self.format(record))
        except Exception:  # logging must never raise into the caller
            self.handleError(record)

    def lines(self) -> list[str]:
        """The kept lines, oldest first (a copy)."""
        return list(self._lines)


def setup_logging(
    log_dir: Path | None,
    *,
    console_level: int = logging.INFO,
    now: dt.datetime | None = None,
) -> RingHandler:
    """Send log records to the console, this run's debug file and a memory ring.

    Args:
        log_dir: Folder for the log files (created if needed), or None for no
            file (tests, read-only installs).
        console_level: Lowest level printed to the console.
        now: The run's start time, for the file name; defaults to now.

    Returns:
        The ``RingHandler`` (pass it to ``write_bug_report``).

    Context:
        Each run writes its own file, ``anticline-<date>-<time>-<pid>.log``, rolled
        over once at ``LOG_FILE_BYTES``. With one shared file a second copy of the
        app held it open and Windows refused the roll-over, so every later record
        failed (2026-12-06). Only the newest ``KEEP_RUN_LOGS`` earlier runs are kept.

    Invariants:
        Calling it again replaces the handlers it installed before, so they are
        never doubled.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_anticline", False):
            root.removeHandler(handler)
            handler.close()
    root.setLevel(logging.DEBUG)
    console = logging.StreamHandler()
    console.setLevel(console_level)
    console.setFormatter(SafeFormatter("%(levelname)s %(name)s: %(message)s"))
    ring = RingHandler()
    handlers: list[logging.Handler] = [console, ring]
    if log_dir is not None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            _prune_run_logs(log_dir)
            stamp = f"{now or dt.datetime.now():%Y%m%d-%H%M%S}"
            file = logging.handlers.RotatingFileHandler(
                log_dir / f"anticline-{stamp}-{os.getpid()}.log",
                maxBytes=LOG_FILE_BYTES,
                backupCount=1,
                encoding="utf-8",
            )
            file.setLevel(logging.DEBUG)
            file.setFormatter(SafeFormatter(LOG_FORMAT))
            handlers.append(file)
        except OSError as exc:  # no log file is not a reason to stop the app
            console.handle(
                logging.makeLogRecord(
                    {"msg": f"debug log file unavailable: {exc}", "levelno": logging.WARNING}
                )
            )
    for handler in handlers:
        handler._anticline = True  # type: ignore[attr-defined]  # marks ours for replacing
        root.addHandler(handler)
    for name in QUIET_LOGGERS:
        quiet = logging.getLogger(name)
        quiet.setLevel(max(quiet.level, QUIET_LEVEL))  # never lower a library's own level
    return ring


def _prune_run_logs(log_dir: Path) -> None:
    """Delete all but the newest ``KEEP_RUN_LOGS`` earlier runs' log files.

    A file another running copy still has open can't be deleted on Windows; it is
    skipped and goes next time.
    """
    runs = sorted(
        (p for p in log_dir.glob("anticline-*.log*") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in runs[KEEP_RUN_LOGS:]:
        try:
            old.unlink()
        except OSError:
            continue


def current_ring() -> RingHandler | None:
    """The ``RingHandler`` ``setup_logging`` installed, or None if logging isn't set up."""
    for handler in logging.getLogger().handlers:
        if isinstance(handler, RingHandler):
            return handler
    return None


def report_path(folder: Path, now: dt.datetime) -> Path:
    """A new file name in ``folder`` for a report made at ``now``: ``bug-<date>_<time>.txt``.

    A second report in the same second gets ``-2``, ``-3``... so none is overwritten.
    """
    stem = f"bug-{now:%Y-%m-%d_%H-%M-%S}"
    path = folder / f"{stem}.txt"
    count = 1
    while path.exists():
        count += 1
        path = folder / f"{stem}-{count}.txt"
    return path


def write_bug_report(
    folder: Path,
    description: str,
    log_lines: Sequence[str],
    context: Mapping[str, str] | None = None,
    *,
    now: dt.datetime | None = None,
) -> Path:
    """Save a bug report: the description, some context and the recent log lines.

    Args:
        folder: Where reports go (created if needed), normally
            ``user_data_dir() / REPORT_FOLDER``.
        description: What the user wrote; cut to ``MAX_DESCRIPTION_CHARS``.
        log_lines: Recent log lines, oldest first (``RingHandler.lines()``).
        context: Extra "key: value" facts (GPU, machine, project...).
        now: The report's time (local); defaults to now.

    Returns:
        The file written (UTF-8 text, never overwriting another report).

    Raises:
        OSError: If the folder or file can't be written.
    """
    now = now or dt.datetime.now()
    folder.mkdir(parents=True, exist_ok=True)
    path = report_path(folder, now)
    text = description.strip()[:MAX_DESCRIPTION_CHARS] or "(no description)"
    facts = {
        "Anticline": __version__,
        "Time": now.isoformat(timespec="seconds"),
        "System": platform.platform(),
        "Python": sys.version.split()[0],
        **(context or {}),
    }
    lines = [
        "Anticline bug report",
        "====================",
        *(f"{key}: {value}" for key, value in facts.items()),
        "",
        "Description",
        "-----------",
        text,
        "",
        f"Recent log ({len(log_lines)} lines, oldest first)",
        "-----------------------------------------",
        *log_lines,
        "",
    ]
    # "x": create only, so a report is never written over another one.
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))
    return path
