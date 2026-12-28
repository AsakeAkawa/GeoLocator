"""Import user data: ESRI Shapefile, GeoJSON, CSV with longitude/latitude columns."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point


class ImportDataError(Exception):
    pass


def _geom_kind(gdf):
    types = set(gdf.geometry.geom_type.dropna().unique())
    if any(t in ("Polygon", "MultiPolygon") for t in types):
        return "area"
    if any(t in ("LineString", "MultiLineString") for t in types):
        return "line"
    return "point"


def _read_geo(path: Path):
    last = None
    for enc in (None, "gbk", "utf-8"):
        try:
            kw = {"encoding": enc} if enc else {}
            gdf = gpd.read_file(str(path), **kw)
            if len(gdf):
                return gdf
        except Exception as e:  # noqa: BLE001
            last = e
    raise ImportDataError(f"无法读取矢量文件：{last}")


def load_csv(path: Path):
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except Exception:
            dialect = csv.excel
        reader = csv.DictReader(fh, dialect=dialect)
        fields = reader.fieldnames or []
        lower = {f.lower().strip(): f for f in fields}
        lon_key = next((lower[k] for k in ("lon", "lng", "longitude", "long", "经度", "x") if k in lower), None)
        lat_key = next((lower[k] for k in ("lat", "latitude", "纬度", "y") if k in lower), None)
        if lon_key is None or lat_key is None:
            raise ImportDataError("CSV 中找不到经纬度列。请把列命名为 lon/lng/longitude 与 lat/latitude，或 经度/纬度。")
        feats = []
        skipped = 0
        for row in reader:
            try:
                x = float(str(row.get(lon_key, "")).strip())
                y = float(str(row.get(lat_key, "")).strip())
                if not (math.isfinite(x) and math.isfinite(y) and -180 <= x <= 180 and -90 <= y <= 90):
                    skipped += 1; continue
            except Exception:
                skipped += 1; continue
            props = {k: ("" if v is None else str(v)) for k, v in row.items() if k is not None}
            feats.append({"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [x, y]}})
        if not feats:
            raise ImportDataError("CSV 中没有合法的经纬度点。")
        return {"type": "FeatureCollection", "features": feats}, "point", skipped


def load_vector(path):
    """Return (geojson_fc_wgs84, kind, name, notes)."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        fc, kind, skipped = load_csv(path)
        return fc, kind, path.stem, (f"跳过 {skipped} 行无效坐标" if skipped else "")
    if suffix in (".geojson", ".json", ".shp", ".gpkg"):
        gdf = _read_geo(path)
        if gdf.crs is None:
            gdf = gdf.set_crs("EPSG:4326", allow_override=True)
        elif str(gdf.crs).upper() not in ("EPSG:4326", "OGC:CRS84"):
            gdf = gdf.to_crs("EPSG:4326")
        try:
            gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
            gdf = gdf.set_geometry(gdf.geometry.make_valid())
        except Exception:
            pass
        kind = _geom_kind(gdf)
        # only keep WGS84 geometry / serialisable properties
        data = json.loads(gdf.to_json(drop_id=True))
        fc = {"type": "FeatureCollection", "features": data.get("features", [])}
        if not fc["features"]:
            raise ImportDataError("文件中没有可用的要素。")
        return fc, kind, path.stem, f"{len(fc['features'])} 个要素"
    raise ImportDataError("仅支持 .shp、.geojson/.json、.csv 文件。")
