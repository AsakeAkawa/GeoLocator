"""Interactive page canvas: select, drag, resize, pan maps, zoom with the wheel."""
from __future__ import annotations

import hashlib
import json
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QImage, QPainter, QPen, QBrush
from PySide6.QtWidgets import QWidget

BLUE = QColor("#0066cc")
SURFACE = QColor("#f5f5f7")
INK = QColor("#1d1d1f")
MUTED = QColor("#7a7a7a")
HAIRLINE = QColor("#e0e0e0")


class Canvas(QWidget):
    def __init__(self, win, renderer, store):
        super().__init__()
        self.win = win
        self.renderer = renderer
        self.store = store
        self.project = None
        self.s = 4.0                  # pixels per millimetre
        self.origin = QPointF(30.0, 24.0)
        self.sel = None               # ("frame", id) | ("element", id) | None
        self.drag = None
        self._pending_checkpoint = False
        self._mutated = False
        self._last_wheel = 0.0
        self._commit_timer = QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.timeout.connect(self._commit_wheel)
        self._wheel_render_timer = QTimer(self)
        self._wheel_render_timer.setSingleShot(True)
        self._wheel_render_timer.timeout.connect(self._finish_wheel_preview)
        self._view_zoom_timer = QTimer(self)
        self._view_zoom_timer.setSingleShot(True)
        self._view_zoom_timer.timeout.connect(self._finish_view_zoom_preview)
        self._frame_cache = {}          # frame id -> (cache key, rendered QImage)
        self._pan_preview = None         # {"id", "image", "shift"}
        self._resize_preview = None      # {"id", "image"}
        self._zoom_preview = None        # {"id", "image", "old_extent"}
        self._view_zoom_preview = None   # frame id -> QImage at previous page scale
        self._snap_guides = {"v": None, "h": None}
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(480, 360)
        self.setAutoFillBackground(False)

    # ------------------------------------------------------------------ project / view
    def set_project(self, project, keep_view=False):
        self.project = project
        self.sel = None
        self.drag = None
        self._frame_cache.clear()
        self._pan_preview = None
        self._resize_preview = None
        self._zoom_preview = None
        self._view_zoom_preview = None
        self._snap_guides = {"v": None, "h": None}
        self._wheel_render_timer.stop()
        self._view_zoom_timer.stop()
        self._commit_timer.stop()
        if project is not None and not keep_view:
            self.fit_page()
        self.update()

    def fit_page(self):
        if self.project is None:
            return
        self._view_zoom_preview = None
        self._view_zoom_timer.stop()
        aw = max(120, self.width() - 56)
        ah = max(120, self.height() - 56)
        s = min(aw / self.project.page_w, ah / self.project.page_h)
        self.s = max(1.2, min(s, 12.0))
        pw, ph = self.project.page_w * self.s, self.project.page_h * self.s
        self.origin = QPointF((self.width() - pw) / 2.0, (self.height() - ph) / 2.0)
        self.update()

    def zoom_view(self, factor, anchor=None):
        if self.project is None:
            return
        anchor = anchor or QPointF(self.width() / 2, self.height() / 2)
        ns = max(1.0, min(40.0, self.s * factor))
        if abs(ns - self.s) < 1e-9:
            return
        # Smooth page-view zoom: stretch the already-rendered frame bitmaps while
        # scrolling; after a short pause the crisp frames are rendered at the new scale.
        if self._view_zoom_preview is None:
            sig = self._scene_signature(self.project)
            self._view_zoom_preview = {fr.id: self._get_frame_image(fr, self.s, sig) for fr in self.project.frames}
        k = ns / self.s
        self.origin = QPointF(anchor.x() - (anchor.x() - self.origin.x()) * k,
                              anchor.y() - (anchor.y() - self.origin.y()) * k)
        self.s = ns
        self._view_zoom_timer.start(220)
        self.update()

    def select(self, sel, notify=True):
        self.sel = sel
        if notify:
            self.win.on_canvas_selection(sel)
        self.update()

    # ------------------------------------------------------------------ coordinate helpers
    def _page_to_widget(self, x, y):
        return QPointF(self.origin.x() + x, self.origin.y() + y)

    def _frame_widget_rect(self, frame):
        return QRectF(self.origin.x() + frame.x * self.s, self.origin.y() + frame.y * self.s,
                      frame.w * self.s, frame.h * self.s)

    def _chip_rect(self, frame):
        fr = self._frame_widget_rect(frame)
        f = QFont()
        f.setPixelSize(12)
        f.setWeight(QFont.Weight.DemiBold)
        fm = QFontMetricsF(f)
        w = fm.horizontalAdvance(frame.name) + 22.0
        h = 22.0
        return QRectF(fr.left(), fr.top() - h - 2.0, w, h)

    def _resize_handle_rect(self, frame):
        fr = self._frame_widget_rect(frame)
        return QRectF(fr.right() - 7.0, fr.bottom() - 7.0, 15.0, 15.0)

    def _element_widget_bbox(self, e):
        b = self.renderer.element_bbox_px(self.project, e, self.s)
        if b is None:
            return None
        return b.translated(self.origin.x(), self.origin.y())

    def _element_handle_rect(self, e):
        b = self._element_widget_bbox(e)
        if b is None:
            return None
        return QRectF(b.right() - 7.0, b.bottom() - 7.0, 16.0, 16.0)

    def _scene_signature(self, project):
        """Cheap signature of everything that affects map-frame content (not furniture)."""
        try:
            h = hashlib.blake2b(digest_size=10)
            for l in project.layers:
                payload = [l.id, l.source, l.kind, l.style, l.label, bool(l.visible), bool(l.legend),
                           l.legend_label, bool(l.builtin)]
                h.update(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8"))
                if l.source == "inline":
                    h.update(str(id(l.geom)).encode())
            return h.hexdigest()
        except Exception:
            return "scene"

    def _get_frame_image(self, frame, s, sig):
        """Return the cached bitmap of a map frame rendered at the current view scale.

        Rebuilding the vector QPainterPaths is by far the most expensive part of a repaint,
        so a frame is only re-rendered when its extent / size / CRS / layers / styles change.
        Furniture (title, legend, scale bar, north arrow, captions) and selection outlines
        are drawn live on top, which keeps dragging them instantaneous.
        """
        fw = max(1, int(round(frame.w * s)))
        fh = max(1, int(round(frame.h * s)))
        key = (sig, frame.crs, tuple(round(float(v), 9) for v in frame.extent),
               round(frame.w, 4), round(frame.h, 4), round(s, 6), fw, fh,
               bool(frame.graticule), round(float(frame.graticule_interval), 9),
               getattr(frame, "graticule_color", "#646c70"), round(float(getattr(frame, "graticule_width", 0.32)), 4),
               frame.bg, bool(frame.show_border),
               getattr(frame, "border_color", "#3c4144"), round(float(getattr(frame, "border_width", 0.55)), 4),
               tuple(frame.layer_ids))
        ent = self._frame_cache.get(frame.id)
        if ent is not None and ent[0] == key:
            return ent[1]
        img = QImage(fw, fh, QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor(0, 0, 0, 0))
        qp = QPainter(img)
        qp.setRenderHint(QPainter.Antialiasing, True)
        qp.setRenderHint(QPainter.TextAntialiasing, True)
        qp.setRenderHint(QPainter.SmoothPixmapTransform, True)
        qp.translate(-frame.x * s, -frame.y * s)
        try:
            self.renderer.draw_frame(qp, self.project, frame, s)
        except Exception as ex:
            print("frame cache render error", frame.id, type(ex).__name__, ex)
            qp.resetTransform()
            qp.fillRect(0, 0, fw, fh, QColor("#fdecec"))
            qp.setPen(QColor("#a33a3a"))
            qp.drawText(10, 24, f"渲染错误: {ex}")
        qp.end()
        self._frame_cache[frame.id] = (key, img)
        return img

    def _finish_wheel_preview(self):
        """After a wheel-zoom pause, swap the stretched bitmap for a crisp re-render."""
        if self._zoom_preview is not None:
            self._zoom_preview = None
            self.update()

    def _finish_view_zoom_preview(self):
        """After a page-view zoom pause, re-render crisp frames at the new scale."""
        if self._view_zoom_preview is not None:
            self._view_zoom_preview = None
            self.update()

    # ------------------------------------------------------------------ painting
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), SURFACE)
        if self.project is None:
            cw = min(640.0, self.width() - 80.0)
            ch = 270.0
            card = QRectF((self.width() - cw) / 2.0, (self.height() - ch) / 2.0, cw, ch)
            p.setPen(QPen(HAIRLINE, 1.0))
            p.setBrush(QColor("#ffffff"))
            p.drawRoundedRect(card, 18.0, 18.0)
            p.setPen(QColor("#0066cc"))
            f = QFont(); f.setPixelSize(13); f.setWeight(QFont.Weight.DemiBold); p.setFont(f)
            p.drawText(QRectF(card.left() + 40, card.top() + 34, cw - 80, 22), Qt.AlignLeft | Qt.AlignVCenter, "开始制图")
            p.setPen(INK)
            f = QFont(); f.setPixelSize(26); f.setWeight(QFont.Weight.DemiBold); p.setFont(f)
            p.drawText(QRectF(card.left() + 40, card.top() + 64, cw - 80, 42), Qt.AlignLeft | Qt.AlignVCenter, "从研究区开始，做一张干净的区位图")
            p.setPen(MUTED)
            f = QFont(); f.setPixelSize(14); f.setWeight(QFont.Weight.Normal); p.setFont(f)
            p.drawText(QRectF(card.left() + 40, card.top() + 118, cw - 80, 62), Qt.AlignLeft | Qt.TextWordWrap,
                       "在左侧输入一个地名，例如 于都县、江西省赣州市、California 或 Japan。\n也可以生成世界地图，或先导入自己的 shp / GeoJSON / CSV 数据再叠加到图上。")
            p.setPen(QColor("#0066cc"))
            f = QFont(); f.setPixelSize(13); f.setWeight(QFont.Weight.DemiBold); p.setFont(f)
            p.drawText(QRectF(card.left() + 40, card.bottom() - 52, cw - 80, 22), Qt.AlignLeft | Qt.AlignVCenter,
                       "输入地名   →   自动成图   →   微调并导出")
            p.end()
            return
        pw, ph = self.project.page_w * self.s, self.project.page_h * self.s
        page_rect = QRectF(self.origin.x(), self.origin.y(), pw, ph)
        # soft, quiet shadow under the sheet only (the map is the artefact on the surface)
        for i, alpha in ((7, 7), (4, 12), (1, 18)):
            p.fillRect(page_rect.adjusted(-i, -i * 0.4, i, i * 1.6), QColor(0, 0, 0, alpha))
        p.fillRect(page_rect, QColor(self.project.page_bg))
        p.setPen(QPen(HAIRLINE, 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawRect(page_rect)
        sig = self._scene_signature(self.project)
        s = self.s
        for fr in self.project.frames:
            target = QRectF(self.origin.x() + fr.x * s, self.origin.y() + fr.y * s, fr.w * s, fr.h * s)
            if self._view_zoom_preview is not None and fr.id in self._view_zoom_preview:
                # whole-page view zoom in progress: stretch the previous frame image to the new target
                p.drawImage(target, self._view_zoom_preview[fr.id])
                continue
            d = self.drag or {}
            if (self._pan_preview is not None and self._pan_preview.get("id") == fr.id
                    and d.get("kind") == "frame_pan"):
                # smooth pan preview: reuse the cached bitmap, shifted inside the (unchanged) frame
                p.save()
                p.setClipRect(target)
                p.fillRect(target, QColor(fr.bg))
                p.drawImage(target.topLeft() + self._pan_preview.get("shift", QPointF(0, 0)),
                            self._pan_preview["image"])
                p.restore()
                continue
            if (self._resize_preview is not None and self._resize_preview.get("id") == fr.id
                    and d.get("kind") == "frame_resize"):
                # smooth resize preview: stretch the old bitmap to the new frame rectangle
                p.save()
                p.setClipRect(target)
                p.fillRect(target, QColor(fr.bg))
                p.drawImage(target, self._resize_preview["image"])
                p.restore()
                continue
            if self._zoom_preview is not None and self._zoom_preview.get("id") == fr.id:
                # smooth wheel-zoom preview: map the old bitmap into the new view transform
                t = self.renderer.frame_transform(fr, s)
                oe = self._zoom_preview["old_extent"]
                x1 = self.origin.x() + t["ox"] + oe[0] * t["sc"]
                x2 = self.origin.x() + t["ox"] + oe[2] * t["sc"]
                y1 = self.origin.y() + t["oy"] - oe[3] * t["sc"]
                y2 = self.origin.y() + t["oy"] - oe[1] * t["sc"]
                p.save()
                p.setClipRect(target)
                p.fillRect(target, QColor(fr.bg))
                p.drawImage(QRectF(x1, y1, x2 - x1, y2 - y1), self._zoom_preview["image"])
                p.restore()
                continue
            img = self._get_frame_image(fr, s, sig)
            p.drawImage(target.topLeft(), img)
        # furniture and captions are always live (cheap); this is what makes them draggable
        p.save()
        p.translate(self.origin.x(), self.origin.y())
        try:
            self.renderer.draw_elements(p, self.project, s)
        except Exception as ex:  # safety net
            p.setPen(QColor("#a33333"))
            p.drawText(QPointF(20, 30), f"渲染失败: {ex}")
        p.restore()
        self._draw_overlays(p)
        p.end()

    def _snap_frame_position(self, frame, rawx, rawy):
        """Snap a dragged frame's edges/centres to other frames and to the page."""
        thr = 6.0 / self.s   # 6 screen pixels, expressed in millimetres
        v_targets = [0.0, float(self.project.page_w), float(self.project.page_w) / 2.0]
        h_targets = [0.0, float(self.project.page_h), float(self.project.page_h) / 2.0]
        for f in self.project.frames:
            if f is frame or f.id == frame.id:
                continue
            v_targets += [f.x, f.x + f.w / 2.0, f.x + f.w]
            h_targets += [f.y, f.y + f.h / 2.0, f.y + f.h]
        best_v = None
        for pos, off in ((rawx, 0.0), (rawx + frame.w / 2.0, frame.w / 2.0), (rawx + frame.w, frame.w)):
            for t in v_targets:
                d = t - pos
                if abs(d) <= thr and (best_v is None or abs(d) < abs(best_v[0])):
                    best_v = (d, t)
        best_h = None
        for pos, off in ((rawy, 0.0), (rawy + frame.h / 2.0, frame.h / 2.0), (rawy + frame.h, frame.h)):
            for t in h_targets:
                d = t - pos
                if abs(d) <= thr and (best_h is None or abs(d) < abs(best_h[0])):
                    best_h = (d, t)
        nx = rawx + (best_v[0] if best_v else 0.0)
        ny = rawy + (best_h[0] if best_h else 0.0)
        return nx, ny, (best_v[1] if best_v else None), (best_h[1] if best_h else None)

    def _draw_overlays(self, p):
        if self.project is None or self.sel is None:
            return
        kind, oid = self.sel
        p.save()
        if kind == "element":
            e = self.project.element(oid)
            if e is not None and e.visible:
                b = self._element_widget_bbox(e)
                if b is not None:
                    pen = QPen(BLUE)
                    pen.setWidthF(1.4)
                    pen.setStyle(Qt.DashLine)
                    p.setPen(pen)
                    p.setBrush(Qt.NoBrush)
                    p.drawRect(b.adjusted(-3, -3, 3, 3))
                    hr = self._element_handle_rect(e)
                    if hr is not None:
                        p.setPen(QPen(QColor("#ffffff"), 1.0))
                        p.setBrush(QBrush(BLUE))
                        p.drawRoundedRect(hr, 3.5, 3.5)
        elif kind == "frame":
            fr = self.project.frame(oid)
            if fr is not None:
                r = self._frame_widget_rect(fr)
                pen = QPen(BLUE)
                pen.setWidthF(1.6)
                pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawRect(r.adjusted(-1.5, -1.5, 1.5, 1.5))
                # resize handle
                hr = self._resize_handle_rect(fr)
                p.setPen(QPen(QColor("#ffffff"), 1.0))
                p.setBrush(QBrush(BLUE))
                p.drawRect(hr)
                # name chip
                cr = self._chip_rect(fr)
                p.setPen(Qt.NoPen)
                p.setBrush(BLUE)
                p.drawRoundedRect(cr, cr.height() / 2.0, cr.height() / 2.0)
                f = QFont()
                f.setPixelSize(12)
                f.setWeight(QFont.Weight.DemiBold)
                p.setFont(f)
                p.setPen(QColor("#ffffff"))
                p.drawText(cr.adjusted(11, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft, fr.name)
        # smart alignment guides while dragging a frame
        if self.drag and self.drag.get("kind") == "frame_move":
            gv, gh = self._snap_guides.get("v"), self._snap_guides.get("h")
            if gv is not None or gh is not None:
                pen = QPen(QColor(0, 102, 204, 210))
                pen.setWidthF(1.0)
                pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                pw, ph = self.project.page_w * self.s, self.project.page_h * self.s
                if gv is not None:
                    x = self.origin.x() + gv * self.s
                    p.drawLine(QPointF(x, self.origin.y() - 8), QPointF(x, self.origin.y() + ph + 8))
                if gh is not None:
                    y = self.origin.y() + gh * self.s
                    p.drawLine(QPointF(self.origin.x() - 8, y), QPointF(self.origin.x() + pw + 8, y))
        p.restore()

    # ------------------------------------------------------------------ hit testing
    def hit_test(self, pos):
        if self.project is None:
            return None
        ox, oy = self.origin.x(), self.origin.y()
        # Overlay chrome drawn on top (selected frame's resize handle / name chip) wins over
        # captions and other furniture underneath it, e.g. an inset caption under its name chip.
        if self.sel and self.sel[0] == "frame":
            fr = self.project.frame(self.sel[1])
            if fr is not None:
                if self._resize_handle_rect(fr).adjusted(-2, -2, 2, 2).contains(pos):
                    return ("frame_resize", fr.id)
                if self._chip_rect(fr).adjusted(-1, -1, 1, 1).contains(pos):
                    return ("frame_chip", fr.id)
        # bottom-right scale handle of the currently selected furniture element
        if self.sel and self.sel[0] == "element":
            se = self.project.element(self.sel[1])
            if se is not None and se.visible:
                hr = self._element_handle_rect(se)
                if hr is not None and hr.adjusted(-2, -2, 2, 2).contains(pos):
                    return ("element_resize", se.id)
        # topmost elements first
        for e in reversed(self.project.elements):
            if not e.visible:
                continue
            b = self.renderer.element_bbox_px(self.project, e, self.s)
            if b is None:
                continue
            hit_pad = 6 if e.type in ("scalebar", "north", "legend") else 4
            if b.translated(ox, oy).adjusted(-hit_pad, -hit_pad, hit_pad, hit_pad).contains(pos):
                return ("element", e.id)
        # selected frame chrome
        if self.sel and self.sel[0] == "frame":
            fr = self.project.frame(self.sel[1])
            if fr is not None:
                r = self._frame_widget_rect(fr)
                if r.contains(pos):
                    inner = r.adjusted(7, 7, -7, -7)
                    if not inner.contains(pos):
                        return ("frame_border", fr.id)
        # frames (reversed: insets first)
        for fr in reversed(self.project.frames):
            if self._frame_widget_rect(fr).contains(pos):
                return ("frame_inside", fr.id)
        return None

    # ------------------------------------------------------------------ mouse
    def mousePressEvent(self, ev):
        if self.project is None:
            return
        pos = ev.position()
        if ev.button() != Qt.LeftButton:
            return
        # leaving a wheel-zoom preview: render crisp content from now on
        if self._zoom_preview is not None:
            self._zoom_preview = None
            self._wheel_render_timer.stop()
        if self._view_zoom_preview is not None:
            self._view_zoom_preview = None
            self._view_zoom_timer.stop()
        self._pan_preview = None
        self._resize_preview = None
        self._snap_guides = {"v": None, "h": None}
        hit = self.hit_test(pos)
        if hit is None:
            self.select(None)
            self.drag = {"kind": "viewpan", "pos0": pos, "origin0": QPointF(self.origin)}
            self._pending_checkpoint = False
            self._mutated = False
            self.setCursor(Qt.ClosedHandCursor)
            return
        kind, oid = hit
        self._pending_checkpoint = True
        self._mutated = False
        if kind == "element":
            self.select(("element", oid))
            e = self.project.element(oid)
            self.drag = {"kind": "element", "id": oid, "pos0": pos, "x0": e.x, "y0": e.y}
        elif kind == "element_resize":
            self.select(("element", oid))
            e = self.project.element(oid)
            b = self._element_widget_bbox(e)
            if b is None:
                return
            self.drag = {"kind": "element_resize", "id": oid, "pos0": pos, "scale0": float(getattr(e, "scale", 1.0) or 1.0),
                         "bbox": QRectF(b)}
        elif kind in ("frame_chip", "frame_border"):
            self.select(("frame", oid))
            fr = self.project.frame(oid)
            self.drag = {"kind": "frame_move", "id": oid, "pos0": pos, "x0": fr.x, "y0": fr.y}
        elif kind == "frame_resize":
            self.select(("frame", oid))
            fr = self.project.frame(oid)
            self.drag = {"kind": "frame_resize", "id": oid, "pos0": pos, "w0": fr.w, "h0": fr.h,
                         "ext0": list(fr.extent)}
            self._resize_preview = {"id": oid, "image": self._get_frame_image(fr, self.s, self._scene_signature(self.project))}
        elif kind == "frame_inside":
            self.select(("frame", oid))
            fr = self.project.frame(oid)
            if ev.modifiers() & Qt.ShiftModifier:
                self.drag = {"kind": "frame_move", "id": oid, "pos0": pos, "x0": fr.x, "y0": fr.y}
            else:
                self.drag = {"kind": "frame_pan", "id": oid, "pos0": pos, "ext0": list(fr.extent)}
                self._pan_preview = {"id": oid, "image": self._get_frame_image(fr, self.s, self._scene_signature(self.project)),
                                     "shift": QPointF(0.0, 0.0)}

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self.drag is None:
            # cursor feedback
            if self.project is not None:
                hit = self.hit_test(pos)
                if hit and hit[0] in ("frame_resize", "element_resize"):
                    self.setCursor(Qt.SizeFDiagCursor)
                elif hit and hit[0] in ("frame_chip", "frame_border"):
                    self.setCursor(Qt.SizeAllCursor)
                else:
                    self.setCursor(Qt.ArrowCursor)
            return
        d = self.drag
        k = d["kind"]
        dx = pos.x() - d["pos0"].x()
        dy = pos.y() - d["pos0"].y()
        if k == "viewpan":
            self.origin = QPointF(d["origin0"].x() + dx, d["origin0"].y() + dy)
            self.update()
            return
        if abs(dx) < 2.0 and abs(dy) < 2.0 and not self._mutated:
            return
        if self._pending_checkpoint:
            self.win.checkpoint()
            self._pending_checkpoint = False
        self._mutated = True
        if k == "element":
            e = self.project.element(d["id"])
            if e is not None:
                e.x = d["x0"] + dx / self.s
                e.y = d["y0"] + dy / self.s
        elif k == "element_resize":
            e = self.project.element(d["id"])
            if e is not None:
                b = d["bbox"]
                anchor = b.topLeft()
                v0 = d["pos0"] - anchor
                v1 = pos - anchor
                l0 = (v0.x() ** 2 + v0.y() ** 2) ** 0.5
                l1 = (v1.x() ** 2 + v1.y() ** 2) ** 0.5
                if l0 > 4.0:
                    e.scale = max(0.2, min(8.0, d["scale0"] * (l1 / l0)))
        elif k == "frame_move":
            fr = self.project.frame(d["id"])
            if fr is not None:
                rawx = d["x0"] + dx / self.s
                rawy = d["y0"] + dy / self.s
                nx, ny, gv, gh = self._snap_frame_position(fr, rawx, rawy)
                fr.x, fr.y = nx, ny
                self._snap_guides = {"v": gv, "h": gh}
        elif k == "frame_resize":
            fr = self.project.frame(d["id"])
            if fr is not None:
                if ev.modifiers() & Qt.ShiftModifier:
                    # constrained aspect ratio
                    aspect = (fr.extent[2] - fr.extent[0]) / max(1e-12, fr.extent[3] - fr.extent[1])
                    if abs(dy) > abs(dx) * 1.3:
                        h = max(12.0, d["h0"] + dy / self.s)
                        w = h * aspect
                    else:
                        w = max(12.0, d["w0"] + dx / self.s)
                        h = w / aspect
                    if w < 12.0:
                        w = 12.0; h = w / aspect
                    fr.w = min(w, 500.0)
                    fr.h = min(h, 500.0)
                else:
                    # free resize: each map frame can be adjusted independently
                    fr.w = max(12.0, min(500.0, d["w0"] + dx / self.s))
                    fr.h = max(12.0, min(500.0, d["h0"] + dy / self.s))
                # The inner map adapts to the new frame shape: keep the old map centre and
                # pixel scale, and let the extent grow/shrink with the frame in both axes.
                # So resizing never leaves white letterbox bars or distorts the map.
                e0 = d.get("ext0", list(fr.extent))
                w0 = max(1e-9, d["w0"]); h0 = max(1e-9, d["h0"])
                cx = (e0[0] + e0[2]) / 2.0
                cy = (e0[1] + e0[3]) / 2.0
                u = ((e0[2] - e0[0]) / w0 + (e0[3] - e0[1]) / h0) / 2.0
                fr.extent = [cx - u * fr.w / 2.0, cy - u * fr.h / 2.0, cx + u * fr.w / 2.0, cy + u * fr.h / 2.0]
        elif k == "frame_pan":
            fr = self.project.frame(d["id"])
            if fr is not None:
                t = self.renderer.frame_transform(fr, self.s)
                sc = t["sc"]
                e0 = d["ext0"]
                fr.extent = [e0[0] - dx / sc, e0[1] + dy / sc, e0[2] - dx / sc, e0[3] + dy / sc]
                if self._pan_preview is not None and self._pan_preview.get("id") == d["id"]:
                    self._pan_preview["shift"] = QPointF(dx, dy)
        self.update()

    def mouseReleaseEvent(self, ev):
        if self.drag is None:
            return
        d = self.drag
        self.drag = None
        self._pan_preview = None
        self._resize_preview = None
        self._snap_guides = {"v": None, "h": None}
        self.setCursor(Qt.ArrowCursor)
        if self._mutated:
            self.win.on_canvas_mutated(refresh_props=(d["kind"] != "frame_pan" or True))
        self.update()
        self._mutated = False
        self._pending_checkpoint = False

    def wheelEvent(self, ev):
        if self.project is None:
            ev.ignore(); return
        pos = ev.position()
        dy = ev.angleDelta().y()
        if dy == 0:
            ev.ignore(); return
        if ev.modifiers() & Qt.ControlModifier:
            self._zoom_preview = None
            self._wheel_render_timer.stop()
            self.zoom_view(1.15 ** (dy / 120.0), pos)
            ev.accept(); return
        if self._view_zoom_preview is not None:
            self._view_zoom_preview = None
            self._view_zoom_timer.stop()
        frame = None
        for fr in reversed(self.project.frames):
            if self._frame_widget_rect(fr).contains(pos):
                frame = fr; break
        if frame is None:
            self.zoom_view(1.15 ** (dy / 120.0), pos)
            ev.accept(); return
        if self._zoom_preview is None or self._zoom_preview.get("id") != frame.id:
            self._zoom_preview = {"id": frame.id,
                                  "image": self._get_frame_image(frame, self.s, self._scene_signature(self.project)),
                                  "old_extent": list(frame.extent)}
        now = time.monotonic()
        if now - self._last_wheel > 0.65:
            self.win.checkpoint()
        self._last_wheel = now
        t = self.renderer.frame_transform(frame, self.s)
        mx, my = self.renderer.px_to_map(frame, self.s, pos.x() - self.origin.x(), pos.y() - self.origin.y(), t)
        f = 0.85 ** (dy / 120.0)
        xmin, ymin, xmax, ymax = frame.extent
        frame.extent = [mx + (xmin - mx) * f, my + (ymin - my) * f, mx + (xmax - mx) * f, my + (ymax - my) * f]
        self.win.mark_dirty(commit=False)
        self._commit_timer.start(650)
        self._wheel_render_timer.start(220)
        self.update()
        ev.accept()

    def _commit_wheel(self):
        """A burst of wheel zooms is recorded as a single undo step."""
        if self.project is not None:
            try:
                self.win.commit()
            except Exception:
                pass

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.select(None)
            return
        if ev.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.sel is not None and self.project is not None:
            kind, oid = self.sel
            if kind == "element":
                self.win.delete_element(oid)
                return
            if kind == "frame":
                self.win.delete_frame(oid)
                return
        # Keyboard nudging: furniture and whole map frames can be positioned precisely
        if self.project is not None and self.sel is not None and ev.key() in (
                Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = 1.0 if (ev.modifiers() & Qt.ShiftModifier) else 0.2
            dx = -step if ev.key() == Qt.Key_Left else (step if ev.key() == Qt.Key_Right else 0.0)
            dy = -step if ev.key() == Qt.Key_Up else (step if ev.key() == Qt.Key_Down else 0.0)
            kind, oid = self.sel
            if kind == "element":
                obj = self.project.element(oid)
                if obj is not None:
                    self.win.checkpoint()
                    obj.x += dx; obj.y += dy
                    self.win.mark_dirty(); self.update(); self.win._build_props()
                    return
            elif kind == "frame":
                obj = self.project.frame(oid)
                if obj is not None:
                    self.win.checkpoint()
                    obj.x += dx; obj.y += dy
                    self.win.mark_dirty(); self.update(); self.win._build_props()
                    return
        super().keyPressEvent(ev)
