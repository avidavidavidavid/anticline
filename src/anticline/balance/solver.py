"""SciPy's linear program solver on a thread of its own.

Context:
    SciPy solves linear programs with HiGHS, which keeps its helpers with the thread that
    calls it. When that thread ends, the next call from another thread can hang forever or
    crash the whole app: seen on Windows with SciPy 1.18 (2026-12-30) after a few dozen
    calls, and in the Balance view after a few. The app starts a new thread for every job.
    So every call goes to one thread, which stays until the process ends.

    Nothing else in Anticline may call ``linprog`` or ``milp`` directly
    (``tests/balance/test_solver.py`` checks it).
"""

from __future__ import annotations

import queue
import threading
from concurrent.futures import Future
from typing import Any, Final

import numpy as np

# scipy ships without type stubs.
import scipy.optimize  # type: ignore[import-untyped]
from numpy.typing import NDArray

_calls: Final[queue.SimpleQueue[tuple[Future[Any], dict[str, Any]]]] = queue.SimpleQueue()
_start: Final = threading.Lock()
_threads: Final[list[threading.Thread]] = []


def solve(
    cost: NDArray[np.float64],
    equal: NDArray[np.float64],
    right: NDArray[np.float64],
    bounds: NDArray[np.float64],
) -> NDArray[np.float64] | None:
    """The x with the least ``cost @ x`` for which ``equal @ x == right``.

    Args:
        cost: float64 (n,).
        equal: float64 (m, n).
        right: float64 (m,).
        bounds: Lowest and highest value of each unknown, float64 (n, 2).

    Returns:
        x, float64 (n,), or None if there is none. Any thread may call this; calls are
        worked off one after the other.
    """
    with _start:
        if not _threads:
            # A daemon: it must never end before the process does.
            _threads.append(threading.Thread(target=_work, name="anticline-solver", daemon=True))
            _threads[0].start()
    answer: Future[Any] = Future()
    _calls.put((answer, {"c": cost, "A_eq": equal, "b_eq": right, "bounds": bounds}))
    found = answer.result().x
    return None if found is None else np.asarray(found, dtype=np.float64)


def _work() -> None:
    """Solve what comes in, forever."""
    while True:
        answer, problem = _calls.get()
        try:
            answer.set_result(scipy.optimize.linprog(method="highs", **problem))
        except BaseException as exc:  # handed to the caller, which raises it
            answer.set_exception(exc)
