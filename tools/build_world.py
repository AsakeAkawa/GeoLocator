"""Build the bundled world basemap layers from Natural Earth public-domain GeoJSON.

Run:  python tools/build_world.py
Outputs compact, pre-simplified GeoJSON in data/builtin plus search entries.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests
from shapely.geometry import mapping, shape
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache" / "raw"
OUT = ROOT / "data" / "builtin"
BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
CACHE.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)


def fetch(name: str) -> Path:
    p = CACHE / f"{name}.geojson"
    if not p.exists() or p.stat().st_size < 1000:
        print("downloading", name, flush=True)
        r = requests.get(BASE + name + ".geojson", timeout=300)
        r.raise_for_status()
        p.write_bytes(r.content)
    return p


def load(name: str) -> dict:
    return json.loads(fetch(name).read_text(encoding="utf-8"))


def clean(geom, tol: float):
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = make_valid(geom)
    try:
        geom = geom.simplify(tol, preserve_topology=True)
    except Exception:
        pass
    if geom.is_empty:
        return None
    # keep only polygonal parts for area layers
    return geom


def is_area(geom) -> bool:
    return geom is not None and geom.geom_type in ("Polygon", "MultiPolygon")


def write_fc(name: str, feats: list) -> None:
    fc = {"type": "FeatureCollection", "features": feats}
    p = OUT / f"{name}.geojson"
    p.write_text(json.dumps(fc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {p.name}: {len(feats)} features, {p.stat().st_size/1e6:.1f} MB", flush=True)


def bbox_of(geom):
    return [round(v, 5) for v in geom.bounds]


def main():
    t0 = time.time()
    # ---------------- countries ----------------
    src = load("ne_10m_admin_0_countries")["features"]
    countries, search = [], []
    a3_to_id = {}
    for i, f in enumerate(src):
        p = f["properties"]
        geom = clean(shape(f["geometry"]), 0.004)
        if not is_area(geom):
            continue
        cid = f"c{i:03d}"
        a3 = (p.get("ADM0_A3") or "").strip()
        props = {
            "id": cid,
            "name": p.get("NAME") or p.get("NAME_EN") or "",
            "name_en": p.get("NAME_EN") or p.get("NAME") or "",
            "name_zh": p.get("NAME_ZH") or "",
            "iso_a2": p.get("ISO_A2") if p.get("ISO_A2") not in ("-99", None) else "",
            "iso_a3": p.get("ISO_A3") if p.get("ISO_A3") not in ("-99", None) else "",
            "adm0_a3": a3,
            "continent": p.get("CONTINENT") or "",
            "subregion": p.get("SUBREGION") or "",
        }
        countries.append({"type": "Feature", "properties": props, "geometry": mapping(geom)})
        a3_to_id.setdefault(a3, cid)
        b = bbox_of(geom)
        names = [n for n in [props["name"], props["name_en"], props["name_zh"], p.get("NAME_ZHT"), props["iso_a3"], p.get("ADM0_A3_HK")] if n]
        search.append({
            "id": f"world_countries:{i}", "layer": "world_countries", "feature_index": len(countries) - 1,
            "name": props["name"], "name_zh": props["name_zh"], "level": "country", "level_rank": 0,
            "parent_id": None, "country": a3, "bbox": b, "names": names,
        })
    write_fc("world_countries", countries)

    # ---------------- admin-1 states / provinces ----------------
    src = load("ne_10m_admin_1_states_provinces")["features"]
    admin1, search1 = [], []
    for i, f in enumerate(src):
        p = f["properties"]
        geom = clean(shape(f["geometry"]), 0.004)
        if not is_area(geom):
            continue
        a3 = (p.get("adm0_a3") or "").strip()
        idx = len(admin1)
        props = {
            "id": f"a{i:04d}",
            "name": p.get("name") or "",
            "name_en": p.get("name_en") or p.get("name") or "",
            "name_zh": p.get("name_zh") or "",
            "adm0_a3": a3,
            "country_id": a3_to_id.get(a3, ""),
            "iso_3166_2": p.get("iso_3166_2") or "",
            "type_en": p.get("type_en") or "",
        }
        admin1.append({"type": "Feature", "properties": props, "geometry": mapping(geom)})
        b = bbox_of(geom)
        names = [n for n in [props["name"], props["name_en"], props["name_zh"], p.get("name_zh") and p.get("name_zh").removesuffix("省").removesuffix("市"), props["iso_3166_2"]] if n]
        search1.append({
            "id": f"world_admin1:{i}", "layer": "world_admin1", "feature_index": idx,
            "name": props["name"], "name_zh": props["name_zh"], "level": "province", "level_rank": 1,
            "parent_id": a3_to_id.get(a3), "country": a3, "bbox": b, "names": names,
        })
    write_fc("world_admin1", admin1)

    # ---------------- populated places ----------------
    src = load("ne_10m_populated_places_simple")["features"]
    places = []
    for i, f in enumerate(src):
        p = f["properties"]
        g = shape(f["geometry"])
        if g.is_empty:
            continue
        props = {k: p.get(k) for k in ("name", "adm0name", "adm1name", "adm0_a3", "pop_max", "scalerank", "labelrank", "adm0cap", "featurecla", "nameascii")}
        props["id"] = f"p{i:04d}"
        props["name_en"] = p.get("name")
        props["name"] = p.get("name")
        places.append({"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [round(g.x, 5), round(g.y, 5)]}})
    write_fc("world_places", places)

    # ---------------- rivers & lakes ----------------
    src = load("ne_10m_rivers_lake_centerlines")["features"]
    rivers = []
    for i, f in enumerate(src):
        p = f["properties"]
        g = shape(f["geometry"])
        if g.is_empty:
            continue
        g = g.simplify(0.004)
        props = {"id": f"r{i:04d}", "name": p.get("name") or "", "name_en": p.get("name_en") or "", "featurecla": p.get("featurecla") or "", "scalerank": p.get("scalerank")}
        rivers.append({"type": "Feature", "properties": props, "geometry": mapping(g)})
    write_fc("world_rivers", rivers)

    src = load("ne_10m_lakes")["features"]
    lakes = []
    for i, f in enumerate(src):
        p = f["properties"]
        g = shape(f["geometry"])
        if not is_area(g):
            continue
        g = g.simplify(0.003)
        props = {"id": f"l{i:04d}", "name": p.get("name") or "", "name_en": p.get("name_en") or "", "name_zh": p.get("name_zh") or "", "featurecla": p.get("featurecla") or "", "scalerank": p.get("scalerank")}
        lakes.append({"type": "Feature", "properties": props, "geometry": mapping(g)})
    write_fc("world_lakes", lakes)

    # ---------------- search index ----------------
    (ROOT / "data" / "builtin" / "_search_world.json").write_text(
        json.dumps(search + search1, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("search entries", len(search) + len(search1), "elapsed", round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    main()
