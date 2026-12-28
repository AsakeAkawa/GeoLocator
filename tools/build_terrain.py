"""Build bundled DEM relief rasters (hypsometric tint + hillshade).

Source: Mapzen / AWS Terrain Tiles (Terrarium encoding; composites of SRTM, ASTER, ETOPO etc.)
- World: zoom 5 tiles, block-averaged to 4096 x 4096 EPSG:3857.
- China: zoom 7 tiles at native ~1.2 km/px (6144 x 4864) EPSG:3857.
Output: data/builtin/relief_world.tif and relief_china.tif, 4-band RGBA uint8.
Band 1-3 = hypsometric colour modulated by a soft NW hillshade; band 4 = land mask.

Run: python tools/build_terrain.py
"""
from __future__ import annotations

import json
import math
import os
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

ROOT = Path(__file__).resolve().parents[1]
TILE_CACHE = ROOT / ".cache" / "terrain"
OUT = ROOT / "data" / "builtin"
TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
HALF = 20037508.342789244
_tls = threading.local()

# Hypsometric tint: lowlands green -> straw -> tan -> rose-brown -> mauve -> pale rock/white
# (elevation in metres above sea level, RGB hex)
HYPSOMETRIC_STOPS = [
    (0, "#a9cda4"), (200, "#c1d9ae"), (500, "#d9e3b0"), (800, "#ebe4a9"),
    (1100, "#efd89c"), (1500, "#e7c18d"), (1900, "#daa982"), (2400, "#cb9479"),
    (2900, "#be8575"), (3400, "#b27e7b"), (3900, "#a68288"), (4400, "#b19ba0"),
    (4900, "#c2b5b7"), (5400, "#d7cfcf"), (5900, "#e9e4e1"), (6500, "#f6f3f0"),
    (7000, "#ffffff"),
]


def lonlat_to_tile(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def tile_path(z, x, y):
    return TILE_CACHE / str(z) / str(x) / f"{y}.png"


def _session():
    s = getattr(_tls, "session", None)
    if s is None:
        s = requests.Session()
        try:
            from requests.adapters import HTTPAdapter
            s.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=8))
        except Exception:
            pass
        _tls.session = s
    return s


def fetch_tile(z, x, y):
    p = tile_path(z, x, y)
    if p.exists() and p.stat().st_size > 100:
        return True
    p.parent.mkdir(parents=True, exist_ok=True)
    s = _session()
    for attempt in range(5):
        try:
            r = s.get(TILE_URL.format(z=z, x=x, y=y), timeout=45)
            if r.status_code == 404:
                return False
            r.raise_for_status()
            tmp = p.with_suffix(".part")
            tmp.write_bytes(r.content)
            tmp.replace(p)
            return True
        except Exception as e:
            if attempt == 4:
                print("tile failed", z, x, y, type(e).__name__, str(e)[:100], flush=True)
                return False
            time.sleep(1.2 * (attempt + 1))
    return False


def stitch(z, x0, x1, y0, y1):
    nx, ny = x1 - x0 + 1, y1 - y0 + 1
    elev = np.zeros((ny * 256, nx * 256), dtype=np.float32)
    missing = 0
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            p = tile_path(z, tx, ty)
            if not p.exists():
                missing += 1
                continue
            a = np.asarray(Image.open(p).convert("RGB"), dtype=np.float32)
            r, g, b = a[..., 0], a[..., 1], a[..., 2]
            e = r * 256.0 + g + b / 256.0 - 32768.0
            oy, ox = (ty - y0) * 256, (tx - x0) * 256
            elev[oy:oy + 256, ox:ox + 256] = e
    if missing:
        print("missing tiles", missing, flush=True)
    return elev


def land_mask(width, height, transform, scale=1.0):
    """Rasterize Natural Earth countries (public domain) in Web Mercator."""
    countries = json.loads((OUT / "world_countries.geojson").read_text(encoding="utf-8"))["features"]
    shapes = []
    for f in countries:
        try:
            g = transform_geom("EPSG:4326", "EPSG:3857", f["geometry"])
            shapes.append((g, 1))
        except Exception:
            pass
    if scale != 1.0:
        sw, sh = max(1, int(width * scale)), max(1, int(height * scale))
        st = rasterize(shapes, out_shape=(sh, sw),
                       transform=transform * transform.scale(width / sw, height / sh),
                       fill=0, all_touched=False, dtype="uint8")
        return np.kron(st, np.ones((math.ceil(height / sh), math.ceil(width / sw)), dtype=np.uint8))[:height, :width] * 255
    return rasterize(shapes, out_shape=(height, width), transform=transform, fill=0, all_touched=True, dtype="uint8") * 255


def _stops_arrays():
    stops = np.array([e for e, _ in HYPSOMETRIC_STOPS], dtype=np.float32)
    cols = np.array([[int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)] for _, h in HYPSOMETRIC_STOPS],
                    dtype=np.float32)
    return stops, cols


def _hypsometric_rgb(elev, illum):
    """Continuous hypsometric tint from DEM elevation, modulated by NW hillshade."""
    stops, cols = _stops_arrays()
    e = np.clip(elev, 0.0, stops[-1])
    rgb = np.empty(e.shape + (3,), dtype=np.float32)
    for i in range(3):
        rgb[..., i] = np.interp(e, stops, cols[:, i])
    # soft relief: flat ground = 0.88 brightness, steep NW faces brighter, SE slopes darker
    shade = (0.60 + 0.40 * np.clip(illum, 0.0, 1.0))[..., None]
    rgb = np.clip(rgb * shade, 0.0, 255.0).astype(np.uint8)
    return rgb


def build_relief(z, x0, x1, y0, y1, downsample=1, out_name="relief.tif"):
    t = time.time()
    print("stitching", z, x0, x1, y0, y1, flush=True)
    elev = stitch(z, x0, x1, y0, y1)
    h, w = elev.shape
    tile_m = (2 * HALF) / (2 ** z)
    xmin = -HALF + x0 * tile_m
    xmax = -HALF + (x1 + 1) * tile_m
    ymax = HALF - y0 * tile_m
    ymin = HALF - (y1 + 1) * tile_m
    if downsample > 1:
        hh, ww = h // downsample, w // downsample
        elev = elev[: hh * downsample, : ww * downsample].reshape(hh, downsample, ww, downsample).mean(axis=(1, 3))
        h, w = hh, ww
        xmax = xmin + (xmax - xmin) * (w * downsample) / (w * downsample)
        ymin = ymax - (ymax - ymin) * (h * downsample) / (h * downsample)
    transform = from_bounds(xmin, ymin, xmax, ymax, w, h)

    # gradient per ground metre in Web Mercator pixel space
    world_px_full = 256.0 * (2 ** z)
    rows_full = y0 * 256.0 + (np.arange(h, dtype=np.float32) + 0.5) * downsample
    lat_rows = np.degrees(np.arctan(np.sinh(np.pi * (1.0 - 2.0 * rows_full / world_px_full))))
    res = np.cos(np.radians(lat_rows)) * 2 * math.pi * 6378137.0 * downsample / world_px_full
    res = np.maximum(res[:, None], 1.0)
    dzdx = np.zeros_like(elev)
    dzdy = np.zeros_like(elev)
    dzdx[:, 1:-1] = (elev[:, 2:] - elev[:, :-2]) / 2.0
    dzdy[1:-1, :] = (elev[:-2, :] - elev[2:, :]) / 2.0  # north positive, rows go south
    p = dzdx / res
    q = dzdy / res
    # light from NW at 45 deg, unit vector (-0.5, +0.5, 0.7071)
    illum = (-p * 0.5 + q * 0.5 + 0.70710678) / np.sqrt(p * p + q * q + 1.0)
    print("  hypsometric colour + hillshade", flush=True)
    rgb = _hypsometric_rgb(elev, illum)
    del dzdx, dzdy, p, q, illum, elev
    print("  rasterize land mask", flush=True)
    mask = land_mask(w, h, transform, scale=1.0 if z >= 7 else 0.5)
    out = OUT / out_name
    profile = {
        "driver": "GTiff", "width": w, "height": h, "count": 4, "dtype": "uint8",
        "crs": "EPSG:3857", "transform": transform, "compress": "deflate", "predictor": 2,
        "tiled": True, "blockxsize": 256, "blockysize": 256, "BIGTIFF": "IF_SAFER",
    }
    with rasterio.open(out, "w", **profile) as dst:
        dst.write(rgb[..., 0], 1)
        dst.write(rgb[..., 1], 2)
        dst.write(rgb[..., 2], 3)
        dst.write(mask, 4)
        dst.update_tags(1, SOURCE="Mapzen/AWS Terrain Tiles (Terrarium), SRTM/ASTER/ETOPO composites",
                        STYLE="DEM hypsometric tint + NW hillshade", ELEVATION_STOPS=json.dumps(HYPSOMETRIC_STOPS))
    print(f"wrote {out.name}: {w}x{h}, {out.stat().st_size/1e6:.1f} MB, {time.time()-t:.1f}s", flush=True)


def main():
    TILE_CACHE.mkdir(parents=True, exist_ok=True)
    z = 5
    n = 2 ** z
    tiles_world = [(z, x, y) for x in range(n) for y in range(n)]
    zc = 7
    xa, ya = lonlat_to_tile(72, 55, zc)
    xb, yb = lonlat_to_tile(137, 16, zc)
    tiles_china = [(zc, x, y) for x in range(xa, xb + 1) for y in range(ya, yb + 1)]
    print("tiles to fetch", len(tiles_world), len(tiles_china), "china range", xa, xb, ya, yb, flush=True)
    t0 = time.time()
    alltiles = tiles_world + tiles_china
    workers = int(os.environ.get("TERRAIN_WORKERS", "24"))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(fetch_tile, *t) for t in alltiles]
        done = 0
        for fut in as_completed(futs):
            done += 1
            if done % 100 == 0:
                print("tiles", done, "/", len(alltiles), round(time.time() - t0, 1), "s", flush=True)
    print("tile download done", round(time.time() - t0, 1), "s", flush=True)
    build_relief(5, 0, 31, 0, 31, downsample=2, out_name="relief_world.tif")
    build_relief(zc, xa, xb, ya, yb, downsample=1, out_name="relief_china.tif")


if __name__ == "__main__":
    main()
