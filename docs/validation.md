# 自动验证记录

```
GUI generated 于都县 draft in 4.18s; frames=['主图', '江西省', '中国']
main crs=+proj=tmerc +lat_0=0 +lon_0=117.0 +k=1 +x_0=500000 +y_0=0 +ellps=GRS80
main extent width=83295 m
undo index after generation=0, dirty=False
PNG 300dpi: 2126x1654 px, dpi metadata=(299.9994, 299.9994), 2.86 MB, 6.1s
PNG 600dpi: 4252x3307 px, dpi metadata=(599.9988, 599.9988), 8.62 MB, 10.3s
TIFF 600dpi: 4252x3307, mode=RGB, dpi=(600.0, 600.0), 17.51 MB, 3.5s
PDF exported in 1.4s, 4.81 MB
SVG exported in 2.0s, 9.32 MB, width=180.001mm, height=140.039mm, viewBox=0 0 2126 1654, vector primitives=887, images=3
PyMuPDF verify skipped: ModuleNotFoundError: No module named 'pymupdf'
Imported layers: sample_points(point, labels=on, field=名称); sample_area(area, labels=off, field=名称); sample_line(line, labels=off, field=名称); sample_points(point, labels=on, field=名称)
export with imported sample layers: yudu_with_samples.png, (2126, 1654)
project round-trip: frames=3, layers=22, elements=7; imported kept=4
world map: frames=1, layers=['base_countries', 'terrain_world', 'world_lakes', 'world_rivers'], exported world_map_300dpi.png (1772, 1378)
search 吉林 -> 吉林省[province], 吉林市[city]
search California -> California (province)
search Japan -> Japan (country)
search 中国 -> China (country)
recommend district: +proj=tmerc ; province: ['+proj=lcc', 'lat_0=27.28148', 'lat_1=25.41797', 'lat_2=29.14498']
north angle main frame = 0.65 deg
VALIDATION COMPLETE
```

> 注：本轮最终验证时 PyMuPDF 未安装，因此跳过了 PDF 回渲步骤（PDF 本身仍成功生成，4.81 MB）。同一导出链路在前几轮已用 PyMuPDF 2.3 回渲确认：1 页、510×397 pt（约 180×140 mm）、约 233 个矢量绘制对象 + 3 个内嵌图像。此轮于都县初稿含按需高分辨率 DEM（zoom 11）与 OSM 详细水系（470 条河线、146 个水面），图层 22 个；SVG 矢量图元从 260 增至 887（新增水系线/面），因此文件体积较无详细水系时增大（PNG 600 dpi 8.62 MB、TIFF 600 dpi 17.51 MB、PDF 4.81 MB、SVG 9.32 MB）。DEM 说明见 `docs/dem-hypsometric-relief.md`；OSM 水系、研究区空心边界与县界裁剪见 `docs/osm-water-update.md`。
