"""``python -m <package>.issue_report`` runs the intake command line."""

from __future__ import annotations

from .intake import main

if __name__ == "__main__":
    raise SystemExit(main())
