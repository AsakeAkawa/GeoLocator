"""Build detailed China inland-water layers from the HOT/OSM Waterways of China export.

Source: https://data.humdata.org/dataset/hotosm_chn_waterways (OpenStreetMap, ODbL 1.0,
snapshot 2026-10-09, 881,563 features). Run on demand; the ~371 MB source zip is cached in
.cache/water/.

Outputs (data/builtin):
- china_rivers_osm.geojson : open (non-tunnel) river / stream / canal centre-lines, simplified
  to ~35 m (WGS84), tiny segments dropped.
- china_lakes_osm.geojson  : lake / reservoir / river-wide / canal-wide / oxbow polygons
  (plus larger ponds & untagged natural=water bodies), simplified and with area attributes.

The old Natural Earth world_rivers/world_lakes layers are kept for the world map and as a
fallback outside China.
"""
from __future__ import annotations

import json
import math
import gzip
import pickle
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "data" / "builtin"
CACHE = ROOT / ".cache" / "water"
ZIP = CACHE / "hotosm_chn_waterways.zip"
GEOJSON = CACHE / "waterways.geojson"
URL = "https://production-raw-data-api.s3.amazonaws.com/ISO3/CHN/waterways/hotosm_chn_waterways_osm_geojson.zip"

from shapely.geometry import shape, mapping  # noqa: E402
from app.geo.datastore import Feature  # noqa: E402

TUNNEL_SKIP = {"yes", "culvert", "covered", "building_passage", "cave", "pipe", "flooded"}
LINE_TOL = 0.00032       # ~35 m at mid-latitude
POLY_TOL = 0.00035
MIN_LINE_DEG = 0.002     # ~220 m; drop tiny fragments
WATER_TYPES = {"lake", "reservoir", "river", "canal", "oxbow", "stream"}
POND_MIN = 0.05          # km², larger ponds only
UNTAGGED_MIN = 0.05      # km², natural=water without a water tag


def _round(obj, nd=5):
    if isinstance(obj, (list, tuple)):
        if len(obj) == 2 and isinstance(obj[0], (int, float)) and isinstance(obj[1], (int, float)):
            return [round(float(obj[0]), nd), round(float(obj[1]), nd)]
        return [_round(x, nd) for x in obj]
    return obj


def _km2(g):
    c = g.centroid
    return g.area * 111.0 * 111.0 * max(0.2, math.cos(math.radians(c.y)))


def ensure_source():
    CACHE.mkdir(parents=True, exist_ok=True)
    if not ZIP.exists():
        import requests
        print("downloading", URL, flush=True)
        with requests.get(URL, stream=True, timeout=90) as r:
            r.raise_for_status()
            with open(ZIP, "wb") as f:
                for chunk in r.iter_content(1024 * 1024 * 4):
                    f.write(chunk)
    if not GEOJSON.exists() or GEOJSON.stat().st_size < 1_000_000_000:
        print("extracting waterways.geojson (1.6 GB) ...", flush=True)
        with zipfile.ZipFile(ZIP) as z, z.open("waterways.geojson") as src, open(GEOJSON, "wb") as dst:
            while True:
                b = src.read(1024 * 1024 * 4)
                if not b:
                    break
                dst.write(b)


def main():
    ensure_source()
    t0 = time.time()
    rivers_out = DATA / "china_rivers_osm.geojson"
    lakes_out = DATA / "china_lakes_osm.geojson"
    fr = open(rivers_out, "w", encoding="utf-8")
    fl = open(lakes_out, "w", encoding="utf-8")
    fr.write('{"type":"FeatureCollection","features":[\n')
    fl.write('{"type":"FeatureCollection","features":[\n')
    nr = nl = 0
    nr_vertices = nl_vertices = 0
    n_scan = 0
    with open(GEOJSON, "rb") as f:
        for line in f:
            if not line.startswith(b'{ "type": "Feature"'):
                continue
            feat = json.loads(line.rstrip().rstrip(b","))
            pr = feat.get("properties") or {}
            gg = feat.get("geometry") or {}
            gt = gg.get("type")
            n_scan += 1
            if gt == "LineString":
                ww = pr.get("waterway")
                if ww not in ("river", "stream", "canal"):
                    continue
                tn = pr.get("tunnel")
                if tn and str(tn).lower() not in ("no", "false", "0"):
                    continue
                try:
                    g = shape(gg)
                    if g.is_empty:
                        continue
                    g = g.simplify(LINE_TOL, preserve_topology=False)
                    if g.is_empty or g.length < MIN_LINE_DEG:
                        continue
                except Exception:
                    continue
                geom = _round(mapping(g))
                props = {"id": f"wr_{nr:06d}", "name": pr.get("name") or "", "name_en": pr.get("name_en") or "",
                         "name_zh": pr.get("name_zh") or "", "waterway": ww,
                         "width": pr.get("width") or "", "natural_class": pr.get("natural_class") or ""}
                if nr:
                    fr.write(",\n")
                fr.write(json.dumps({"type": "Feature", "properties": props, "geometry": geom}, ensure_ascii=False, separators=(",", ":")))
                nr += 1; nr_vertices += len(geom.get("coordinates", []))
            elif gt in ("Polygon", "MultiPolygon"):
                wt = pr.get("water")
                nat = pr.get("natural_class")
                if wt in WATER_TYPES:
                    pass
                elif wt == "pond":
                    pass
                elif wt is None and nat == "water":
                    pass
                else:
                    continue
                try:
                    g = shape(gg)
                    if g.is_empty:
                        continue
                    a = _km2(g)
                    if wt in WATER_TYPES:
                        keep = a >= 0.01
                    elif wt == "pond":
                        keep = a >= POND_MIN
                    else:
                        keep = a >= UNTAGGED_MIN
                    if not keep:
                        continue
                    g = g.simplify(POLY_TOL, preserve_topology=True)
                    if g.is_empty or g.area <= 0:
                        continue
                    a2 = _km2(g)
                except Exception:
                    continue
                geom = _round(mapping(g))
                props = {"id": f"wl_{nl:06d}", "name": pr.get("name") or "", "name_en": pr.get("name_en") or "",
                         "name_zh": pr.get("name_zh") or "", "water": wt or "lake",
                         "natural_class": nat or "", "area_km2": round(a2, 3)}
                if nl:
                    fl.write(",\n")
                fl.write(json.dumps({"type": "Feature", "properties": props, "geometry": geom}, ensure_ascii=False, separators=(",", ":")))
                nl += 1; nl_vertices += len(geom.get("coordinates", []))
            if n_scan % 200000 == 0:
                print("scan", n_scan, "rivers", nr, "lakes", nl, round(time.time() - t0, 1), "s", flush=True)
    fr.write("\n]}\n"); fl.write("\n]}\n")
    fr.close(); fl.close()
    print(f"rivers: {nr} features, {nr_vertices} vertices, {rivers_out.stat().st_size/1e6:.1f} MB")
    print(f"lakes: {nl} features, {nl_vertices} vertices, {lakes_out.stat().st_size/1e6:.1f} MB")
    # Build the compressed geometry caches the app actually loads (GeoJSON can then be deleted;
    # DataStore falls back to features from geo+props when only a cache is present).
    cache_dir = DATA / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    feature_lists = {}
    for key in ("china_rivers_osm", "china_lakes_osm"):
        src = DATA / f"{key}.geojson"
        t1 = time.time()
        d = json.loads(src.read_text(encoding="utf-8"))
        feats = []
        for f in d.get("features", []):
            try:
                g = shape(f["geometry"])
            except Exception:
                continue
            if not g.is_empty:
                feats.append(Feature(geom=g, props=f.get("properties", {}) or {}))
        out = cache_dir / f"{key}.pkl.gz"
        with gzip.open(out, "wb", compresslevel=6) as fh:
            pickle.dump(feats, fh, protocol=5)
        feature_lists[key] = feats
        print(f"{key}: cache {len(feats)} features, {out.stat().st_size/1e6:.1f} MB, {time.time()-t1:.1f}s")
    # Major subsets: named main rivers (waterway=river) and lakes/reservoirs >= 0.5 km².
    # They keep city/province maps readable & fast; the app further hides <10 km main-river segments
    # on those layers (style["min_length_km"]).
    majors = {
        "china_rivers_major_osm": [f for f in feature_lists["china_rivers_osm"] if f.props.get("waterway") == "river"],
        "china_lakes_major_osm": [f for f in feature_lists["china_lakes_osm"]
                                  if float(f.props.get("area_km2", 0) or 0) >= 0.5],
    }
    for key, feats in majors.items():
        gp = DATA / f"{key}.geojson"
        with open(gp, "w", encoding="utf-8") as fh:
            fh.write('{"type":"FeatureCollection","features":[\n')
            for i, f in enumerate(feats):
                if i:
                    fh.write(",\n")
                fh.write(json.dumps({"type": "Feature", "properties": f.props, "geometry": mapping(f.geom)},
                                    ensure_ascii=False, separators=(",", ":")))
            fh.write("\n]}\n")
        out = cache_dir / f"{key}.pkl.gz"
        with gzip.open(out, "wb", compresslevel=6) as fh:
            pickle.dump(feats, fh, protocol=5)
        print(f"{key}: {len(feats)} features, cache {out.stat().st_size/1e6:.1f} MB")
    # 2-degree spatial tiles: the renderer loads only tiles intersecting a frame's bbox.
    all_feats = dict(feature_lists)
    all_feats.update(majors)
    for key, feats in all_feats.items():
        tiledir = cache_dir / "tiles" / key
        tiledir.mkdir(parents=True, exist_ok=True)
        buckets = {}
        for f in feats:
            b = f.geom.bounds
            ix0 = max(0, int((b[0] + 180.0) // 2)); ix1 = min(179, int((b[2] + 180.0) // 2))
            iy0 = max(0, int((b[1] + 90.0) // 2)); iy1 = min(89, int((b[3] + 90.0) // 2))
            for iy in range(iy0, iy1 + 1):
                for ix in range(ix0, ix1 + 1):
                    buckets.setdefault((ix, iy), []).append(f)
        for (ix, iy), fs in buckets.items():
            with gzip.open(tiledir / f"{ix}_{iy}.pkl.gz", "wb", compresslevel=6) as fh:
                pickle.dump(fs, fh, protocol=5)
        print(f"{key}: {len(buckets)} spatial tiles")
    print("done", round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    main()
