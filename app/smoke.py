"""Headless packaging smoke test: build a real project and render a PNG.

Used by ``GeoLocator.exe --smoke-test [output_dir]`` to verify that the frozen
executable can find its bundled data/assets and run the Qt + raster stack.
The windowed release exe has no console, so a plain-text result is also written
to ``<output_dir>/smoke-result.txt``.
"""
from __future__ import annotations

import os
import tempfile
import time
import traceback
from pathlib import Path


def run_smoke(output_dir: str | Path | None = None) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "windows" if os.name == "nt" else "offscreen")
    outdir = Path(output_dir) if output_dir else Path(tempfile.gettempdir()) / "GeoLocator"
    outdir.mkdir(parents=True, exist_ok=True)
    log_path = outdir / "smoke-result.txt"
    lines: list[str] = []

    def finish(code: int, message: str) -> int:
        text = message + "\n" + ("\n".join(lines) + "\n" if lines else "")
        try:
            log_path.write_text(text, encoding="utf-8")
        except Exception:
            pass
        try:
            print(text, flush=True)
        except Exception:
            pass
        return code

    try:
        from PySide6.QtWidgets import QApplication

        from app import __version__
        from app.export.exporter import render_image
        from app.ui.mainwindow import MainWindow

        app = QApplication.instance() or QApplication(["GeoLocator", "--smoke-test"])
        t0 = time.perf_counter()
        w = MainWindow()
        entries = w.store.search("于都县")
        if not entries:
            return finish(2, "SMOKE FAIL: search returned no result")
        w.generate_from_entry(entries[0])
        app.processEvents()
        proj = w.project
        if proj is None or len(proj.frames) < 2:
            return finish(3, "SMOKE FAIL: no project generated")
        main = proj.main_frame()
        terrain = next((l for l in proj.layers if l.id == "terrain_china"), None)
        if terrain is None:
            return finish(4, "SMOKE FAIL: bundled terrain layer missing")
        preview = render_image(proj, w.renderer, 100)
        if preview.isNull() or preview.width() < 500:
            return finish(5, "SMOKE FAIL: render produced no image")
        outpath = outdir / "smoke-100dpi.png"
        if not preview.save(str(outpath), "PNG"):
            return finish(6, "SMOKE FAIL: could not write " + str(outpath))
        extra = ""
        if terrain.style.get("hires"):
            extra = " hires=" + str(terrain.style["hires"].get("id"))
        return finish(
            0,
            f"SMOKE OK GeoLocator {__version__} | frames={len(proj.frames)} layers={len(proj.layers)} "
            f"| main={main.name} | image={preview.width()}x{preview.height()} | {outpath} "
            f"| {time.perf_counter()-t0:.1f}s{extra}",
        )
    except Exception:
        lines.append(traceback.format_exc())
        return finish(1, "SMOKE FAIL: unexpected exception")
