"""Build China province / prefecture / county layers from DataV GeoAtlas public GeoJSON.

Run:  python tools/build_china.py
Caches raw responses under .cache/datav; writes simplified GeoJSON to data/builtin.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
from shapely.geometry import mapping, shape
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache" / "datav"
OUT = ROOT / "data" / "builtin"
BASE = "https://geo.datav.aliyun.com/areas_v3/bound/"
CACHE.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)

session = requests.Session()
session.headers.update({"User-Agent": "geo-locator-builder/1.0"})


def fetch_full(adcode):
    """Fetch boundaries with children for a province/city. Returns dict or None."""
    p = CACHE / f"{adcode}_full.json"
    if p.exists() and p.stat().st_size > 200:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    url = f"{BASE}{adcode}_full.json"
    for attempt in range(4):
        try:
            r = session.get(url, timeout=60)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            data = r.json()
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return data
        except Exception as e:
            if attempt == 3:
                print("FAILED", adcode, type(e).__name__, str(e)[:100], flush=True)
                return None
            time.sleep(1.5 * (attempt + 1))
    return None


def clean_geom(g, tol):
    if g is None or g.is_empty:
        return None
    if not g.is_valid:
        g = make_valid(g)
    try:
        g = g.simplify(tol, preserve_topology=True)
    except Exception:
        pass
    if g.geom_type != "MultiPolygon":
        try:
            from shapely.geometry import MultiPolygon
            g = MultiPolygon([g]) if g.geom_type == "Polygon" else g
        except Exception:
            pass
    return g


def short_names(name):
    out = []
    for suffix in ("维吾尔自治区", "壮族自治区", "回族自治区", "特别行政区", "自治区", "自治州", "自治县", "自治旗", "地区", "林区", "新区", "省", "市", "区", "县", "旗", "盟"):
        if name.endswith(suffix) and len(name) - len(suffix) >= 2:
            out.append(name[: -len(suffix)])
            break
    return out


def main():
    t0 = time.time()
    root_raw = CACHE / "_100000_full.json"
    if root_raw.exists():
        root = json.loads(root_raw.read_text(encoding="utf-8"))
    else:
        r = session.get(BASE + "100000_full.json", timeout=60)
        r.raise_for_status()
        root = r.json()
        root_raw.write_text(json.dumps(root, ensure_ascii=False), encoding="utf-8")

    layers = {"china_admin1": [], "china_admin2": [], "china_admin3": [], "china_south_sea": []}
    search = []
    provinces = []
    for f in root["features"]:
        p = f["properties"]
        ad = str(p.get("adcode"))
        if ad == "100000_JD":
            g = shape(f["geometry"])
            layers["china_south_sea"].append({
                "type": "Feature",
                "properties": {"id": "cn_south_sea", "name": "南海诸岛", "level": "special"},
                "geometry": mapping(g),
            })
            continue
        if p.get("level") != "province" or f.get("geometry") is None:
            continue
        provinces.append((p, f))

    def add_feature(layer, f, props, parent_adcode, tol):
        g = clean_geom(shape(f["geometry"]), tol)
        if g is None or g.is_empty:
            return
        idx = len(layers[layer])
        center = props.get("center") or props.get("centroid") or list(shape(f["geometry"]).representative_point().coords)[0]
        centroid = props.get("centroid") or center
        pp = {
            "id": f"cn_{props['adcode']}",
            "adcode": props["adcode"],
            "name": props["name"],
            "level": props["level"],
            "parent_adcode": parent_adcode,
            "center": [round(float(center[0]), 5), round(float(center[1]), 5)],
            "label_point": [round(float(centroid[0]), 5), round(float(centroid[1]), 5)],
            "children_num": int(props.get("childrenNum") or 0),
        }
        layers[layer].append({"type": "Feature", "properties": pp, "geometry": mapping(g)})
        b = [round(v, 5) for v in g.bounds]
        names = [pp["name"]] + short_names(pp["name"])
        search.append({
            "id": f"{layer}:{idx}", "layer": layer, "feature_index": idx, "name": pp["name"],
            "name_zh": pp["name"], "level": {"china_admin1": "province", "china_admin2": "city", "china_admin3": "district"}[layer],
            "level_rank": {"china_admin1": 1, "china_admin2": 2, "china_admin3": 3}[layer],
            "parent_adcode": parent_adcode, "adcode": pp["adcode"], "country": "CHN",
            "bbox": b, "names": names,
        })

    # provinces
    prov_nodes = []
    for p, f in provinces:
        add_feature("china_admin1", f, p, 100000, 0.0008)
        prov_nodes.append(p)

    # fetch all province _full concurrently
    prov_children = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fetch_full, p["adcode"]): p["adcode"] for p in prov_nodes if int(p.get("childrenNum") or 0) > 0}
        for fut in as_completed(futs):
            ad = futs[fut]
            prov_children[ad] = fut.result()
            print("province", ad, "children", len((prov_children[ad] or {}).get("features", [])), flush=True)

    city_nodes = []  # (props, parent_adcode)
    for p in prov_nodes:
        ad = p["adcode"]
        d = prov_children.get(ad)
        if not d:
            continue
        for f in d.get("features", []):
            cp = f["properties"]
            if f.get("geometry") is None:
                continue
            lvl = cp.get("level")
            cad = str(cp.get("adcode"))
            if lvl == "city":
                add_feature("china_admin2", f, cp, ad, 0.0008)
                if int(cp.get("childrenNum") or 0) > 0:
                    city_nodes.append((cp, ad))
            elif lvl == "district":
                add_feature("china_admin3", f, cp, ad, 0.0009)
            else:
                print("unexpected level", lvl, cad, cp.get("name"), flush=True)

    # fetch city children concurrently
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fetch_full, cp["adcode"]): (cp, parent) for cp, parent in city_nodes}
        for fut in as_completed(futs):
            cp, parent = futs[fut]
            d = fut.result()
            n = 0
            for f in (d or {}).get("features", []):
                fp = f["properties"]
                if f.get("geometry") is None:
                    continue
                if fp.get("level") == "district":
                    add_feature("china_admin3", f, fp, str(cp["adcode"]), 0.0009)
                    n += 1
                else:
                    print("unexpected child", cp.get("name"), fp.get("level"), fp.get("name"), flush=True)
            print("city", cp.get("name"), n, flush=True)

    for name, feats in layers.items():
        p = OUT / f"{name}.geojson"
        p.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"wrote {p.name}: {len(feats)} features, {p.stat().st_size/1e6:.1f} MB", flush=True)

    (OUT / "_search_china.json").write_text(json.dumps(search, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("search entries", len(search), "elapsed", round(time.time() - t0, 1), "s")
    print("counts", {k: len(v) for k, v in layers.items()})


if __name__ == "__main__":
    main()
