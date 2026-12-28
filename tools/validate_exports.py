"""End-to-end validation + build the example deliverables under examples/.

Run with the project's Python on Windows (needs a desktop session for the GUI tests):
  python tools/validate_exports.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / ".deps")); sys.path.insert(0, str(ROOT / ".devtools"))

from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.export.exporter import export_to, pixel_size  # noqa: E402
from app.geo.importer import load_vector  # noqa: E402
from app.model.autolayout import build_project  # noqa: E402
from app.model.project import Project  # noqa: E402
from app.ui.mainwindow import MainWindow  # noqa: E402

OUT = ROOT / "examples" / "output"
EX = ROOT / "examples"
OUT.mkdir(parents=True, exist_ok=True)
lines: list[str] = []


def rec(s=""):
    print(s, flush=True)
    lines.append(s)


def main():
    app = QApplication([])
    app.setStyle("Fusion")
    w = MainWindow(); w.resize(1480, 920); w.show(); app.processEvents()
    t0 = time.time()
    w.search_edit.setText("于都县"); w.do_search(); app.processEvents()
    proj = w.project
    assert proj is not None and len(proj.frames) == 3
    rec(f"GUI generated 于都县 draft in {time.time()-t0:.2f}s; frames={[f.name for f in proj.frames]}")
    rec("main crs=" + proj.frame("main").crs[:70])
    rec(f"main extent width={proj.frame('main').extent[2]-proj.frame('main').extent[0]:.0f} m")
    rec(f"undo index after generation={w.undo_index}, dirty={w.dirty}")
    # example project (clean)
    (EX / "yudu_region.gloc.json").write_text(proj.to_json(indent=1), encoding="utf-8")
    # PNG at 300 & 600
    for dpi in (300, 600):
        path = OUT / f"yudu_region_{dpi}dpi.png"
        t = time.time(); export_to(path, proj, w.renderer, "PNG", dpi); dt = time.time() - t
        im = Image.open(path)
        exp = pixel_size(proj, dpi)
        assert im.size == exp, (im.size, exp)
        rec(f"PNG {dpi}dpi: {im.size[0]}x{im.size[1]} px, dpi metadata={im.info.get('dpi')}, {path.stat().st_size/1e6:.2f} MB, {dt:.1f}s")
    # TIFF at 600
    tp = OUT / "yudu_region_600dpi.tif"
    t = time.time(); export_to(tp, proj, w.renderer, "TIFF", 600); dt = time.time() - t
    tim = Image.open(tp)
    assert tuple(round(x) for x in tim.info.get("dpi", (0, 0))) == (600, 600), tim.info.get("dpi")
    rec(f"TIFF 600dpi: {tim.size[0]}x{tim.size[1]}, mode={tim.mode}, dpi={tim.info.get('dpi')}, {tp.stat().st_size/1e6:.2f} MB, {dt:.1f}s")
    # PDF vector
    pp = OUT / "yudu_region.pdf"
    t = time.time(); export_to(pp, proj, w.renderer, "PDF", 600); dt = time.time() - t
    rec(f"PDF exported in {dt:.1f}s, {pp.stat().st_size/1e6:.2f} MB")
    # SVG
    sp = OUT / "yudu_region.svg"
    t = time.time(); export_to(sp, proj, w.renderer, "SVG", 300); dt = time.time() - t
    root = ET.parse(sp).getroot()
    rec(f"SVG exported in {dt:.1f}s, {sp.stat().st_size/1e6:.2f} MB, width={root.attrib.get('width')}, height={root.attrib.get('height')}, viewBox={root.attrib.get('viewBox')}, vector primitives={sum(1 for e in root.iter() if e.tag.endswith('path') or e.tag.endswith('polyline') or e.tag.endswith('rect'))}, images={sum(1 for e in root.iter() if e.tag.endswith('image'))}")
    # PDF inspect with PyMuPDF if available
    try:
        import pymupdf
        doc = pymupdf.open(str(pp))
        page = doc[0]
        rec(f"PDF verify: pages={doc.page_count}, page={page.rect.width:.1f}x{page.rect.height:.1f} pt ({page.rect.width/72*25.4:.1f}x{page.rect.height/72*25.4:.1f} mm), vector drawings={len(page.get_drawings())}, images={len(page.get_images())}")
        pix = page.get_pixmap(dpi=100)
        pix.save(str(ROOT / "tests" / "pdf_verify.png"))
        rec(f"PDF rendered back for visual check: tests/pdf_verify.png ({pix.width}x{pix.height})")
        doc.close()
    except Exception as e:
        rec(f"PyMuPDF verify skipped: {type(e).__name__}: {e}")

    # ---- import samples through the real UI callback path
    for f in ["sample_points.csv", "sample_area.geojson", "sample_line.geojson", "sample_points.shp"]:
        try:
            w.import_dialog(str(ROOT / "examples" / "import" / f)); app.processEvents()
        except Exception as e:
            rec(f"IMPORT FAIL {f}: {type(e).__name__}: {e}")
    imported = [l for l in w.project.layers if not l.builtin]
    rec("Imported layers: " + "; ".join(f"{l.name}({l.kind}, labels={'on' if l.label.get('enabled') else 'off'}, field={l.label.get('field')})" for l in imported if l.id.startswith("import")))
    assert any(l.id.startswith("import") and l.kind == "point" and l.label.get("enabled") for l in imported)
    w.canvas.select(("frame", "main")); app.processEvents()
    exp_import = OUT / "yudu_with_samples.png"
    export_to(exp_import, w.project, w.renderer, "PNG", 300)
    rec(f"export with imported sample layers: {exp_import.name}, {Image.open(exp_import).size}")
    (EX / "yudu_with_samples.gloc.json").write_text(w.project.to_json(indent=1), encoding="utf-8")
    # reopen round-trip
    p2 = Project.from_json((EX / "yudu_with_samples.gloc.json").read_text(encoding="utf-8"))
    rec(f"project round-trip: frames={len(p2.frames)}, layers={len(p2.layers)}, elements={len(p2.elements)}; imported kept={sum(1 for l in p2.layers if l.id.startswith('import'))}")
    # visual GUI screenshot after import
    w.grab().save(str(ROOT / "tests" / "gui_final.png"))

    # ---- world example
    store = w.store
    pw = build_project(store, store.search("世界")[0]); pw.meta["title"] = "世界"
    (EX / "world_map.gloc.json").write_text(pw.to_json(indent=1), encoding="utf-8")
    wp = OUT / "world_map_300dpi.png"
    from app.export.exporter import render_image
    img = render_image(pw, w.renderer, 250); img.save(str(wp))
    rec(f"world map: frames={len(pw.frames)}, layers={[l.id for l in pw.layers if l.id in pw.frames[0].layer_ids]}, exported {wp.name} {Image.open(wp).size}")

    # ---- search / recommendation sanity
    rec("search 吉林 -> " + ", ".join(f"{r['name']}[{r['level']}]" for r in store.search("吉林")[:4]))
    for q in ["California", "Japan", "中国"]:
        r = store.search(q)[0]
        rec(f"search {q} -> {r['name']} ({r['level']})")
    rec(f"recommend district: {proj.frames[0].crs.split(' +')[0]} ; province: {build_project(store, store.search('江西省')[0]).frames[0].crs.split(' +')[0:4]}")
    rec(f"north angle main frame = {w.renderer.north_angle(proj.frame('main')):.2f} deg")
    # total time
    rec("VALIDATION COMPLETE")
    (ROOT / "docs" / "validation.md").write_text("# 自动验证记录\n\n```\n" + "\n".join(lines) + "\n```\n", encoding="utf-8")


if __name__ == "__main__":
    main()
