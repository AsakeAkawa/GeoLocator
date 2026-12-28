# UI 重做记录（Apple design tokens · 强制浅色）

依据 `DESIGN-apple.md`（Apple design analysis）重做 GeoLocator 的界面，修复“亮色模式下文字发白、看不清”的问题。

## 问题根因

旧实现只给 `QMainWindow / QListWidget / 输入框 / 按钮` 写了浅色 QSS，很多 `QLabel`、`QCheckBox` 等仍使用系统调色板的 `WindowText`。Windows 处于深色模式时该角色是白色，于是出现白字落在被 QSS 刷白的背景上。

## 处理方式

- 新增 `app/ui/theme.py`：先 `QApplication.setStyle("Fusion")`，再对 **Active / Inactive / Disabled 三组状态**显式设置完整 `QPalette`（Window `#f5f5f7`、WindowText/Text `#1d1d1f`、Base `#ffffff`、Highlight `#0066cc`、HighlightedText `#ffffff`、Placeholder `#7a7a7a` 等），最后加载整套 QSS。`MainWindow.__init__` 和 `run()` 都调用 `apply_theme()`，因此即使系统主题是深色，也会强制进入浅色系统。
- Apple design tokens 落地：
  - 单一 Action Blue `#0066cc`；ink `#1d1d1f`；parchment `#f5f5f7`；canvas `#ffffff`；hairline `#e0e0e0`；muted `#7a7a7a`。
  - 字体：Inter 可变字体（随项目 `assets/fonts/Inter[opsz,wght].ttf` + OFL），中文回退 `Microsoft YaHei UI`。标题 600 字重；正文 13–14px；提示 12px。
  - 圆角：卡片 18px；珍珠胶囊 11px；主按钮/搜索框/工具按钮药丸 999px；深色 utility 按钮 8px。
  - 无装饰渐变、无卡片/按钮/文字阴影；只有画布上的“图纸”保留很轻的投影（把地图当作画面中的产品）。
  - 主 CTA：“生成区位图”（左栏）与“导出地图”（工具栏）为蓝底白字胶囊；次要按钮为 ghost pill / pearl capsule；危险操作为墨黑 utility 按钮（不再使用额外强调色）。
- 新布局：
  - 顶部白底工具栏 + 精简菜单；左侧 `#f5f5f7` 背景上的白色圆角卡片（查找研究区 / 图框 / 图层）；右侧白底属性检查器（自绘“属性”标题，去掉系统标题栏）。
  - 画布空状态为白色卡片 + “开始制图 / 从研究区开始，做一张干净的区位图”的引导。
  - 画布背景 `#f5f5f7`，图纸白底 + 1px hairline + 轻柔投影。
- 自绘图标（`assets/icons/`，随项目附带）：复选框选中/未选中/禁用（蓝色圆角块 + 白色对勾），下拉箭头和数字微调上下箭头。旧截图中的黑色方块与不见的箭头由这些图标替代。
- 对话窗口（导出地图）重排为 490px 宽，标题/说明/主按钮统一主题；`QMessageBox`、菜单、提示、滚动条也全部纳入浅色 QSS。

## 不同地图框的独立调整

每个图框（主图 / 各区位小图）都是一份独立的 `MapFrame`：自己的位置、宽、高、投影、经纬网、背景与图层成员。

- 右侧“宽 / 高 / X / Y”四个字段可直接输入毫米值，**互不影响**；每个图框都可以单独改变形状与大小。
- 画布右下角手柄：现在默认 **自由缩放**（宽高同时独立变化）；**按住 Shift 拖动**则保持地图内容的原始长宽比。
- 右侧“按地图内容适配宽高比”按钮：一键把当前图框的高调整为与投影后内容范围相同的比例（例如自由缩放后出现留白时使用）。
- 移动：拖蓝色名称条或边框；Shift+在图框内拖动；在图框内拖动=X/Y 平移地图，滚轮=在框内缩放地图（这些只改地图视野，不改图框物理尺寸）。
- 图框名称、投影、经纬网开关/间隔、边线、背景色仍是各自独立的属性。

### 程序化验证（Qt 真实事件循环）

- 深色 Windows 系统调色板下启动：`apply_theme` 后 `Window = #f5f5f7`、`WindowText = #1d1d1f`；截图与正常启动逐字节一致（sha256 相同），无白字。
- 自由缩放：把 `main` 图框从 92.21×116.00 mm 拖到 104.48×121.11 mm（宽高均独立变化），撤销后恢复 92.21×116.00 mm，undo 索引 0→1。
- “按地图内容适配宽高比”：自由缩放到 107.55×118.56 mm 后点击按钮，高变为 135.30 mm，与 `宽 ÷ 内容长宽比` 一致（误差 < 1e-6）。
- Shift 受限缩放：宽高从 107.55×135.30 mm 变为 117.78×148.17 mm，长宽比前后均为 0.7949。
- 原有交互/导出回归全部通过：拖拽平移、拖标题、撤销/重做、图层勾选、切换投影再撤销、导入 CSV/GeoJSON/Shapefile 后导出。

## 截图

- `docs/screenshot.png` — 生成“于都县区位图”后的主界面（新主题）
- `docs/screenshot-empty.png` — 空状态引导
- `docs/screenshot-layer-editor.png` — 选中图层后的属性检查器（样式 / 标注 / 图例）
- `docs/screenshot-export-dialog.png` — 导出地图对话框（含自定义箭头）
- `docs/screenshot-dark-mode.png` — 强制深色系统调色板后启动的截图（与正常启动相同）
