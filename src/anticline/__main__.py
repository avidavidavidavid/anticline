"""Entry point: ``anticline`` / ``python -m anticline``.

Context:
    ``anticline slice ...`` runs the headless command-line slicer (``anticline.cli``)
    and never imports Qt or the renderer, so it works without a display. Anything
    else starts the UI (``anticline.ui.app``) with the same arguments as before
    (``--no-models``, ``--smoke SECONDS``...). The imports are inside ``main`` so
    each path loads only what it needs.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch to the command line or the UI.

    Args:
        argv: Arguments without the program name; defaults to ``sys.argv[1:]``.

    Returns:
        The process exit code.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    frozen = getattr(sys, "frozen", False)
    if frozen and args[:1] == ["--anticline-worker"]:
        # A packaged build re-runs itself to parse a file in a contained worker
        # (S25); only allow-listed modules run (io.worker_process).
        from anticline.io.worker_process import run_frozen_worker

        return run_frozen_worker(args[1:])
    if args[:1] == ["slice"]:
        from anticline.cli import main as slice_main

        return slice_main(args[1:])
    from anticline.ui.app import main as ui_main

    if frozen and "--no-models" not in args:
        args = ["--no-models", *args]  # the dev test models aren't shipped (S25)
    return ui_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
