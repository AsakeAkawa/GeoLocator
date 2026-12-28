# GeoLocator · 研究区位图工坊

**v1.0.0** · Windows x64 · 面向论文作者与研究生的离线优先桌面 GIS 区位图工具

一个**离线、轻量、面向论文作者**的桌面小工具：输入一个研究区名称，自动配好边界、地形底图、区位小图、投影与整饰；随后像普通制图软件一样手动微调，最后导出 **300–600 dpi 位图 / 矢量 PDF / SVG**。

定位很明确：**替代 ArcGIS / QGIS 里反复调“研究区位图”的繁琐流程**，而不是做一个平台或 AI 产品。完全由规则与人工操作驱动，没有大模型、没有账号；离线为主（仅城市/县域主图首次获取高分辨率 DEM 时需要联网，失败自动回退内置底图）。

![GeoLocator 界面](docs/screenshot.png)

## 下载即用（v1.0.0 Release）

**推荐 Windows 10/11 x64 用户直接下载 exe，无需安装 Python、Qt、GDAL：**

➡️ **[GitHub Releases · GeoLocator v1.0.0](https://github.com/AsakeAkawa/GeoLocator/releases/tag/v1.0.0)** — 下载 `GeoLocator-1.0.0-win64.exe`

1. 双击 `GeoLocator-1.0.0-win64.exe`。这是单文件便携版，内置 Qt、Python 运行时与全部基础数据（约 330 MB 内置数据）；首次启动会解压到临时目录，等待几秒即可。
2. Release 未做代码签名，Windows SmartScreen 可能提示“已保护你的电脑”：点 **“更多信息 → 仍要运行”**。
3. 左上输入研究区名称，例如 `于都县`、`江西省赣州市`、`California`、`Japan`、`中国`、`世界`，回车。自动得到一版区位图初稿：主图 + 1–2 个区位小图（含定位框）、DEM 分层设色地形底图、行政边界、水系、图例、比例尺、指北针、经纬网、标题与数据来源。
4. 点选画布上的任何图框 / 文字 / 比例尺 / 指北针 / 图例，在右侧改属性；点左侧图层行改样式、标注与图例。左侧“＋ 添加整饰元素…”可再加元素，“＋ 添加图框”“＋ 添加图层…”可扩展版面与底图。
5. `Ctrl+E` → 选择 PNG / TIFF（300 或 600 dpi）或 PDF / SVG → 保存。

> **关于联网与缓存**：基础底图、详细水系（OSM 中国数据切块）、TIF 地形等全部随 exe / 仓库提供，离线即可运行。城市/县域主图首次默认会自动联网下载更精细的 DEM（9–13 级 Terrarium 瓦片）；下载到 `%LOCALAPPDATA%\GeoLocator\cache\` 后会一直离线复用；网络不可用时自动回退内置底图。  
> 1.0.0 已预缓存 于都县（z11）、赣州市（z10）、江西省（z9）、海淀区（z13）等主图的高清块，开箱体验这几处无需等待下载。

### 界面与视觉

界面按照 Apple 风格 design tokens（`DESIGN-apple.md`）重做，并强制为**浅色模式**：

- 仅使用 `#ffffff` / `#f5f5f7` 画布、`#1d1d1f` 墨色文字、`#7a7a7a` 辅助文字与单一 Action Blue `#0066cc`；显式设置整套 `QPalette`，Windows 本身处于深色模式时也不会出现白字落在浅色面板上。
- 左栏是 `#f5f5f7` 上的白色圆角卡片（18px 圆角、1px hairline 边框），主操作“生成区位图”和“导出地图”为蓝色胶囊按钮；右栏为白底属性检查器。
- 输入框 / 下拉框 / 数字框统一白底、8px 圆角、蓝色聚焦描边；复选框与下拉/微调箭头使用 `assets/icons/` 中自绘的浅色图标。
- 英文/数字优先使用随项目附带的 Inter（SIL OFL，`assets/fonts/`），中文回退到 Microsoft YaHei UI。

## 从源码运行

**环境**：Windows 10/11 64 位，Python 3.11+（本机验证于 Python 3.14.2）。Qt/PySide6 与所有地理库都列在 `requirements.txt` 中。

```powershell
git clone https://github.com/AsakeAkawa/GeoLocator.git
cd GeoLocator
python -m pip install -r requirements.txt
python main.py            # 或双击 run.bat
python main.py --smoke-test .tmp\smoke   # 无需界面交互的打包/环境自检（生成 100dpi PNG）
```

开发机可保留一个本地的 `.deps/`（PySide6-Essentials 6.12.1 轮子解包目录）以实现免安装 Qt；**GitHub 仓库不包含 `.deps/`**，`requirements.txt` 已包含 PySide6-Essentials，可正常重新安装。仓库包含约 333 MB 的内置数据与示例导出（用于离线运行与预览）；如只需使用成品，直接下载 exe 即可。

## 已实现的功能（对照需求）

| 需求 | 实现 |
|---|---|
| ① 内置基础数据 | 中国省/地/县三级边界（DataV GeoAtlas）；世界国界、一级行政区、主要城市、河流、湖泊（Natural Earth 10m 简化）；**中国境内详细河流/湖泊/水库（OpenStreetMap / HOT Waterways of China，2026-10-09 快照，ODbL）**；世界 + 中国精细两级 DEM 地形底图：按高程连续分层设色（低地绿 → 丘陵黄褐 → 高原棕灰 → 高山浅灰白）并叠加山体阴影（Mapzen/AWS Terrarium），不透明度可调；南海诸岛与九段线。内置数据全部离线；**城市/县域主图会自动联网下载更高分辨率 DEM（约按 300 dpi 选 9–13 级），缓存后离线，失败则回退内置底图**。 |
| ② 输入研究区自动成图 | 支持中文/英文名、短名、全名、层级名；重名（如“吉林”“鼓楼区”）弹出候选列表双击选择；自动匹配边界、留边、选投影、排版、加整饰。内置“世界”全图入口。 |
| ③ 手动调整 | 画布点选；拖动文字/比例尺/指北针/图例；图框内拖动平移、滚轮缩放、Shift+拖动或拖蓝色名称条/边框移动图框。**每个图框的 X / Y / 宽 / 高 可分别修改，每个图框可各自独立调整**：右下角手柄默认自由缩放（宽高独立），按住 Shift 保持比例；右侧另有“按地图内容适配宽高比”。图框可各自设置投影、经纬网、背景、图层成员；图层样式/标注/图例编辑；整饰文字/字号/字体/颜色/加粗等；32 步撤销重做。 |
| 添加与删除 | 左栏“＋ 添加图框”复制当前图框为新图框；图框属性底部“删除这个图框”；左栏“＋ 添加整饰元素…”加文本框 / 标题 / 数据来源 / 比例尺 / 指北针 / 图例；选中整饰元素或图框后 `Delete` 可删除；左栏“＋ 添加图层…”可导入自己的矢量/点位，或**恢复删除过的内置底图图层**；图层属性底部“从工程移除这个图层”对自定义和内置图层都可用。删除后均可用 Ctrl+Z 撤销。 |
| 整饰元素拖拽缩放 | 选中文字 / 比例尺 / 指北针 / 图例后，右下角出现蓝色手柄，拖动即可整体缩放该元素；也可在右侧改“整体缩放 %”。图例的字号、色块与底框同步缩放；比例尺的长度、条高、字号与读数一起按比例更新（读数仍符合地图比例）；指北针和文字一起缩放。 |
| 图框智能对齐 | 移动任意图框时，它的上/下/左/右边界或中心线，与其它图框的边界/中心线、页面边界或页面中心线相距 ≤ 6 屏幕像素时自动吸附，并显示蓝色虚线辅助线；继续拖动可脱离吸附，松手后辅助线消失。 |
| 经纬网与边线样式 | 每个图框可独立设置**经纬网颜色、线宽（pt）、间隔**，以及**图框边线颜色、线宽（pt）**，在右侧“经纬网与图框”中修改。 |
| ④ 投影 | 基于当前图框地理范围的规则推荐（给出候选 + 理由）：全国/跨省 → 中国 Albers（105°E，25°N/47°N）；省域 → 按范围定制的 Lambert / Albers；市县级 / 中国境内局地 → CGCS2000 高斯-克吕格 3°带，其他 → UTM；世界 → Equal Earth / Robinson。可手动从常用列表选，或输入 EPSG 码 / PROJ 串。每个图框独立投影，切换时尽量保持当前地理范围。 |
| 整饰要素 | 比例尺（**无底框**，文字带白色描边；随图框缩放/平移/投影自动重算；4 种样式：经典黑白条 / 双排棋盘格 / 开口刻度线 / 极简线段）；指北针（按图框投影在参考点的经线方向求真北；4 种样式：双色指北针 / 线框箭头 / 罗盘环 / 粗体 N）；经纬网（自动间隔，沿图廓标注经纬度，颜色/线宽可定制）；标题、图例（自动条目）、数据来源/审图号文字。均可添加、删除、拖动、拖动改大小。 |
| 字体字号 | 所有文字使用 pt 字号；内置字体下拉（SimSun / Microsoft YaHei / SimHei / KaiTi / FangSong / Times New Roman / Arial 等，也可输入系统字体名）。标注自动避让。 |
| 300–600 dpi | PNG / TIFF 可选 300 或 600 dpi（也可在导出对话框手动输入 72–1200）；导出会显示输出像素数；TIFF 使用 LZW 压缩并写入 DPI 标签。 |
| 矢量 PDF | PDF 与 SVG 为矢量输出：边界、图框、比例尺、指北针、图例、文字轮廓均为矢量，只有 DEM 地形底图是位图。字形转为曲线，不依赖对方机器字体。 |
| 导入自己的数据 | `.shp`（含同目录 .dbf/.shx/.prj）、`.geojson/.json`、`.csv`（需 lon/lat、lng/latitude、经度/纬度列之一；也认 x/y）。导入到当前图框，自动识别点/线/面与默认符号；可选择标注字段，改颜色/线宽/符号形状/大小/线型；支持非 WGS84 矢量自动重投影。 |
| 工程管理 | 保存/打开 `.gloc.json`（含图层、内联几何、样式、图框、整饰、投影、导出页面）；最近不用数据库；示例工程见 `examples/`。 |

### 内置图层的默认样式与显示逻辑

- 图层全局只有一份样式；左侧图层列表是**当前图框**的图层成员关系（勾选 = 在该图框显示）。例如主图默认用“中国精细”地形，而世界小图用“世界”地形，不会重复叠加。
- 自动生成的图层：`base_countries`（陆地底色/国界）、`terrain_world`、`terrain_china`、`world_lakes`、`world_rivers`、`world_admin1`、`world_places`、`cn_prov`、`cn_city`、`cn_county`、`cn_lakes`（OSM 详细水面）、`cn_lakes_major`（主要水面）、`cn_rivers`（OSM 详细河线）、`cn_rivers_major`（主要河流）、`cn_southsea`、`study_area`（研究区，仅红色边界、不填充）及每个小图一个 `loc_*`（定位范围轮廓，红色）。
- 区县主图用 `cn_lakes` + `cn_rivers`（全量详细水系）；城市主图用 `cn_lakes` + `cn_rivers_major`；省域主图用 `cn_lakes_major` + `cn_rivers_major`；中国全国/国外/世界图沿用 Natural Earth 10m 概览水系。`cn_county` 通过 `Layer.clip_to="study_area"` 只显示研究区内部；未启用研究区的小图/其他图框按原样。旧工程加载时会自动把旧的橙色默认填充迁移为无填充，并补上县界裁剪设置。
- 默认标注：省级界、地级界等只在主图标注（小图由题注说明内容）；世界国名、州省名等在相应的主图/小图里按尺度自动出现或省略。可在图层属性里任意开关、换字段、改字号/颜色/加粗。
- 研究区只画红色空心边界（不填充），让 DEM 分层设色与水系清晰显示；颜色/描边/填充仍可在“研究区”图层属性里修改。县级行政区图层只显示研究区内部的县界（`clip_to="study_area"`）。

## 自动版式与投影规则

自动成图时按研究区类型套用不同层级模板：

- 县/区：主图 + 省域 + 中国（GPS/高斯-克吕格局部投影）；定位框为所在地级市，国家级小图定位框为省。
- 地级市：主图 + 省域 + 中国；定位框为本地级市 / 省。
- 省：主图 + 中国 + 世界；世界小图定位框为中国。
- 中国：主图（中国 Albers）+ 世界（中国高亮）。
- 其他国家：主图（按其范围的区域等角/等积圆锥或 UTM）+ 世界（该国高亮）。
- 美国等国家的一级行政区（如 `California`）：主图 + 国家 + 世界。
- `世界`：单幅 Equal Earth 世界全图，含地形、湖泊、河流、国名。
- 国家目标若带有很远的海外领地（Natural Earth 常把法国本土与法属圭亚那、挪威与布韦岛放在同一几何里），主图取“最大陆块 + 距其 2500 km 内的岛屿”决定范围与投影，避免把主图拉成跨半个地球的细条；`France`、`Norway`、`United States` 等已验证。超宽或跨日期变更线的国家（Russia、United States 含阿拉斯加/阿留申）优先用 Equal Earth 世界等积投影展示。
- 自动推荐规则补充：跨经度超过 100° 的大范围/跨日期变更线 → Equal Earth（首选）/ 区域 Albers / 区域 Lambert；避免圆锥投影在高纬跨缝处的裁剪问题。

页面默认 180 × 140 mm；顶部留标题带，底部留数据来源行。自动初稿的每个图框按投影后范围的长宽比生成；之后你可以独立移动/改变任意一个图框的宽高。**改变图框形状时，内图的范围会同步调整为新框形，始终填满图框，不出现上下/左右白边，也不拉伸地图**——拖大多看周边、拖小收紧视野；直接输入宽/高与切换投影时同样自动适配。需要等比时按住 Shift 拖动图框手柄。标题、图例、比例尺、指北针、来源都是独立整饰元素，可任意拖动/缩放/改字。

投影候选会在右侧“投影”中实时给出（基于当前图框视野重算），**第一条为推荐**，附适用理由。切换投影后会尽量保持当前覆盖的地理范围；小图可各自独立设投影（例如主图高斯-克吕格、中国小图 Albers）。指北针按当前图框中央附近经线切向求得的“真北”旋转。

## 操作速查

| 操作 | 效果 |
|---|---|
| 点击图框内部/边框/名称条 | 选中图框（显示蓝色虚线、名称条、右下缩放柄） |
| 在图框内部拖动 | 平移地图（只改该图框的 extent，不改图幅物理位置） |
| Shift + 在图框内部拖动 / 拖蓝色名称条或边框 | 移动图框（页面 mm 坐标） |
| 拖图框右下蓝色手柄 | 自由缩放该图框（宽高独立）；内图范围随框形同步适配、无白边；按住 Shift 拖动则保持长宽比 |
| 右侧“宽 / 高”字段 | 对当前选中的图框输入任意毫米值，各图框互不影响；另有“按地图内容适配宽高比” |
| 滚轮在图框上 | 以鼠标位置为中心缩放地图视图 |
| Ctrl + 滚轮 | 缩放整个画布视图（不修改数据） |
| F / Ctrl+= / Ctrl+- | 适合窗口 / 放大视图 / 缩小视图 |
| 点击文字、比例尺、指北针、图例 | 选中并在右侧改属性；直接拖动可换位置 |
| 拖已选中整饰元素右下角的蓝色手柄 | 整体缩放该元素（图例 / 比例尺 / 指北针 / 文字）；也可改右侧“整体缩放 %” |
| 选中图框 / 文字 / 比例尺 / 指北针 / 图例后按方向键 | 每次移动 0.2 mm；`Shift + 方向键` 每次 1.0 mm（另可直接改右侧 X / Y） |
| 拖名称条/边框或在框内 Shift+拖动图框 | 靠近其它图框边/中心线或页面边界/中心时自动吸附并显示蓝色辅助线 |
| 左栏“＋ 添加图框” | 以当前图框为模板新建一个独立可调的图框（投影、extent、图层初始复制） |
| 左栏“＋ 添加图层…” | 导入 shp/GeoJSON/CSV 到当前图框，或恢复删除过的内置底图图层 |
| 左栏“＋ 添加整饰元素…” | 添加文本框、标题、数据来源/审图号、比例尺、指北针、图例 |
| Delete / Backspace | 删除选中的整饰元素或图框（最后一个图框受保护，不会删除） |
| 左侧“图框”列表 | 选择图框 |
| 左侧“图层”列表 | 勾选控制当前图框显示；点一行显示图块样式面板 |
| Ctrl+Z / Ctrl+Y | 撤销 / 重做（最多 32 步；连续滚轮缩放合为一步） |
| Ctrl+S / Ctrl+O / Ctrl+N | 保存 / 打开 / 新建工程 |
| Ctrl+E | 导出地图（PNG/TIFF/PDF/SVG，页面宽高与 DPI 可调） |
| 菜单“添加整饰” | 增加文本框、标题、数据来源/审图号、比例尺、指北针、图例 |
| 视图 → 更新主图高清地形… | 为当前主图联网下载/更新更高分辨率 DEM（也可在地形图层属性中点击按钮） |

元素添加/删除、整饰元素拖拽缩放、经纬网颜色/线宽、图框智能对齐的实现与验证数据见 [docs/elements-and-layout.md](docs/elements-and-layout.md)。

整页缩放优化、图框形状自适应与比例尺/指北针样式详见 [docs/zoom-aspect-and-cartographic-styles.md](docs/zoom-aspect-and-cartographic-styles.md)。

DEM 地形底图的生成、19 级高程色带与渲染说明见 [docs/dem-hypsometric-relief.md](docs/dem-hypsometric-relief.md)。

OSM 详细水系（来源/ODbL、筛选阈值、图层组合、性能）与研究区空心边界、县界裁剪见 [docs/osm-water-update.md](docs/osm-water-update.md)。

城市/县域主图的高分辨率 DEM（按需下载、离线缓存、自动回退）的原理、zoom 选择和实测数据也见该文档第 4 节；地形图层属性截图见 [screenshot-hires-terrain.png](docs/screenshot-hires-terrain.png)。

## 性能：之前为什么卡，以及怎么解决

主因不是地形瓦片太大，而是**每次鼠标移动触发整页重绘时都要重新构造大量矢量 `QPainterPath`**（当时约 2303 个多边形环 / 18 万顶点，整页重绘约 0.58 s；真正绘制填充/描边只有约 0.06 s）。交互事件被 0.6 s 的重绘压住，手感上就像拖不动比例尺/图例。

优化后：

- **地图框整幅位图缓存**：每个图框的底图、边界、标注、经纬网只在自身 extent/CRS/宽高/样式/图层等变化时重渲；标题、图例、比例尺、指北针和选择框实时叠加。稳态重绘从约 **580 ms → 7–20 ms**，拖整饰元素 5 个鼠标步约 56–75 ms。
- **平移预览**：拖动图框内部时先平移缓存位图（7–10 ms/步），松手后仅重渲该图框（实测约 114 ms）。
- **滚轮缩放预览**：缩放中先用旧位图映射（约 9 ms/步），停 220 ms 后自动换成清晰帧；撤销仍在停 650 ms 后合并为一步。
- **改图框大小预览**：拖动右下角手柄时先拉伸旧位图（约 12 ms/步），松手后重渲清晰帧。
- **整页视图缩放预览（Ctrl+滚轮 / 放大视图 / 缩小视图）**：复用旧比例的图框位图拉伸预览（实测 11 ms/步），停 220 ms 后自动清晰重渲；不再每个滚轮步重画所有矢量路径。
- 地形、导出分辨率和现有图层均未降级；导出路径仍走原始高质量 `draw_page()`。比例尺/指北针/图例的命中区域外扩 6 px，并新增方向键微调（0.2 mm，Shift 1 mm），作为鼠标拖动的补充。
- 整饰元素的拖拽缩放只改元素自身的整体缩放（实时绘制，不走图框缓存），拖动过程仍为毫秒级；图框吸附计算仅比较少量边界/中心坐标，不触发额外的地图重渲。

诊断方法、代码路径、前后计时见 [docs/performance.md](docs/performance.md)。

## 数据来源与合规提醒

| 数据 | 来源 | 备注 |
|---|---|---|
| 中国省/市/县行政边界 | 阿里云 DataV.GeoAtlas（`geo.datav.aliyun.com/areas_v3/bound`） | 公开 GeoJSON；开发/科研参考。已在构建时简化；如正式发表涉及国界的地图，建议换用自然资源部标准地图服务或天地图等权威版本，并按要求标注审图号。 |
| 世界国界、一级行政区 | Natural Earth 1:10m Admin 0 / Admin 1 | 公有领域；Douglas–Peucker 简化后打包。 |
| 世界城市、河流、湖泊 | Natural Earth 1:10m populated places / rivers / lakes | 公有领域；简化后打包。境外、世界图以及中国全国概览图使用此概览水系。 |
| 中国详细河流、湖泊、水库 | OpenStreetMap contributors / HOT *Waterways of China*（HDX `hotosm_chn_waterways`，2026-10-09 快照） | **© OpenStreetMap contributors，ODbL 1.0**。中国境内：详细河线 221,325 条、水面 99,555 个；另有主要河流 72,476 条、主要水面 17,908 个用于城市/省域。数据已构建为 `data/builtin/cache/tiles/china_*_osm/` 的 2° 空间分块 `.pkl.gz`（1,190 个文件，约 151 MB），渲染时只加载图框范围内的分块；构建脚本 `tools/build_water_osm.py`（需网络、`.cache/water` 需约 2 GB 临时空间）。 |
| DEM 地形分层设色 | Mapzen / AWS Terrain Tiles（Terrarium 编码，基于 SRTM/ASTER/ETOPO 等数字高程模型） | 世界为 z5 块平均到 4096²；中国精细层为 z7 原生 6144×4864；EPSG:3857。输出 4 波段 RGBA：RGB = 按高程连续分层设色 × 西北向山体阴影，A = 陆地掩膜。 |
| 投影、地理计算 | pyproj / PROJ、shapely、rasterio | 开源库。 |

**正式出版注意**：工具默认保留“数据来源：…　审图号：________”文字（可编辑）。本工具不代替地图审核；涉及中国国界、省界、南海诸岛等的正式出版物请以自然资源部标准地图为准并填写审图号。工具中的数据来源仅用于开发与科研参考。DEM 精度为概览级（全国 z5 约 5–10 km/像素，中国 z7 约 1.2 km/像素），省级/全国图足够作为地形底纹，县级大比例尺地形请导入更精细的 DEM/底图或把地形图层关闭。

## 工程与输出文件

- 工程文件：`.gloc.json`（UTF-8，JSON）。导入的自定义图层几何会内联进工程，因此移动工程文件不会丢数据；内置图层只存引用。
- 示例：
  - `examples/yudu_region.gloc.json` — 于都县默认初稿（生成后直接保存）。
  - `examples/yudu_with_samples.gloc.json` — 同上，叠加了 `examples/import/` 的样点、样区、样线（CSV/GeoJSON/Shapefile 各种来源）。
  - `examples/world_map.gloc.json` — 世界地图示例。
  - `examples/import/` — 可用来练习导入的样例文件（CSV、GeoJSON、Shapefile、线/面）。
  - `examples/output/` — 实际导出的样例：`yudu_region_300dpi.png`、`yudu_region_600dpi.png`、`yudu_region_600dpi.tif`、`yudu_region.pdf`、`yudu_region.svg`、`yudu_with_samples.png`、`world_map_300dpi.png`。
- 自动验证记录：`docs/validation.md`（尺寸、DPI、文件大小、PDF 页尺寸/图元数、导入往返等）。`tests/` 保留了程序化界面测试的截图与导出验证图。

## 目录结构

```
geo_locator/
├─ main.py / run.bat          # 源码入口（run.bat 供双击）；支持 --version / --smoke-test
├─ GeoLocator.spec            # PyInstaller 单文件 exe 构建配置
├─ build_files/version_info.txt  # Windows exe 的 1.0.0 文件版本资源
├─ requirements.txt / requirements-build.txt
├─ app/
│  ├─ smoke.py                # 打包自检：生成于都县初稿并导出 100dpi 预览
│  ├─ ui/mainwindow.py        # 主窗口、属性面板、菜单/工具栏、导入/导出流程
│  ├─ ui/canvas.py            # 交互画布：选择、拖动、缩放、平移、图框手柄
│  ├─ ui/dialogs.py           # 导出选项对话框
│  ├─ ui/theme.py             # 浅色 Apple 设计令牌、QSS/QPalette、应用图标
│  ├─ model/project.py        # Project / MapFrame / Layer / Element 数据模型与 JSON
│  ├─ model/autolayout.py     # 规则驱动的自动成图与版式
│  ├─ geo/crs.py              # 投影推荐、重投影、范围/单位工具
│  ├─ geo/datastore.py        # 内置数据懒加载、地名搜索/模糊匹配
│  ├─ geo/hires_relief.py     # 按需高清 DEM：下载、配色烘焙、磁盘缓存
│  ├─ geo/importer.py         # shp / GeoJSON / CSV 读入并转 WGS84
│  ├─ render/renderer.py      # QPainter 制图渲染器（屏幕+导出共用）
│  └─ export/exporter.py      # PNG / TIFF / PDF / SVG
├─ assets/                    # Inter 字体 + OFL 许可、自绘图标、geolocator.ico/png
├─ data/builtin/              # 内置边界/水系/搜索索引 + relief_*.tif + 分块缓存
├─ data/hires/                # 预置高清 DEM 块（于都/赣州/江西/海淀）
├─ examples/                  # 示例工程、导入样例、导出成品
├─ docs/                      # 界面截图、验证记录与专题文档
├─ tests/                     # 样例地图预览（重建脚本在 tools/）
├─ tools/                     # 数据重建 / 验证 / 测试脚本
└─ .deps/                     # 仅开发者本机可选用：PySide6-Essentials（.gitignore 排除）
```
## 技术路线

- **界面**：Python + PySide6（Qt 6 Widgets），Windows 桌面；无 Web 服务；除城市/县域主图自动下载的高分辨率 DEM 外不发网络请求。`app/ui/theme.py` 集中定义 design tokens 与整套浅色 QSS/QPalette，`MainWindow` 初始化时无条件应用，确保深色系统主题下仍有足够对比度。
- **画布交互性能**：`Canvas` 采用图框级 `QImage` 缓存 + 场景签名 key；平移/滚轮缩放/改图框大小时用缓存位图做轻预览，空闲后自动重渲清晰帧。整饰元素不进缓存，直接实时绘制，因此可即时拖动。
- **渲染**：`QPainter` 单套代码同时负责画布预览与全部导出。页面/元素以毫米定义，字号以 pt；绘制时统一乘 `px_per_mm`（导出时 = DPI/25.4），所以屏幕与成品布局一致、矢量 PDF/SVG 与位图一致。
- **数据**：内置 GeoJSON 经 `shapely` 构建并序列化为 pickle 几何缓存（大体积 OSM 水系统一用 2° 空间分块 `.pkl.gz`，只放缓存也可按需加载；`get_layer` 也能合并全部 tile 回退）；启动只读搜索索引；图层首次使用时懒加载。渲染前按图框的地理包围盒 + 投影后包围盒双重过滤，避免为视野外要素建路径；对 OSM 水系等 10 万+ 大图层再套 **STRtree 空间索引**按 bbox 取候选，避免每次重绘扫描全部要素。全部内置数据（含 OSM 水系缓存）离线随包，无需联网。
- **投影**：`pyproj`。推荐是规则函数（尺度/是否中国/经纬范围 → 候选与说明）。范围转换用网格采样在旧新 CRS 间近似保持覆盖区。经纬网由经纬线投影后裁剪；指北针由投影后经线切向求真北；比例尺由图框“每 mm 对应的地面米数”选择 1/2/5 整数长度。
- **DEM 地形底图**：构建脚本下载 Terrarium DEM 瓦片 → 拼接（世界 z5 块平均到 4096²，中国 z7 原生 6144×4864）→ 按 DEM 高程对 R/G/B 做连续分层设色（0–7000 m 共 19 个色标，绿→黄褐→棕灰→白）→ 用 Horn 梯度/西北向软光照计算山体阴影并乘到 RGB → 用 Natural Earth 国界栅格化陆地掩膜作 alpha → 输出 4 波段 RGBA Deflate GeoTIFF。渲染时 rasterio 重投影 4 个波段到图框 CRS/范围，正片叠底并带 LRU 缓存。
- **城市/县域高分辨率 DEM**：内置底图精度约 1.1 km/px（z7），城市主图按 300 dpi 输出只需约 30–270 m/px。`app/geo/hires_relief.py` 在生成初稿后按主图范围与尺寸自动选择更高的 Terrarium 级别（z9–z13，瓦片上限 180），后台下载并烘焙成同样的 4 波段局部 RGBA 块（`data/hires/hi_z…tif`（打包 exe 时写到 `%LOCALAPPDATA%\GeoLocator\cache\hires`），以 `layer.style["hires"]` 记在对应地形图层上），完成后自动替换主图底图；屏幕预览从高清块降采样读取，导出用足细节；小图/移出覆盖区/离线/文件缺失时自动回退内置底图。缓存命中时生成仍然秒开。
- **编辑模型**：所有操作修改同一份 `Project` 对象；撤销用 JSON 快照栈（每步足够小）。保存就是序列化该对象。
- **导出**：
  - PNG/TIFF：按 DPI 直接渲染到 `QImage`；TIFF 通过 Pillow 写 LZW；DPI 写入元数据。
  - PDF：`QPdfWriter` 一整页矢量绘制（地形为内嵌位图）。
  - SVG：`QSvgGenerator`（viewBox 对应像素画布，宽度/高度为物理 mm）。
- **依赖与版本**（本机）：PySide6 6.12.1、numpy 2.4.1、shapely 2.1.2、pyproj 3.7.2、rasterio 1.5.0、geopandas 1.1.2、pyogrio 0.12.1、Pillow 12.3.0。

### 从源码打包 Windows 单文件 exe

```powershell
python -m pip install -r requirements-build.txt
$env:PYTHONPATH = "$PWD;$PWD\.deps"
python -m PyInstaller --noconfirm --clean GeoLocator.spec
# → dist\GeoLocator.exe（无控制台窗口的单文件 exe）
dist\GeoLocator.exe --smoke-test .tmp\smoke   # 输出 .tmp\smoke\smoke-result.txt
```

`GeoLocator.spec` 会自动收集 `data/`、`assets/`、Window 版本资源图标以及 rasterio/pyogrio 的 GDAL/PROJ 数据与 DLL。exe 的下载 DEM 缓存写在 `%LOCALAPPDATA%\GeoLocator\cache`；预置高清块从包内 `data/hires/` 读取。

**v1.0.0 Release 附件**：`GeoLocator-1.0.0-win64.exe`（单文件便携版，内置约 333 MB 数据）、`SHA256SUMS.txt`。源代码在仓库的 `main` 分支；`dist/`、`.deps/`、`.builddeps/`、`.tmp/` 均不进 Git。

### 重新构建内置数据（可选）

```powershell
python tools/build_world.py      # Natural Earth 世界图层 + 搜索索引（需网络）
python tools/build_china.py      # DataV 中国省市县（需网络；已带缓存）
python tools/build_terrain.py    # Terrarium DEM → 世界/中国两级分层设色 RGBA 底图（需网络）
python tools/build_water_osm.py  # HOT/OSM 中国详细水系 → china_*_osm.pkl.gz（需网络，约 371 MB 源文件）
python tools/build_geom_cache.py # GeoJSON → pickle 几何缓存（加速启动）
```

数据构建脚本只用于开发；基础功能离线可用。唯一的联网功能是城市/县域主图的高分辨率 DEM 自动下载（首次；之后使用 `data/hires/` 缓存，离线自动回退内置底图），可在“视图 → 更新主图高清地形…”手动重试。构建/验证缓存（`.cache/`、`.wheels/`、`.devtools/`、`pipcache/` 等）已在交付前清理。`tools/` 中保留的 `validate_exports.py`、`test_cases.py`、`test_interactions.py`、`gui_smoke.py`、`test_import_loader.py`、`make_samples.py` 可用于复测。

## 验证摘要

`docs/validation.md` 为自动生成的记录。关键结果：

- GUI 自动生成“于都县”初稿约 4.2 s（含本机已缓存 zoom 11 高清 DEM 的加载与正式界面渲染；首次无缓存时先显示内置底图并在后台下载）；主图为 CGCS2000 高斯-克吕格 3°带（中央经线 117°E），并生成“江西省”“中国”两个区位小图。首次系统加载 OSM 详细水系（2°分块）另需约 0.2–1 s，随后同会话复用。
- PNG 300 dpi：2126×1654 px，DPI 元数据 300，~2.86 MB；PNG 600 dpi：4252×3307 px，~8.62 MB（高分辨率 DEM + OSM 水系使体积增大，但山脊/沟谷与水系细节明显更清晰）。
- TIFF 600 dpi：4252×3307 RGB，DPI 写入 (600,600)，LZW，~17.51 MB。
- PDF：1 页，510×397 pt（≈180×140 mm），约 233 个矢量绘制对象 + 3 个内嵌图像（DEM 地形底图），~4.81 MB；已用 PyMuPDF 回渲目视检查。
- SVG：180×140 mm，viewBox 0 0 2126 1654，约 887 个矢量图元 + 3 个图像（OSM 水系增加的线/面）。
- 导入 CSV / GeoJSON / Shapefile 的点、线、面均成功；样点自动按“名称”字段标注；保存工程再读回后图框/图层/整饰/导入几何完整。
- 自动布局覆盖 10 类检索：于都县、赣州市、江西省、海淀区、中国、Japan、California、世界、Russia、Singapore。
- 交互测试通过：拖拽平移地图、拖拽标题元素、撤销/重做、图层勾选、投影切换与撤销、导入并导出。
- **1.0.0 打包验证**：`GeoLocator.spec` 单文件 exe 打包成功（451.5 MB，版本资源 1.0.0.0）；用同一分析的 onedir 变体执行冻结运行时 `--smoke-test` 通过：于都县初稿（3 个图框/18 个图层、预置 z11 高清 DEM 命中）导出 100 dpi PNG 709×551，耗时约 6.5 s。源码侧 `gui_smoke.py`、`test_import_loader.py`、`test_interactions.py` 与 `python main.py --smoke-test` 均复测通过。
- 世界/国家/省/市县四类主图投影推荐均按预期给出；"吉林" 返回吉林省与吉林市两个候选。
- UI 重做验证（详见 `docs/ui_redesign.md`）：深色系统调色板下强制浅色主题，`WindowText=#1d1d1f`，截图与正常启动一致；复选框/下拉箭头图标正常。自由缩放 main 图框 92.21×116.00 → 104.48×121.11 mm 并可撤销；Shift 约束缩放前后长宽比均为 0.7949；“按地图内容适配宽高比”计算误差 < 1e-6。

## 已知限制（MVP 取舍）

- 不含大模型/自然语言交互；自动成图与推荐都是确定性规则。
- 世界范围只有国家级 + 一级行政区；县级只覆盖中国（DataV）。其他国家的二级以下可导入自己的矢量。
- 对含遥远海外领地的国家，主图取本土及 2500 km 内岛屿决定取景（世界小图里的高亮同样按此“本土范围”，不包含超远领地）；如需单独展示海外领地可搜索该领地（若它在世界一级行政区/国家列表中）或导入自己的矢量。
- 不支持节点级矢量编辑、旋转图框、手绘新增面/线（可导入）、标注手动拖拽或任意沿线排字；自动标注避让是简单的贪心法。
- 图框右下角手柄默认为自由宽高缩放；如果手动改成了与地图内容不一致的宽高比，地图在框内等比适配并留白（可用“按地图内容适配宽高比”恢复）。
- 地形底图为概览级 DEM（世界 z5 约 5–10 km/像素、中国 z7 约 1.2 km/像素）；只做分层设色与山体阴影，不能替代精细 DEM 分析；色带是全局固定高程色标，不随图幅自动调整。
- 数据边界是以公开 GeoJSON 为源的开发/科研底图；正式出版物请以自然资源部标准地图为准并填写审图号。
- **单文件 exe** 的体积约 452 MB（内置 Qt/Python/GDAL 与数据），首次启动需解压到系统临时目录，通常需几秒到十几秒；仅支持 Windows 10/11 x64。若单位终端限制 `%TEMP%` 解压，请改用源代码运行，或把 `%TEMP%`/`%TMP%` 指向可写目录后启动。
- 本工具在 Windows 上使用系统自带中文字体（宋体/微软雅黑等）；其他平台需自备相应字体。
