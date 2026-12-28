"""Document model: Project / MapFrame / Layer / Element. Plain dicts keep JSON round-trips easy."""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field, fields

DEFAULT_STYLE = {
    "fill": "#f6f2e7", "fill_opacity": 1.0,
    "stroke": "#8b8577", "stroke_opacity": 1.0, "stroke_width": 0.45, "line_style": "solid",
    "symbol": "circle", "symbol_size": 3.0,
}
DEFAULT_LABEL = {
    "enabled": False, "field": "name", "size": 6.5, "family": "SimSun", "bold": False,
    "italic": False, "color": "#333333", "halo": True, "halo_color": "#ffffff", "main_only": False,
}


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:7]}"


@dataclass
class Layer:
    id: str
    name: str
    source: str            # builtin key (world_countries, china_admin1, ...), 'inline', 'raster:world', ...
    kind: str = "area"     # area | line | point | raster
    geom: dict | None = None       # inline GeoJSON FeatureCollection (WGS84) when not builtin
    style: dict = field(default_factory=lambda: dict(DEFAULT_STYLE))
    label: dict = field(default_factory=lambda: dict(DEFAULT_LABEL))
    legend: bool = True
    legend_label: str = ""
    visible: bool = True
    builtin: bool = False
    clip_to: str | None = None     # optional layer id whose geometry clips this layer's features

    def fix(self):
        st = dict(DEFAULT_STYLE)
        st.update(self.style or {})
        self.style = st
        lb = dict(DEFAULT_LABEL)
        lb.update(self.label or {})
        self.label = lb
        if not self.legend_label:
            self.legend_label = self.name


@dataclass
class MapFrame:
    id: str
    name: str
    x: float
    y: float
    w: float
    h: float
    crs: str = "EPSG:4326"
    extent: list = field(default_factory=lambda: [-180.0, -60.0, 180.0, 85.0])
    layer_ids: list = field(default_factory=list)
    graticule: bool = False
    graticule_interval: float = 0.0    # degrees, 0 = automatic
    graticule_color: str = "#646c70"
    graticule_width: float = 0.32      # points
    bg: str = "#eef4f7"
    role: str = "main"                 # main | inset
    show_border: bool = True
    border_color: str = "#3c4144"
    border_width: float = 0.55         # points


@dataclass
class Element:
    id: str
    type: str                          # text | scalebar | north | legend
    role: str = "custom"               # title | source | caption | custom | scalebar | north | legend
    x: float = 0.0
    y: float = 0.0
    text: str = ""
    font_size: float = 9.0
    font_family: str = "SimSun"
    bold: bool = False
    italic: bool = False
    color: str = "#222222"
    scale: float = 1.0                # overall visual scale (drag-resize handles / % field)
    frame_id: str | None = None
    visible: bool = True
    locked: bool = False
    style: dict = field(default_factory=dict)


@dataclass
class Project:
    version: int = 1
    page_w: float = 180.0
    page_h: float = 140.0
    page_bg: str = "#ffffff"
    layers: list = field(default_factory=list)
    frames: list = field(default_factory=list)
    elements: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    # ------------------------------------------------------------------ lookup
    def layer(self, lid):
        for l in self.layers:
            if l.id == lid:
                return l
        return None

    def frame(self, fid):
        for f in self.frames:
            if f.id == fid:
                return f
        return None

    def element(self, eid):
        for e in self.elements:
            if e.id == eid:
                return e
        return None

    def main_frame(self) -> MapFrame | None:
        for f in self.frames:
            if f.role == "main":
                return f
        return self.frames[0] if self.frames else None

    # ------------------------------------------------------------------ serialise
    def to_dict(self):
        return {
            "version": self.version, "page_w": self.page_w, "page_h": self.page_h, "page_bg": self.page_bg,
            "layers": [asdict(l) for l in self.layers],
            "frames": [asdict(f) for f in self.frames],
            "elements": [asdict(e) for e in self.elements],
            "meta": self.meta,
        }

    def to_json(self, indent=1) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, d):
        p = cls(version=d.get("version", 1), page_w=d.get("page_w", 180.0), page_h=d.get("page_h", 140.0),
                page_bg=d.get("page_bg", "#ffffff"), meta=d.get("meta", {}) or {})
        lf = {f.name for f in fields(Layer)}
        for ld in d.get("layers", []):
            l = Layer(**{k: v for k, v in ld.items() if k in lf})
            l.fix()
            # backward-compatible migration for projects saved before the boundary-only/clip defaults
            if l.id == "cn_county" and "clip_to" not in ld:
                l.clip_to = "study_area"
            if l.id == "study_area":
                old_style = ld.get("style") or {}
                if str(old_style.get("fill", "")).lower() == "#e8552f":
                    l.style["fill"] = "none"; l.style["fill_opacity"] = 0.0
                    if float(old_style.get("stroke_width", 0) or 0) < 1.3:
                        l.style["stroke_width"] = 1.3
            p.layers.append(l)
        ff = {f.name for f in fields(MapFrame)}
        for fd in d.get("frames", []):
            p.frames.append(MapFrame(**{k: v for k, v in fd.items() if k in ff}))
        ef = {f.name for f in fields(Element)}
        for ed in d.get("elements", []):
            p.elements.append(Element(**{k: v for k, v in ed.items() if k in ef}))
        return p

    @classmethod
    def from_json(cls, text: str):
        return cls.from_dict(json.loads(text))

    def clone(self) -> "Project":
        return Project.from_json(self.to_json(indent=0))


def elem_short_label(e: Element) -> str:
    if e.type == "scalebar":
        return "比例尺"
    if e.type == "north":
        return "指北针"
    if e.type == "legend":
        return "图例"
    if e.role == "title":
        return "标题"
    if e.role == "source":
        return "数据来源"
    if e.role == "caption":
        return "小图题注"
    return "文本"
