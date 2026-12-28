"""Export the project to PNG / TIFF (300-600 dpi) or vector PDF / SVG."""
from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRect, QRectF, QSize, QSizeF
from PySide6.QtGui import QColor, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter
from PySide6.QtSvg import QSvgGenerator


class ExportError(Exception):
    pass


def pixel_size(project, dpi):
    s = dpi / 25.4
    return max(1, int(round(project.page_w * s))), max(1, int(round(project.page_h * s)))


def render_image(project, renderer, dpi: int) -> QImage:
    s = dpi / 25.4
    w, h = pixel_size(project, dpi)
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(project.page_bg))
    p = QPainter(img)
    try:
        renderer.draw_page(p, project, s, (0.0, 0.0), quality="export")
    finally:
        p.end()
    dm = int(round(dpi / 0.0254))
    img.setDotsPerMeterX(dm)
    img.setDotsPerMeterY(dm)
    return img


def _export_png(path, project, renderer, dpi):
    img = render_image(project, renderer, dpi)
    if not img.save(str(path), "PNG"):
        raise ExportError("PNG 写入失败")


def _export_tiff(path, project, renderer, dpi):
    from PIL import Image
    img = render_image(project, renderer, dpi)
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())
    raw = bytes(mv[: bpl * h])
    pil = Image.frombuffer("RGBA", (w, h), raw, "raw", "RGBA", bpl, 1).convert("RGB")
    pil.save(str(path), "TIFF", compression="tiff_lzw", dpi=(dpi, dpi))


def _export_pdf(path, project, renderer, dpi):
    writer = QPdfWriter(str(path))
    writer.setResolution(int(dpi))
    writer.setPageSize(QPageSize(QSizeF(project.page_w, project.page_h), QPageSize.Millimeter))
    try:
        writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter)
    except Exception:
        pass
    writer.setTitle(str(project.meta.get("title", "GeoLocator map")))
    writer.setCreator("GeoLocator")
    p = QPainter(writer)
    try:
        renderer.draw_page(p, project, dpi / 25.4, (0.0, 0.0), quality="export")
    finally:
        p.end()


def _export_svg(path, project, renderer, dpi):
    w, h = pixel_size(project, dpi)
    gen = QSvgGenerator()
    gen.setFileName(str(path))
    gen.setSize(QSize(w, h))
    gen.setViewBox(QRect(0, 0, w, h))
    gen.setResolution(int(dpi))
    gen.setTitle(str(project.meta.get("title", "GeoLocator map")))
    gen.setDescription("Map exported by GeoLocator")
    p = QPainter(gen)
    try:
        renderer.draw_page(p, project, dpi / 25.4, (0.0, 0.0), quality="export")
    finally:
        p.end()


def export_to(path, project, renderer, fmt: str, dpi: int = 300):
    fmt = fmt.upper()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "PNG":
        _export_png(path, project, renderer, dpi)
    elif fmt in ("TIF", "TIFF"):
        _export_tiff(path, project, renderer, dpi)
    elif fmt == "PDF":
        _export_pdf(path, project, renderer, dpi)
    elif fmt == "SVG":
        _export_svg(path, project, renderer, dpi)
    else:
        raise ExportError(f"不支持的导出格式: {fmt}")
    if not path.exists() or path.stat().st_size < 100:
        raise ExportError("导出文件为空或写入失败")
    return path
