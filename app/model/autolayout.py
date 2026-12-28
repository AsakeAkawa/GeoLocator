"""Rule-based automatic location-map layout.

Input: a search entry from DataStore. Output: a fully editable Project with a main frame,
nested context insets, base layers, locator highlights and map furniture.
"""
from __future__ import annotations

import math

import numpy as np
from shapely.geometry import mapping
from shapely.ops import unary_union

from app.geo.crs import (
    CHINA_ALBERS, WGS84, extent_aspect, fit_extent_aspect, recommend_crs, transform_geom, transformer,
)
from app.geo.datastore import DataStore, Feature
from app.model.project import (
    DEFAULT_LABEL, DEFAULT_STYLE, Element, Layer, MapFrame, Project,
)

WORLD_CRS = "EPSG:8857"
CHINA_KEYS = ("china_admin1", "china_admin2", "china_admin3")
WORLD_INSET_NAME = "世界"


def _fc(items):
    """items: list of (shapely geom, props) -> GeoJSON FeatureCollection dict."""
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": props or {}, "geometry": mapping(g)} for g, props in items
    ]}


def _style(**kw):
    s = dict(DEFAULT_STYLE)
    s.update(kw)
    return s


def _label(**kw):
    s = dict(DEFAULT_LABEL)
    s.update(kw)
    return s


class AutoLayout:
    def __init__(self, store: DataStore):
        self.store = store
        self._china_union = None
        self._world_ll_bounds = None
        self._a3_map = None

    # -------------------------------------------------------------- geometry caches
    @property
    def china_union(self):
        if self._china_union is None:
            feats = self.store.get_layer("china_admin1")
            self._china_union = unary_union([f.geom for f in feats])
        return self._china_union

    @property
    def a3_map(self):
        if self._a3_map is None:
            m = {}
            for f in self.store.get_layer("world_countries"):
                a3 = f.props.get("adm0_a3")
                if a3 and a3 not in m:
                    m[a3] = f
            self._a3_map = m
        return self._a3_map

    @property
    def world_ll_bounds(self):
        if self._world_ll_bounds is None:
            xs0, ys0, xs1, ys1 = 180.0, 90.0, -180.0, -90.0
            for f in self.store.get_layer("world_countries"):
                if f.props.get("adm0_a3") == "ATA":
                    continue
                b = f.geom.bounds
                xs0, ys0, xs1, ys1 = min(xs0, b[0]), min(ys0, b[1]), max(xs1, b[2]), max(ys1, b[3])
            self._world_ll_bounds = (xs0, ys0, xs1, ys1)
        return self._world_ll_bounds

    def world_extent(self, crs=WORLD_CRS):
        lon0, lat0, lon1, lat1 = self.world_ll_bounds
        tr = transformer(WGS84, crs)
        lons = np.linspace(lon0, lon1, 81)
        lats = np.linspace(lat0, lat1, 41)
        xx, yy = np.meshgrid(lons, lats)
        x, y = tr.transform(xx.ravel(), yy.ravel())
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        ok = np.isfinite(x) & np.isfinite(y)
        x0, x1 = float(x[ok].min()), float(x[ok].max())
        y0, y1 = float(y[ok].min()), float(y[ok].max())
        px = (x1 - x0) * 0.004
        py = (y1 - y0) * 0.004
        return [x0 - px, y0 - py, x1 + px, y1 + py]

    def core_country_geom(self, geom, max_dist_km: float = 2500.0):
        """Drop far-flung outlying polygons of a country for framing/projection purposes.

        Natural Earth bundles e.g. metropolitan France with French Guiana and Norway with
        Bouvet Island. Framing the whole bundle produces unusable slivers. Keep the largest
        polygon plus parts within max_dist_km of it (measured in an equal-area world CRS).
        """
        if geom is None or geom.geom_type != "MultiPolygon":
            return geom
        parts = [g for g in geom.geoms if g.geom_type == "Polygon" and not g.is_empty]
        if len(parts) <= 1:
            return geom
        try:
            from shapely.geometry import MultiPolygon
            proj = transform_geom(geom, WGS84, WORLD_CRS)
            pparts = list(proj.geoms) if proj.geom_type == "MultiPolygon" else [proj]
            if len(pparts) != len(parts):
                return geom
            order = sorted(range(len(parts)), key=lambda i: -pparts[i].area)
            main = pparts[order[0]]
            sel = [order[0]]
            for i in order[1:]:
                try:
                    if main.distance(pparts[i]) <= max_dist_km * 1000.0:
                        sel.append(i)
                except Exception:
                    pass
            if len(sel) == len(parts):
                return geom
            sel.sort()
            return MultiPolygon([parts[i] for i in sel])
        except Exception:
            return geom

    def padded_extent(self, geom_ll, crs, pad_ratio):
        g = transform_geom(geom_ll, WGS84, crs)
        b = g.bounds
        dx, dy = b[2] - b[0], b[3] - b[1]
        p = max(dx, dy) * pad_ratio
        # At very high latitudes a generous padding on a wide conic projection can
        # cross the projection's valid domain (past the pole). Shrink padding until
        # the rectangle stays invertible.
        try:
            inv = transformer(crs, WGS84)
            for k in (1.0, 0.6, 0.3, 0.1, 0.0):
                ext = [b[0] - p * k, b[1] - p * k, b[2] + p * k, b[3] + p * k]
                xs = np.linspace(ext[0], ext[2], 3)
                ys = np.linspace(ext[1], ext[3], 3)
                xx, yy = np.meshgrid(xs, ys)
                lon, lat = inv.transform(xx.ravel(), yy.ravel())
                lon = np.asarray(lon, dtype=float); lat = np.asarray(lat, dtype=float)
                if np.isfinite(lon).all() and np.isfinite(lat).all() and np.abs(lat).max() < 89.0:
                    return ext
        except Exception:
            pass
        return [b[0] - p, b[1] - p, b[2] + p, b[3] + p]

    # -------------------------------------------------------------- base layers
    def base_layers(self):
        return [
            Layer(id="base_countries", name="国家（陆地底色）", source="world_countries", kind="area", builtin=True,
                  style=_style(fill="#ffffff", fill_opacity=1.0, stroke="#8e887a", stroke_width=0.45),
                  label=_label(field="name_zh", size=6.4, main_only=True), legend=True, legend_label="国界"),
            Layer(id="terrain_world", name="地形分层设色（世界）", source="raster:world", kind="raster", builtin=True,
                  style={"opacity": 1.0}, label=_label(enabled=False), legend=False, legend_label="地形"),
            Layer(id="terrain_china", name="地形分层设色（中国精细）", source="raster:china", kind="raster", builtin=True,
                  style={"opacity": 1.0}, label=_label(enabled=False), legend=False, legend_label="地形"),
            Layer(id="world_lakes", name="湖泊", source="world_lakes", kind="area", builtin=True,
                  style=_style(fill="#c5dce9", stroke="#9dbfd4", stroke_width=0.25),
                  label=_label(field="name_zh", size=5.8), legend=True, legend_label="湖泊"),
            Layer(id="world_rivers", name="河流", source="world_rivers", kind="line", builtin=True,
                  style=_style(fill="none", stroke="#8eb8d0", stroke_width=0.45),
                  label=_label(field="name", size=5.8), legend=True, legend_label="河流"),
            Layer(id="world_admin1", name="一级行政区界（世界）", source="world_admin1", kind="area", builtin=True,
                  style=_style(fill="none", stroke="#a59f92", stroke_width=0.35),
                  label=_label(field="name_zh", size=6.0, main_only=True), legend=True, legend_label="一级行政区界"),
            Layer(id="world_places", name="主要城市", source="world_places", kind="point", builtin=True,
                  style=_style(fill="#555555", stroke="#ffffff", stroke_width=0.3, symbol="circle", symbol_size=2.6),
                  label=_label(field="name", size=5.8), legend=True, legend_label="主要城市"),
            Layer(id="cn_prov", name="省级行政区", source="china_admin1", kind="area", builtin=True,
                  style=_style(fill="none", stroke="#8e887a", stroke_width=0.55),
                  label=_label(enabled=True, field="name", size=6.3, main_only=True), legend=True, legend_label="省级界"),
            Layer(id="cn_city", name="地级行政区", source="china_admin2", kind="area", builtin=True,
                  style=_style(fill="none", stroke="#aba597", stroke_width=0.36),
                  label=_label(field="name", size=5.9, main_only=True), legend=True, legend_label="地级界"),
            Layer(id="cn_county", name="县级行政区", source="china_admin3", kind="area", builtin=True,
                  style=_style(fill="none", stroke="#c6c0b3", stroke_width=0.27),
                  label=_label(field="name", size=5.4, main_only=True), legend=True, legend_label="县级界",
                  clip_to="study_area"),
            Layer(id="cn_lakes", name="湖泊与水库（OSM 详细）", source="china_lakes_osm", kind="area", builtin=True,
                  style=_style(fill="#a9cfe2", fill_opacity=0.90, stroke="#6b9cb4", stroke_width=0.22),
                  label=_label(enabled=False, field="name", size=5.2), legend=True, legend_label="湖泊/水库"),
            Layer(id="cn_rivers", name="河流（OSM 详细）", source="china_rivers_osm", kind="line", builtin=True,
                  style=_style(fill="none", stroke="#5f9fbd", stroke_width=0.38),
                  label=_label(enabled=False, field="name", size=5.2), legend=True, legend_label="河流"),
            Layer(id="cn_lakes_major", name="湖泊与水库（主要）", source="china_lakes_major_osm", kind="area", builtin=True,
                  style=_style(fill="#a9cfe2", fill_opacity=0.90, stroke="#6b9cb4", stroke_width=0.26),
                  label=_label(enabled=False, field="name", size=5.2), legend=True, legend_label="湖泊/水库"),
            Layer(id="cn_rivers_major", name="河流（主要）", source="china_rivers_major_osm", kind="line", builtin=True,
                  style=_style(fill="none", stroke="#5f9fbd", stroke_width=0.42, min_length_km=10.0),
                  label=_label(enabled=False, field="name", size=5.2), legend=True, legend_label="河流"),
            Layer(id="cn_southsea", name="南海诸岛", source="china_south_sea", kind="area", builtin=True,
                  style=_style(fill="#5f6b70", fill_opacity=0.9, stroke="#5f6b70", stroke_width=0.3),
                  label=_label(enabled=False), legend=False, legend_label="南海诸岛"),
        ]

    # -------------------------------------------------------------- main entry
    def build(self, entry: dict, page_w: float = 180.0, page_h: float = 140.0) -> Project:
        p = Project(page_w=page_w, page_h=page_h)
        p.meta["source_query"] = entry.get("name_zh") or entry.get("name")
        layers = {l.id: l for l in self.base_layers()}
        p.layers = list(layers.values())

        layer = entry.get("layer")
        feat = self.store.entry_feature(entry)
        if feat is None and layer != "__world__":
            raise ValueError("找不到该研究区要素")

        # -------- figure out the case and chain
        ctx = {"case": None, "target": feat, "prov": None, "city": None, "country": None}
        title = ""
        if layer == "__world__":
            ctx["case"] = "world"; title = "世界地图"
        elif layer == "world_countries":
            a3 = feat.props.get("adm0_a3")
            ctx["case"] = "china_country" if a3 == "CHN" else "country"
            ctx["country"] = feat
            title = "中国" if a3 == "CHN" else (feat.props.get("name_zh") or feat.props.get("name") or entry.get("name"))
        elif layer == "world_admin1":
            ctx["case"] = "admin1"
            cid = feat.props.get("country_id")
            country = None
            for f in self.store.get_layer("world_countries"):
                if f.props.get("id") == cid:
                    country = f; break
            if country is None:
                country = self.a3_map.get(feat.props.get("adm0_a3"))
            ctx["country"] = country
            title = feat.props.get("name_zh") or feat.props.get("name") or entry.get("name")
        elif layer in CHINA_KEYS:
            ctx["case"] = {"china_admin1": "province", "china_admin2": "city", "china_admin3": "district"}[layer]
            title = feat.props.get("name") or entry.get("name")
            by = {}
            for key in CHINA_KEYS:
                for i, f in enumerate(self.store.get_layer(key)):
                    by[str(f.props.get("adcode"))] = (key, i, f)
            if ctx["case"] == "city":
                pa = str(feat.props.get("parent_adcode"))
                if pa in by:
                    ctx["prov"] = by[pa][2]
            elif ctx["case"] == "district":
                pa = str(feat.props.get("parent_adcode"))
                if pa in by:
                    pk, pi, pf = by[pa]
                    if pk == "china_admin2":
                        ctx["city"] = pf
                        pp = str(pf.props.get("parent_adcode"))
                        if pp in by:
                            ctx["prov"] = by[pp][2]
                    elif pk == "china_admin1":
                        ctx["prov"] = pf
            if ctx["case"] == "province":
                ctx["prov"] = feat
            ctx["country"] = self.a3_map.get("CHN")
        else:
            raise ValueError(f"不支持的要素类型: {layer}")

        case = ctx["case"]
        is_china = case in ("china_country", "province", "city", "district")

        # -------- target geometry used for extents & study-area highlight
        if case == "china_country":
            target_geom = self.china_union
        elif case == "country":
            # ignore far-flung overseas territories when framing / highlighting a country
            target_geom = self.core_country_geom(feat.geom)
        else:
            target_geom = feat.geom if feat is not None else None

        # -------- choose CRS, inset definitions and layer lists
        insets = []
        main_crs = WORLD_CRS
        main_extent = None
        main_ids = []

        def make_inset(name, context_geom, locator_geom, ids, crs=None, pad=0.02, is_world=False, world_crs=WORLD_CRS):
            if is_world:
                ext = self.world_extent(world_crs); use_crs = world_crs
            else:
                b = context_geom.bounds
                if crs is None:
                    c = context_geom.centroid
                    cands = recommend_crs(b, (c.x, c.y), is_china=is_china and (name != WORLD_INSET_NAME))
                    use_crs = cands[0]["crs"]
                else:
                    use_crs = crs
                ext = self.padded_extent(context_geom, use_crs, pad)
            ids = list(ids)
            loc_id = None
            if locator_geom is not None:
                loc_id = f"loc_{len(insets) + 1}"
                lids = [i for i in ids if i != "LOC"]
                styles = _style(fill="none", fill_opacity=0.0, stroke="#d6402a", stroke_width=1.15)
                p.layers.append(Layer(id=loc_id, name=f"定位框 · {name}", source="inline", kind="area",
                                      geom=_fc([(locator_geom, {"name": name})]), style=styles,
                                      label=_label(enabled=False), legend=False, legend_label="定位框"))
                ids = [loc_id if i == "LOC" else i for i in ids]
            else:
                ids = [i for i in ids if i != "LOC"]
            insets.append({"name": name, "crs": use_crs, "extent": ext, "layer_ids": ids})

        if case in ("district", "city", "province"):
            prov = ctx.get("prov")
            if case == "province":
                prov = feat
            if prov is None:
                raise ValueError("缺少上级行政区信息，无法生成区位小图")
            # main extent in recommended CRS
            c = target_geom.centroid
            cands = recommend_crs(target_geom.bounds, (c.x, c.y), is_china=True)
            main_crs = cands[0]["crs"]
            pad = {"district": 0.10, "city": 0.12, "province": 0.08}[case]
            main_extent = self.padded_extent(target_geom, main_crs, pad)
            layers["base_countries"].label["enabled"] = False
            layers["cn_prov"].label["enabled"] = True
            layers["cn_city"].label["enabled"] = case in ("district", "city")
            layers["cn_county"].label["enabled"] = False

            if case in ("district", "city"):
                if case == "district":
                    water_ids = ["cn_lakes", "cn_rivers"]
                else:
                    # city-scale maps use detailed lakes (small reservoirs matter) but only main river lines
                    water_ids = ["cn_lakes", "cn_rivers_major"]
                main_ids = ["base_countries", "terrain_china"] + water_ids + ["cn_prov", "cn_city",
                                                                            "cn_county", "study_area"]
                make_inset(prov.props.get("name", "省域"), prov.geom, ctx.get("city").geom if ctx.get("city") is not None else target_geom,
                           ["base_countries", "terrain_china", "cn_prov", "cn_city", "study_area", "LOC"], pad=0.025)
                make_inset("中国", self.china_union, prov.geom,
                           ["base_countries", "terrain_china", "cn_prov", "cn_southsea", "study_area", "LOC"],
                           crs=CHINA_ALBERS, pad=0.012)
            else:  # province main
                main_ids = ["base_countries", "terrain_china", "cn_lakes_major", "cn_rivers_major", "cn_prov", "cn_city",
                            "study_area"]
                make_inset("中国", self.china_union, None,
                           ["base_countries", "terrain_china", "cn_prov", "cn_southsea", "study_area"],
                           crs=CHINA_ALBERS, pad=0.012)
                make_inset(WORLD_INSET_NAME, None, self.china_union,
                           ["base_countries", "terrain_world", "LOC"], pad=0, is_world=True)
        elif case == "china_country":
            c = self.china_union.centroid
            cands = recommend_crs(self.china_union.bounds, (c.x, c.y), is_china=True)
            main_crs = cands[0]["crs"]
            main_extent = self.padded_extent(self.china_union, main_crs, 0.02)
            layers["base_countries"].label["enabled"] = False
            layers["cn_prov"].label["enabled"] = True
            main_ids = ["base_countries", "terrain_china", "world_lakes", "world_rivers", "cn_prov",
                        "cn_southsea", "study_area"]
            make_inset(WORLD_INSET_NAME, None, None, ["base_countries", "terrain_world", "study_area"],
                       pad=0, is_world=True)
        elif case == "country":
            c = target_geom.centroid
            cands = recommend_crs(target_geom.bounds, (c.x, c.y), is_china=False)
            main_crs = cands[0]["crs"]
            main_extent = self.padded_extent(target_geom, main_crs, 0.05)
            layers["base_countries"].label["enabled"] = True
            layers["world_admin1"].label["enabled"] = True
            main_ids = ["base_countries", "terrain_world", "world_lakes", "world_rivers", "world_admin1", "study_area"]
            make_inset(WORLD_INSET_NAME, None, None, ["base_countries", "terrain_world", "study_area"],
                       pad=0, is_world=True)
        elif case == "admin1":
            country = ctx.get("country")
            c = target_geom.centroid
            cands = recommend_crs(target_geom.bounds, (c.x, c.y), is_china=False)
            main_crs = cands[0]["crs"]
            main_extent = self.padded_extent(target_geom, main_crs, 0.09)
            layers["base_countries"].label["enabled"] = False
            layers["world_admin1"].label["enabled"] = True
            main_ids = ["base_countries", "terrain_world", "world_lakes", "world_rivers", "world_admin1", "study_area"]
            if country is not None:
                cc = country.geom.centroid
                cname = country.props.get("name_zh") or country.props.get("name") or "国家"
                make_inset(cname, country.geom, target_geom,
                           ["base_countries", "terrain_world", "world_admin1", "study_area", "LOC"], pad=0.03)
                make_inset(WORLD_INSET_NAME, None, country.geom,
                           ["base_countries", "terrain_world", "LOC"], pad=0, is_world=True)
        elif case == "world":
            main_crs = WORLD_CRS
            main_extent = self.world_extent(WORLD_CRS)
            layers["base_countries"].label["enabled"] = True
            main_ids = ["base_countries", "terrain_world", "world_lakes", "world_rivers"]

        # -------- dynamic study-area layer
        if case != "world":
            # study area is boundary-only: no fill, so DEM hypsometric colours read through cleanly
            st = _style(fill="none", fill_opacity=0.0, stroke="#c43d1c", stroke_opacity=1.0, stroke_width=1.3)
            nm = title if case != "china_country" else "中国"
            # The target name is already drawn by its own administrative layer for
            # city/province/admin1/country targets; avoid a duplicate label there.
            target_label = case in ("district", "china_country")
            p.layers.append(Layer(id="study_area", name="研究区", source="inline", kind="area",
                                  geom=_fc([(target_geom, {"name": nm})]), style=st,
                                  label=_label(enabled=target_label, field="name", size=8.0, bold=True,
                                               main_only=True, color="#7a2a12"),
                                  legend=True, legend_label="研究区"))
        # dynamic layers must be appended AFTER base layers (order in p.layers matters)
        # Locator layers were appended while make_inset ran; keep them at the end.
        if case != "world":
            # ensure study_area sits before locator layers in draw order
            sa = p.layer("study_area")
            p.layers.remove(sa)
            first_loc = next((i for i, l in enumerate(p.layers) if l.id.startswith("loc_")), len(p.layers))
            p.layers.insert(first_loc, sa)

        # -------- page layout
        M = 4.0; TITLE_H = 9.0; FOOTER_H = 7.0; GAP = 3.0; COL_W = 36.0; IGAP = 2.0
        top = M + TITLE_H
        bottom = page_h - M - FOOTER_H
        avail_h = bottom - top
        if insets:
            m_area_w = page_w - 2 * M - COL_W - GAP
            mw, mh = fit_extent_aspect(main_extent, m_area_w, avail_h)
            mx = M + (m_area_w - mw) / 2.0
            my = top + (avail_h - mh) / 2.0
            frames = [MapFrame(id="main", name="主图", x=mx, y=my, w=mw, h=mh, crs=main_crs, extent=main_extent,
                               layer_ids=main_ids, graticule=True, role="main")]
            n = len(insets)
            slot_h = (avail_h - IGAP * (n - 1)) / n
            col_x = page_w - M - COL_W
            for i, ins in enumerate(insets):
                sy = top + i * (slot_h + IGAP)
                iw, ih = fit_extent_aspect(ins["extent"], COL_W, slot_h)
                ix = col_x + (COL_W - iw) / 2.0
                iy = sy + (slot_h - ih) / 2.0
                frames.append(MapFrame(id=f"inset_{i + 1}", name=ins["name"], x=ix, y=iy, w=iw, h=ih,
                                       crs=ins["crs"], extent=ins["extent"], layer_ids=ins["layer_ids"],
                                       graticule=False, role="inset"))
        else:
            mw, mh = fit_extent_aspect(main_extent, page_w - 2 * M, avail_h)
            mx = (page_w - mw) / 2.0
            my = top + (avail_h - mh) / 2.0
            frames = [MapFrame(id="main", name="主图", x=mx, y=my, w=mw, h=mh, crs=main_crs, extent=main_extent,
                               layer_ids=main_ids, graticule=True, role="main")]
        p.frames = frames
        main = frames[0]

        # -------- furniture elements
        p.elements.append(Element(id="el_title", type="text", role="title", x=M + 0.8, y=M - 0.8,
                                  text=title + "区位图" if case != "world" else "世界地图",
                                  font_size=13.0, font_family="Microsoft YaHei", bold=True, color="#1f2a2e"))
        # inset captions sit just above each inset frame (outside the map face)
        for i, fr in enumerate(frames[1:], start=1):
            p.elements.append(Element(id=f"el_cap_{i}", type="text", role="caption", x=fr.x + 0.3, y=fr.y - 3.55,
                                      text=fr.name, font_size=6.8, font_family="Microsoft YaHei", bold=True,
                                      color="#30373a", style={"halo": False}))
        # legend
        items_n = 0
        for lid in main.layer_ids:
            l = p.layer(lid)
            if l and l.legend and l.legend_label:
                items_n += 1
        if items_n:
            lh = 1.6 + items_n * 3.45
            p.elements.append(Element(id="el_legend", type="legend", role="legend", x=main.x + 2.4,
                                      y=main.y + main.h - 2.2 - lh, font_size=6.2, font_family="SimSun",
                                      frame_id=main.id, text=""))
        p.elements.append(Element(id="el_scalebar", type="scalebar", role="scalebar",
                                  x=main.x + main.w - 42.0, y=main.y + main.h - 8.2,
                                  font_size=6.0, font_family="SimSun", frame_id=main.id))
        p.elements.append(Element(id="el_north", type="north", role="north",
                                  x=main.x + main.w - 12.0, y=main.y + 2.4,
                                  font_size=7.0, font_family="Times New Roman", frame_id=main.id,
                                  style={"size": 8.5}))
        src = ("数据来源：阿里云 DataV（中国行政区划）；Natural Earth（世界）；Mapzen / AWS Terrain Tiles（DEM）；"
               "© OpenStreetMap contributors（水系，ODbL）　　审图号：__________")
        p.elements.append(Element(id="el_source", type="text", role="source", x=M + 0.8, y=page_h - M - 4.1,
                                  text=src, font_size=5.3, font_family="SimSun", color="#4c4c4c"))
        p.meta["title"] = title
        p.meta["case"] = case
        # normalise every layer exactly like Project.from_dict() will after an undo/load
        for _l in p.layers:
            _l.fix()
        return p


def build_project(store: DataStore, entry: dict, page_w: float = 180.0, page_h: float = 140.0) -> Project:
    return AutoLayout(store).build(entry, page_w=page_w, page_h=page_h)
