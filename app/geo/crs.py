"""Projection helpers: rule-based recommendation, geometry reprojection, extent tools."""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import shapely
from pyproj import CRS, Transformer

WGS84 = "EPSG:4326"

CHINA_ALBERS = (
    "+proj=aea +lat_0=0 +lon_0=105 +lat_1=25 +lat_2=47 "
    "+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
)


@lru_cache(maxsize=64)
def transformer(src: str, dst: str) -> Transformer:
    return Transformer.from_crs(src, dst, always_xy=True)


def crs_name(crs_str: str) -> str:
    try:
        c = CRS.from_user_input(crs_str)
        nm = (c.name or "").strip()
    except Exception:
        return crs_str
    if nm and nm.lower() not in ("unknown", "unnamed", "unknown cs"):
        return nm
    import re
    low = str(crs_str).lower()

    def _p(key):
        m = re.search(r"\+" + key + r"=([^\s]+)", low)
        return m.group(1) if m else None

    if "tmerc" in low:
        lon0 = _p("lon_0")
        return f"横轴墨卡托 / 高斯-克吕格（中央经线 {lon0}°）" if lon0 else "横轴墨卡托 / 高斯-克吕格"
    if "lcc" in low:
        return f"兰伯特等角圆锥（中央经线 {_p('lon_0')}°）" if _p("lon_0") else "兰伯特等角圆锥"
    if "aea" in low:
        return f"Albers 等积圆锥（中央经线 {_p('lon_0')}°）" if _p("lon_0") else "Albers 等积圆锥"
    if "robin" in low:
        return "Robinson 罗宾森世界投影"
    if "eqearth" in low:
        return "Equal Earth 等积世界投影"
    return "自定义投影"


def crs_is_geographic(crs_str: str) -> bool:
    try:
        return bool(CRS.from_user_input(crs_str).is_geographic)
    except Exception:
        return False


def unit_to_meters(crs_str: str) -> float:
    """Meters per CRS horizontal unit; None for geographic."""
    try:
        c = CRS.from_user_input(crs_str)
        if c.is_geographic:
            return None
        f = c.axis_info[0].unit_conversion_factor
        return float(f) if f else 1.0
    except Exception:
        return 1.0


def transform_geom(geom, src: str, dst: str):
    """Reproject a shapely geometry using vectorised coordinate transform."""
    if geom is None or geom.is_empty:
        return geom
    if src == dst:
        return geom
    tr = transformer(src, dst)

    def _fn(coords):
        x, y = tr.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])

    try:
        return shapely.transform(geom, _fn, include_z=False)
    except Exception:
        from shapely.ops import transform as shp_transform
        return shp_transform(tr.transform, geom)


def _clean_latlat(bounds):
    return bounds


def recommend_crs(bounds, centroid=None, is_china: bool = False, is_world: bool = False):
    """Return an ordered list of candidate projections.

    Each candidate: {"label", "crs", "note"}. bounds are lon/lat degrees.
    """
    if is_world:
        return [
            {"label": "Equal Earth（世界等积）", "crs": "EPSG:8857",
             "note": "世界全图首选：保持面积比例，视觉自然。"},
            {"label": "Robinson（罗宾森）", "crs": "+proj=robin +lon_0=0 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs",
             "note": "经典世界地图外观，面积略有变形。"},
            {"label": "WGS84 经纬度", "crs": WGS84, "note": "仅适合作为定位参考，高纬面积变形很大。"},
        ]

    lon_min, lat_min, lon_max, lat_max = [float(v) for v in bounds]
    sw = lon_max - lon_min
    sh = lat_max - lat_min
    cx = (lon_min + lon_max) / 2.0
    cy = (lat_min + lat_max) / 2.0
    if centroid is not None:
        cx = float(centroid[0]) if abs(float(centroid[0])) <= 180 else cx
        cy = float(centroid[1])
    cands = []

    def lcc(lon0):
        lat0 = (lat_min + lat_max) / 2.0
        l1 = lat_min + sh / 6.0
        l2 = lat_max - sh / 6.0
        if l2 - l1 < 0.1:
            l1, l2 = lat0 - 0.5, lat0 + 0.5
        return (f"+proj=lcc +lat_0={lat0:.5f} +lat_1={l1:.5f} +lat_2={l2:.5f} +lon_0={lon0:.5f} "
                "+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")

    def aea(lon0):
        lat0 = (lat_min + lat_max) / 2.0
        l1 = lat_min + sh / 6.0
        l2 = lat_max - sh / 6.0
        if l2 - l1 < 0.1:
            l1, l2 = lat0 - 0.5, lat0 + 0.5
        return (f"+proj=aea +lat_0={lat0:.5f} +lat_1={l1:.5f} +lat_2={l2:.5f} +lon_0={lon0:.5f} "
                "+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")

    # China-wide view
    if is_china and (sw > 16.0 or sh > 16.0) and sw <= 90:
        cands.append({"label": "中国 Albers 等积圆锥（105°E）", "crs": CHINA_ALBERS,
                      "note": "全国/跨省大范围的标准选择：以 105°E 为中央经线，双标准纬线 25°N、47°N，面积不变形。"})
        cands.append({"label": "区域 Lambert 等角圆锥（按范围定制）", "crs": lcc(cx),
                      "note": "等角投影，局部形状准确，适合形状分析的地图。"})
        cands.append({"label": "Equal Earth（等积世界投影）", "crs": "EPSG:8857",
                      "note": "若研究区横跨多个大区，可考虑用全球等积投影作背景。"})
        return cands

    # Very wide or antimeridian-ambiguous geometries (e.g. Russia, USA with Aleutians)
    if sw > 100:
        lon0 = cx
        if centroid is not None and not (lon_min <= float(centroid[0]) <= lon_max):
            lon0 = 0.0
        cands.append({"label": "Equal Earth（等积世界投影）", "crs": "EPSG:8857",
                      "note": "研究区跨越很大经度范围（可能跨日期变更线）：用全球等积投影可避免区域圆锥的跨缝与高纬裁剪问题。"})
        cands.append({"label": "区域 Albers 等积圆锥（大范围）", "crs": aea(lon0),
                      "note": "以区域中心为中央经线的等积圆锥；若研究区不离极区太近、不跨日期变更线，可用它获得更贴合区域的形状。"})
        cands.append({"label": "区域 Lambert 等角圆锥（大范围）", "crs": lcc(lon0),
                      "note": "同样为大范围定制；更重视形状保真时使用。"})
        return cands

    # Local (city / county scale)
    if sw <= 3.0 and sh <= 3.0:
        utm_zone = int((cx + 180.0) // 6.0) + 1
        utm_zone = max(1, min(60, utm_zone))
        if is_china:
            cm = 3.0 * round(cx / 3.0)
            gk = (f"+proj=tmerc +lat_0=0 +lon_0={cm:.1f} +k=1 +x_0=500000 +y_0=0 "
                  "+ellps=GRS80 +towgs84=0,0,0 +units=m +no_defs")
            cands.append({"label": f"CGCS2000 高斯-克吕格 3°带（中央经线 {cm:g}°E）", "crs": gk,
                          "note": "中国小范围研究区的常用选择：局部长度与形状变形极小，比例尺准确。"})
            cands.append({"label": f"UTM {utm_zone} 带（WGS84）", "crs": f"EPSG:{32600 + utm_zone}",
                          "note": "国际通用的小范围投影，便于与英文期刊/国际数据对接。"})
        else:
            cands.append({"label": f"UTM {utm_zone} 带（WGS84）", "crs": f"EPSG:{32600 + utm_zone}",
                          "note": "小范围研究区的通用选择：中央经线接近研究区中心，局部长度与形状变形极小。"})
            cands.append({"label": "区域 Lambert 等角圆锥（按范围定制）", "crs": lcc(cx),
                          "note": "等角投影，形状保真，适合东西向延伸的小区域。"})
        cands.append({"label": "区域 Albers 等积圆锥（按范围定制）", "crs": aea(cx),
                      "note": "若之后要按面积着色/统计，可选等积投影。"})
        return cands

    # Regional (province / country scale)
    if is_china:
        cands.append({"label": "区域 Lambert 等角圆锥（按范围定制）", "crs": lcc(cx),
                      "note": "等角投影，保持局部形状，适合省级/区域尺度的区位图。"})
        cands.append({"label": "区域 Albers 等积圆锥（按范围定制）", "crs": aea(cx),
                      "note": "面积不变形，后续做面积统计或分级色彩时更合适。"})
        cands.append({"label": "中国 Albers 等积圆锥（105°E）", "crs": CHINA_ALBERS,
                      "note": "标准中国全图投影；若地图需与全国其他图件保持投影一致可选它。"})
    else:
        cands.append({"label": "区域 Lambert 等角圆锥（按范围定制）", "crs": lcc(cx),
                      "note": "中纬度区域优先：等角投影，形状和局部角度保真。"})
        cands.append({"label": "区域 Albers 等积圆锥（按范围定制）", "crs": aea(cx),
                      "note": "面积不变形，适合做面积表达。"})
        cands.append({"label": "Equal Earth（等积世界投影）", "crs": "EPSG:8857",
                      "note": "如果区域很大或需要与全球图件保持一致，可考虑它。"})
    return cands


def common_crs_options():
    return [
        {"label": "WGS84 经纬度（EPSG:4326）", "crs": WGS84},
        {"label": "Web 墨卡托 EPSG:3857（不推荐出图）", "crs": "EPSG:3857"},
        {"label": "Equal Earth 等积（EPSG:8857）", "crs": "EPSG:8857"},
        {"label": "Robinson 罗宾森世界投影", "crs": "+proj=robin +lon_0=0 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"},
        {"label": "中国 Albers 等积（105°E）", "crs": CHINA_ALBERS},
        {"label": "CGCS2000 经纬度（EPSG:4490）", "crs": "EPSG:4490"},
    ]


def _sample_extent(extent, n=15):
    xmin, ymin, xmax, ymax = extent
    xs = np.linspace(xmin, xmax, n)
    ys = np.linspace(ymin, ymax, n)
    xx, yy = np.meshgrid(xs, ys)
    return xx.ravel(), yy.ravel()


def geo_bbox_of_extent(extent, crs_str: str, pad: float = 0.0):
    """Approximate lon/lat bbox covered by a projected rectangle."""
    try:
        tr = transformer(crs_str, WGS84)
        xs, ys = _sample_extent(extent, 11)
        lon, lat = tr.transform(xs, ys)
        lon = np.asarray(lon, dtype=float)
        lat = np.asarray(lat, dtype=float)
        good = np.isfinite(lon) & np.isfinite(lat)
        if not good.any():
            return None
        lo, hi = float(lon[good].min()), float(lon[good].max())
        la, lb = float(lat[good].min()), float(lat[good].max())
        return (lo - pad, la - pad, hi + pad, lb + pad)
    except Exception:
        return None


def reproject_extent(extent, old_crs: str, new_crs: str, n: int = 25):
    """Approximate the same geographic area's bounding box in a new CRS."""
    try:
        inv = transformer(old_crs, WGS84)
        xs, ys = _sample_extent(extent, n)
        lon, lat = inv.transform(xs, ys)
        fwd = transformer(WGS84, new_crs)
        nx, ny = fwd.transform(np.asarray(lon, dtype=float), np.asarray(lat, dtype=float))
        nx = np.asarray(nx, dtype=float)
        ny = np.asarray(ny, dtype=float)
        good = np.isfinite(nx) & np.isfinite(ny)
        if not good.any():
            return extent
        return [float(nx[good].min()), float(ny[good].min()), float(nx[good].max()), float(ny[good].max())]
    except Exception:
        return extent


def fit_extent_aspect(extent, target_w, target_h):
    """Return frame w,h (mm) whose aspect equals extent's; fit inside target box."""
    bw, bh = float(target_w), float(target_h)
    dx = max(1e-12, extent[2] - extent[0])
    dy = max(1e-12, extent[3] - extent[1])
    aspect = dx / dy
    if bw / bh > aspect:
        h = bh
        w = bh * aspect
    else:
        w = bw
        h = bw / aspect
    return w, h


def extent_aspect(extent):
    dx = max(1e-12, extent[2] - extent[0])
    dy = max(1e-12, extent[3] - extent[1])
    return dx / dy
