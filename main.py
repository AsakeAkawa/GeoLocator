"""GeoLocator entry point.

Run:  python main.py [project.gloc.json]
The PySide6 wheels are kept in .deps/ so the app runs without a global Qt install.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for p in (str(ROOT), str(ROOT / ".deps")):
    if p not in sys.path:
        sys.path.insert(0, p)


def main():
    from app import __version__
    args = sys.argv[1:]
    if "--version" in args or "-V" in args:
        print(f"GeoLocator {__version__}")
        return 0
    if "--smoke-test" in args:
        i = args.index("--smoke-test")
        out = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else None
        from app.smoke import run_smoke
        return run_smoke(out)
    from app.ui.mainwindow import run
    return run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
