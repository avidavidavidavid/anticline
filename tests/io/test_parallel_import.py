"""Tests for importing a project's sources side by side, and for stopping an import.

Context:
    Opening a project imports each distinct source once; small ones run a few at a time
    in daemon threads and share the memory cap and the triangle allowance. ``cancel``
    stops a running worker, ``max_triangles`` caps what is accepted, and the arrays an
    import returns are read-only (2026-12-26). The fakes here stand in for
    ``import_file`` so the scheduling can be checked without starting workers.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import textwrap
import threading
import time
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal
from unittest import mock

import msgspec
import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io import importer as importer_module
from anticline.io import project_codec as codec
from anticline.io.import_worker import BodyRecord, Manifest
from anticline.io.importer import (
    ImportCancelledError,
    ImportedBody,
    ImportResult,
    ImportTimeoutError,
    ModelImportError,
    import_file,
    read_worker_output,
)
from anticline.io.project_codec import open_project_file
from anticline.io.project_file import (
    ONE_PLATE_SCHEMA_VERSION,
    BodyDoc,
    ProjectDoc,
    ProjectFileError,
    source_doc,
    write_project,
)
from anticline.io.step_mesh import TriMesh
from anticline.io.worker_process import (
    DEFAULT_MEMORY_LIMIT,
    WorkerCancelledError,
    WorkerTimeoutError,
    run_contained,
)

# ------------------------------------------------------------------ helpers

CUBE_FACES = np.array(
    [
        [0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
        [2, 3, 7], [2, 7, 6], [1, 2, 6], [1, 6, 5], [3, 0, 4], [3, 4, 7],
    ],
    dtype=np.int32,
)  # fmt: skip


def _cube_vertices(offset: float = 0.0) -> NDArray[np.float64]:
    """The 8 corners of a 10 mm cube, shifted ``offset`` mm along X."""
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], dtype=np.float64)
    corners[[2, 3, 6, 7]] = corners[[3, 2, 7, 6]]  # counter-clockwise bottom and top rings
    shifted: NDArray[np.float64] = corners * 10.0 + np.array([offset, 0.0, 0.0])
    return shifted


def _write_stl(path: Path, offset: float = 0.0) -> Path:
    """A 12-triangle cube as a binary STL; ``offset`` makes the content differ."""
    vertices = _cube_vertices(offset).astype(np.float32)
    data = bytearray(b"test cube".ljust(80, b"\0") + struct.pack("<I", 12))
    for a, b, c in CUBE_FACES:
        data += struct.pack("<3f", 0.0, 0.0, 0.0)
        for index in (a, b, c):
            data += struct.pack("<3f", *vertices[index])
        data += b"\0\0"
    path.write_bytes(bytes(data))
    return path


def _base_python(code: str) -> list[str]:
    base = getattr(sys, "_base_executable", None) or sys.executable
    return [base, "-I", "-S", "-c", code]


def _source(
    tag: str = "a", size: int = 100, suffix: str = ".stl", axis: Literal["Z", "Y"] = "Z"
) -> codec._Source:
    return codec._Source(tag.ljust(64, "0"), size, suffix, axis)


def _result(path: Path, axis: Literal["Z", "Y"] = "Z") -> ImportResult:
    """A cheap fake import: one cube whose position depends on the file's bytes."""
    offset = float(sum(path.read_bytes()[84:100]) % 97)
    mesh = TriMesh(_cube_vertices(offset), CUBE_FACES.copy())
    body = ImportedBody("cube", "solid", mesh, np.full(12, -1, dtype=np.int32))
    return ImportResult(path, axis, (body,))


@pytest.fixture
def windows_like(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``_next_batch`` think it runs on Windows (the module's ``os``, not the real one)."""
    monkeypatch.setattr(codec, "os", types.SimpleNamespace(name="nt"))


# ------------------------------------------------------------------ 1. run_contained


@pytest.mark.slow
def test_cancel_from_another_thread_stops_a_worker_and_kills_it(tmp_path: Path) -> None:
    # The worker beats a file until it is killed, so we can tell when it is really gone.
    code = "import time\nwhile True:\n    open('beat', 'a').write('x')\n    time.sleep(0.05)\n"
    stop = threading.Event()

    def cancel_when_running() -> None:
        deadline = time.monotonic() + 30.0
        while not (tmp_path / "beat").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        stop.set()

    helper = threading.Thread(target=cancel_when_running, daemon=True)
    helper.start()
    with pytest.raises(WorkerCancelledError):
        run_contained(_base_python(code), cwd=tmp_path, timeout_s=60.0, cancel=stop)
    helper.join(5.0)
    assert stop.is_set()
    size = (tmp_path / "beat").stat().st_size
    time.sleep(0.5)
    assert (tmp_path / "beat").stat().st_size == size, "the worker is still running"


def test_cancel_is_prompt_once_set(tmp_path: Path) -> None:
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    started = time.monotonic()
    with pytest.raises(WorkerCancelledError):
        run_contained(
            _base_python("import time; time.sleep(60)"), cwd=tmp_path, timeout_s=60.0, cancel=stop
        )
    assert time.monotonic() - started < 5.0


def test_a_cancel_event_that_is_set_before_the_start_stops_the_worker(tmp_path: Path) -> None:
    stop = threading.Event()
    stop.set()
    with pytest.raises(WorkerCancelledError):
        run_contained(
            _base_python("import time; time.sleep(60)"), cwd=tmp_path, timeout_s=60.0, cancel=stop
        )


def test_timeout_still_gives_a_timeout_error(tmp_path: Path) -> None:
    started = time.monotonic()
    with pytest.raises(WorkerTimeoutError):
        run_contained(
            _base_python("import time; time.sleep(60)"),
            cwd=tmp_path,
            timeout_s=0.5,
            cancel=threading.Event(),  # never set
        )
    assert time.monotonic() - started < 10.0


def test_a_cancel_event_that_is_never_set_changes_nothing(tmp_path: Path) -> None:
    code = "import sys; sys.stderr.write('done')"
    plain = run_contained(_base_python(code), cwd=tmp_path, timeout_s=30.0)
    with_event = run_contained(
        _base_python(code), cwd=tmp_path, timeout_s=30.0, cancel=threading.Event()
    )
    assert with_event == plain
    assert plain.returncode == 0
    assert plain.stderr_tail == "done"


def test_the_worker_environment_is_minimal_with_one_blas_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTICLINE_SECRET_FOR_TEST", "leak")
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "64")  # the parent's value must not get through
    code = "import os, sys, json; sys.stderr.write(json.dumps(dict(os.environ)))"
    result = run_contained(_base_python(code), cwd=tmp_path, timeout_s=30.0)
    seen = json.loads(result.stderr_tail)
    assert seen["OPENBLAS_NUM_THREADS"] == "1"
    assert "ANTICLINE_SECRET_FOR_TEST" not in seen
    allowed = {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE", "HOME", "LANG"}
    # Python itself may add a locale variable (LC_CTYPE coercion) on Linux.
    extra = {k for k in seen if k.upper() not in allowed | {"OPENBLAS_NUM_THREADS", "LC_CTYPE"}}
    assert not extra


# ------------------------------------------------------------------ 2. import_file


def test_new_import_errors_are_model_import_errors() -> None:
    assert issubclass(ImportTimeoutError, ModelImportError)
    assert issubclass(ImportCancelledError, ModelImportError)
    assert not issubclass(ImportTimeoutError, ImportCancelledError)
    assert not issubclass(ImportCancelledError, ImportTimeoutError)


def test_import_file_reports_a_cancel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def cancelled(*args: Any, **kwargs: Any) -> None:
        raise WorkerCancelledError("stopped by the user")

    monkeypatch.setattr(importer_module, "run_contained", cancelled)
    with pytest.raises(ImportCancelledError, match="stopped"):
        import_file(_write_stl(tmp_path / "a.stl"))


def test_import_file_reports_a_timeout_as_its_own_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hang(*args: Any, **kwargs: Any) -> None:
        raise WorkerTimeoutError("stopped after 1 s")

    monkeypatch.setattr(importer_module, "run_contained", hang)
    with pytest.raises(ImportTimeoutError, match="longer than"):
        import_file(_write_stl(tmp_path / "a.stl"), timeout_s=1.0)


@pytest.mark.slow
def test_import_file_passes_the_limits_and_the_event_on(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    real = run_contained

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return real(*args, **kwargs)

    stop = threading.Event()
    with mock.patch.object(importer_module, "run_contained", spy):
        import_file(_write_stl(tmp_path / "a.stl"), memory_limit=5 << 30, cancel=stop)
        import_file(_write_stl(tmp_path / "b.stl"))
    assert calls[0]["memory_limit"] == 5 << 30
    assert calls[0]["cancel"] is stop
    assert calls[1]["memory_limit"] == DEFAULT_MEMORY_LIMIT
    assert calls[1]["cancel"] is None


def test_imported_arrays_are_read_only(tmp_path: Path) -> None:
    body = import_file(_write_stl(tmp_path / "a.stl")).bodies[0]
    assert len(body.mesh.faces) == 12
    for array in (body.mesh.vertices, body.mesh.faces, body.face_ids):
        assert not array.flags.writeable
        with pytest.raises(ValueError, match="read-only"):
            array[...] = 0


# ------------------------------------------------------------------ 3. max_triangles


def _write_cube_output(folder: Path) -> None:
    np.save(folder / "body_0_vertices.npy", _cube_vertices())
    np.save(folder / "body_0_faces.npy", CUBE_FACES)
    np.save(folder / "body_0_face_ids.npy", np.zeros(12, dtype=np.int32))
    record = BodyRecord(
        name="b",
        kind="solid",
        vertices="body_0_vertices.npy",
        faces="body_0_faces.npy",
        face_ids="body_0_face_ids.npy",
    )
    manifest = Manifest(schema_version=1, source="x.stl", up_axis="Z", bodies=(record,))
    (folder / "manifest.json").write_bytes(msgspec.json.encode(manifest))


def test_a_cube_fits_exactly_its_triangle_count(tmp_path: Path) -> None:
    _write_cube_output(tmp_path)
    result = read_worker_output(tmp_path, Path("x.stl"), max_triangles=12)
    assert len(result.bodies[0].mesh.faces) == 12


def test_one_triangle_too_few_is_refused(tmp_path: Path) -> None:
    _write_cube_output(tmp_path)
    with pytest.raises(ModelImportError, match="more than 11 triangles"):
        read_worker_output(tmp_path, Path("x.stl"), max_triangles=11)


def test_zero_triangles_allowed_means_none_not_unlimited(tmp_path: Path) -> None:
    _write_cube_output(tmp_path)
    with pytest.raises(ModelImportError):
        read_worker_output(tmp_path, Path("x.stl"), max_triangles=0)


def test_no_limit_keeps_the_default_maximum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_cube_output(tmp_path)
    assert len(read_worker_output(tmp_path, Path("x.stl")).bodies) == 1
    monkeypatch.setattr(importer_module, "MAX_TRIANGLES", 11)
    with pytest.raises(ModelImportError, match="more than 11 triangles"):
        read_worker_output(tmp_path, Path("x.stl"), max_triangles=None)
    monkeypatch.setattr(importer_module, "MAX_TRIANGLES", 12)
    assert len(read_worker_output(tmp_path, Path("x.stl"), max_triangles=None).bodies) == 1


def test_the_size_is_checked_before_an_array_is_loaded(tmp_path: Path) -> None:
    _write_cube_output(tmp_path)
    with (
        mock.patch.object(np, "load", side_effect=AssertionError("loaded before the check")),
        pytest.raises(ModelImportError, match="wrong size"),
    ):
        read_worker_output(tmp_path, Path("x.stl"), max_triangles=1)


@pytest.mark.slow
def test_import_file_passes_max_triangles_to_the_reader(tmp_path: Path) -> None:
    source = _write_stl(tmp_path / "a.stl")
    with pytest.raises(ModelImportError, match="more than 11 triangles"):
        import_file(source, max_triangles=11)
    assert len(import_file(source, max_triangles=12).bodies[0].mesh.faces) == 12


# ------------------------------------------------------------------ 4. _next_batch


def _waiting(*sources: codec._Source) -> dict[codec._Source, Path]:
    return {s: Path(f"{s.sha256[:3]}{i}{s.suffix}") for i, s in enumerate(sources)}


def _small(n: int, prefix: str = "s") -> list[codec._Source]:
    return [_source(f"{prefix}{i}") for i in range(n)]


def test_a_batch_takes_at_most_the_parallel_limit_in_order(windows_like: None) -> None:
    sources = _small(codec.PARALLEL_IMPORTS + 3)
    batch = codec._next_batch(_waiting(*sources))
    assert list(batch) == sources[: codec.PARALLEL_IMPORTS]


def test_a_batch_may_be_shorter_than_the_limit(windows_like: None) -> None:
    sources = _small(2)
    assert list(codec._next_batch(_waiting(*sources))) == sources


def test_a_large_first_source_goes_alone(windows_like: None) -> None:
    big = _source("big", size=codec.SMALL_SOURCE_BYTES + 1)
    assert list(codec._next_batch(_waiting(big, *_small(3)))) == [big]


def test_a_source_of_exactly_the_small_size_counts_as_small(windows_like: None) -> None:
    edge = _source("edge", size=codec.SMALL_SOURCE_BYTES)
    others = _small(2)
    assert list(codec._next_batch(_waiting(edge, *others))) == [edge, *others]


def test_a_large_source_later_in_the_list_is_not_mixed_in(windows_like: None) -> None:
    big = _source("big", size=codec.SMALL_SOURCE_BYTES + 1)
    first, last = _small(2)
    batch = codec._next_batch(_waiting(first, big, last))
    assert list(batch) == [first, last]


def _drain(waiting: dict[codec._Source, Path]) -> list[list[codec._Source]]:
    batches = []
    while waiting:
        batch = codec._next_batch(waiting)
        assert batch
        batches.append(list(batch))
        for source in batch:
            del waiting[source]
    return batches


def test_every_source_is_eventually_taken_exactly_once(windows_like: None) -> None:
    big = _source("big", size=codec.SMALL_SOURCE_BYTES + 5)
    huge = _source("huge", size=codec.SMALL_SOURCE_BYTES * 2)
    sources = [*_small(5), big, *_small(3, "t"), huge]
    batches = _drain(_waiting(*sources))
    taken = [s for batch in batches for s in batch]
    assert sorted(taken, key=lambda s: s.sha256) == sorted(sources, key=lambda s: s.sha256)
    assert all(len(batch) <= codec.PARALLEL_IMPORTS for batch in batches)
    assert all(len(batch) == 1 for batch in batches if batch[0].size > codec.SMALL_SOURCE_BYTES)


def test_elsewhere_than_windows_it_is_always_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(codec, "os", types.SimpleNamespace(name="posix"))
    sources = _small(6)
    waiting = _waiting(*sources)
    assert list(codec._next_batch(waiting)) == [sources[0]]
    assert [len(b) for b in _drain(waiting)] == [1] * 6


# ------------------------------------------------------------------ 5. _import_batch


class FakeImports:
    """A stand-in for ``import_file`` that records every call, and can fail on demand."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.behaviour: Callable[[dict[str, Any]], ImportResult] | None = None

    def __call__(self, path: Path, **kwargs: Any) -> ImportResult:
        call = {"path": path, **kwargs, "thread": threading.current_thread()}
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            call["concurrent"] = self.active
            self.calls.append(call)
        try:
            if self.behaviour is not None:
                return self.behaviour(call)
            return ImportResult(path, kwargs.get("up_axis", "Z"), ())
        finally:
            with self.lock:
                self.active -= 1


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeImports:
    imports = FakeImports()
    monkeypatch.setattr(codec, "import_file", imports)
    return imports


def _batch(n: int) -> dict[codec._Source, Path]:
    return {_source(f"s{i}"): Path(f"file{i}.stl") for i in range(n)}


def _run(
    batch: dict[codec._Source, Path],
    *,
    remaining: float = 1000.0,
    triangles_left: int = 1_000_000,
    cancel: threading.Event | None = None,
    timeout_s: float = 50.0,
) -> dict[codec._Source, Any]:
    return codec._import_batch(
        batch,
        timeout_s=timeout_s,
        remaining_s=lambda: remaining,
        triangles_left=triangles_left,
        cancel=cancel,
    )


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_limits_of_side_by_side_imports_add_up_to_one_allowance(fake: FakeImports, n: int) -> None:
    results = _run(_batch(n), triangles_left=1_000_001)
    assert len(results) == n
    assert len(fake.calls) == n
    assert sum(c["memory_limit"] for c in fake.calls) <= DEFAULT_MEMORY_LIMIT
    if n == 1:
        assert fake.calls[0]["memory_limit"] == DEFAULT_MEMORY_LIMIT
    else:
        assert sum(c["max_triangles"] for c in fake.calls) <= 1_000_001
        assert all(c["max_triangles"] >= 0 for c in fake.calls)


def test_each_import_gets_its_own_path_axis_and_time(fake: FakeImports) -> None:
    batch = {_source("a", axis="Y"): Path("a.stl"), _source("b"): Path("b.stl")}
    _run(batch, remaining=7.0, timeout_s=50.0)
    by_path = {c["path"]: c for c in fake.calls}
    assert by_path[Path("a.stl")]["up_axis"] == "Y"
    assert by_path[Path("b.stl")]["up_axis"] == "Z"
    # The shorter of the per-file timeout and the project's time left.
    assert all(c["timeout_s"] == pytest.approx(7.0, abs=1e-6) for c in fake.calls)


def test_results_are_keyed_by_source_and_hold_the_bodies(fake: FakeImports) -> None:
    batch = _batch(3)
    results = _run(batch)
    assert list(results) == list(batch)
    for source, path in batch.items():
        assert isinstance(results[source], ImportResult)
        assert results[source].source == path


def _fail_when_sharing(call: dict[str, Any]) -> ImportResult:
    if call["memory_limit"] < DEFAULT_MEMORY_LIMIT:
        raise ModelImportError("out of memory")
    return ImportResult(call["path"], "Z", ())


def test_a_failed_import_is_retried_alone_with_the_full_allowance(fake: FakeImports) -> None:
    fake.behaviour = _fail_when_sharing
    batch = _batch(3)
    results = _run(batch, triangles_left=900)
    assert all(isinstance(r, ImportResult) for r in results.values())  # the retry's result wins
    assert len(fake.calls) == 6
    retries = fake.calls[3:]
    assert {c["path"] for c in retries} == set(batch.values())
    assert all(c["memory_limit"] == DEFAULT_MEMORY_LIMIT for c in retries)
    assert all(c["max_triangles"] is None for c in retries)
    assert all(c["concurrent"] == 1 for c in retries)  # one at a time
    assert all(c["thread"] is threading.current_thread() for c in retries)


def test_only_the_failed_one_is_retried(fake: FakeImports) -> None:
    def behaviour(call: dict[str, Any]) -> ImportResult:
        if call["path"] == Path("file1.stl") and call["memory_limit"] < DEFAULT_MEMORY_LIMIT:
            raise ModelImportError("not a model")
        return ImportResult(call["path"], "Z", ())

    fake.behaviour = behaviour
    results = _run(_batch(3))
    assert all(isinstance(r, ImportResult) for r in results.values())
    paths = [c["path"] for c in fake.calls]
    assert paths.count(Path("file1.stl")) == 2
    assert paths.count(Path("file0.stl")) == 1


def test_a_failure_of_the_retry_comes_back_as_a_model_import_error(fake: FakeImports) -> None:
    def behaviour(call: dict[str, Any]) -> ImportResult:
        raise ModelImportError("broken")

    fake.behaviour = behaviour
    results = _run(_batch(2))
    assert len(fake.calls) == 4
    for result in results.values():
        assert isinstance(result, ModelImportError)
        assert not isinstance(result, ImportTimeoutError | ImportCancelledError)


def test_a_single_import_that_fails_is_not_repeated(fake: FakeImports) -> None:
    def behaviour(call: dict[str, Any]) -> ImportResult:
        raise ModelImportError("broken")

    fake.behaviour = behaviour
    results = _run(_batch(1))
    assert len(fake.calls) == 1  # it already had the full allowance
    assert isinstance(next(iter(results.values())), ModelImportError)


@pytest.mark.parametrize("error", [ImportTimeoutError, ImportCancelledError])
@pytest.mark.parametrize("n", [1, 3])
def test_timeouts_and_cancels_are_not_retried(
    fake: FakeImports, error: type[ModelImportError], n: int
) -> None:
    def behaviour(call: dict[str, Any]) -> ImportResult:
        raise error("stopped")

    fake.behaviour = behaviour
    results = _run(_batch(n))
    assert len(fake.calls) == n
    assert all(isinstance(r, error) for r in results.values())


@pytest.mark.parametrize("remaining", [0.0, -3.0])
@pytest.mark.parametrize("n", [1, 3])
def test_no_time_left_gives_none_without_importing(
    fake: FakeImports, remaining: float, n: int
) -> None:
    results = _run(_batch(n), remaining=remaining)
    assert fake.calls == []
    assert list(results.values()) == [None] * n


def test_an_unexpected_exception_in_a_thread_is_raised_on_the_callers_thread(
    fake: FakeImports,
) -> None:
    def behaviour(call: dict[str, Any]) -> ImportResult:
        if call["path"] == Path("file1.stl"):
            raise RuntimeError("bug in the import")
        return ImportResult(call["path"], "Z", ())

    fake.behaviour = behaviour
    with pytest.raises(RuntimeError, match="bug in the import"):
        _run(_batch(3))


def test_an_unexpected_exception_of_a_single_import_is_raised_too(fake: FakeImports) -> None:
    def behaviour(call: dict[str, Any]) -> ImportResult:
        raise RuntimeError("bug")

    fake.behaviour = behaviour
    with pytest.raises(RuntimeError, match="bug"):
        _run(_batch(1))


@pytest.mark.parametrize("n", [2, 4])
def test_the_imports_really_overlap(fake: FakeImports, n: int) -> None:
    barrier = threading.Barrier(n, timeout=10.0)

    def behaviour(call: dict[str, Any]) -> ImportResult:
        barrier.wait()  # raises BrokenBarrierError unless all n are running together
        return ImportResult(call["path"], "Z", ())

    fake.behaviour = behaviour
    results = _run(_batch(n))
    assert all(isinstance(r, ImportResult) for r in results.values())
    assert fake.max_active == n


def test_the_import_threads_are_daemons_and_not_the_callers(fake: FakeImports) -> None:
    _run(_batch(3))
    threads = [c["thread"] for c in fake.calls]
    assert all(t.daemon for t in threads)
    assert all(t is not threading.current_thread() for t in threads)
    assert len({t.ident for t in threads}) == 3


@pytest.mark.parametrize("n", [1, 3])
def test_no_import_starts_once_cancel_is_set(fake: FakeImports, n: int) -> None:
    stop = threading.Event()
    stop.set()
    results = _run(_batch(n), cancel=stop)
    assert fake.calls == []
    assert all(isinstance(r, ImportCancelledError) for r in results.values())


def test_the_event_reaches_every_import(fake: FakeImports) -> None:
    stop = threading.Event()
    _run(_batch(3), cancel=stop)
    assert all(c["cancel"] is stop for c in fake.calls)


# ------------------------------------------------------------------ 6. open_project_file


def _placement(k: int) -> tuple[float, ...]:
    matrix = np.eye(4)
    matrix[:3, 3] = [20.0 * k, 5.0 * k, 0.0]
    return tuple(float(v) for v in matrix.ravel())


def _project(
    tmp_path: Path,
    files: list[Path],
    *,
    bodies: list[tuple[int, str]] | None = None,
    names: list[str] | None = None,
) -> Path:
    """A project with one source per file; ``bodies`` is (source number, up axis) per body."""
    uses = bodies if bodies is not None else [(i, "Z") for i in range(len(files))]
    docs = tuple(
        msgspec.convert(
            {
                "id": f"body-{k}",
                "name": f"part {k}",
                "kind": "solid",
                "role": "part",
                "source": f"src-{number}",
                "body_index": 0,
                "up_axis": axis,
                "matrix": _placement(k),
            },
            BodyDoc,
        )
        for k, (number, axis) in enumerate(uses)
    )
    doc = ProjectDoc(
        schema_version=ONE_PLATE_SCHEMA_VERSION,
        machine_id="a1_mini",
        plate_type="textured_pei",
        bodies=docs,
        sources=tuple(
            source_doc(f"src-{i}", i, f, names[i] if names else None) for i, f in enumerate(files)
        ),
    )
    path = tmp_path / "plate.anticline"
    write_project(path, doc, {f"src-{i}": f for i, f in enumerate(files)})
    return path


def _out(tmp_path: Path, name: str = "out") -> Path:
    folder = tmp_path / name
    folder.mkdir(exist_ok=True)
    return folder


def _cubes(tmp_path: Path, count: int) -> list[Path]:
    folder = tmp_path / "models"
    folder.mkdir(exist_ok=True)
    return [_write_stl(folder / f"cube{i}.stl", offset=3.0 * i) for i in range(count)]


@pytest.fixture
def counting_import(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Path, str]]:
    """A cheap fake ``import_file`` in the codec; the list gets (path, axis) per call."""
    calls: list[tuple[Path, str]] = []
    lock = threading.Lock()

    def fake_import(path: Path, *, up_axis: Literal["Z", "Y"] = "Z", **kwargs: Any) -> ImportResult:
        with lock:
            calls.append((path, up_axis))
        return _result(path, up_axis)

    monkeypatch.setattr(codec, "import_file", fake_import)
    return calls


@pytest.mark.slow
def test_several_small_sources_open_the_same_in_parallel_and_one_by_one(
    tmp_path: Path, windows_like: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f"cube {i}.stl" for i in range(5)]
    path = _project(tmp_path, _cubes(tmp_path, 5), names=names)
    parallel = open_project_file(path, _out(tmp_path))
    monkeypatch.setattr(codec, "PARALLEL_IMPORTS", 1)
    serial = open_project_file(path, _out(tmp_path, "out2"))
    assert parallel.warnings == serial.warnings == ()
    mine, theirs = parallel.project.plate.bodies, serial.project.plate.bodies
    assert [b.id for b in mine] == [f"body-{k}" for k in range(5)]
    assert [b.id for b in mine] == [b.id for b in theirs]
    assert [b.name for b in mine] == [b.name for b in theirs]
    assert dict(parallel.source_names) == dict(serial.source_names)
    for a, b in zip(mine, theirs, strict=True):
        assert np.array_equal(a.mesh.vertices, b.mesh.vertices)
        assert np.array_equal(a.mesh.faces, b.mesh.faces)
        assert np.array_equal(a.face_ids, b.face_ids)
        assert np.array_equal(a.transform.matrix, b.transform.matrix)
    # Each body kept its own file's geometry (the cubes sit 3 mm apart).
    for k, body in enumerate(mine):
        assert body.mesh.vertices[:, 0].min() == pytest.approx(3.0 * k, abs=1e-4)


def test_parallel_order_follows_the_project_not_the_finish_order(
    tmp_path: Path, windows_like: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = _cubes(tmp_path, 4)
    path = _project(tmp_path, files)
    first_bytes = files[0].read_bytes()

    def slow_first(file: Path, *, up_axis: Literal["Z", "Y"] = "Z", **kwargs: Any) -> ImportResult:
        if file.read_bytes() == first_bytes:
            time.sleep(0.3)  # the first one finishes last
        return _result(file, up_axis)

    monkeypatch.setattr(codec, "import_file", slow_first)
    opened = open_project_file(path, _out(tmp_path))
    assert [b.id for b in opened.project.plate.bodies] == [f"body-{k}" for k in range(4)]


def test_two_sources_with_identical_content_are_imported_once(
    tmp_path: Path, windows_like: None, counting_import: list[tuple[Path, str]]
) -> None:
    same = _write_stl(tmp_path / "same.stl")
    copy = tmp_path / "copy.stl"
    copy.write_bytes(same.read_bytes())
    other = _write_stl(tmp_path / "other.stl", offset=7.0)
    path = _project(tmp_path, [same, other, copy], names=["same.stl", "other.stl", "copy.stl"])
    opened = open_project_file(path, _out(tmp_path))
    assert opened.warnings == ()
    assert len(counting_import) == 2
    bodies = opened.project.plate.bodies
    assert [b.id for b in bodies] == ["body-0", "body-1", "body-2"]
    assert [b.name for b in bodies] == ["part 0", "part 1", "part 2"]
    assert bodies[0].mesh is bodies[2].mesh  # one import, shared
    assert dict(opened.source_names) == {
        "src-0": "same.stl",
        "src-1": "other.stl",
        "src-2": "copy.stl",
    }


def test_a_source_used_by_two_bodies_is_imported_once(
    tmp_path: Path, windows_like: None, counting_import: list[tuple[Path, str]]
) -> None:
    path = _project(tmp_path, _cubes(tmp_path, 1), bodies=[(0, "Z"), (0, "Z")])
    opened = open_project_file(path, _out(tmp_path))
    assert len(opened.project.plate.bodies) == 2
    assert len(counting_import) == 1


def test_the_same_content_with_another_up_axis_is_imported_twice(
    tmp_path: Path, windows_like: None, counting_import: list[tuple[Path, str]]
) -> None:
    path = _project(tmp_path, _cubes(tmp_path, 1), bodies=[(0, "Z"), (0, "Y")])
    opened = open_project_file(path, _out(tmp_path))
    assert len(opened.project.plate.bodies) == 2
    assert sorted(axis for _, axis in counting_import) == ["Y", "Z"]


def test_identical_files_with_different_axes_are_not_merged(
    tmp_path: Path, windows_like: None, counting_import: list[tuple[Path, str]]
) -> None:
    one = _write_stl(tmp_path / "one.stl")
    two = tmp_path / "two.stl"
    two.write_bytes(one.read_bytes())
    path = _project(tmp_path, [one, two], bodies=[(0, "Z"), (1, "Y")])
    open_project_file(path, _out(tmp_path))
    assert sorted(axis for _, axis in counting_import) == ["Y", "Z"]


def test_one_broken_file_among_good_ones_is_one_warning(
    tmp_path: Path, windows_like: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = _cubes(tmp_path, 4)
    files[2].write_bytes(b"not a model at all")
    path = _project(tmp_path, files, names=[f.name for f in files])
    broken = files[2].read_bytes()

    def fake_import(file: Path, **kwargs: Any) -> ImportResult:
        if file.read_bytes() == broken:
            raise ModelImportError("cannot read this")
        return _result(file)

    monkeypatch.setattr(codec, "import_file", fake_import)
    opened = open_project_file(path, _out(tmp_path))
    assert [b.id for b in opened.project.plate.bodies] == ["body-0", "body-1", "body-3"]
    assert opened.warnings == ("cube2.stl: could not be re-imported (cannot read this)",)


@pytest.mark.slow
def test_one_really_broken_file_among_good_ones_is_one_warning(
    tmp_path: Path, windows_like: None
) -> None:
    files = _cubes(tmp_path, 3)
    files[1].write_bytes(b"\x00" * 20)  # too short for a binary STL
    path = _project(tmp_path, files, names=[f.name for f in files])
    opened = open_project_file(path, _out(tmp_path))
    assert [b.id for b in opened.project.plate.bodies] == ["body-0", "body-2"]
    assert len(opened.warnings) == 1
    assert opened.warnings[0].startswith("cube1.stl: could not be re-imported")


def test_cancel_during_running_imports_stops_opening_promptly(
    tmp_path: Path, windows_like: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _project(tmp_path, _cubes(tmp_path, 3))
    stop = threading.Event()

    def waits(file: Path, *, cancel: threading.Event | None = None, **kwargs: Any) -> ImportResult:
        assert cancel is stop
        if cancel.wait(30.0):
            raise ImportCancelledError("the import was stopped")
        return _result(file)

    monkeypatch.setattr(codec, "import_file", waits)
    threading.Timer(0.3, stop.set).start()
    started = time.monotonic()
    with pytest.raises(ProjectFileError, match="cancelled"):
        open_project_file(path, _out(tmp_path), cancel=stop)
    assert time.monotonic() - started < 10.0


def test_cancel_during_a_single_import_stops_opening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codec, "os", types.SimpleNamespace(name="posix"))  # one at a time
    path = _project(tmp_path, _cubes(tmp_path, 2))
    stop = threading.Event()

    def waits(file: Path, *, cancel: threading.Event | None = None, **kwargs: Any) -> ImportResult:
        assert cancel is not None
        cancel.wait(30.0)
        raise ImportCancelledError("the import was stopped")

    monkeypatch.setattr(codec, "import_file", waits)
    threading.Timer(0.3, stop.set).start()
    started = time.monotonic()
    with pytest.raises(ProjectFileError, match="cancelled"):
        open_project_file(path, _out(tmp_path), cancel=stop)
    assert time.monotonic() - started < 10.0


def test_the_project_triangle_limit_still_stops_further_sources(
    tmp_path: Path, windows_like: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int | None] = []

    def fake_import(file: Path, *, max_triangles: int | None = None, **kwargs: Any) -> ImportResult:
        seen.append(max_triangles)
        return _result(file)

    monkeypatch.setattr(codec, "import_file", fake_import)
    monkeypatch.setattr(codec, "MAX_PROJECT_TRIANGLES", 11)  # one cube has 12
    path = _project(tmp_path, _cubes(tmp_path, 4), names=[f"cube{i}.stl" for i in range(4)])
    opened = open_project_file(path, _out(tmp_path))
    assert [b.id for b in opened.project.plate.bodies] == ["body-0"]
    assert opened.warnings == tuple(
        f"cube{i}.stl: not opened (the project is too large)" for i in (1, 2, 3)
    )
    assert sum(t for t in seen if t is not None) <= 11  # shared, not 11 each


def test_a_project_out_of_time_reports_every_source_and_imports_none(
    tmp_path: Path, windows_like: None, counting_import: list[tuple[Path, str]]
) -> None:
    path = _project(tmp_path, _cubes(tmp_path, 3), names=["a.stl", "b.stl", "c.stl"])
    opened = open_project_file(path, _out(tmp_path), deadline_s=0.0)
    assert opened.project.plate.bodies == ()
    assert opened.warnings == tuple(
        f"{name}: not opened (the project took too long)" for name in ("a.stl", "b.stl", "c.stl")
    )
    assert counting_import == []


def test_an_import_that_timed_out_is_one_warning_per_source(
    tmp_path: Path, windows_like: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _project(tmp_path, _cubes(tmp_path, 2), names=["a.stl", "b.stl"])

    def times_out(file: Path, **kwargs: Any) -> ImportResult:
        raise ImportTimeoutError("took longer")

    monkeypatch.setattr(codec, "import_file", times_out)
    opened = open_project_file(path, _out(tmp_path))
    assert opened.project.plate.bodies == ()
    assert len(opened.warnings) == 2
    assert all("could not be re-imported" in w for w in opened.warnings)


# ------------------------------------------------------------------ 7. quitting


_QUIT_SCRIPT = """
import sys, threading, time, types
from pathlib import Path
from anticline.io import project_codec as codec

# Imports that hang: a non-daemon thread would keep the interpreter alive for a minute.
codec.os = types.SimpleNamespace(name="nt")

def hang(path, **kwargs):
    time.sleep(60)

codec.import_file = hang
started = threading.Event()

def open_it():
    started.set()
    codec.open_project_file(Path(sys.argv[1]), Path(sys.argv[2]))

threading.Thread(target=open_it, daemon=True).start()
started.wait(10)
time.sleep(1.0)  # let the batch start its (hanging) imports
print("main-done", flush=True)
"""


@pytest.mark.slow
def test_the_interpreter_exits_while_imports_hang(tmp_path: Path) -> None:
    path = _project(tmp_path, _cubes(tmp_path, 3))
    script = tmp_path / "quit.py"
    script.write_text(textwrap.dedent(_QUIT_SCRIPT), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    with subprocess.Popen(  # noqa: S603  # our own interpreter and a script we wrote
        [sys.executable, str(script), str(path), str(_out(tmp_path))],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    ) as process:
        try:
            assert process.stdout is not None
            line = process.stdout.readline()
            assert line.strip() == "main-done", process.stderr.read() if process.stderr else ""
            said = time.monotonic()
            process.wait(timeout=20.0)
            assert time.monotonic() - said < 10.0
            assert process.returncode == 0
        finally:
            if process.poll() is None:
                process.kill()


def test_hanging_batch_imports_run_on_daemon_threads(fake: FakeImports) -> None:
    release = threading.Event()

    def behaviour(call: dict[str, Any]) -> ImportResult:
        release.wait(30.0)
        return ImportResult(call["path"], "Z", ())

    fake.behaviour = behaviour
    runner = threading.Thread(target=lambda: _run(_batch(3)), daemon=True)
    runner.start()
    deadline = time.monotonic() + 10.0
    while len(fake.calls) < 3 and time.monotonic() < deadline:
        time.sleep(0.02)
    try:
        assert len(fake.calls) == 3
        assert all(c["thread"].daemon for c in fake.calls)
    finally:
        release.set()
        runner.join(10.0)
