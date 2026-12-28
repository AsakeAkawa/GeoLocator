"""Create fast binary caches of built-in geometries (pickled shapely Features).

DataStore uses these when present; deleting data/builtin/cache makes it rebuild on demand.
"""
from __future__ import annotations

import json
import pickle
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shapely.geometry import shape  # noqa: E402
from app.geo.datastore import Feature, ALL_KEYS  # noqa: E402

DATA = ROOT / "data" / "builtin"
CACHE = DATA / "cache"


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    for key in ALL_KEYS:
        p = DATA / f"{key}.geojson"
        if not p.exists():
            continue
        t = time.time()
        d = json.loads(p.read_text(encoding="utf-8"))
        feats = []
        for f in d.get("features", []):
            if not f.get("geometry"):
                continue
            try:
                g = shape(f["geometry"])
            except Exception:
                continue
            if not g.is_empty:
                feats.append(Feature(geom=g, props=f.get("properties", {}) or {}))
        out = CACHE / f"{key}.pkl"
        with open(out, "wb") as fh:
            pickle.dump(feats, fh, protocol=5)
        print(f"{key}: {len(feats)} features, build {time.time()-t:.1f}s, cache {out.stat().st_size/1e6:.1f} MB", flush=True)
    t = time.time()
    with open(CACHE / "china_admin3.pkl", "rb") as fh:
        x = pickle.load(fh)
    print("load cache china_admin3", len(x), round(time.time() - t, 2), "s")


if __name__ == "__main__":
    main()
