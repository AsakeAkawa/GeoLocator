# 详细水系更新（OSM / HOT Waterways of China）+ 研究区只描边、县界按研究区裁剪

## 1. 为什么原来的河流/湖泊显得粗糙、不全面

- 原来的 `world_rivers.geojson` / `world_lakes.geojson` 来自 **Natural Earth 1:10m**，并且构建时又做了较重的简化（河流 `0.004°`、湖泊 `0.003°`，约 300–400 m）。Natural Earth 主要收录大江大河和大湖，中国县域/城市尺度下能看到的水系很少，小支流、中小型水库、城市河段基本没有。
- 因此在中国县域/城市主图中，原来的河流/湖泊层几乎看不到或只剩几条很粗的线。

## 2. 新的数据源

- **© OpenStreetMap contributors，ODbL 1.0**；来自 HOT（Humanitarian OpenStreetMap Team）的 *Waterways of China* 导出（HDX `hotosm_chn_waterways`）。
- 快照：**2026-10-09**（GeoFabrik CHN 提取；ODbL 许可；881,563 个要素，覆盖中国范围）。
- 下载地址：`https://production-raw-data-api.s3.amazonaws.com/ISO3/CHN/waterways/hotosm_chn_waterways_osm_geojson.zip`（371 MB，1.6 GB GeoJSON，临时缓存到 `.cache/water/`）。
- 新的构建脚本：`tools/build_water_osm.py`。它按行流式解析 GeoJSON、筛选、简化、写出 GeoJSON，再生成应用实际读取的压缩几何缓存 `data/builtin/cache/china_*_osm.pkl.gz`。

### 筛选与简化规则

**河流（线）**：仅保留 `waterway ∈ {river, stream, canal}` 且非隧道/地下/暗渠（去掉 tunnel=yes / culvert / covered / building_passage / cave / pipe / flooded）；WGS84 简化容差 `0.00032°`（约 35 m），剔除短于约 `0.002°`（约 220 m）的碎段。属性包含 `id, name, name_en, name_zh, waterway, width, natural_class`。

**湖泊与水面（面）**：保留
- `water ∈ {lake, reservoir, river, canal, oxbow, stream}` 且面积 ≥ 0.01 km²；
- `water=pond` 且面积 ≥ 0.05 km²（较大的池塘）；
- 没有 `water` 标签的 `natural=water` 水体且面积 ≥ 0.05 km²（OSM 中大量无标签湖泊/水库）。

简化容差 `0.00035°`（约 35 m），属性包含 `id, name, name_en, name_zh, water, natural_class, area_km2`。

### 产出与大小

| 数据 | 要素数 | 说明 |
|---|---:|---|
| `china_rivers_osm` | **221,325** 条线 | 开放河段/溪流/运河，简化后共约 350 万顶点 |
| `china_lakes_osm` | **99,555** 个面 | 湖泊/水库/河面/运河面等 |
| `china_rivers_major_osm` | **72,476** 条线 | 仅 `waterway=river`；城市/省域用 |
| `china_lakes_major_osm` | **17,908** 个面 | 面积 ≥ 0.5 km²；省域/主要水面用 |

> 交付包只包含这 4 套 **2° 空间分块缓存**（`data/builtin/cache/tiles/<源名>/<ix>_<iy>.pkl.gz`，共 1,190 个文件、约 151 MB），不含 219 MB 的 GeoJSON 中间文件和单文件 `.pkl.gz`；每个要素按其 bbox 写入所有相交网格（长河流会跨多个网格）。`DataStore.get_layer_tiles(source, geo_bbox)` 只读取与当前图框 bbox 相交的 2° 网格（含按要素 bbox 的二次过滤与按 `id` 去重），因此于都县主图只加载几十 KB～几百 KB 的水系，而不是全套 32 万要素。`DataStore.get_layer()` 仍可通过 `.pkl.gz` 或（缺少单文件缓存时）合并全部 tile 加载完整图层，供工具/导出以外用途使用。重新运行 `python tools/build_water_osm.py` 会重新生成 GeoJSON、单文件压缩缓存与空间分块缓存。旧工程/其他机器上没有这些缓存时，对应图层为空但不影响边界底图。

## 3. 新的 OSM 水系图层与默认使用层级

新增内置图层（`app/model/autolayout.py`）：

| 图层 id | 名称 | source | 默认用于 |
|---|---|---|---|
| `cn_lakes` | 湖泊与水库（OSM 详细） | `china_lakes_osm` | 区县级、城市级主图 |
| `cn_rivers` | 河流（OSM 详细） | `china_rivers_osm` | 区县级主图 |
| `cn_rivers_major` | 河流（主要） | `china_rivers_major_osm` | 城市级、省域主图（**样式 `min_length_km: 10`**，即线长约 ≥ 10 km 的河段才画） |
| `cn_lakes_major` | 湖泊与水库（主要） | `china_lakes_major_osm` | 省域主图 |

默认组合：
- **区县**：`cn_lakes` + `cn_rivers`（水系全量，例如于都县范围有约 **470 条河线**、**146 个水面**）
- **城市**：`cn_lakes`（详细水库/湖泊）+ `cn_rivers_major`（≥10 km 主要河道；例如赣州市范围约 **469 条河线** + **1,121 个水面**）
- **省域**：`cn_lakes_major` + `cn_rivers_major`（经过长度过滤后，江西省范围约 **2,572 条河线**；避免几千条小溪把省图变成蓝网）
- **中国全国图**：仍用 Natural Earth 的 `world_lakes` / `world_rivers`（全国尺度下 OSM 微观河网过密）
- **国外/世界**：沿用 Natural Earth 10m 的 `world_rivers` / `world_lakes`；国家/一级行政区主图现在也默认显示这两层
- 区位小图（inset）不挂 OSM 详细水系，保持清晰

**视觉**：河流 `#5f9fbd`，线宽 0.38 pt（主要河流 0.42 pt）；湖泊 `#a9cfe2`（90% 填充）、边线 `#6b9cb4` 0.22–0.26 pt。OSM 水系标签默认关闭，可在图层属性里启用标注（部分河流/湖泊有名称）。

**数据来源署名**：画布默认数据来源文字更新为：
`数据来源：阿里云 DataV（中国行政区划）；Natural Earth（世界）；Mapzen / AWS Terrain Tiles（DEM）；© OpenStreetMap contributors（水系，ODbL）　　审图号：__________`
字号略降为 5.3 pt 以保持单行。

## 4. 性能处理（空间分块 + 空间索引）

- **2° 空间分块缓存**：全量 OSM 水系有 32 万要素；若每次启动都加载全套 `.pkl.gz`，单 rivers 约 2.2 s、lakes 约 1.1 s（四套合计约 4.5 s）。改为 `data/builtin/cache/tiles/<源名>/<ix>_<iy>.pkl.gz` 后，渲染器对每个图框按 padded 地理 bbox 只加载相交的 2° 网格并二次过滤/去重。于都县主图实测第一次加载水系 tile 约 **0.17 s（rivers）+ 0.05 s（lakes）**，候选从 221,325/99,555 降到 816+290 个（bbox 内有效候选再按需裁剪/投影）。
- `DataStore.get_layer_tiles()` 缓存每个已加载 tile；对旧的 `.pkl` / `.pkl.gz` 或完整 GeoJSON 加载路径仍保留回退。`Renderer._projected_features()` 对普通大图层还保留 **STRtree 空间索引**作为 fallback。
- 100 dpi 整页渲染实测（包含 DEM 栅格重投影与首次高分辨率块读取，数字会随 OS / 缓存状态波动）：最终回归 `test_cases.py`（同一进程顺序跑完 10 个样例）的主图 render 时间为于都县 **约 4.3 s**、赣州市 **约 2.8 s**、江西省 **约 5.3 s**；同一图幅随后再次重渲的典型耗时约为 **0.7–1.0 s / 1.1–1.8 s / 2.8–3.8 s**。没有 OSM 水系时全页约 0.5–1 s（首个 DEM 栅格重投影另计）；首帧的大头是 DEM 4 波段重投影与数百个水面/河线的矢量路径绘制，水系数据加载本身已从约 3.3 s 降到约 0.2 s。
- 省域图水网要素多，后续重渲仍约 3–4 s；为此省域默认用主要河流（10 km 阈值）和主要水面（≥0.5 km²），把江西省内河线从 25,086 条压到约 2,572 条。若需要更快，可调大 `min_length_km` 或删减 `cn_lakes_major` 的阈值后再生成主要子集。
- 注意：上述“首次”是全新进程的首次；同一 `DataStore`/`Renderer` 会话内对同一图幅再次渲染会命中逐要素投影缓存，接近“后续”的耗时。

## 5. 研究区只显示边界（不填充）

- `autolayout` 默认 `study_area` 样式改为：
  - `fill = "none"`、`fill_opacity = 0.0`
  - 描边 `#c43d1c` 1.3 pt（比原 1.15 pt 略加粗，弥补无填充后的视觉弱化）
- 图例中的研究区符号也自动变成**红色空心边框**。
- 仍可在图层属性里手动改填充/描边（用户自定义）。旧工程加载迁移：`Project.from_dict()` 若检测到旧的默认填充色 `#e8552f`，自动改为 `fill=none, fill_opacity=0`，描边不足 1.3 时补到 1.3；若用户已改过其他填充色则保留自定义。

## 6. 县级行政区只显示研究区内部

- `Layer` 新增可选字段 `clip_to: str | None = None`，`cn_county` 默认为 `"study_area"`。
- 渲染时 `Renderer._projected_features(..., clip_geom=study_area 的并集)` 对每个县多边形先做 `intersection(study_area_geom)`，只投影/绘制结果，结果按 `(src_tag, feature_index, crs, clip_tag)` 缓存。
- `_clip_cache` 缓存研究区并集；对研究区外的县不再绘制 **边界和标注**。
- 效果：
  - 于都县主图中，图框内的 13 个县级要素经裁剪只剩与于都县范围重叠的 7 个（其中只有于都县自身是面，邻居只剩与研究区重合的边段），研究区外不再出现邻县县界。
  - 赣州市主图中，市域外县界消失，市域内各区县界保留。省级主图若在左侧图层中勾选县级行政区，也只会出现省域内部的县界。
- 旧工程加载迁移：若 `cn_county` 的 JSON 缺少 `clip_to` 字段，则自动补为 `"study_area"`。新工程默认自带该字段。

`_build_layer_props()` 对带有 `clip_to` 的图层会显示提示：“只显示「研究区」范围内部的部分（按范围裁剪）。”

## 7. 验证摘要

- 重新运行 `tools/test_cases.py`：10 类样例全部渲染成功，预览更新于 `tests/previews/`。
- 于都县主图：470 条 OSM 河线、146 个 OSM 水面明显示于底图上；赣州市、江西省同样出现真实水系；全省地图在图例/底部来源中带有 `© OpenStreetMap contributors（水系，ODbL）`。
- `Element`/`Layer` 序列化字段 round-trip 通过；旧工程加载迁移见上。
- 最终导出回归记录见 `docs/validation.md`；DEM 与高分辨率缓存见 `docs/dem-hypsometric-relief.md`。

## 8. 许可与限制

- **OpenStreetMap 数据：© OpenStreetMap contributors，ODbL 1.0**。公开成果请保留来源署名；若再分发衍生数据库，请遵守 ODbL 的相同方式共享要求。工具已在画布底部数据来源中自动加入署名。
- OSM 数据完整性随志愿者覆盖而变：城市、东部人口密集区较完整，西部/无人区的小溪、小水体可能缺失或较旧。筛选会去掉微小水体/极短碎段；如需更细，可调小 `tools/build_water_osm.py` 里的阈值重新构建并重新生成缓存。
- 详细水系只覆盖**中国境内**；境外和世界地图仍使用 Natural Earth 10m。全国尺度使用 Natural Earth 概览水系以维持清晰度。
- 首次加载全量 OSM 水系会多花约 3 s（每会话一次）；首次生成后同会话很快。缓存只存在本机 `data/builtin/cache/`，可重新构建。
