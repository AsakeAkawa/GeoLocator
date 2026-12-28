"""Lazy loader for bundled world/China GeoJSON layers and the place-name search index."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from shapely.geometry import shape

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "builtin"

WORLD_KEYS = ["world_countries", "world_admin1", "world_places", "world_rivers", "world_lakes"]
CHINA_KEYS = ["china_admin1", "china_admin2", "china_admin3", "china_south_sea",
              "china_rivers_osm", "china_lakes_osm", "china_rivers_major_osm", "china_lakes_major_osm"]
ALL_KEYS = WORLD_KEYS + CHINA_KEYS

_PUNCT = re.compile(r"[\s\-_'’.·•,，、()（）\[\]【】]")


def norm_name(s: str) -> str:
    return _PUNCT.sub("", str(s).strip().lower())


@dataclass
class Feature:
    geom: object
    props: dict
    _anchor: tuple | None = field(default=None, repr=False)

    def anchor(self):
        """A representative lon/lat anchor used for automatic labels."""
        if self._anchor is not None:
            return self._anchor
        p = self.props
        lp = p.get("label_point")
        if lp and len(lp) == 2:
            a = (float(lp[0]), float(lp[1]))
        elif self.geom.geom_type == "Point":
            a = (float(self.geom.x), float(self.geom.y))
        else:
            try:
                rp = self.geom.representative_point()
                a = (float(rp.x), float(rp.y))
            except Exception:
                a = None
        self._anchor = a
        return a


class DataStore:
    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir) if data_dir else DATA_DIR
        self._layers: dict[str, list[Feature]] = {}
        self._tile_cache: dict[tuple, list[Feature]] = {}
        self._search: list[dict] = []
        self._norm_names: list[tuple[list[str], dict]] = []
        self._load_search()

    # ------------------------------------------------------------------ search
    def _load_search(self):
        entries: list[dict] = []
        wp = self.data_dir / "_search_world.json"
        cp = self.data_dir / "_search_china.json"
        if wp.exists():
            entries += json.loads(wp.read_text(encoding="utf-8"))
        if cp.exists():
            entries += json.loads(cp.read_text(encoding="utf-8"))
        # DataV already supplies mainland China / Taiwan / HK / Macau admin1, so drop
        # duplicate Natural Earth entries for those areas.
        filtered = []
        for e in entries:
            if e.get("layer") == "world_admin1" and e.get("country") in ("CHN", "TWN", "HKG", "MAC"):
                continue
            filtered.append(e)
        # Chinese alias for the country entry
        for e in filtered:
            if e.get("layer") == "world_countries" and e.get("country") == "CHN":
                names = e.setdefault("names", [])
                names += ["中国", "中华人民共和国", "China", "PRC"]
        filtered.append({
            "id": "world:world", "layer": "__world__", "feature_index": 0, "name": "世界", "name_zh": "世界",
            "level": "world", "level_rank": 0, "country": "", "bbox": [-180, -55, 180, 84],
            "names": ["世界", "全球", "world", "globe", "earth"],
        })
        self._search = filtered
        for e in filtered:
            ns = []
            for n in e.get("names", []) + [e.get("name", "")]:
                nn = norm_name(n)
                if nn and nn not in ns:
                    ns.append(nn)
            self._norm_names.append((ns, e))

    def all_entries(self):
        return self._search

    def search(self, query: str, limit: int = 30) -> list[dict]:
        qn = norm_name(query)
        if not qn:
            return []
        scored = []
        for names, e in self._norm_names:
            best = 0.0
            for n in names:
                if not n:
                    continue
                if n == qn:
                    s = 100.0
                elif n.startswith(qn):
                    s = 86.0 - min(8.0, (len(n) - len(qn)) * 0.5)
                elif qn in n:
                    s = 72.0 - min(8.0, (len(n) - len(qn)) * 0.3)
                else:
                    s = 0.0
                if s > best:
                    best = s
            if best > 0:
                scored.append((best - 0.35 * e.get("level_rank", 3), e))
        # fuzzy fallback if nothing strong found
        if not scored or max(s[0] for s in scored) < 72:
            for names, e in self._norm_names:
                best = 0.0
                for n in names:
                    if abs(len(n) - len(qn)) > 2 or not n or n[0] != qn[0]:
                        continue
                    try:
                        ratio = SequenceMatcher(None, qn, n).ratio()
                    except Exception:
                        ratio = 0
                    if ratio >= 0.72:
                        best = max(best, 50.0 * ratio)
                if best > 0:
                    scored.append((best - 0.35 * e.get("level_rank", 3), e))
        scored.sort(key=lambda t: (-t[0], t[1].get("level_rank", 9), t[1].get("name", "")))
        out, seen = [], set()
        for sc, e in scored:
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            item = dict(e)
            item["_score"] = round(sc, 1)
            out.append(item)
            if len(out) >= limit:
                break
        return out

    # ------------------------------------------------------------------ layers
    def get_layer(self, key: str) -> list[Feature]:
        if key in self._layers:
            return self._layers[key]
        p = self.data_dir / f"{key}.geojson"
        cache = self.data_dir / "cache" / f"{key}.pkl"
        cache_gz = self.data_dir / "cache" / f"{key}.pkl.gz"
        # fast binary geometry caches (plain for the normal layers; gzipped for the large OSM water layers)
        use_cache = None
        for cp in (cache, cache_gz):
            if cp.exists() and (not p.exists() or cp.stat().st_mtime >= p.stat().st_mtime):
                if use_cache is None or cp.stat().st_mtime > use_cache.stat().st_mtime:
                    use_cache = cp
        if not p.exists() and use_cache is None:
            self._layers[key] = []
            return []
        feats = None
        if use_cache is not None:
            try:
                import gzip, pickle
                opener = gzip.open if use_cache.name.endswith(".gz") else open
                with opener(use_cache, "rb") as fh:
                    feats = pickle.load(fh)
            except Exception:
                feats = None
        if feats is None and not p.exists():
            # cache may be split into 2° tile files (large OSM water layers); reassemble on demand
            tiled = self.data_dir / "cache" / "tiles" / key
            if tiled.is_dir():
                try:
                    import gzip, pickle
                    feats = []
                    seen = set()
                    for tp in sorted(tiled.glob("*.pkl.gz")):
                        with gzip.open(tp, "rb") as fh:
                            got = pickle.load(fh)
                        for f in got:
                            fid = f.props.get("id")
                            if fid is not None:
                                if fid in seen:
                                    continue
                                seen.add(fid)
                            feats.append(f)
                except Exception:
                    feats = None
            if feats is None:
                self._layers[key] = []
                return []
            self._layers[key] = feats
            return feats
        if feats is None:
            if not p.exists():
                self._layers[key] = []
                return []
            fc = json.loads(p.read_text(encoding="utf-8"))
            feats = []
            for f in fc.get("features", []):
                g = f.get("geometry")
                if not g:
                    continue
                try:
                    geom = shape(g)
                except Exception:
                    continue
                if geom.is_empty:
                    continue
                feats.append(Feature(geom=geom, props=f.get("properties", {})))
            try:
                import pickle
                cache.parent.mkdir(parents=True, exist_ok=True)
                with open(cache, "wb") as fh:
                    pickle.dump(feats, fh, protocol=5)
            except Exception:
                pass
        self._layers[key] = feats
        return feats

    def get_layer_tiles(self, key: str, geo_bbox) -> list[Feature] | None:
        """Load only the 2-degree feature tiles intersecting a WGS84 bbox (large water layers).

        Returns None when no tiled cache exists for this key, so callers can fall back to get_layer().
        """
        base = self.data_dir / "cache" / "tiles" / key
        if not base.is_dir() or geo_bbox is None:
            return None
        try:
            import gzip, pickle
            lo0, la0, lo1, la1 = [float(v) for v in geo_bbox]
            grid = 2.0
            ix0 = max(0, int((lo0 + 180.0) // grid)); ix1 = min(179, int((lo1 + 180.0) // grid))
            iy0 = max(0, int((la0 + 90.0) // grid)); iy1 = min(89, int((la1 + 90.0) // grid))
            out = []
            seen = set()
            for iy in range(iy0, iy1 + 1):
                for ix in range(ix0, ix1 + 1):
                    p = base / f"{ix}_{iy}.pkl.gz"
                    if not p.exists():
                        continue
                    got = self._tile_cache.get((key, ix, iy))
                    if got is None:
                        with gzip.open(p, "rb") as fh:
                            got = pickle.load(fh)
                        self._tile_cache[(key, ix, iy)] = got
                    for feat in got:
                        fid = feat.props.get("id")
                        if fid is not None:
                            if fid in seen:
                                continue
                            seen.add(fid)
                        try:
                            b = feat.geom.bounds
                            if b[2] < lo0 or b[0] > lo1 or b[3] < la0 or b[1] > la1:
                                continue
                        except Exception:
                            continue
                        out.append(feat)
            return out
        except Exception:
            return None

    def entry_feature(self, entry: dict) -> Feature | None:
        layer = entry.get("layer")
        if layer in (None, "__world__"):
            return None
        feats = self.get_layer(layer)
        i = entry.get("feature_index", -1)
        if 0 <= i < len(feats):
            return feats[i]
        return None

    def load_all(self):
        for k in ALL_KEYS:
            self.get_layer(k)
