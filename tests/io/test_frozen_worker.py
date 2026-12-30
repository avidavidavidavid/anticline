"""S25: a packaged build re-runs itself as the import worker (allow-listed modules only)."""

from __future__ import annotations

import sys

import pytest

from anticline import __main__ as entry
from anticline.io.worker_process import (
    FROZEN_WORKER_FLAG,
    FROZEN_WORKER_MODULES,
    run_frozen_worker,
    worker_command,
)


def test_unfrozen_command_runs_an_isolated_interpreter() -> None:
    command = worker_command("anticline.io.import_worker", ["a", "b", "Z"])
    assert command[1:3] == ["-I", "-S"]


def test_frozen_command_reruns_the_exe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    command = worker_command("anticline.io.import_worker", ["a", "b", "Z"])
    assert command == [
        sys.executable,
        FROZEN_WORKER_FLAG,
        "anticline.io.import_worker",
        "a",
        "b",
        "Z",
    ]


def test_only_allow_listed_modules_run() -> None:
    assert run_frozen_worker(["os"]) == 2
    assert run_frozen_worker([]) == 2


def test_allow_listed_module_gets_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    class _Fake:
        @staticmethod
        def main(argv: list[str]) -> int:
            seen.append(argv)
            return 0

    monkeypatch.setattr("importlib.import_module", lambda _name: _Fake)
    assert run_frozen_worker(["anticline.io.import_worker", "x", "y", "Z"]) == 0
    assert seen == [["x", "y", "Z"]]


def test_the_flag_is_ignored_when_not_frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[list[str]] = []

    def fake_ui(argv: list[str]) -> int:
        called.append(list(argv))
        return 0

    monkeypatch.setattr("anticline.ui.app.main", fake_ui)
    assert entry.main([FROZEN_WORKER_FLAG, "os"]) == 0
    assert called == [[FROZEN_WORKER_FLAG, "os"]]  # went to the UI, not a worker


def test_the_export_worker_is_allowed_and_so_is_the_import_worker() -> None:
    assert {"anticline.io.import_worker", "anticline.io.export_worker"} == FROZEN_WORKER_MODULES


def test_the_export_worker_gets_its_arguments_when_frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    class _Fake:
        @staticmethod
        def main(argv: list[str]) -> int:
            seen.append(argv)
            return 0

    monkeypatch.setattr("importlib.import_module", lambda name: _Fake)
    assert run_frozen_worker(["anticline.io.export_worker", "job.json", "out"]) == 0
    assert seen == [["job.json", "out"]]


@pytest.mark.parametrize(
    "module",
    [
        "anticline.io.model_export",
        "anticline.io.importer",
        "anticline.io.export_worker.evil",
        "anticline.io.export_worker ",
        "Anticline.io.export_worker",
        "anticline.ui.app",
    ],
)
def test_other_modules_are_still_refused(module: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def never(name: str) -> None:
        raise AssertionError(f"imported {name}")

    monkeypatch.setattr("importlib.import_module", never)
    assert run_frozen_worker([module, "x"]) == 2


def test_the_frozen_command_names_the_export_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    command = worker_command("anticline.io.export_worker", ["job.json", "out"])
    assert command == [
        sys.executable,
        FROZEN_WORKER_FLAG,
        "anticline.io.export_worker",
        "job.json",
        "out",
    ]
