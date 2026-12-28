"""On-demand high-resolution DEM relief for the main map frame.

The bundled DEMs are intentionally small (world z5→4096 px, China z7→6144 px) so the app
starts quickly and stays a reasonable download.  For a city/county-scale main frame that
resolution is far below what the printed map can show, so we fetch the same Terrarium DEM
tiles at a zoom chosen from the frame size (≈300 dpi of the final map), cache them, bake a
local RGBA relief GeoTIFF with exactly the same colour ramp/hillshade as the bundled relief,
and attach it to the main frame's terrain layer (style["hires"]).

Coverage is checked against the frame's geographic bbox at render time; wherever the view
goes outside the cached high-res block the renderer transparently falls back to the bundled
relief.  No network is needed after a block has been downloaded once.
"""
from __future__ import annotations

import json
import math
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import rasterio
import requests
from PIL import Image
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from rasterio.warp import transform_geom
from shapely.geometry import box, shape

from app.geo.crs import geo_bbox_of_extent

# Resources (bundled relief, Natural Earth borders) come from the PyInstaller bundle when
# frozen; newly downloaded hi-res blocks are user-writable and persist in %LOCALAPPDATA%.
FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"
if FROZEN:
    _cache_base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or Path.home())
    CACHE_ROOT = _cache_base / "GeoLocator" / "cache"
else:
    CACHE_ROOT = DATA
TILES_DIR = CACHE_ROOT / "hires_tiles"
OUT_DIR = CACHE_ROOT / "hires"
URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
HALF = 20037508.342789244
MAX_ZOOM = 13
TILE_BUDGET = 180
TARGET_DPI = 300


def existing_hires_file(hid):
    """Return an already available hi-res block from the user cache or bundled examples."""
    for base in (OUT_DIR, DATA / "hires"):
        p = base / f"{hid}.tif"
        try:
            if p.exists() and p.stat().st_size > 1000:
                return p
        except OSError:
            pass
    return None

# keep in sync with tools/build_terrain.py (the bundled palette)
HYPSOMETRIC_STOPS = [
    (0, "#a9cda4"), (200, "#c1d9ae"), (500, "#d9e3b0"), (800, "#ebe4a9"),
    (1100, "#efd89c"), (1500, "#e7c18d"), (1900, "#daa982"), (2400, "#cb9479"),
    (2900, "#be8575"), (3400, "#b27e7b"), (3900, "#a68288"), (4400, "#b19ba0"),
    (4900, "#c2b5b7"), (5400, "#d7cfcf"), (5900, "#e9e4e1"), (6500, "#f6f3f0"),
    (7000, "#ffffff"),
]

_tls = threading.local()
_shapes = None
_online: bool | None = None
_stops = None


def reset_network_probe():
    global _online
    _online = None


def _session():
    s = getattr(_tls, "session", None)
    if s is None:
        s = requests.Session()
        _tls.session = s
    return s


def _tile_path(z, x, y):
    return TILES_DIR / str(z) / str(x) / f"{y}.png"


def _tile_bounds_ll(z, x0, x1, y0, y1):
    n = float(2 ** z)
    lon0 = x0 / n * 360.0 - 180.0
    lon1 = (x1 + 1) / n * 360.0 - 180.0
    lat_top = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y0 / n))))
    lat_bot = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y1 + 1) / n))))
    return [lon0, lat_bot, lon1, lat_top]


def _lonlat_to_tile(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def _fetch_tile(z, x, y):
    p = _tile_path(z, x, y)
    if p.exists() and p.stat().st_size > 100:
        return True
    p.parent.mkdir(parents=True, exist_ok=True)
    s = _session()
    for attempt in range(2):
        try:
            r = s.get(URL.format(z=z, x=x, y=y), timeout=(5, 15))
            if r.status_code == 404:
                return False
            r.raise_for_status()
            tmp = p.with_suffix(".part")
            tmp.write_bytes(r.content)
            tmp.replace(p)
            return True
        except Exception:
            if attempt == 1:
                return False
            time.sleep(0.8 * (attempt + 1))
    return False


def _ensure_online(z, x, y):
    """One quick probe; if the network is unavailable, skip hi-res quietly for this session."""
    global _online
    if _online is not None:
        return _online
    p = _tile_path(z, x, y)
    if p.exists() and p.stat().st_size > 100:
        _online = True
        return True
    try:
        r = _session().get(URL.format(z=z, x=x, y=y), timeout=6)
        r.raise_for_status()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(r.content)
        _online = True
    except Exception:
        _online = False
    return _online


def _country_shapes():
    global _shapes
    if _shapes is not None:
        return _shapes
    fc = json.loads((DATA / "builtin" / "world_countries.geojson").read_text(encoding="utf-8"))
    out = []
    for f in fc["features"]:
        try:
            g = shape(transform_geom("EPSG:4326", "EPSG:3857", f["geometry"]))
            if not g.is_empty:
                out.append((g, g.bounds))
        except Exception:
            pass
    _shapes = out
    return out


def _land_mask(width, height, transform):
    xmin = transform.c
    ymax = transform.f
    xmax = xmin + transform.a * width
    ymin = ymax + transform.e * height
    area = box(min(xmin, xmax), min(ymin, ymax), max(xmin, xmax), max(ymin, ymax))
    shapes = []
    for g, b in _country_shapes():
        if b[2] < area.bounds[0] or b[0] > area.bounds[2] or b[3] < area.bounds[1] or b[1] > area.bounds[3]:
            continue
        try:
            gg = g.intersection(area)
            if not gg.is_empty:
                shapes.append((gg.__geo_interface__, 1))
        except Exception:
            pass
    return rasterize(shapes, out_shape=(height, width), transform=transform, fill=0,
                     all_touched=True, dtype="uint8") * 255


def _ramp_arrays():
    global _stops
    if _stops is None:
        e = np.array([x for x, _ in HYPSOMETRIC_STOPS], dtype=np.float32)
        c = np.array([[int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)] for _, h in HYPSOMETRIC_STOPS], dtype=np.float32)
        _stops = (e, c)
    return _stops


def _relief_rgba(elev, illum, mask):
    stops, cols = _ramp_arrays()
    e = np.clip(elev, 0.0, stops[-1])
    rgb = np.empty(e.shape + (3,), dtype=np.uint8)
    shade = (0.60 + 0.40 * np.clip(illum, 0.0, 1.0))[..., None]
    for i in range(3):
        rgb[..., i] = np.clip(np.interp(e, stops, cols[:, i]) * shade[..., 0], 0, 255).astype(np.uint8)
    rgba = np.empty(e.shape + (4,), dtype=np.uint8)
    rgba[..., :3] = rgb
    rgba[..., 3] = mask
    return rgba


def plan_hires(frame, base_zoom, target_dpi=TARGET_DPI, budget=TILE_BUDGET, max_zoom=MAX_ZOOM):
    """Pick a Terrarium zoom and tile window that covers the frame with ~target_dpi detail."""
    gb = geo_bbox_of_extent(frame.extent, frame.crs, 0.0)
    if not gb:
        return None
    lon0, lat0, lon1, lat1 = gb
    if not (math.isfinite(lon0) and math.isfinite(lon1) and lon1 > lon0):
        return None
    if lon1 - lon0 > 60 or lat1 - lat0 > 60:
        return None
    # geographic bbox approximation is conservative; add a safe margin
    padx = (lon1 - lon0) * 0.05 + 0.008
    pady = (lat1 - lat0) * 0.05 + 0.008
    ol0 = max(-179.9, lon0 - padx)
    ol1 = min(179.9, lon1 + padx)
    oa0 = max(-85.0, lat0 - pady)
    oa1 = min(85.0, lat1 + pady)
    lat_mid = math.radians((lat0 + lat1) / 2.0)
    coslat = max(0.1, math.cos(lat_mid))
    width_m = (lon1 - lon0) * 111320.0 * coslat
    height_m = (lat1 - lat0) * 110540.0
    px_w = max(1.0, frame.w / 25.4 * target_dpi)
    px_h = max(1.0, frame.h / 25.4 * target_dpi)
    target_res = min(width_m / px_w, height_m / px_h)
    z_need = math.log2(156543.03392 * coslat / max(target_res, 1e-6))
    z = int(min(max_zoom, max(0, math.ceil(z_need - 1e-9))))
    if z <= base_zoom:
        return None
    for zz in range(z, base_zoom, -1):
        x0, y1 = _lonlat_to_tile(ol0, oa0, zz)
        x1, y0 = _lonlat_to_tile(ol1, oa1, zz)
        n = (x1 - x0 + 1) * (y1 - y0 + 1)
        if n <= budget:
            return {"zoom": zz, "x0": x0, "x1": x1, "y0": y0, "y1": y1,
                    "tiles": n, "z_need": z_need, "target_res_m": target_res,
                    "geo": _tile_bounds_ll(zz, x0, x1, y0, y1), "frame_geo": [lon0, lat0, lon1, lat1]}
    return None


def build_hires(plan, progress=None):
    """Download the tile window (cached) and bake a local RGBA relief GeoTIFF. Returns hires dict."""
    z = plan["zoom"]; x0, x1, y0, y1 = plan["x0"], plan["x1"], plan["y0"], plan["y1"]
    hid = f"hi_z{z}_{x0}_{x1}_{y0}_{y1}"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{hid}.tif"
    geo = plan["geo"]
    if existing_hires_file(hid) is not None:
        return {"id": hid, "zoom": z, "geo": geo, "file": f"data/hires/{hid}.tif"}
    tiles = [(z, x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    if not _ensure_online(*tiles[0]):
        return None
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=32) as ex:
        futs = [ex.submit(_fetch_tile, *t) for t in tiles]
        for fut in as_completed(futs):
            fut.result()
    nx, ny = x1 - x0 + 1, y1 - y0 + 1
    elev = np.zeros((ny * 256, nx * 256), dtype=np.float32)
    missing = 0
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            p = _tile_path(z, tx, ty)
            if not p.exists():
                missing += 1
                continue
            a = np.asarray(Image.open(p).convert("RGB"), dtype=np.float32)
            e = a[..., 0] * 256.0 + a[..., 1] + a[..., 2] / 256.0 - 32768.0
            oy, ox = (ty - y0) * 256, (tx - x0) * 256
            elev[oy:oy + 256, ox:ox + 256] = e
    if missing:
        print("hires: missing tiles", missing, "of", len(tiles), flush=True)
        if missing > len(tiles) * 0.02:
            return None
    h, w = elev.shape
    tile_m = (2 * HALF) / (2 ** z)
    xmin = -HALF + x0 * tile_m; xmax = -HALF + (x1 + 1) * tile_m
    ymax = HALF - y0 * tile_m; ymin = HALF - (y1 + 1) * tile_m
    transform = from_bounds(xmin, ymin, xmax, ymax, w, h)
    world_px = 256.0 * (2 ** z)
    rows = y0 * 256.0 + (np.arange(h, dtype=np.float32) + 0.5)
    lat_rows = np.degrees(np.arctan(np.sinh(np.pi * (1.0 - 2.0 * rows / world_px))))
    res = np.maximum(np.cos(np.radians(lat_rows)) * 2 * math.pi * 6378137.0 / world_px, 1.0)[:, None]
    dzdx = np.zeros_like(elev); dzdy = np.zeros_like(elev)
    dzdx[:, 1:-1] = (elev[:, 2:] - elev[:, :-2]) / 2.0
    dzdy[1:-1, :] = (elev[:-2, :] - elev[2:, :]) / 2.0
    p = dzdx / res; q = dzdy / res
    illum = (-p * 0.5 + q * 0.5 + 0.70710678) / np.sqrt(p * p + q * q + 1.0)
    del dzdx, dzdy, p, q
    mask = _land_mask(w, h, transform)
    rgba = _relief_rgba(elev, illum, mask)
    del elev, illum, mask
    profile = {
        "driver": "GTiff", "width": w, "height": h, "count": 4, "dtype": "uint8",
        "crs": "EPSG:3857", "transform": transform, "compress": "deflate", "predictor": 2,
        "tiled": True, "blockxsize": 256, "blockysize": 256, "BIGTIFF": "IF_SAFER",
    }
    tmp = out.with_suffix(".tmp.tif")
    with rasterio.open(tmp, "w", **profile) as dst:
        for i in range(4):
            dst.write(rgba[..., i], i + 1)
        dst.update_tags(1, SOURCE="Mapzen/AWS Terrain Tiles (Terrarium)", STYLE="hi-res DEM hypsometric tint + hillshade",
                        ZOOM=str(z), ELEVATION_STOPS=json.dumps(HYPSOMETRIC_STOPS))
    tmp.replace(out)
    print(f"hires relief {hid}: {w}x{h}px, {len(tiles)} tiles, {out.stat().st_size/1e6:.1f} MB, {time.time()-t0:.1f}s", flush=True)
    return {"id": hid, "zoom": z, "geo": geo, "file": f"data/hires/{hid}.tif"}


def prefetch_for_frame(frame, layer, base_zoom, target_dpi=TARGET_DPI, budget=TILE_BUDGET):
    """Plan + download/bake high-res relief for a frame. Returns the hires dict or None."""
    try:
        plan = plan_hires(frame, base_zoom, target_dpi=target_dpi, budget=budget)
        if plan is None:
            return None
        return build_hires(plan)
    except Exception as e:
        print("hires relief failed:", type(e).__name__, e, flush=True)
        return None
