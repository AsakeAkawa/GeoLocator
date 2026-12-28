"""QPainter cartographic renderer shared by the canvas preview and all exporters."""
from __future__ import annotations

import math
from collections import OrderedDict
from pathlib import Path

import numpy as np
import rasterio
from affine import Affine
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject
from pyproj import Transformer
from shapely import STRtree
from shapely.geometry import box, shape
from shapely.ops import unary_union

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPolygonF,
)

from app.geo.crs import (
    geo_bbox_of_extent, transform_geom, transformer, unit_to_meters, WGS84,
)
from app.geo.datastore import DATA_DIR
from app.geo.hires_relief import existing_hires_file

PT_MM = 25.4 / 72.0  # one point in millimetres
GRAY = "#4a4f52"

SCALEBAR_VARIANTS = [
    ("经典黑白条", "classic"),
    ("双排棋盘格", "blocks"),
    ("开口刻度线", "ticks"),
    ("极简线段", "minimal"),
]
NORTH_VARIANTS = [
    ("双色指北针", "classic"),
    ("线框箭头", "outline"),
    ("罗盘环", "compass"),
    ("粗体 N", "boldN"),
]


def qcolor(s, opacity=1.0, default="#000000"):
    if s is None:
        return QColor(default)
    if isinstance(s, QColor):
        c = QColor(s)
    else:
        st = str(s).strip()
        if st == "" or st.lower() == "none":
            return QColor(0, 0, 0, 0)
        c = QColor(st)
        if not c.isValid():
            c = QColor(default)
    c.setAlphaF(max(0.0, min(1.0, float(opacity))))
    return c


def _pen_for(style, s, default_color=GRAY, default_width=0.45):
    col = style.get("stroke", "#888888")
    if col is None or str(col).lower() == "none" or style.get("stroke_width", 0.45) <= 0:
        return None
    w = float(style.get("stroke_width", default_width)) * PT_MM * s
    pen = QPen(qcolor(col, style.get("stroke_opacity", 1.0), default_color))
    pen.setWidthF(max(0.6, w))
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setCapStyle(Qt.RoundCap)
    ls = style.get("line_style", "solid")
    pen.setStyle({"solid": Qt.SolidLine, "dash": Qt.DashLine, "dot": Qt.DotLine, "dashdot": Qt.DashDotLine}.get(ls, Qt.SolidLine))
    return pen


def _brush_for(style):
    f = style.get("fill", "#f6f2e7")
    if f is None or str(f).lower() == "none" or float(style.get("fill_opacity", 1.0)) <= 0:
        return None
    return QBrush(qcolor(f, style.get("fill_opacity", 1.0)))


def _set_font(family, pt, s, bold=False, italic=False):
    f = QFont(family or "SimSun")
    f.setPixelSize(max(1, int(round(pt * PT_MM * s))))
    f.setBold(bool(bold))
    f.setItalic(bool(italic))
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


class Renderer:
    def __init__(self, store, data_dir: Path | None = None):
        self.store = store
        self.data_dir = Path(data_dir) if data_dir else DATA_DIR
        self._proj_cache: dict = {}
        self._inline_cache: dict = {}
        self._clip_cache: dict = {}
        self._tree_cache: dict = {}
        self._raster_cache: "OrderedDict[tuple, QImage]" = OrderedDict()
        self._raster_ds = {}
        self._warned = set()

    # ------------------------------------------------------------------ utilities
    def _geo_bbox(self, frame):
        bb = geo_bbox_of_extent(frame.extent, frame.crs, pad=0.0)
        if bb is None:
            return None
        lo, la, hi, lb = bb
        if hi - lo > 300:
            return None
        pad = max(0.15, (hi - lo) * 0.04, (lb - la) * 0.04)
        return (lo - pad, la - pad, hi + pad, lb + pad)

    def _inline_features(self, layer):
        key = (layer.id, id(layer.geom))
        got = self._inline_cache.get(key)
        if got is not None and got[0] is layer.geom:
            return got[1]
        out = []
        gj = layer.geom or {}
        for f in gj.get("features", []):
            g = f.get("geometry")
            if not g:
                continue
            try:
                out.append((shape(g), f.get("properties", {}) or {}))
            except Exception:
                continue
        self._inline_cache[key] = (layer.geom, out)
        return out

    def _clip_geometry(self, layer):
        """WGS84 union used to restrict a clipped layer (e.g. counties inside the study area)."""
        key = (layer.id, id(layer.geom), layer.source)
        got = self._clip_cache.get(key)
        if got is not None and got[0] is layer.geom:
            return got[1]
        if layer.source in ("inline", None):
            feats = self._inline_features(layer)
        else:
            feats = [(f.geom, f.props) for f in self.store.get_layer(layer.source)]
        try:
            geom = unary_union([g for g, _ in feats]) if feats else None
        except Exception:
            geom = None
        self._clip_cache[key] = (layer.geom, geom)
        return geom

    def _bbox_candidate_indices(self, source, feats_all, geo_bbox):
        """Spatial-index candidate lookup for large layers (OSM water: 100k–200k features)."""
        key = (source, id(feats_all))
        cached = self._tree_cache.get(key)
        if cached is None or cached[0] is not feats_all:
            tree = STRtree([f.geom for f in feats_all])
            self._tree_cache[key] = (feats_all, tree)
        else:
            tree = cached[1]
        try:
            return [int(i) for i in tree.query(box(*geo_bbox))]
        except Exception:
            return list(range(len(feats_all)))

    def _projected_features(self, layer, crs, geo_bbox, frame_extent=None, clip_geom=None, clip_tag=None):
        """List of (projected geom, props) for builtin or inline layers, cached per feature+CRS."""
        if layer.source in ("inline",) or layer.source is None:
            raw = self._inline_features(layer)
            feats = [(i, g, p) for i, (g, p) in enumerate(raw)]
            src_tag = ("inline", layer.id, id(layer.geom))
        else:
            tiled = self.store.get_layer_tiles(layer.source, geo_bbox) if geo_bbox is not None else None
            if tiled is not None:
                # large water layers: only the 2° tiles intersecting this frame were loaded
                feats = [(str(f.props.get("id", i)), f.geom, f.props) for i, f in enumerate(tiled)]
                src_tag = ("tiled", layer.source)
            else:
                raw = self.store.get_layer(layer.source)
                if geo_bbox is not None and len(raw) >= 1500:
                    inds = self._bbox_candidate_indices(layer.source, raw, geo_bbox)
                    feats = [(int(i), raw[int(i)].geom, raw[int(i)].props) for i in inds]
                else:
                    feats = [(i, f.geom, f.props) for i, f in enumerate(raw)]
                src_tag = ("builtin", layer.source)
        out = []
        ext_pad = None
        if frame_extent is not None:
            ex0, ey0, ex1, ey1 = [float(v) for v in frame_extent]
            pad = 0.25 * max(ex1 - ex0, ey1 - ey0)
            ext_pad = (ex0 - pad, ey0 - pad, ex1 + pad, ey1 + pad)
        clip_bounds = clip_geom.bounds if clip_geom is not None else None
        min_len_km = float((layer.style or {}).get("min_length_km", 0.0) or 0.0)
        for idx, g, props in feats:
            if min_len_km > 0:
                try:
                    if g.length * 105.0 < min_len_km:  # degrees -> km (mid-latitude approximation)
                        continue
                except Exception:
                    pass
            if geo_bbox is not None or clip_geom is not None:
                try:
                    b = g.bounds
                except Exception:
                    continue
                if geo_bbox is not None and (b[2] < geo_bbox[0] or b[0] > geo_bbox[2] or b[3] < geo_bbox[1] or b[1] > geo_bbox[3]):
                    continue
                if clip_bounds is not None and (b[2] < clip_bounds[0] or b[0] > clip_bounds[2] or b[3] < clip_bounds[1] or b[1] > clip_bounds[3]):
                    continue
            if clip_geom is not None:
                try:
                    g = g.intersection(clip_geom)
                except Exception:
                    continue
                if g.is_empty:
                    continue
            key = (src_tag, idx, crs, clip_tag)
            if key in self._proj_cache:
                pg = self._proj_cache[key]
            else:
                try:
                    pg = transform_geom(g, WGS84, crs)
                except Exception:
                    pg = None
                if pg is not None:
                    try:
                        bb = pg.bounds
                        if not all(math.isfinite(v) for v in bb):
                            pg = None
                    except Exception:
                        pg = None
                self._proj_cache[key] = pg
            if pg is None:
                continue
            if ext_pad is not None:
                try:
                    bb = pg.bounds
                    if bb[2] < ext_pad[0] or bb[0] > ext_pad[2] or bb[3] < ext_pad[1] or bb[1] > ext_pad[3]:
                        continue
                except Exception:
                    continue
            out.append((pg, props, g))
        return out

    def frame_transform(self, frame, s):
        fx, fy, fw, fh = frame.x * s, frame.y * s, frame.w * s, frame.h * s
        xmin, ymin, xmax, ymax = [float(v) for v in frame.extent]
        dx, dy = xmax - xmin, ymax - ymin
        sc = min(fw / dx, fh / dy)
        map_w, map_h = dx * sc, dy * sc
        map_x = fx + (fw - map_w) / 2.0
        map_y = fy + (fh - map_h) / 2.0
        ox = map_x - xmin * sc
        oy = map_y + ymax * sc
        return {"fx": fx, "fy": fy, "fw": fw, "fh": fh, "sc": sc, "ox": ox, "oy": oy,
                "map_x": map_x, "map_y": map_y, "map_w": map_w, "map_h": map_h,
                "map_rect": QRectF(map_x, map_y, map_w, map_h)}

    def px_to_map(self, frame, s, px, py, t=None):
        t = t or self.frame_transform(frame, s)
        return ((px - t["ox"]) / t["sc"], (t["oy"] - py) / t["sc"])

    def map_to_px(self, t, x, y):
        return (t["ox"] + x * t["sc"], t["oy"] - y * t["sc"])

    # ------------------------------------------------------------------ page
    def draw_page(self, painter: QPainter, project, s: float, origin=(0.0, 0.0), quality: str = "screen"):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.translate(origin[0], origin[1])
        painter.fillRect(QRectF(0, 0, project.page_w * s, project.page_h * s), QColor(project.page_bg))
        for frame in project.frames:
            try:
                self.draw_frame(painter, project, frame, s, quality)
            except Exception as e:  # keep the app alive if one frame misbehaves
                painter.fillRect(self.frame_transform(frame, s)["map_rect"], QColor(250, 230, 230))
                painter.setPen(QColor("#a33"))
                painter.drawText(QPointF(frame.x * s + 6, frame.y * s + 20), f"渲染错误: {type(e).__name__}: {e}")
                import traceback
                print("frame render error", type(e).__name__, e)
                print(traceback.format_exc())
        self.draw_elements(painter, project, s)
        painter.restore()

    def draw_elements(self, painter: QPainter, project, s: float):
        """Draw furniture in page coordinates (caller applies any canvas origin translation)."""
        for e in project.elements:
            if not e.visible:
                continue
            try:
                self.draw_element(painter, project, e, s)
            except Exception as ex:
                print("element render error", e.id, type(ex).__name__, ex)

    # ------------------------------------------------------------------ frame
    def draw_frame(self, p: QPainter, project, frame, s, quality="screen"):
        t = self.frame_transform(frame, s)
        fx, fy, fw, fh = t["fx"], t["fy"], t["fw"], t["fh"]
        p.save()
        p.setClipRect(QRectF(fx, fy, fw, fh))
        p.fillRect(QRectF(fx, fy, fw, fh), QColor(frame.bg))
        p.setClipRect(t["map_rect"])
        gb = self._geo_bbox(frame)
        label_jobs = []
        include = set(frame.layer_ids)
        for layer in project.layers:
            if not layer.visible or layer.id not in include:
                continue
            if layer.kind == "raster":
                self._draw_hillshade(p, layer, frame, t, s)
                continue
            clip_geom = None; clip_tag = None
            cid = getattr(layer, "clip_to", None)
            if cid:
                cl = project.layer(cid)
                if cl is not None:
                    clip_geom = self._clip_geometry(cl)
                    clip_tag = (cl.id, id(cl.geom))
            feats = self._projected_features(layer, frame.crs, gb, frame.extent, clip_geom=clip_geom, clip_tag=clip_tag)
            if not feats:
                continue
            self._draw_geoms(p, layer, feats, t, s)
            lb = layer.label or {}
            if lb.get("enabled") and (not lb.get("main_only") or frame.role == "main"):
                label_jobs.append((layer, feats))
        if frame.graticule:
            self._draw_graticule(p, frame, t, s)
        if label_jobs:
            self._draw_all_labels(p, label_jobs, frame, t, s)
        p.setClipping(False)
        if frame.show_border:
            pen = QPen(QColor(getattr(frame, "border_color", "#3c4144")))
            pen.setWidthF(max(0.6, float(getattr(frame, "border_width", 0.55)) * PT_MM * s))
            pen.setJoinStyle(Qt.MiterJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(fx, fy, fw, fh))
        p.restore()

    # ------------------------------------------------------------------ geometry drawing
    def _draw_geoms(self, p: QPainter, layer, feats, t, s):
        st = layer.style or {}
        kind = layer.kind
        if kind == "point":
            brush = QBrush(qcolor(st.get("fill", "#555555")))
            pen = _pen_for(st, s, "#ffffff")
            if pen is None:
                pen = QPen(Qt.NoPen)
            size = float(st.get("symbol_size", 3.0)) * PT_MM * s
            sym = st.get("symbol", "circle")
            for geom, props, _orig in feats:
                pts = []
                if geom.geom_type == "Point":
                    pts = [geom]
                elif geom.geom_type == "MultiPoint":
                    pts = list(geom.geoms)
                for pt in pts:
                    px = t["ox"] + pt.x * t["sc"]
                    py = t["oy"] - pt.y * t["sc"]
                    if px < t["map_x"] - size or px > t["map_x"] + t["map_w"] + size or py < t["map_y"] - size or py > t["map_y"] + t["map_h"] + size:
                        continue
                    self._draw_symbol(p, px, py, max(1.4, size), sym, brush, pen)
            return
        pen = _pen_for(st, s)
        brush = _brush_for(st) if kind == "area" else None
        if brush is None and pen is None:
            return
        need_fill = brush is not None
        need_stroke = pen is not None
        if kind == "line":
            if pen is None:
                return
            for geom, props, _orig in feats:
                path = self._line_path(geom, t)
                if path is not None:
                    p.strokePath(path, pen)
            return
        # area
        for geom, props, _orig in feats:
            path = self._area_path(geom, t)
            if path is None:
                continue
            if need_fill:
                p.fillPath(path, brush)
            if need_stroke:
                p.strokePath(path, pen)

    def _area_path(self, geom, t):
        path = QPainterPath()
        path.setFillRule(Qt.OddEvenFill)

        def add_poly(poly):
            if poly.is_empty:
                return
            for ring in [poly.exterior] + list(poly.interiors):
                coords = list(ring.coords)
                if len(coords) < 3:
                    continue
                pg = QPolygonF([QPointF(t["ox"] + x * t["sc"], t["oy"] - y * t["sc"]) for x, y, *_ in coords])
                path.addPolygon(pg)
                path.closeSubpath()

        gt = geom.geom_type
        if gt == "Polygon":
            add_poly(geom)
        elif gt == "MultiPolygon":
            for g in geom.geoms:
                add_poly(g)
        elif gt == "GeometryCollection":
            for g in geom.geoms:
                sub = self._area_path(g, t)
                if sub is not None and not sub.isEmpty():
                    path.addPath(sub)
        else:
            return None
        return None if path.isEmpty() else path

    def _line_path(self, geom, t):
        path = QPainterPath()
        has = False

        def add_line(line):
            nonlocal has
            coords = list(line.coords)
            if len(coords) < 2:
                return
            path.moveTo(t["ox"] + coords[0][0] * t["sc"], t["oy"] - coords[0][1] * t["sc"])
            for c in coords[1:]:
                path.lineTo(t["ox"] + c[0] * t["sc"], t["oy"] - c[1] * t["sc"])
            has = True

        if geom.geom_type in ("LineString", "LinearRing"):
            add_line(geom)
        elif geom.geom_type == "MultiLineString":
            for g in geom.geoms:
                add_line(g)
        elif geom.geom_type == "GeometryCollection":
            for g in geom.geoms:
                if g.geom_type in ("LineString", "MultiLineString", "LinearRing"):
                    sub = self._line_path(g, t)
                    if sub is not None:
                        path.addPath(sub); has = True
        return path if has else None

    def _draw_symbol(self, p, px, py, size, symbol, brush, pen):
        r = size / 2.0
        p.save()
        p.setBrush(brush)
        p.setPen(pen)
        if symbol == "square":
            p.drawRect(QRectF(px - r, py - r, size, size))
        elif symbol == "triangle":
            path = QPainterPath()
            path.moveTo(px, py - r * 1.1); path.lineTo(px + r, py + r * 0.8); path.lineTo(px - r, py + r * 0.8); path.closeSubpath()
            p.drawPath(path)
        elif symbol == "diamond":
            path = QPainterPath()
            path.moveTo(px, py - r * 1.15); path.lineTo(px + r * 0.85, py); path.lineTo(px, py + r * 1.15); path.lineTo(px - r * 0.85, py); path.closeSubpath()
            p.drawPath(path)
        elif symbol == "star":
            path = QPainterPath()
            for i in range(10):
                ang = -math.pi / 2 + i * math.pi / 5
                rr = r * 1.15 if i % 2 == 0 else r * 0.5
                pt = QPointF(px + rr * math.cos(ang), py + rr * math.sin(ang))
                if i == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
            path.closeSubpath()
            p.drawPath(path)
        else:
            p.drawEllipse(QPointF(px, py), r, r)
        p.restore()

    # ------------------------------------------------------------------ DEM relief (hypsometric tint + hillshade)
    def _raster_meta(self, rid):
        cached = self._raster_ds.get(rid)
        if cached is not None:
            return cached
        if rid not in self._raster_ds or cached is None:
            if rid.startswith("hi:"):
                path = existing_hires_file(rid[3:])
                if path is None:
                    self._raster_ds[rid] = None
                    return None
            else:
                path = self.data_dir / f"relief_{rid}.tif"
            if not path.exists():
                self._raster_ds[rid] = None
            else:
                ds = rasterio.open(path)
                self._raster_ds[rid] = {"path": path, "bounds": ds.bounds, "crs": ds.crs, "transform": ds.transform,
                                        "width": ds.width, "height": ds.height, "count": ds.count}
                ds.close()
        return self._raster_ds.get(rid)

    def _draw_hillshade(self, p: QPainter, layer, frame, t, s):
        rid = (layer.source or "").split(":", 1)[-1]
        use_rid = rid
        hi = (layer.style or {}).get("hires")
        if isinstance(hi, dict) and hi.get("id") and hi.get("geo"):
            gb = geo_bbox_of_extent(frame.extent, frame.crs, 0.0)
            geo = hi.get("geo")
            if (gb is not None and len(geo) == 4 and gb[0] >= geo[0] - 1e-6 and gb[1] >= geo[1] - 1e-6
                    and gb[2] <= geo[2] + 1e-6 and gb[3] <= geo[3] + 1e-6):
                use_rid = "hi:" + str(hi["id"])
        meta = self._raster_meta(use_rid)
        if meta is None and use_rid != rid:
            # hi-res block missing (e.g. project moved to another machine): fall back to bundled relief
            use_rid = rid
            meta = self._raster_meta(use_rid)
        if meta is None:
            return
        xmin, ymin, xmax, ymax = frame.extent
        # Skip entirely outside raster bounds: warp handles CRS but bounds in different CRS;
        # easiest is just to attempt warp.
        w_px = max(2, int(round(t["map_w"])))
        h_px = max(2, int(round(t["map_h"])))
        # avoid gigantic warps during preview
        maxdim = 2600
        if max(w_px, h_px) > maxdim:
            scale = maxdim / max(w_px, h_px)
            w_px = max(2, int(w_px * scale)); h_px = max(2, int(h_px * scale))
        key = (use_rid, frame.crs, round(xmin, 6), round(ymin, 6), round(xmax, 6), round(ymax, 6), w_px, h_px)
        img = self._raster_cache.get(key)
        if img is not None:
            self._raster_cache.move_to_end(key)
        else:
            img = self._warp_hillshade(meta, frame.crs, frame.extent, w_px, h_px)
            self._raster_cache[key] = img
            while len(self._raster_cache) > 24:
                self._raster_cache.popitem(last=False)
        if img is None or img.isNull():
            return
        opacity = float((layer.style or {}).get("opacity", 1.0))
        p.save()
        p.setClipRect(t["map_rect"])
        p.setCompositionMode(QPainter.CompositionMode_Multiply)
        p.setOpacity(opacity)
        p.drawImage(QRectF(t["map_x"], t["map_y"], t["map_w"], t["map_h"]), img)
        p.restore()

    def _warp_hillshade(self, meta, dst_crs, extent, w_px, h_px):
        try:
            xmin, ymin, xmax, ymax = [float(v) for v in extent]
            dst_transform = from_bounds(xmin, ymin, xmax, ymax, w_px, h_px)
            with rasterio.open(meta["path"]) as ds:
                # Quick reject: compare bounds only when CRS matches
                if str(ds.crs) == str(dst_crs):
                    b = ds.bounds
                    if xmax < b.left or xmin > b.right or ymax < b.bottom or ymin > b.top:
                        return None
                count = ds.count
                if count >= 4:
                    # new DEM relief: RGB hypsometric tint + hillshade, A = land mask
                    dst4 = np.zeros((4, h_px, w_px), dtype=np.uint8)
                    src_h, src_w = ds.height, ds.width
                    # Hi-res cached blocks can be much larger than a screen frame. Decimated reads
                    # (with bilinear averaging) keep screen previews fast while exports still use
                    # full source detail (cap grows with the output size).
                    cap = max(256, int(max(w_px, h_px) * 1.6))
                    if max(src_h, src_w) > cap * 1.25:
                        rw = max(2, int(round(src_w * cap / max(src_h, src_w))))
                        rh = max(2, int(round(src_h * cap / max(src_h, src_w))))
                        arr = ds.read(out_shape=(4, rh, rw), resampling=Resampling.bilinear)
                        stf = ds.transform * Affine.scale(src_w / rw, src_h / rh)
                        for bi in range(4):
                            reproject(arr[bi], dst4[bi], src_transform=stf, src_crs=ds.crs,
                                      dst_transform=dst_transform, dst_crs=dst_crs, resampling=Resampling.bilinear)
                    else:
                        for bi in (1, 2, 3, 4):
                            reproject(rasterio.band(ds, bi), dst4[bi - 1], src_transform=ds.transform, src_crs=ds.crs,
                                      dst_transform=dst_transform, dst_crs=dst_crs, resampling=Resampling.bilinear)
                    rgba = np.ascontiguousarray(np.transpose(dst4, (1, 2, 0)))
                else:
                    # legacy 2-band hillshade fallback (only if someone still has the old files)
                    dst_shade = np.zeros((h_px, w_px), dtype=np.uint8)
                    dst_mask = np.zeros((h_px, w_px), dtype=np.uint8)
                    reproject(rasterio.band(ds, 1), dst_shade, src_transform=ds.transform, src_crs=ds.crs,
                              dst_transform=dst_transform, dst_crs=dst_crs, resampling=Resampling.bilinear)
                    reproject(rasterio.band(ds, 2), dst_mask, src_transform=ds.transform, src_crs=ds.crs,
                              dst_transform=dst_transform, dst_crs=dst_crs, resampling=Resampling.nearest)
                    rgba = np.empty((h_px, w_px, 4), dtype=np.uint8)
                    rgba[..., 0] = dst_shade; rgba[..., 1] = dst_shade; rgba[..., 2] = dst_shade; rgba[..., 3] = dst_mask
            # In very high-latitude conic maps the bounding rectangle can include
            # points outside the projection's valid domain (beyond the pole). GDAL may
            # edge-replicate source pixels there, producing rectangular smears; mask
            # those invalid destination pixels out.
            try:
                inv = transformer(dst_crs, WGS84)
                gw = min(w_px, 257); gh = min(h_px, 257)
                px = np.linspace(0.5, w_px - 0.5, gw)
                py = np.linspace(0.5, h_px - 0.5, gh)
                xs = xmin + px / w_px * (xmax - xmin)
                ys = ymax - py / h_px * (ymax - ymin)
                XX, YY = np.meshgrid(xs, ys)
                lon_v, lat_v = inv.transform(XX.ravel(), YY.ravel())
                valid = np.isfinite(lon_v) & np.isfinite(lat_v) & (np.abs(lat_v) <= 89.5)
                valid = valid.reshape(gh, gw)
                ix = np.linspace(0, gw - 1, w_px).round().astype(int)
                iy = np.linspace(0, gh - 1, h_px).round().astype(int)
                full_valid = valid[np.ix_(iy, ix)]
                rgba[..., 3] = np.where(full_valid, rgba[..., 3], 0).astype(np.uint8)
            except Exception:
                pass
            rgba = np.ascontiguousarray(rgba)
            img = QImage(rgba.data, w_px, h_px, w_px * 4, QImage.Format_RGBA8888).copy()
            return img
        except Exception as e:
            print("relief warp error", type(e).__name__, e)
            return None

    # ------------------------------------------------------------------ text helpers
    def _text_layout(self, text, font):
        fm = QFontMetricsF(font)
        lines = str(text).split("\n")
        widths = [fm.horizontalAdvance(ln) for ln in lines] or [0]
        h = fm.lineSpacing() * len(lines)
        return lines, widths, h, fm

    def _draw_text_lines(self, p, text, x, y, font, color, halo=False, halo_color="#ffffff", align="left", halo_px=None):
        lines, widths, h, fm = self._text_layout(text, font)
        lh = fm.lineSpacing()
        for i, ln in enumerate(lines):
            if not ln:
                continue
            w = widths[i]
            bx = x
            if align == "center":
                bx = x - w / 2.0
            elif align == "right":
                bx = x - w
            by = y + fm.ascent() + i * lh
            path = QPainterPath()
            path.addText(QPointF(bx, by), font, ln)
            if halo:
                hp = QPen(QColor(halo_color), halo_px if halo_px else max(2.0, fm.height() * 0.18))
                hp.setJoinStyle(Qt.RoundJoin)
                hp.setCapStyle(Qt.RoundCap)
                p.strokePath(path, hp)
            p.fillPath(path, QColor(color))
        return widths, h

    # ------------------------------------------------------------------ labels
    def _draw_all_labels(self, p, jobs, frame, t, s):
        boxes = []
        rect = t["map_rect"]
        for layer, feats in jobs:
            lb = layer.label or {}
            field = lb.get("field") or "name"
            size = float(lb.get("size", 6.5))
            font = _set_font(lb.get("family") or "SimSun", size, s, lb.get("bold", False), lb.get("italic", False))
            fm = QFontMetricsF(font)
            text_h = fm.lineSpacing()
            color = lb.get("color", "#333333")
            halo_color = lb.get("halo_color", "#ffffff")
            fallback_fields = ["name", "name_zh", "name_en"]
            if field not in fallback_fields and field not in ("name",):
                fallback_fields = [field, "name", "name_zh", "name_en"]
            elif field == "name_zh":
                fallback_fields = ["name_zh", "name", "name_en"]
            tr = transformer(WGS84, frame.crs)
            for geom, props, orig in feats:
                txt = None
                for fld in fallback_fields:
                    v = props.get(fld)
                    if v is not None and str(v).strip():
                        txt = str(v).strip(); break
                if not txt:
                    continue
                if layer.source == "world_countries" and props.get("adm0_a3") in ("UMI", "ATA"):
                    continue
                b = geom.bounds
                # label anchor from original lon/lat feature
                if "label_point" in props and props.get("label_point"):
                    lp = props["label_point"]
                    ax, ay = tr.transform(float(lp[0]), float(lp[1]))
                else:
                    c = orig.representative_point()
                    ax, ay = tr.transform(c.x, c.y)
                px = t["ox"] + ax * t["sc"]
                py = t["oy"] - ay * t["sc"]
                if not (rect.left() - 2 <= px <= rect.right() + 2 and rect.top() - 2 <= py <= rect.bottom() + 2):
                    continue
                # skip labels for tiny polygons on screen
                if geom.geom_type in ("Polygon", "MultiPolygon"):
                    bw = (b[2] - b[0]) * t["sc"]
                    bh = (b[3] - b[1]) * t["sc"]
                    tw = fm.horizontalAdvance(txt)
                    if bw < tw * 1.05 or bh < text_h * 0.55:
                        continue
                else:
                    tw = fm.horizontalAdvance(txt)
                w = fm.horizontalAdvance(txt)
                lr = QRectF(px - w / 2.0 - 2.0, py - text_h / 2.0 - 1.0, w + 4.0, text_h + 2.0)
                # keep inside map rect
                if not rect.contains(QRectF(px - w / 2.0, py - text_h / 2.0, w, text_h)):
                    continue
                collide = False
                for ob in boxes:
                    if lr.intersects(ob):
                        collide = True; break
                if collide:
                    continue
                boxes.append(lr)
                self._draw_text_lines(p, txt, px, py - text_h / 2.0, font, color,
                                      halo=bool(lb.get("halo", True)), halo_color=halo_color, align="center")

    # ------------------------------------------------------------------ graticule
    NICE_STEPS = [60, 45, 30, 20, 15, 10, 5, 2, 1, 0.5, 0.25, 0.2, 0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001, 0.0005]
    NICE_STEPS = sorted(NICE_STEPS, reverse=True)

    def _draw_graticule(self, p: QPainter, frame, t, s):
        bb = geo_bbox_of_extent(frame.extent, frame.crs, 0.0)
        if bb is None:
            return
        lon_min, lat_min, lon_max, lat_max = bb
        lon_min = max(-180.0, lon_min); lon_max = min(180.0, lon_max)
        lat_min = max(-89.0, lat_min); lat_max = min(89.0, lat_max)
        sw, sh = max(1e-9, lon_max - lon_min), max(1e-9, lat_max - lat_min)
        if frame.graticule_interval and frame.graticule_interval > 0:
            step = float(frame.graticule_interval)
        else:
            step = self.NICE_STEPS[-1]
            for cand in self.NICE_STEPS:
                cnt = max(sw, sh) / cand
                if 3.0 <= cnt <= 9.0:
                    step = cand
                    break
            else:
                step = max(sw, sh) / 5.0
        tr = transformer(WGS84, frame.crs)
        rect = t["map_rect"]
        gcol = QColor(getattr(frame, "graticule_color", "#646c70"))
        if not gcol.isValid():
            gcol = QColor("#646c70")
        line_col = QColor(gcol); line_col.setAlpha(155)
        line_pen = QPen(line_col)
        line_pen.setWidthF(max(0.6, float(getattr(frame, "graticule_width", 0.32)) * PT_MM * s))
        line_pen.setStyle(Qt.DotLine)
        font = _set_font("Times New Roman", 5.6, s)
        fs = s
        label_col = QColor(gcol); label_col.setAlpha(238)

        def add_label(text, x, y, align):
            self._draw_text_lines(p, text, x, y, font, label_col, halo=True, halo_color="#ffffff", align=align,
                                  halo_px=max(2.0, font.pixelSize() * 0.18))

        # meridians
        start = math.ceil(lon_min / step - 1e-9) * step
        lon = start
        while lon <= lon_max + 1e-9:
            lats = np.linspace(lat_min, lat_max, 61)
            xs, ys = tr.transform(np.full_like(lats, lon), lats)
            pts = [(t["ox"] + x * t["sc"], t["oy"] - y * t["sc"]) for x, y in zip(xs, ys) if math.isfinite(x) and math.isfinite(y)]
            if len(pts) >= 2:
                path = QPainterPath()
                path.moveTo(*pts[0])
                for pt in pts[1:]:
                    path.lineTo(*pt)
                p.strokePath(path, line_pen)
                # labels at bottom edge, else top
                lab = self._edge_cross_x(pts, rect.top(), rect.bottom(), prefer="bottom")
                if lab is not None:
                    lx, ly = lab
                    fm_gr = QFontMetricsF(font)
                    add_label(self._fmt_lon(lon, step), lx, ly - fm_gr.height() - 1.5, "center")
            lon += step
        # parallels
        lat = math.ceil(lat_min / step - 1e-9) * step
        while lat <= lat_max + 1e-9:
            lons = np.linspace(lon_min, lon_max, 81)
            xs, ys = tr.transform(lons, np.full_like(lons, lat))
            pts = [(t["ox"] + x * t["sc"], t["oy"] - y * t["sc"]) for x, y in zip(xs, ys) if math.isfinite(x) and math.isfinite(y)]
            if len(pts) >= 2:
                path = QPainterPath()
                path.moveTo(*pts[0])
                for pt in pts[1:]:
                    path.lineTo(*pt)
                p.strokePath(path, line_pen)
                lab = self._edge_cross_y(pts, rect.left(), rect.right(), prefer="left")
                if lab is not None:
                    lx, ly = lab
                    fm = QFontMetricsF(font)
                    add_label(self._fmt_lat(lat, step), lx + 2.5, ly - fm.height() / 2.0, "left")
            lat += step

    def _edge_cross_x(self, pts, ytop, ybottom, prefer="bottom"):
        """Find crossing of polyline with top/bottom edge; return point (inside, y adjusted)."""
        for target_y, inward in ((ybottom, -1), (ytop, 1)):
            for i in range(len(pts) - 1):
                x1, y1 = pts[i]; x2, y2 = pts[i + 1]
                if (y1 - target_y) * (y2 - target_y) <= 0 and y1 != y2:
                    tt = (target_y - y1) / (y2 - y1)
                    x = x1 + tt * (x2 - x1)
                    if 0 <= tt <= 1:
                        return (x, target_y + inward * 1.5)
        return None

    def _edge_cross_y(self, pts, xleft, xright, prefer="left"):
        for target_x, inward in ((xleft, 1), (xright, -1)):
            for i in range(len(pts) - 1):
                x1, y1 = pts[i]; x2, y2 = pts[i + 1]
                if (x1 - target_x) * (x2 - target_x) <= 0 and x1 != x2:
                    tt = (target_x - x1) / (x2 - x1)
                    y = y1 + tt * (y2 - y1)
                    if 0 <= tt <= 1:
                        return (target_x + inward * 2.0, y)
        return None

    @staticmethod
    def _fmt_lon(lon, step):
        return _fmt_angle(lon, step, "E", "W")

    @staticmethod
    def _fmt_lat(lat, step):
        return _fmt_angle(lat, step, "N", "S")

    # ------------------------------------------------------------------ elements
    def draw_element(self, p: QPainter, project, e, s):
        if e.type == "text":
            self._draw_text_element(p, e, s)
        elif e.type == "legend":
            self._draw_legend(p, project, e, s)
        elif e.type == "scalebar":
            self._draw_scalebar(p, project, e, s)
        elif e.type == "north":
            self._draw_north(p, project, e, s)

    def _draw_text_element(self, p, e, s):
        font = _set_font(e.font_family, e.font_size * max(0.05, float(getattr(e, "scale", 1.0) or 1.0)), s, e.bold, e.italic)
        st = e.style or {}
        halo = bool(st.get("halo", e.role == "caption"))
        halo_color = st.get("halo_color", "#ffffff")
        self._draw_text_lines(p, e.text, e.x * s, e.y * s, font, e.color, halo=halo, halo_color=halo_color,
                             halo_px=max(2.0, font.pixelSize() * 0.2))

    def text_bbox(self, e, s):
        font = _set_font(e.font_family, e.font_size * max(0.05, float(getattr(e, "scale", 1.0) or 1.0)), s, e.bold, e.italic)
        _, widths, h, fm = self._text_layout(e.text, font)
        w = max(widths) if widths else 0
        return QRectF(e.x * s, e.y * s, max(w, 4), h)

    # ----- legend
    def legend_items(self, project, e):
        fr = project.frame(e.frame_id) if e.frame_id else project.main_frame()
        out = []
        ids = set(fr.layer_ids) if fr else set()
        for l in project.layers:
            if not l.visible or not l.legend or not l.legend_label:
                continue
            if fr is not None and l.id not in ids:
                continue
            out.append(l)
        return out

    def legend_layout(self, project, e, s):
        items = self.legend_items(project, e)
        fr = project.frame(e.frame_id) if e.frame_id else project.main_frame()
        k = max(0.05, float(getattr(e, "scale", 1.0) or 1.0))
        font = _set_font(e.font_family, e.font_size * k, s)
        fm = QFontMetricsF(font)
        x = e.x * s; y = e.y * s
        pad = 1.4 * s * k
        sw = 5.2 * s * k
        gap = 1.3 * s * k
        row_h = max(font.pixelSize() * 1.45, 2.9 * s * k)
        title_h = 0.0
        if e.text.strip():
            title_h = fm.lineSpacing() + 0.8 * s * k
        maxw = max([fm.horizontalAdvance(l.legend_label) for l in items] + [0])
        width = pad * 2 + sw + gap + maxw
        height = pad * 2 + title_h + len(items) * row_h
        # Keep an auto-grown legend from running into the footer/source line or outside the page.
        # (Users can still drag it anywhere; the clamp applies only when it would overflow.)
        max_bottom = project.page_h * s - 8.6 * s
        right_limit = project.page_w * s - 1.0 * s
        left_limit = 1.0 * s
        if fr is not None:
            max_bottom = min(max_bottom, (fr.y + fr.h - 2.0) * s)
            right_limit = min(right_limit, (fr.x + fr.w - 1.2) * s)
            left_limit = max(left_limit, (fr.x + 1.0) * s)
        if y + height > max_bottom:
            y = max(2.0 * s, max_bottom - height)
        if x + width > right_limit:
            x = max(left_limit, right_limit - width)
        return {"items": items, "font": font, "fm": fm, "k": k, "x": x, "y": y, "pad": pad, "sw": sw, "gap": gap,
                "row_h": row_h, "title_h": title_h, "width": width, "height": height,
                "bbox": QRectF(x, y, width, height)}

    def _draw_legend(self, p: QPainter, project, e, s):
        L = self.legend_layout(project, e, s)
        x, y, w, h = L["x"], L["y"], L["width"], L["height"]
        k = L["k"]
        p.save()
        p.setPen(QPen(QColor(150, 150, 150, 180), max(0.8, 0.3 * PT_MM * s)))
        p.setBrush(QColor(255, 255, 255, 236))
        p.drawRoundedRect(QRectF(x, y, w, h), 1.1 * s * k, 1.1 * s * k)
        cy = y + L["pad"]
        if e.text.strip():
            font_t = _set_font(e.font_family, e.font_size * k, s, bold=True)
            self._draw_text_lines(p, e.text, x + L["pad"], cy, font_t, e.color or "#222222")
            cy += L["title_h"]
        row_h = L["row_h"]; sw = L["sw"]; gap = L["gap"]
        for layer in L["items"]:
            st = layer.style or {}
            sy = cy + row_h * 0.5
            sx = x + L["pad"]
            kind = layer.kind
            if kind == "point":
                brush = QBrush(qcolor(st.get("fill", "#555555")))
                pen = _pen_for(st, s, "#ffffff") or QPen(Qt.NoPen)
                self._draw_symbol(p, sx + sw / 2, sy, max(2.0, float(st.get("symbol_size", 3.0)) * PT_MM * s * 0.95 * k), st.get("symbol", "circle"), brush, pen)
            elif kind == "line":
                pen = _pen_for(st, s)
                if pen:
                    p.setPen(pen)
                    p.drawLine(QPointF(sx, sy), QPointF(sx + sw, sy))
            else:
                br = _brush_for(st)
                pen = _pen_for(st, s)
                rect = QRectF(sx, sy - 0.95 * s * k, sw, 1.9 * s * k)
                p.setBrush(br if br is not None else Qt.NoBrush)
                p.setPen(pen if pen is not None else QPen(Qt.NoPen))
                p.drawRect(rect)
            font = L["font"]
            fm = L["fm"]
            self._draw_text_lines(p, layer.legend_label, sx + sw + gap, sy - fm.lineSpacing() / 2.0, font,
                                  "#2c3032")
            cy += row_h
        p.restore()

    # ----- scale bar
    def scalebar_layout(self, project, e, s):
        frame = project.frame(e.frame_id) if e.frame_id else project.main_frame()
        k = max(0.05, float(getattr(e, "scale", 1.0) or 1.0))
        variant = (e.style or {}).get("variant") or "classic"
        if variant not in ("classic", "blocks", "ticks", "minimal"):
            variant = "classic"
        font = _set_font(e.font_family, e.font_size * k, s)
        fm = QFontMetricsF(font)
        x = e.x * s; y = e.y * s
        if frame is None:
            return None
        u2m = unit_to_meters(frame.crs)
        t = self.frame_transform(frame, s)
        if u2m is None:
            text = "经纬度坐标 · 不适用比例尺"
            w = fm.horizontalAdvance(text) + 4 * s * k
            h = fm.lineSpacing() + 2.4 * s * k
            return {"info": None, "bbox": QRectF(x, y, w, h), "font": font, "fm": fm, "text": text, "k": k}
        meters_per_mm = (s / t["sc"]) * u2m
        base_max_units = meters_per_mm * 24.0
        if base_max_units >= 1000:
            unit = "km"; factor = 1000.0
        else:
            unit = "m"; factor = 1.0
        base_nice = _nice_ceil_floor(base_max_units / factor)
        # Visual scaling: the bar length, label value, tick height and type all grow together,
        # so a 1.5x handle drag gives a 30 km bar where it used to say 20 km (still true to scale).
        display_val = base_nice * k
        if display_val >= 1:
            display_val = float(round(display_val))
        else:
            display_val = float(f"{display_val:.2g}")
        length_mm = display_val * factor / meters_per_mm
        length_mm = max(4.0, min(260.0, length_mm))
        display_val = length_mm * meters_per_mm / factor
        segs = 4
        bar_h = 1.25 * k
        bx = x; by = y + 2.3 * s * k
        bar_w = length_mm * s
        bar_rows = 2 if variant == "blocks" else 1
        label_y = by + bar_h * bar_rows * s + 0.7 * s * k
        texts = ["0", _fmt_num(display_val / 2), f"{_fmt_num(display_val)} {unit}"]
        widths = [fm.horizontalAdvance(tx) for tx in texts]
        full_w = max(bar_w + fm.horizontalAdvance(texts[2]) * 0.1, widths[0] + widths[2] + 4 * s * k, bar_w + 2 * s * k)
        total_w = max(bar_w + fm.horizontalAdvance(texts[2]) - widths[2] + 3 * s * k, full_w + 2.0 * s * k)
        pad = 1.2 * s * k
        bbox = QRectF(x - pad, y - 0.6 * s * k, total_w + pad * 2, (label_y - y) + fm.height() + 1.2 * s * k)
        return {"info": {"length_mm": length_mm, "nice": display_val, "unit": unit, "segs": segs, "bar_h": bar_h,
                         "bar_w": bar_w, "labels": texts, "label_widths": widths, "variant": variant,
                         "bar_rows": bar_rows},
                "bbox": bbox, "font": font, "fm": fm, "text": None, "x": bx, "y": by, "label_y": label_y, "k": k,
                "variant": variant}

    def _draw_scalebar(self, p: QPainter, project, e, s):
        L = self.scalebar_layout(project, e, s)
        if L is None:
            return
        k = L.get("k", 1.0)
        p.save()
        bbox = L["bbox"]
        if L["info"] is None:
            self._draw_text_lines(p, L["text"], bbox.left() + 2 * s * k, bbox.top() + 1.2 * s * k, L["font"], "#333333",
                                  halo=True, halo_color="#ffffff")
            p.restore(); return
        info = L["info"]
        variant = info.get("variant", "classic")
        bx, by = L["x"], L["y"]
        bw = info["bar_w"]; bh = info["bar_h"] * s
        nseg = info["segs"]
        segw = bw / nseg
        ink = QColor("#1d1d1f")
        thin = max(0.7, 0.30 * PT_MM * s * k)
        if variant == "classic":
            # traditional alternating black/white blocks, but no background box
            for i in range(nseg):
                p.setPen(QPen(ink, max(0.6, 0.26 * PT_MM * s * k)))
                p.setBrush(ink if i % 2 == 0 else QColor("#ffffff"))
                p.drawRect(QRectF(bx + i * segw, by, segw + 0.4, bh))
        elif variant == "blocks":
            # two-row checkerboard, common in journal maps
            for row in range(2):
                for i in range(nseg):
                    p.setPen(QPen(ink, max(0.5, 0.22 * PT_MM * s * k)))
                    p.setBrush(ink if (i + row) % 2 == 0 else QColor("#ffffff"))
                    p.drawRect(QRectF(bx + i * segw, by + row * bh, segw + 0.4, bh + 0.4))
        elif variant == "ticks":
            # open bracket scale: horizontal baseline with downward ticks (no filled blocks)
            pen = QPen(ink, thin); pen.setCapStyle(Qt.FlatCap); p.setPen(pen)
            p.drawLine(QPointF(bx, by), QPointF(bx + bw, by))
            for i in range(nseg + 1):
                x = bx + i * segw
                major = i in (0, nseg // 2, nseg)
                tick_h = bh * (1.0 if major else 0.55)
                p.drawLine(QPointF(x, by), QPointF(x, by + tick_h))
        else:  # minimal
            # only a clean line and two end ticks
            pen = QPen(ink, thin); pen.setCapStyle(Qt.RoundCap); p.setPen(pen)
            ymid = by + bh * 0.5
            p.drawLine(QPointF(bx, ymid), QPointF(bx + bw, ymid))
            tick = bh * 0.55
            p.drawLine(QPointF(bx, ymid - tick), QPointF(bx, ymid + tick))
            p.drawLine(QPointF(bx + bw, ymid - tick), QPointF(bx + bw, ymid + tick))
        font = L["font"]; fm = L["fm"]
        ly = L["label_y"]
        labels = info["labels"]
        halo_px = max(2.0, fm.height() * 0.24)
        # 0 at left, mid at center, end text starts at bar end; white halo keeps readings legible on the map
        self._draw_text_lines(p, labels[0], bx, ly, font, "#333333", halo=True, halo_color="#ffffff", halo_px=halo_px)
        self._draw_text_lines(p, labels[1], bx + bw / 2.0, ly, font, "#333333", align="center", halo=True,
                              halo_color="#ffffff", halo_px=halo_px)
        self._draw_text_lines(p, labels[2], bx + bw + 1.0 * s * k, ly, font, "#333333", halo=True,
                              halo_color="#ffffff", halo_px=halo_px)
        p.restore()

    # ----- north arrow
    def north_angle(self, frame):
        """Clockwise rotation (degrees) of true north relative to screen-up."""
        try:
            xmin, ymin, xmax, ymax = [float(v) for v in frame.extent]
            cx, cy = (xmin + xmax) / 2.0, (ymin + ymax) / 2.0
            inv = transformer(frame.crs, WGS84)
            lon, lat = inv.transform(cx, cy)
            fwd = transformer(WGS84, frame.crs)
            x0, y0 = fwd.transform(lon, lat)
            x1, y1 = fwd.transform(lon, min(89.9, lat + 0.05) if lat < 89 else lat)
            if abs(x1 - x0) < 1e-12 and abs(y1 - y0) < 1e-12:
                return 0.0
            return math.degrees(math.atan2(x1 - x0, y1 - y0))
        except Exception:
            return 0.0

    def north_layout(self, project, e, s):
        frame = project.frame(e.frame_id) if e.frame_id else project.main_frame()
        k = max(0.05, float(getattr(e, "scale", 1.0) or 1.0))
        size_mm = float((e.style or {}).get("size", 8.5)) * k
        total_h = size_mm
        total_w = size_mm * 0.72
        x = e.x * s; y = e.y * s
        return {"bbox": QRectF(x, y, total_w * s, total_h * s), "size_mm": size_mm, "frame": frame,
                "angle": self.north_angle(frame) if frame else 0.0}

    def _draw_north(self, p: QPainter, project, e, s):
        L = self.north_layout(project, e, s)
        bbox = L["bbox"]
        size = L["size_mm"] * s
        cx = bbox.center().x()
        y0 = bbox.top()
        variant = (e.style or {}).get("variant") or "classic"
        ink = QColor("#1d1d1f")
        white = QColor("#ffffff")
        kscale = max(0.05, float(getattr(e, "scale", 1.0) or 1.0))

        if variant == "boldN":
            fb = QFont(e.font_family or "Times New Roman")
            fb.setPixelSize(max(6, int(size * 0.80)))
            fb.setBold(True)
            fmb = QFontMetricsF(fb)
            nw = fmb.horizontalAdvance("N")
            ty = y0 + max(0.0, (size - fmb.height()) / 2.0)
            self._draw_text_lines(p, "N", cx - nw / 2.0, ty, fb, "#1d1d1f", halo=True, halo_color="#ffffff")
            pen = QPen(ink, max(0.8, size * 0.035)); pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(cx - size * 0.17, y0 + size * 0.95), QPointF(cx + size * 0.17, y0 + size * 0.95))
            return

        if variant == "classic":
            # soft white backing for readability (not a box)
            p.save()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 145))
            p.drawEllipse(QRectF(cx - size * 0.34, y0 + size * 0.02, size * 0.68, size * 0.68))
            p.restore()

        # N letter (upright, not rotated)
        f = _set_font(e.font_family or "Times New Roman", e.font_size * kscale, s, True)
        fm = QFontMetricsF(f)
        nw = fm.horizontalAdvance("N")
        self._draw_text_lines(p, "N", cx - nw / 2.0, y0, f, "#1d1d1f", halo=True, halo_color="#ffffff")
        arrow_top = y0 + fm.lineSpacing() * 0.78

        if variant == "outline":
            bottom = y0 + size * 0.96
            top = arrow_top + size * 0.05
            pen = QPen(ink, max(1.0, size * 0.055)); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.MiterJoin)
            p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawLine(QPointF(cx, bottom), QPointF(cx, top))
            hw = size * 0.17
            p.drawLine(QPointF(cx - hw, top + hw * 1.35), QPointF(cx, top))
            p.drawLine(QPointF(cx + hw, top + hw * 1.35), QPointF(cx, top))
            p.drawLine(QPointF(cx - size * 0.11, bottom), QPointF(cx + size * 0.11, bottom))
            return

        if variant == "compass":
            R = size * 0.28
            cy = y0 + size * 0.66
            p.save(); p.setPen(Qt.NoPen); p.setBrush(QColor(255, 255, 255, 155))
            p.drawEllipse(QPointF(cx, cy), R * 1.12, R * 1.12); p.restore()
            pen = QPen(ink, max(0.8, size * 0.042)); p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), R, R)
            for i in range(8):
                ang = i * math.pi / 4.0
                r1 = R * 0.72; r2 = R * (0.98 if i % 2 == 0 else 0.86)
                p.drawLine(QPointF(cx + math.sin(ang) * r1, cy - math.cos(ang) * r1),
                           QPointF(cx + math.sin(ang) * r2, cy - math.cos(ang) * r2))
            p.save(); p.translate(cx, cy); p.rotate(L["angle"])
            nl = R * 0.70; hw = R * 0.24
            left = QPainterPath()
            left.moveTo(0, -nl); left.lineTo(-hw, nl); left.lineTo(0, nl * 0.30); left.closeSubpath()
            right = QPainterPath()
            right.moveTo(0, -nl); right.lineTo(hw, nl); right.lineTo(0, nl * 0.30); right.closeSubpath()
            p.setPen(Qt.NoPen); p.setBrush(ink); p.drawPath(left)
            p.setPen(QPen(ink, max(0.7, size * 0.028))); p.setBrush(white); p.drawPath(right)
            p.restore()
            return

        # classic split needle
        arrow_len = size * 0.74
        half = arrow_len * 0.235
        acy = arrow_top + arrow_len / 2.0
        p.save()
        p.translate(cx, acy)
        p.rotate(L["angle"])
        pathL = QPainterPath()
        pathL.moveTo(0, -arrow_len / 2.0); pathL.lineTo(-half, arrow_len / 2.0); pathL.lineTo(0, arrow_len * 0.25); pathL.closeSubpath()
        pathR = QPainterPath()
        pathR.moveTo(0, -arrow_len / 2.0); pathR.lineTo(half, arrow_len / 2.0); pathR.lineTo(0, arrow_len * 0.25); pathR.closeSubpath()
        p.setPen(Qt.NoPen); p.setBrush(ink); p.drawPath(pathL)
        p.setPen(QPen(ink, max(0.8, 0.3 * PT_MM * s))); p.setBrush(white); p.drawPath(pathR)
        p.restore()

    # ------------------------------------------------------------------ UI hit boxes
    def element_bbox_px(self, project, e, s):
        if e.type == "text":
            return self.text_bbox(e, s)
        if e.type == "legend":
            return self.legend_layout(project, e, s)["bbox"]
        if e.type == "scalebar":
            L = self.scalebar_layout(project, e, s)
            return L["bbox"] if L else None
        if e.type == "north":
            return self.north_layout(project, e, s)["bbox"]
        return None


def _fmt_angle(val, step, pos, neg):
    if abs(val) < 1e-9:
        return "0°"
    hemi = pos if val > 0 else neg
    a = abs(val)
    if step >= 1 - 1e-9:
        return f"{a:.0f}°{hemi}"
    deg = int(math.floor(a + 1e-9))
    minutes_f = (a - deg) * 60.0
    minutes = int(round(minutes_f))
    if minutes >= 60:
        deg += 1; minutes -= 60
    if step >= 1 / 60.0 - 1e-9:
        return f"{deg}°{minutes:02d}′{hemi}"
    sec_f = (minutes_f - int(minutes_f)) * 60.0
    return f"{deg}°{int(minutes_f):02d}′{sec_f:.0f}″{hemi}"


def _nice_ceil_floor(max_val):
    if max_val <= 0 or not math.isfinite(max_val):
        return 1.0
    exp = math.floor(math.log10(max_val))
    best = 1.0
    for base in (1, 2, 5):
        for e in (exp - 1, exp, exp + 1):
            v = base * (10.0 ** e)
            if v <= max_val * 1.0000001 and v > best:
                best = v
    # if max_val < 1, best starts at 1.0 wrongly; recompute properly
    cands = [b * 10.0 ** e for b in (1, 2, 5) for e in range(exp - 2, exp + 2) if b * 10.0 ** e <= max_val * 1.0000001]
    return max(cands) if cands else 1.0


def _fmt_num(v):
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:g}"
