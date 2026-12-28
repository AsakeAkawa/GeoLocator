"""Main window: search & generate, layer/frame/element editing, projection, import/export."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

from pyproj import CRS
from PySide6.QtCore import QPointF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QFontDatabase, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialogButtonBox, QDockWidget,
    QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QToolBar, QVBoxLayout, QWidget, QMenu,
)

from app import APP_VERSION
from app.export.exporter import export_to, pixel_size
from app.geo.crs import (
    common_crs_options, crs_name, geo_bbox_of_extent, recommend_crs, reproject_extent,
)
from app.geo.datastore import DataStore
from app.geo.hires_relief import build_hires, existing_hires_file, plan_hires, prefetch_for_frame, reset_network_probe
from app.geo.importer import ImportDataError, load_vector
from app.model.autolayout import AutoLayout, build_project
from app.model.project import Element, Layer, MapFrame, Project, elem_short_label, new_id
from app.render.renderer import NORTH_VARIANTS, PT_MM, SCALEBAR_VARIANTS, Renderer
from app.ui.canvas import Canvas
from app.ui.dialogs import ExportDialog
from app.ui.theme import T, apply_theme

LEVEL_ZH = {"country": "国家", "province": "省级", "city": "地级", "district": "县级",
            "world": "全球", "admin1": "一级行政区"}

FONT_CHOICES = ["SimSun", "Microsoft YaHei", "SimHei", "KaiTi", "FangSong", "DengXian",
                "Times New Roman", "Arial", "Calibri", "Georgia", "Cambria"]

APP_TITLE = f"GeoLocator · 研究区位图工坊 {APP_VERSION}"


def _label(text, bold=False, color=None, small=False, wrap=True):
    l = QLabel(text)
    l.setWordWrap(wrap)
    parts = []
    if bold:
        parts.append("font-weight:600;")
    if small:
        parts.append(f"font-size:12px; color:{color or T['muted']};")
    elif color:
        parts.append(f"color:{color};")
    if parts:
        l.setStyleSheet("".join(parts))
    return l


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        apply_theme(QApplication.instance())
        self.store = DataStore()
        self.renderer = Renderer(self.store)
        self.project: Project | None = None
        self.path: Path | None = None
        self.dirty = False
        self.undo_stack: list[str] = []
        self.undo_index = -1
        self.selection = None
        self.active_frame_id = None
        self.layer_focus = None
        self._building_props = False
        self._updating_lists = False
        self._hires_jobs: list[dict] = []
        self._hires_poll = QTimer(self)
        self._hires_poll.setInterval(250)
        self._hires_poll.timeout.connect(self._poll_hires_jobs)
        self._candidates: list[dict] = []
        self.canvas = Canvas(self, self.renderer, self.store)
        self.setCentralWidget(self.canvas)
        self._build_actions()
        self._build_menus()
        self._build_left_dock()
        self._build_right_dock()
        self.setStatusBar(self._make_status())
        self.setWindowTitle(APP_TITLE)
        self.resize(1480, 920)
        self._refresh_all()

    # ================================================================== UI setup
    def _act(self, text, slot, shortcut=None, checkable=False):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(slot)
        return a

    def _build_actions(self):
        self.act_new = self._act("新建", self.new_project, "Ctrl+N")
        self.act_open = self._act("打开工程…", self.open_project_dialog, "Ctrl+O")
        self.act_save = self._act("保存", self.save_project, "Ctrl+S")
        self.act_save_as = self._act("另存为…", self.save_project_as, "Ctrl+Shift+S")
        self.act_export = self._act("导出地图…", self.export_dialog, "Ctrl+E")
        self.act_quit = self._act("退出", self.close, "Ctrl+Q")
        self.act_undo = self._act("撤销", self.undo, "Ctrl+Z")
        self.act_redo = self._act("重做", self.redo, "Ctrl+Y")
        self.act_fit = self._act("适合窗口", lambda: self.canvas.fit_page(), "F")
        self.act_zoom_in = self._act("放大视图", lambda: self.canvas.zoom_view(1.2), "Ctrl+=")
        self.act_zoom_out = self._act("缩小视图", lambda: self.canvas.zoom_view(1 / 1.2), "Ctrl+-")
        self.act_help = self._act("使用说明", self.show_help, "F1")
        self.act_about = self._act("关于", self.show_about)

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("文件")
        for a in (self.act_new, self.act_open, self.act_save, self.act_save_as):
            m.addAction(a)
        m.addSeparator(); m.addAction(self.act_export); m.addSeparator(); m.addAction(self.act_quit)
        m = mb.addMenu("编辑")
        m.addAction(self.act_undo); m.addAction(self.act_redo)
        m.addSeparator()
        m.addAction(self._act("页面设置…", self.page_settings_dialog))
        m = mb.addMenu("添加整饰")
        m.addAction(self._act("文本框", lambda: self.add_element("text")))
        m.addAction(self._act("标题文字", lambda: self.add_element("title")))
        m.addAction(self._act("数据来源 / 审图号", lambda: self.add_element("source")))
        m.addSeparator()
        m.addAction(self._act("比例尺", lambda: self.add_element("scalebar")))
        m.addAction(self._act("指北针", lambda: self.add_element("north")))
        m.addAction(self._act("图例", lambda: self.add_element("legend")))
        m.addSeparator()
        m.addAction(self._act("新图框（复制当前图框）", self.add_frame))
        m = mb.addMenu("视图")
        for a in (self.act_fit, self.act_zoom_in, self.act_zoom_out):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self._act("更新主图高清地形（联网下载 DEM）…", self.refresh_highres_terrain))
        m = mb.addMenu("帮助")
        m.addAction(self.act_help); m.addAction(self.act_about)
        tb = QToolBar("主工具栏", self)
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        brand = QLabel("GeoLocator")
        brand.setObjectName("brandLabel")
        tb.addWidget(brand)
        tb.addSeparator()
        for a in (self.act_new, self.act_open, self.act_save, self.act_export, None,
                  self.act_undo, self.act_redo, None, self.act_fit, self.act_zoom_in, self.act_zoom_out):
            if a is None:
                tb.addSeparator()
            else:
                tb.addAction(a)
        exp_btn = tb.widgetForAction(self.act_export)
        if exp_btn is not None:
            exp_btn.setObjectName("primaryToolButton")
        self.addToolBar(tb)

    def _make_card(self):
        card = QFrame()
        card.setObjectName("card")
        v = QVBoxLayout(card)
        v.setContentsMargins(15, 12, 15, 14)
        v.setSpacing(7)
        return card, v

    def _step_title(self, text):
        l = QLabel(text)
        l.setObjectName("stepTitle")
        return l

    def _build_left_dock(self):
        d = QDockWidget("", self)
        d.setObjectName("left_dock")
        d.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        d.setFeatures(QDockWidget.NoDockWidgetFeatures)
        d.setTitleBarWidget(QWidget())
        w = QWidget()
        w.setObjectName("leftPanel")
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(10)

        # ---- search card
        card, cv = self._make_card()
        cv.addWidget(self._step_title("查找研究区"))
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("searchEdit")
        self.search_edit.setPlaceholderText("于都县 / 江西省赣州市 / California / Japan")
        self.search_edit.returnPressed.connect(self.do_search)
        cv.addWidget(self.search_edit)
        self.search_btn = QPushButton("生成区位图")
        self.search_btn.setObjectName("primaryButton")
        self.search_btn.setCursor(Qt.PointingHandCursor)
        self.search_btn.clicked.connect(self.do_search)
        cv.addWidget(self.search_btn)
        cv.addWidget(_label("中文或英文名均可；重名时在下方列表双击选择。也支持：中国、世界。", small=True))
        self.cand_list = QListWidget()
        self.cand_list.setMaximumHeight(128)
        self.cand_list.setVisible(False)
        self.cand_list.itemDoubleClicked.connect(self._choose_candidate)
        cv.addWidget(self.cand_list)
        v.addWidget(card)

        # ---- frames card
        card, cv = self._make_card()
        cv.addWidget(self._step_title("图框"))
        self.frame_list = QListWidget()
        self.frame_list.setMinimumHeight(84)
        self.frame_list.setMaximumHeight(112)
        self.frame_list.itemClicked.connect(self._frame_list_clicked)
        cv.addWidget(self.frame_list)
        self.add_frame_btn = QPushButton("＋ 添加图框")
        self.add_frame_btn.setObjectName("pearlButton")
        self.add_frame_btn.setCursor(Qt.PointingHandCursor)
        self.add_frame_btn.clicked.connect(self.add_frame)
        cv.addWidget(self.add_frame_btn)
        cv.addWidget(_label("点选后在右侧改位置、宽高、投影；拖动名称条移动，右下角手柄自由缩放（Shift 保持比例）。", small=True))
        v.addWidget(card)

        # ---- layers card
        card, cv = self._make_card()
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._step_title("图层"))
        row.addStretch(1)
        self.layer_scope_label = QLabel("当前：—")
        self.layer_scope_label.setObjectName("panelSubtitle")
        row.addWidget(self.layer_scope_label)
        cv.addLayout(row)
        cv.addWidget(_label("勾选＝当前图框显示；点选一行＝右侧编辑样式、标注与图例。", small=True))
        self.layer_list = QListWidget()
        self.layer_list.setMinimumHeight(150)
        self.layer_list.itemChanged.connect(self._layer_item_changed)
        self.layer_list.currentItemChanged.connect(self._layer_current_changed)
        cv.addWidget(self.layer_list, 1)
        self.import_btn = QPushButton("＋ 添加图层…")
        self.import_btn.setObjectName("pearlButton")
        self.import_btn.setCursor(Qt.PointingHandCursor)
        self.import_btn.clicked.connect(self.show_add_layer_menu)
        cv.addWidget(self.import_btn)
        self.add_elem_btn = QPushButton("＋ 添加整饰元素…")
        self.add_elem_btn.setObjectName("pearlButton")
        self.add_elem_btn.setCursor(Qt.PointingHandCursor)
        self.add_elem_btn.clicked.connect(self.show_add_element_menu)
        cv.addWidget(self.add_elem_btn)
        cv.addWidget(_label("可导入 shp / GeoJSON / CSV（导入当前图框），或恢复删除过的内置图层。", small=True))
        v.addWidget(card, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(w)
        scroll.setStyleSheet("QScrollArea { background: #f5f5f7; border: none; }")
        d.setWidget(scroll)
        d.setMinimumWidth(328)
        self.addDockWidget(Qt.LeftDockWidgetArea, d)
        self.left_dock = d

    def _build_right_dock(self):
        d = QDockWidget("", self)
        d.setObjectName("right_dock")
        d.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        d.setFeatures(QDockWidget.NoDockWidgetFeatures)
        d.setTitleBarWidget(QWidget())
        panel = QWidget()
        panel.setObjectName("rightPanel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(0)
        head = QWidget()
        hv = QVBoxLayout(head)
        hv.setContentsMargins(22, 16, 22, 10)
        hv.setSpacing(2)
        title = QLabel("属性")
        title.setObjectName("panelTitle")
        sub = QLabel("选中图框、整饰元素或图层后在此调整")
        sub.setObjectName("panelSubtitle")
        hv.addWidget(title)
        hv.addWidget(sub)
        pv.addWidget(head)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setStyleSheet("QScrollArea { background: #ffffff; border: none; }")
        inner = QWidget()
        inner.setObjectName("inspectorContent")
        self.props_layout = QVBoxLayout(inner)
        self.props_layout.setContentsMargins(22, 4, 22, 24)
        self.props_layout.setSpacing(8)
        sc.setWidget(inner)
        self.props_scroll = sc
        pv.addWidget(sc, 1)
        d.setWidget(panel)
        d.setMinimumWidth(392)
        self.addDockWidget(Qt.RightDockWidgetArea, d)
        self.right_dock = d

    def _make_status(self):
        sb = self.statusBar()
        sb.showMessage("提示：在左侧输入研究区名称开始。")
        self.status_hint = QLabel("拖动框内平移 · 滚轮缩放 · Shift+拖动移动图框 · 拖名称条/边框移动 · 右下角手柄缩放")
        sb.addPermanentWidget(self.status_hint)
        return sb

    # ================================================================== state helpers
    def _update_title(self):
        if self.project is None:
            self.setWindowTitle(APP_TITLE)
            return
        t = self.project.meta.get("title") or "未命名"
        name = self.path.name if self.path else "未保存"
        self.setWindowTitle(f"{t} — {name}{' *' if self.dirty else ''} — {APP_TITLE}")

    def _update_actions(self):
        self.act_undo.setEnabled(self.project is not None and self.undo_index > 0)
        self.act_redo.setEnabled(self.project is not None and self.undo_index < len(self.undo_stack) - 1)
        has = self.project is not None
        for a in (self.act_save, self.act_save_as, self.act_export):
            a.setEnabled(has)
        self.import_btn.setEnabled(has)

    def mark_dirty(self, commit=True):
        if self.project is not None and not self.dirty:
            self.dirty = True
            self._update_title()
        if commit:
            self.commit()
        self._update_actions()

    def commit(self):
        """Record the current (post-mutation) project state on the undo stack."""
        if self.project is None:
            return
        snap = self.project.to_json(indent=0)
        if 0 <= self.undo_index < len(self.undo_stack) and self.undo_stack[self.undo_index] == snap:
            return
        self.undo_stack = self.undo_stack[: self.undo_index + 1]
        self.undo_stack.append(snap)
        if len(self.undo_stack) > 32:
            self.undo_stack = self.undo_stack[-32:]
        self.undo_index = len(self.undo_stack) - 1
        self._update_actions()

    def checkpoint(self):
        """Push the pre-mutation snapshot onto the undo stack."""
        if self.project is None:
            return
        snap = self.project.to_json(indent=0)
        if self.undo_index >= 0 and self.undo_index < len(self.undo_stack) and self.undo_stack[self.undo_index] == snap:
            return
        self.undo_stack = self.undo_stack[: self.undo_index + 1]
        self.undo_stack.append(snap)
        if len(self.undo_stack) > 32:
            self.undo_stack = self.undo_stack[-32:]
        self.undo_index = len(self.undo_stack) - 1
        self._update_actions()

    def _reset_undo(self):
        if self.project is not None:
            self.undo_stack = [self.project.to_json(indent=0)]
            self.undo_index = 0
        else:
            self.undo_stack = []; self.undo_index = -1
        self._update_actions()

    def undo(self):
        if self.project is None or self.undo_index <= 0:
            return
        self.undo_index -= 1
        self._restore_snapshot(self.undo_stack[self.undo_index])
        self.dirty = True
        self._update_title(); self._update_actions()

    def redo(self):
        if self.project is None or self.undo_index >= len(self.undo_stack) - 1:
            return
        self.undo_index += 1
        self._restore_snapshot(self.undo_stack[self.undo_index])
        self.dirty = True
        self._update_title(); self._update_actions()

    def _restore_snapshot(self, snap):
        try:
            p = Project.from_json(snap)
        except Exception as e:
            QMessageBox.critical(self, "撤销失败", str(e)); return
        self.project = p
        self.layer_focus = None
        self._validate_state()
        self.canvas.set_project(p, keep_view=True)
        self._refresh_all()

    def _validate_state(self):
        if self.project is None:
            self.selection = None; self.active_frame_id = None; self.layer_focus = None
            return
        if self.selection:
            k, oid = self.selection
            if (k == "frame" and self.project.frame(oid) is None) or (k == "element" and self.project.element(oid) is None):
                self.selection = None
        if self.active_frame_id is None or self.project.frame(self.active_frame_id) is None:
            m = self.project.main_frame()
            self.active_frame_id = m.id if m else None
        if self.layer_focus and self.project.layer(self.layer_focus) is None:
            self.layer_focus = None
        self.canvas.sel = self.selection

    # ================================================================== search / generation
    def _candidate_label(self, e):
        zh = e.get("name_zh") or e.get("name") or ""
        en = e.get("name") or ""
        lvl = LEVEL_ZH.get(e.get("level"), e.get("level") or "")
        parts = [zh]
        if en and en != zh:
            parts.append(f"({en})")
        parts.append(f"· {lvl}")
        return " ".join(parts)

    def do_search(self):
        q = self.search_edit.text().strip()
        if not q:
            self.statusBar().showMessage("请输入研究区名称。", 4000); return
        try:
            res = self.store.search(q, limit=40)
        except Exception as e:
            QMessageBox.critical(self, "搜索失败", str(e)); return
        self._candidates = res
        self.cand_list.clear()
        if not res:
            self.cand_list.setVisible(False)
            QMessageBox.information(self, "没有找到", f"没有找到与“{q}”匹配的研究区。\n可尝试输入完整地名，例如“于都县”“江西省赣州市”“California”“Japan”“中国”。")
            return
        if len(res) == 1:
            self.cand_list.setVisible(False)
            self.generate_from_entry(res[0])
            return
        # if one result is clearly exact and top-scoring and unique, auto-generate
        top = res[0].get("_score", 0)
        if top >= 95 and (len(res) == 1 or top - res[1].get("_score", 0) > 3):
            self.cand_list.setVisible(False)
            self.generate_from_entry(res[0])
            return
        for e in res[:30]:
            it = QListWidgetItem(self._candidate_label(e))
            self.cand_list.addItem(it)
        self.cand_list.setVisible(True)
        self.cand_list.setCurrentRow(0)
        self.statusBar().showMessage(f"找到 {len(res[:30])} 个候选：请在列表中双击你要的研究区。", 6000)

    def _choose_candidate(self, item):
        i = self.cand_list.row(item)
        if 0 <= i < len(self._candidates):
            self.cand_list.setVisible(False)
            self.generate_from_entry(self._candidates[i])

    def generate_from_entry(self, entry):
        if not self._confirm_discard():
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        extra = ""
        hi = None
        try:
            proj = build_project(self.store, entry)
            # City/county-scale main frames get an on-demand, higher-zoom DEM block (cached locally).
            # If it was already downloaded before, attach it instantly; otherwise the download/bake
            # runs in a background thread after the coarse preview is shown (UI stays responsive).
            try:
                layer, hi = self._attach_cached_main_hires(proj)
                if hi:
                    extra = f" 已加载 zoom {hi.get('zoom')} 高清 DEM。"
            except Exception as _hx:
                print("hires prefetch skipped:", type(_hx).__name__, _hx)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "生成失败", f"{type(e).__name__}: {e}")
            return
        QApplication.restoreOverrideCursor()
        # A freshly generated draft is reproducible from the search; treat it as clean so
        # that trying another study area does not nag about unsaved changes. Any edit marks it dirty.
        self._install_project(proj, path=None, dirty=False, fit=True)
        self.statusBar().showMessage(f"已根据“{entry.get('name_zh') or entry.get('name')}”生成区位图初稿；可继续调整图框、图层与整饰。{extra}", 9000)
        if hi is None:
            try:
                if self._queue_main_hires(self.project):
                    self.statusBar().showMessage(
                        self.statusBar().currentMessage() + " 正在后台下载高分辨率 DEM，完成后自动更新…", 12000)
            except Exception as _hx:
                print("hires background queue skipped:", type(_hx).__name__, _hx)

    # ------------------------------------------------------------------ on-demand hi-res DEM relief
    def _main_terrain_layer(self, proj):
        main = proj.main_frame()
        if main is None:
            return None, None
        for lid in main.layer_ids:
            l = proj.layer(lid)
            if l is not None and l.kind == "raster" and (l.source or "").startswith("raster:"):
                return main, l
        return main, None

    @staticmethod
    def _base_zoom_for_layer(layer):
        src = (layer.source or "") if layer is not None else ""
        if src.endswith("china"):
            return 7          # bundled relief_china.tif comes from z7 tiles
        return 4              # bundled relief_world.tif is a 4096 px (z4-equivalent) raster

    @staticmethod
    def _hires_info_from_plan(plan):
        hid = f"hi_z{plan['zoom']}_{plan['x0']}_{plan['x1']}_{plan['y0']}_{plan['y1']}"
        return {"id": hid, "zoom": plan["zoom"], "geo": plan["geo"], "file": f"data/hires/{hid}.tif"}

    def _attach_cached_main_hires(self, proj):
        """Attach an already-downloaded hi-res block instantly (no network)."""
        main, layer = self._main_terrain_layer(proj)
        if main is None or layer is None:
            return None, None
        try:
            plan = plan_hires(main, self._base_zoom_for_layer(layer))
            if plan is None:
                return layer, None
            info = self._hires_info_from_plan(plan)
            if existing_hires_file(info["id"]) is not None:
                layer.style["hires"] = info
                return layer, info
        except Exception as e:
            print("hires cache lookup skipped:", type(e).__name__, e)
        return layer, None

    def _queue_main_hires(self, proj):
        """Start downloading/baking the hi-res DEM block for a generated project's main frame."""
        main, layer = self._main_terrain_layer(proj)
        if main is None or layer is None or layer.style.get("hires"):
            return False
        plan = plan_hires(main, self._base_zoom_for_layer(layer))
        if plan is None:
            return False
        info = self._hires_info_from_plan(plan)
        if existing_hires_file(info["id"]) is not None:
            layer.style["hires"] = info
            return False
        job = {"project": proj, "layer_id": layer.id, "plan": plan, "result": {},
               "undo_index": self.undo_index, "thread": None}

        def worker():
            try:
                job["result"]["hi"] = build_hires(plan)
            except Exception as e:
                print("hires background build failed:", type(e).__name__, e)
                job["result"]["hi"] = None

        t = threading.Thread(target=worker, name="hires-relief", daemon=True)
        job["thread"] = t
        self._hires_jobs.append(job)
        self._hires_poll.start()
        t.start()
        return True

    def _poll_hires_jobs(self):
        for job in list(self._hires_jobs):
            t = job.get("thread")
            if t is not None and t.is_alive():
                continue
            self._hires_jobs.remove(job)
            hi = job.get("result", {}).get("hi")
            if self.project is not job.get("project"):
                continue
            if not hi:
                self.statusBar().showMessage("高清 DEM 暂未下载成功（网络不可用或瓦片缺失），继续使用内置地形底图；可稍后手动重试。", 9000)
                continue
            layer = self.project.layer(job.get("layer_id"))
            if layer is None or layer.style.get("hires") == hi:
                continue
            if self.undo_index == job.get("undo_index") and 0 <= self.undo_index < len(self.undo_stack):
                # No user edits were made while downloading: update the baseline in place,
                # keeping a freshly generated draft clean so another search does not nag.
                layer.style["hires"] = hi
                self.undo_stack[self.undo_index] = self.project.to_json(indent=0)
                if self.path is not None and not self.dirty:
                    self.dirty = True
                    self._update_title()
                    self._update_actions()
            else:
                self.checkpoint()
                layer.style["hires"] = hi
                self.mark_dirty()
            self.canvas.update()
            if self.layer_focus == layer.id:
                self._build_props()
            self.statusBar().showMessage(f"高清 DEM 已下载并启用（zoom {hi.get('zoom')}），可保存工程。", 9000)
        if not self._hires_jobs:
            self._hires_poll.stop()

    def refresh_highres_terrain(self, layer_id=None):
        """Menu / button action: fetch a new hi-res DEM block for the main frame (needs network)."""
        if self.project is None:
            return
        main, layer = self._main_terrain_layer(self.project)
        if layer_id and self.project.layer(layer_id) is not None and layer_id in (main.layer_ids if main else []):
            layer = self.project.layer(layer_id)
        if main is None or layer is None:
            QMessageBox.information(self, "高清地形", "当前工程没有可用于主图的地形图层。")
            return
        old = layer.style.get("hires")
        reset_network_probe()  # allow a manual retry after the network comes back
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            hi = prefetch_for_frame(main, layer, self._base_zoom_for_layer(layer))
        except Exception as e:
            hi = None
            print("hires refresh failed:", type(e).__name__, e)
        finally:
            QApplication.restoreOverrideCursor()
        if not hi:
            QMessageBox.information(self, "高清地形",
                "当前主图范围使用内置 DEM 已足够精细（约达到 300 dpi 所需分辨率），或网络暂不可用。\n"
                "把主图放大到更小的范围/更高缩放后，可再次执行本命令。")
            return
        if hi == old:
            self.statusBar().showMessage(f"当前已是可用的最高分辨率 DEM（zoom {hi.get('zoom')}）。", 5000)
            return
        self.checkpoint()
        layer.style["hires"] = hi
        self.mark_dirty()
        self.canvas.update()
        self._build_props()
        geo = hi.get("geo", [0, 0, 0, 0])
        QMessageBox.information(self, "高清地形已更新",
            f"已为当前主图加载 zoom {hi.get('zoom')} 的高分辨率 DEM。\n"
            f"覆盖范围：{geo[0]:.2f}°–{geo[2]:.2f}°E，{geo[1]:.2f}°–{geo[3]:.2f}°N\n"
            "缓存保存在 data/hires/ 与 data/hires_tiles/；再次打开该范围无需联网。")

    def _install_project(self, proj: Project, path: Path | None = None, dirty=False, fit=True):
        self.project = proj
        # normalise loaded/generated frames so the map always fills its frame (no letterbox)
        for fr in proj.frames:
            self._adapt_extent_to_frame(fr, fr.w, fr.h, list(fr.extent))
        self.path = path
        self.dirty = dirty
        self.selection = None
        self.layer_focus = None
        m = proj.main_frame()
        self.active_frame_id = m.id if m else None
        self.canvas.set_project(proj, keep_view=not fit)
        if m is not None:
            self.selection = ("frame", m.id)
            self.canvas.sel = self.selection
        self._reset_undo()
        self.cand_list.setVisible(False)
        self._refresh_all()
        self._update_title()
        self._update_actions()

    # ================================================================== project files
    def _confirm_discard(self):
        if self.project is None or not self.dirty:
            return True
        r = QMessageBox.question(self, "未保存的更改", "当前工程有未保存的更改，是否先保存？",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.save_project()
        return r == QMessageBox.Discard

    def new_project(self):
        if not self._confirm_discard():
            return
        self.project = None; self.path = None; self.dirty = False
        self.selection = None; self.active_frame_id = None; self.layer_focus = None
        self.undo_stack = []; self.undo_index = -1
        self.canvas.set_project(None)
        self._refresh_all()

    def open_project_dialog(self):
        if not self._confirm_discard():
            return
        p, _ = QFileDialog.getOpenFileName(self, "打开 GeoLocator 工程", str(self.path.parent if self.path else Path.cwd()),
                                           "GeoLocator 工程 (*.gloc.json *.json);;所有文件 (*.*)")
        if p:
            self.open_path(p)

    def open_path(self, path):
        try:
            text = Path(path).read_text(encoding="utf-8")
            proj = Project.from_json(text)
        except Exception as e:
            QMessageBox.critical(self, "打开失败", f"无法读取工程文件：\n{e}")
            return False
        self._install_project(proj, path=Path(path), dirty=False, fit=True)
        self.statusBar().showMessage(f"已打开工程：{path}", 5000)
        return True

    def save_project(self):
        if self.project is None:
            return False
        if self.path is None:
            return self.save_project_as()
        try:
            self.path.write_text(self.project.to_json(indent=1), encoding="utf-8")
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e)); return False
        self.dirty = False
        self._update_title(); self._update_actions()
        self.statusBar().showMessage(f"已保存：{self.path}", 5000)
        return True

    def save_project_as(self):
        if self.project is None:
            return False
        title = self.project.meta.get("title") or "区位图"
        default = str(self.path) if self.path else str(Path.cwd() / f"{title}.gloc.json")
        p, _ = QFileDialog.getSaveFileName(self, "保存 GeoLocator 工程", default, "GeoLocator 工程 (*.gloc.json);;JSON 文件 (*.json)")
        if not p:
            return False
        path = Path(p)
        if "." not in path.name:
            path = path.with_suffix(".gloc.json")
        self.path = path
        return self.save_project()

    # ================================================================== refresh lists & props
    def _refresh_all(self):
        self._validate_state()
        self._sync_frame_list()
        self._refresh_layer_list()
        self._build_props()
        self.canvas.update()
        self._update_title(); self._update_actions()

    def _sync_frame_list(self):
        self._updating_lists = True
        try:
            self.frame_list.blockSignals(True)
            self.frame_list.clear()
            if self.project is not None:
                for f in self.project.frames:
                    text = f.name if f.role == "main" else f"{f.name}   ·   小图"
                    it = QListWidgetItem(text)
                    it.setData(Qt.UserRole, f.id)
                    self.frame_list.addItem(it)
                    if f.id == self.active_frame_id:
                        self.frame_list.setCurrentItem(it)
            self.frame_list.blockSignals(False)
        finally:
            self._updating_lists = False

    def _refresh_layer_list(self):
        self._updating_lists = True
        try:
            self.layer_list.blockSignals(True)
            self.layer_list.clear()
            if self.project is not None:
                fr = self.project.frame(self.active_frame_id) or self.project.main_frame()
                if hasattr(self, "layer_scope_label"):
                    self.layer_scope_label.setText("当前：" + (fr.name if fr is not None else "—"))
                inc = set(fr.layer_ids) if fr is not None else set()
                current = None
                for l in self.project.layers:
                    text = l.name
                    if not l.builtin:
                        text = f"{text}  [自定义]"
                    it = QListWidgetItem(text)
                    it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                    it.setData(Qt.UserRole, l.id)
                    it.setCheckState(Qt.Checked if (l.id in inc and l.visible) else Qt.Unchecked)
                    if l.kind == "raster":
                        it.setToolTip("DEM 分层设色 + 山体阴影栅格图层")
                    else:
                        it.setToolTip(f"source={l.source} · kind={l.kind}")
                    self.layer_list.addItem(it)
                    if l.id == self.layer_focus:
                        current = it
                if current is not None:
                    self.layer_list.setCurrentItem(current)
                    self.layer_list.scrollToItem(current)
            elif hasattr(self, "layer_scope_label"):
                self.layer_scope_label.setText("当前：—")
            self.layer_list.blockSignals(False)
        finally:
            self._updating_lists = False

    def _frame_list_clicked(self, item):
        fid = item.data(Qt.UserRole)
        if fid and self.project and self.project.frame(fid):
            self.canvas.select(("frame", fid))

    def _layer_current_changed(self, cur, prev):
        if self._updating_lists or self._building_props:
            return
        self.layer_focus = cur.data(Qt.UserRole) if cur is not None else None
        if self.layer_focus is not None:
            # editing a layer: drop the old canvas selection outline so the two views don't disagree
            self.canvas.sel = None
            self.selection = None
            self.canvas.update()
        self._build_props()

    def _layer_item_changed(self, item):
        if self._updating_lists or self._building_props or self.project is None:
            return
        lid = item.data(Qt.UserRole)
        fr = self.project.frame(self.active_frame_id) or self.project.main_frame()
        if fr is None:
            return
        want = item.checkState() == Qt.Checked
        has = lid in fr.layer_ids
        if want == has:
            return
        self.checkpoint()
        if want:
            fr.layer_ids.append(lid)
            l = self.project.layer(lid)
            if l is not None:
                l.visible = True
        else:
            fr.layer_ids.remove(lid)
        self.mark_dirty()
        self.canvas.update()
        if self.layer_focus == lid:
            QTimer.singleShot(0, self._build_props)

    # ================================================================== canvas callbacks
    def on_canvas_selection(self, sel):
        self.selection = sel
        if sel and sel[0] == "frame" and self.project and self.project.frame(sel[1]) is not None:
            self.active_frame_id = sel[1]
        self.layer_focus = None
        self._sync_frame_list()
        self._refresh_layer_list()
        self._build_props()
        self.canvas.update()

    def on_canvas_mutated(self, refresh_props=True):
        self.mark_dirty()
        self._update_actions()
        if refresh_props and self.layer_focus is None:
            self._build_props()

    def refresh_view_dependent_props(self):
        pass

    # ================================================================== widget helpers
    def _clear_layout(self, layout):
        while layout.count():
            it = layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None); w.deleteLater()
            else:
                sub = it.layout()
                if sub is not None:
                    self._clear_layout(sub)
                    sub.deleteLater()

    def _section(self, text):
        l = QLabel(text)
        l.setObjectName("fieldCaption")
        return l

    def _hint(self, text):
        return _label(text, small=True)

    def _spin(self, value, lo, hi, step, decimals=2, suffix="", callback=None, special=None):
        sb = QDoubleSpinBox()
        sb.setRange(lo, hi); sb.setDecimals(decimals); sb.setSingleStep(step); sb.setSuffix(suffix)
        if special is not None:
            sb.setSpecialValueText(special)
        sb.setValue(value)
        if callback is not None:
            sb.valueChanged.connect(callback)
        return sb

    def _color_button(self, current, on_pick):
        btn = QPushButton()
        btn._current = current if current else "#ffffff"

        def refresh():
            c = btn._current
            if c is None or str(c).lower() == "none":
                btn.setText("无填充（点击选择颜色）")
                btn.setStyleSheet("text-align:left; padding:6px 10px; background:#ffffff; color:#1d1d1f; border:1px solid #d2d2d7; border-radius:8px;")
            else:
                qc = QColor(c)
                btn.setText(f"■ {c.upper()}")
                light = qc.lightness() > 135
                btn.setStyleSheet(f"text-align:left; padding:6px 10px; background:{qc.name()}; color:{'#1d1d1f' if light else '#ffffff'}; border:1px solid #d2d2d7; border-radius:8px;")

        def click():
            cur = btn._current
            col = QColor(cur if cur not in (None, "", "none") else "#ffffff")
            c = QColorDialog.getColor(col, self, "选择颜色")
            if c.isValid():
                hx = c.name()
                btn._current = hx
                refresh()
                on_pick(hx)

        btn.clicked.connect(click)
        refresh()
        return btn

    def _family_combo(self, current, on_change):
        cb = QComboBox()
        cb.setEditable(True)
        cb.addItems(FONT_CHOICES)
        cb.setCurrentText(current or "SimSun")
        cb.activated.connect(lambda i: on_change(cb.itemText(i)))
        if cb.lineEdit() is not None:
            cb.lineEdit().editingFinished.connect(lambda: on_change(cb.currentText().strip() or "SimSun"))
        return cb

    def _apply_style(self, layer, key, value):
        """Shared simple style setter (caller pushes checkpoint separately)."""
        layer.style[key] = value

    # ================================================================== properties dispatcher
    def _build_props(self):
        self._building_props = True
        try:
            self._clear_layout(self.props_layout)
            if self.project is None:
                self.props_layout.addWidget(self._section("开始使用"))
                self.props_layout.addWidget(self._hint("在左侧输入研究区名称，点击“生成区位图”。\n生成后，画布上的图框、文字、比例尺、指北针、图例都可点选；右侧会显示对应属性。"))
                self.props_layout.addWidget(self._hint("支持：于都县 / 江西省赣州市 / California / Japan / 中国 / 世界。"))
            elif self.layer_focus and self.project.layer(self.layer_focus) is not None:
                self._build_layer_props(self.project.layer(self.layer_focus))
            elif self.selection and self.selection[0] == "frame" and self.project.frame(self.selection[1]) is not None:
                self._build_frame_props(self.project.frame(self.selection[1]))
            elif self.selection and self.selection[0] == "element" and self.project.element(self.selection[1]) is not None:
                self._build_element_props(self.project.element(self.selection[1]))
            else:
                self._build_page_props()
            self.props_layout.addStretch(1)
        finally:
            self._building_props = False
        QTimer.singleShot(0, self._scroll_props_to_top)
        QTimer.singleShot(80, self._scroll_props_to_top)

    def _scroll_props_to_top(self):
        try:
            self.props_scroll.verticalScrollBar().setValue(0)
        except Exception:
            pass

    def _schedule_rebuild_props(self):
        QTimer.singleShot(0, self._build_props)

    def _schedule_refresh_lists(self):
        QTimer.singleShot(0, self._refresh_layer_list)

    # ================================================================== page props
    def _build_page_props(self):
        p = self.project
        self.props_layout.addWidget(self._section("页面 / 工程"))
        if p is None:
            return
        title = p.meta.get("title") or "未命名"
        self.props_layout.addWidget(_label(f"当前图件：{title}", bold=True))
        self.props_layout.addWidget(self._hint("提示：点击画布上的图框、文字、比例尺、指北针、图例，可编辑相应属性；点击左侧图层行可编辑图层样式。"))
        form = QFormLayout()
        w = self._spin(p.page_w, 30, 600, 1, 1, " mm")
        h = self._spin(p.page_h, 30, 600, 1, 1, " mm")

        def apply_page():
            if self._building_props:
                return
            nw, nh = w.value(), h.value()
            if abs(nw - p.page_w) < 1e-9 and abs(nh - p.page_h) < 1e-9:
                return
            self.checkpoint()
            p.page_w, p.page_h = nw, nh
            self.mark_dirty(); self.canvas.update()

        w.valueChanged.connect(apply_page); h.valueChanged.connect(apply_page)
        form.addRow("页面宽：", w); form.addRow("页面高：", h)
        self.props_layout.addLayout(form)
        self.props_layout.addWidget(_label("页面背景色：", color="#6e6e73"))
        self.props_layout.addWidget(self._color_button(p.page_bg, lambda c: (self.checkpoint(), setattr(p, "page_bg", c), self.mark_dirty(), self.canvas.update())))
        self.props_layout.addWidget(self._hint(f"图框 {len(p.frames)} 个 · 图层 {len(p.layers)} 个 · 整饰元素 {len(p.elements)} 个\n页面尺寸单位为毫米（mm）。导出时的 DPI 在导出对话框中设置。"))

    def page_settings_dialog(self):
        if self.project is None:
            return
        self.canvas.select(None)

    # ================================================================== frame props
    def _build_frame_props(self, f):
        p = self.project
        self.props_layout.addWidget(self._section(f"图框 · {f.name}（{'主图' if f.role == 'main' else '区位小图'}）"))
        name = QLineEdit(f.name)

        def apply_name():
            if self._building_props or not name.text().strip() or name.text() == f.name:
                return
            self.checkpoint(); f.name = name.text().strip(); self.mark_dirty(); self._sync_frame_list(); self.canvas.update()

        name.editingFinished.connect(apply_name)
        form = QFormLayout(); form.addRow("图框名称：", name); self.props_layout.addLayout(form)
        form = QFormLayout()
        sx = self._spin(f.x, -500, 900, 0.5, 2, " mm"); sy = self._spin(f.y, -500, 900, 0.5, 2, " mm")
        sw = self._spin(f.w, 12, 500, 0.5, 2, " mm"); sh = self._spin(f.h, 12, 500, 0.5, 2, " mm")

        def apply_geom():
            if self._building_props:
                return
            vals = (sx.value(), sy.value(), sw.value(), sh.value())
            if abs(vals[0] - f.x) < 1e-9 and abs(vals[1] - f.y) < 1e-9 and abs(vals[2] - f.w) < 1e-9 and abs(vals[3] - f.h) < 1e-9:
                return
            old_w, old_h, old_ext = f.w, f.h, list(f.extent)
            self.checkpoint(); f.x, f.y, f.w, f.h = vals
            if abs(vals[2] - old_w) > 1e-9 or abs(vals[3] - old_h) > 1e-9:
                self._adapt_extent_to_frame(f, old_w, old_h, old_ext)
            self.mark_dirty(); self.canvas.update()

        for s in (sx, sy, sw, sh):
            s.valueChanged.connect(apply_geom)
        form.addRow("X：", sx); form.addRow("Y：", sy); form.addRow("宽：", sw); form.addRow("高：", sh)
        self.props_layout.addLayout(form)
        fit_btn = QPushButton("按地图内容适配宽高比")

        def fit_frame_aspect():
            dx = max(1e-9, f.extent[2] - f.extent[0])
            dy = max(1e-9, f.extent[3] - f.extent[1])
            nh = max(12.0, min(500.0, f.w / (dx / dy)))
            if abs(nh - f.h) < 1e-6:
                return
            self.checkpoint(); f.h = nh; self.mark_dirty(); self.canvas.update(); self._schedule_rebuild_props()

        fit_btn.clicked.connect(fit_frame_aspect)
        self.props_layout.addWidget(fit_btn)
        self.props_layout.addWidget(self._hint("X / Y / 宽 / 高都可以分别修改，每个图框独立。图框内拖动=平移地图，滚轮=缩放地图，Shift+拖动=移动图框；拖动蓝色名称条或边框可移动，右下角手柄自由缩放（按住 Shift 保持比例）。选中图框后也可用方向键微调位置（Shift = 1 mm/步）。"))

        # ---------- projection
        self.props_layout.addWidget(self._section("投影"))
        self.props_layout.addWidget(_label(f"当前：{crs_name(f.crs)}", bold=True))
        self.props_layout.addWidget(self._hint(f.crs if len(f.crs) < 150 else f.crs[:147] + "…"))
        cands = self._projection_candidates(f)
        cb = QComboBox()
        cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        cb.setMinimumContentsLength(12)
        for c in cands:
            cb.addItem("★ " + c["label"], c["crs"])
            cb.setItemData(cb.count() - 1, c.get("note", ""), Qt.ToolTipRole)
        existing = {c["crs"] for c in cands}
        for c in common_crs_options():
            if c["crs"] not in existing:
                cb.addItem(c["label"], c["crs"])
        # select the current CRS if listed
        for i in range(cb.count()):
            if cb.itemData(i) == f.crs:
                cb.setCurrentIndex(i); break
        self.props_layout.addWidget(cb)
        if cands:
            note = QLabel("推荐理由：" + cands[0].get("note", ""))
            note.setWordWrap(True); note.setStyleSheet("color:#7a7a7a; font-size:12px;")
            self.props_layout.addWidget(note)
        apply_btn = QPushButton("应用所选投影")
        apply_btn.clicked.connect(lambda: self._apply_projection_from_combo(f, cb.currentData()))
        self.props_layout.addWidget(apply_btn)

        row = QHBoxLayout()
        cust = QLineEdit(); cust.setPlaceholderText("EPSG 代码或 PROJ/WKT，如 EPSG:32650")
        row.addWidget(cust, 1)
        cbtn = QPushButton("应用自定义")
        row.addWidget(cbtn)
        wrow = QWidget(); wrow.setLayout(row); self.props_layout.addWidget(wrow)
        cbtn.clicked.connect(lambda: self._apply_projection_custom(f, cust.text()))
        self.props_layout.addWidget(self._hint("切换投影时，会尽量保持当前视野覆盖的地理范围；小图可各自使用适合其尺度的投影。"))

        # ---------- graticule & frame
        self.props_layout.addWidget(self._section("经纬网与图廓"))
        g = QCheckBox("显示经纬网"); g.setChecked(f.graticule)

        def set_grat(checked):
            if self._building_props or checked == f.graticule:
                return
            self.checkpoint(); f.graticule = checked; self.mark_dirty(); self.canvas.update()

        g.toggled.connect(set_grat)
        self.props_layout.addWidget(g)
        self.props_layout.addWidget(self._hint("自动选择经纬网间隔并沿图廓标注；可在下面手动指定间隔（度）。"))
        gi = self._spin(f.graticule_interval, 0, 60, 0.1, 3, " °", special="自动间隔")

        def set_interval(v):
            if self._building_props or abs(v - f.graticule_interval) < 1e-12:
                return
            self.checkpoint(); f.graticule_interval = float(v); self.mark_dirty(); self.canvas.update()

        gi.valueChanged.connect(set_interval)
        self.props_layout.addWidget(_label("经纬网间隔：", color="#6e6e73")); self.props_layout.addWidget(gi)
        self.props_layout.addWidget(_label("经纬网颜色：", color="#6e6e73"))
        self.props_layout.addWidget(self._color_button(
            getattr(f, "graticule_color", "#646c70"),
            lambda c: (self.checkpoint(), setattr(f, "graticule_color", c), self.mark_dirty(), self.canvas.update())))
        gw = self._spin(float(getattr(f, "graticule_width", 0.32)), 0.05, 4.0, 0.05, 2, " pt")

        def set_gw(v):
            if self._building_props:
                return
            self.checkpoint(); f.graticule_width = float(v); self.mark_dirty(); self.canvas.update()

        gw.valueChanged.connect(set_gw)
        self.props_layout.addWidget(_label("经纬网线宽（pt）：", color="#6e6e73")); self.props_layout.addWidget(gw)
        b = QCheckBox("显示图框边线"); b.setChecked(f.show_border)

        def set_border(on):
            if self._building_props or on == f.show_border:
                return
            self.checkpoint(); f.show_border = on; self.mark_dirty(); self.canvas.update()

        b.toggled.connect(set_border); self.props_layout.addWidget(b)
        self.props_layout.addWidget(_label("图框边线颜色：", color="#6e6e73"))
        self.props_layout.addWidget(self._color_button(
            getattr(f, "border_color", "#3c4144"),
            lambda c: (self.checkpoint(), setattr(f, "border_color", c), self.mark_dirty(), self.canvas.update())))
        bw = self._spin(float(getattr(f, "border_width", 0.55)), 0.05, 5.0, 0.05, 2, " pt")

        def set_bw(v):
            if self._building_props:
                return
            self.checkpoint(); f.border_width = float(v); self.mark_dirty(); self.canvas.update()

        bw.valueChanged.connect(set_bw)
        self.props_layout.addWidget(_label("图框边线宽（pt）：", color="#6e6e73")); self.props_layout.addWidget(bw)
        self.props_layout.addWidget(_label("图框背景 / 水域底色：", color="#6e6e73"))
        self.props_layout.addWidget(self._color_button(f.bg, lambda c: (self.checkpoint(), setattr(f, "bg", c), self.mark_dirty(), self.canvas.update())))
        del_btn = QPushButton("删除这个图框")
        del_btn.setObjectName("dangerButton")
        del_btn.clicked.connect(lambda: self.delete_frame(f.id))
        self.props_layout.addWidget(del_btn)

    def _projection_candidates(self, f):
        bb = geo_bbox_of_extent(f.extent, f.crs, 0.0)
        if not bb:
            return []
        lo, la, hi, lb = bb
        sw = hi - lo
        is_world = sw > 200 or (hi - lo > 350)
        is_china = (not is_world) and (hi > 70 and lo < 140 and lb > 0 and la < 60)
        try:
            return recommend_crs(bb, ((lo + hi) / 2.0, (la + lb) / 2.0), is_china=is_china, is_world=is_world)
        except Exception:
            return []

    def _apply_projection_from_combo(self, f, new_crs):
        if not new_crs or new_crs == f.crs:
            self.statusBar().showMessage("当前已经是该投影。", 3000); return
        self._set_frame_crs(f, new_crs)

    def _apply_projection_custom(self, f, text):
        t = text.strip()
        if not t:
            return
        try:
            if t.isdigit():
                t = "EPSG:" + t
            cr = CRS.from_user_input(t)
            new = t.strip() if t.lower().startswith("+proj") else cr.to_string()
            # verify it can be parsed consistently later
            CRS.from_user_input(new)
        except Exception as e:
            QMessageBox.warning(self, "无法识别投影", f"不是有效的 EPSG/PROJ/WKT 定义：\n{e}")
            return
        self._set_frame_crs(f, new)

    def _set_frame_crs(self, f, new):
        if new == f.crs:
            return
        self.checkpoint()
        old = f.crs; oldext = list(f.extent)
        try:
            ext = reproject_extent(oldext, old, new)
        except Exception as e:
            QMessageBox.warning(self, "投影切换失败", str(e)); return
        f.crs = new; f.extent = ext
        self._adapt_extent_to_frame(f, f.w, f.h, ext)
        self.mark_dirty(); self.canvas.update()
        self._schedule_rebuild_props()
        self.statusBar().showMessage(f"已切换投影为：{crs_name(new)}", 4000)

    def _adapt_extent_to_frame(self, f, old_w, old_h, ext):
        """Make the map extent exactly match the frame's new aspect ratio (no letterbox)."""
        try:
            ow = max(1e-9, float(old_w)); oh = max(1e-9, float(old_h))
            cx = (ext[0] + ext[2]) / 2.0
            cy = (ext[1] + ext[3]) / 2.0
            u = ((ext[2] - ext[0]) / ow + (ext[3] - ext[1]) / oh) / 2.0
            f.extent = [cx - u * f.w / 2.0, cy - u * f.h / 2.0, cx + u * f.w / 2.0, cy + u * f.h / 2.0]
        except Exception:
            pass

    # ================================================================== layer props
    def _build_layer_props(self, l):
        p = self.project
        self.props_layout.addWidget(self._section(f"图层 · {l.name}"))
        self.props_layout.addWidget(self._hint(f"类型：{'地形栅格' if l.kind == 'raster' else {'area': '面', 'line': '线', 'point': '点'}.get(l.kind, l.kind)} · 来源：{l.source}"))
        if getattr(l, "clip_to", None):
            clip = p.layer(l.clip_to)
            self.props_layout.addWidget(self._hint(
                f"只显示「{clip.name if clip is not None else l.clip_to}」范围内部的部分（按范围裁剪）。"))
        form = QFormLayout()
        legedit = QLineEdit(l.legend_label or l.name)

        def apply_legend_text():
            if self._building_props:
                return
            txt = legedit.text().strip()
            if not txt or txt == l.legend_label:
                return
            self.checkpoint(); l.legend_label = txt; self.mark_dirty(); self.canvas.update(); self._schedule_refresh_lists()

        legedit.editingFinished.connect(apply_legend_text)
        form.addRow("图例文字：", legedit)
        self.props_layout.addLayout(form)
        lg = QCheckBox("在图例中显示本图层"); lg.setChecked(bool(l.legend))

        def set_legend(on):
            if self._building_props or on == l.legend:
                return
            self.checkpoint(); l.legend = on; self.mark_dirty(); self.canvas.update()

        lg.toggled.connect(set_legend); self.props_layout.addWidget(lg)

        st = l.style
        if l.kind == "raster":
            self.props_layout.addWidget(self._section("DEM 地形分层设色"))
            op = self._spin(float(st.get("opacity", 1.0)), 0.0, 1.0, 0.05, 2)

            def set_op(v):
                if self._building_props:
                    return
                self.checkpoint(); st["opacity"] = float(v); self.mark_dirty(); self.canvas.update()

            op.valueChanged.connect(set_op)
            self.props_layout.addWidget(_label("地形不透明度（0–1）：", color="#6e6e73")); self.props_layout.addWidget(op)
            self.props_layout.addWidget(self._hint("底图由 DEM 生成：按高程连续分层设色（低地绿 → 丘陵黄褐 → 高原棕灰 → 高山浅灰白）并叠加地形阴影，正片叠底只作用于陆地；调低可让底图更淡。"))
            main = self.project.main_frame()
            if main is not None and l.id in main.layer_ids:
                hi = st.get("hires")
                if isinstance(hi, dict) and hi.get("zoom"):
                    self.props_layout.addWidget(self._hint(
                        f"当前主图已加载 zoom {hi['zoom']} 高清 DEM（仅覆盖主图附近范围；平移出覆盖区会自动退回内置底图，可再次更新）。"))
                else:
                    self.props_layout.addWidget(self._hint(
                        "当前主图使用内置概览 DEM。城市/县域尺度可点击下面按钮下载更高分辨率 DEM（首次联网，之后离线缓存）。"))
                hb = QPushButton("下载 / 更新主图高清 DEM（联网）")
                hb.setObjectName("pearlButton")
                hb.clicked.connect(lambda: self.refresh_highres_terrain(l.id))
                self.props_layout.addWidget(hb)
        else:
            self.props_layout.addWidget(self._section("样式"))
            form = QFormLayout()
            if l.kind == "area":
                fill_on = QCheckBox("显示填充"); fill_on.setChecked(str(st.get("fill", "")).lower() != "none")

                def toggle_fill(on):
                    if self._building_props:
                        return
                    self.checkpoint()
                    if on:
                        st["fill"] = st.get("_last_fill") or "#f6f2e7"
                    else:
                        if str(st.get("fill", "")).lower() != "none":
                            st["_last_fill"] = st.get("fill")
                        st["fill"] = "none"
                    self.mark_dirty(); self.canvas.update(); self._schedule_rebuild_props()

                fill_on.toggled.connect(toggle_fill)
                self.props_layout.addWidget(fill_on)
                form.addRow("填充颜色：", self._color_button(st.get("fill", "#f6f2e7"), lambda c: (self.checkpoint(), st.__setitem__("fill", c), self.mark_dirty(), self.canvas.update())))
                fo = self._spin(float(st.get("fill_opacity", 1.0)), 0.0, 1.0, 0.05, 2)

                def set_fo(v):
                    if self._building_props:
                        return
                    self.checkpoint(); st["fill_opacity"] = float(v); self.mark_dirty(); self.canvas.update()

                fo.valueChanged.connect(set_fo); form.addRow("填充不透明度：", fo)
            if l.kind == "point":
                sym = QComboBox()
                for lab, val in [("圆形", "circle"), ("方形", "square"), ("三角形", "triangle"), ("菱形", "diamond"), ("星形", "star")]:
                    sym.addItem(lab, val)
                idx = sym.findData(st.get("symbol", "circle"))
                sym.setCurrentIndex(max(0, idx))

                def set_sym(i):
                    if self._building_props:
                        return
                    self.checkpoint(); st["symbol"] = sym.itemData(i); self.mark_dirty(); self.canvas.update()

                sym.currentIndexChanged.connect(set_sym); form.addRow("符号形状：", sym)
                form.addRow("符号颜色：", self._color_button(st.get("fill", "#d6362b"), lambda c: (self.checkpoint(), st.__setitem__("fill", c), self.mark_dirty(), self.canvas.update())))
                ss = self._spin(float(st.get("symbol_size", 3.0)), 0.5, 24.0, 0.2, 1)

                def set_ss(v):
                    if self._building_props:
                        return
                    self.checkpoint(); st["symbol_size"] = float(v); self.mark_dirty(); self.canvas.update()

                ss.valueChanged.connect(set_ss); form.addRow("符号大小：", ss)
            if l.kind in ("area", "line"):
                form.addRow("描边颜色：" if l.kind == "area" else "线条颜色：", self._color_button(st.get("stroke", "#888888"), lambda c: (self.checkpoint(), st.__setitem__("stroke", c), self.mark_dirty(), self.canvas.update())))
            sw = self._spin(float(st.get("stroke_width", 0.45)), 0.0, 8.0, 0.05, 2)

            def set_sw(v):
                if self._building_props:
                    return
                self.checkpoint(); st["stroke_width"] = float(v); self.mark_dirty(); self.canvas.update()

            sw.valueChanged.connect(set_sw); form.addRow("线宽（pt）：", sw)
            if l.kind in ("area", "line"):
                ls = QComboBox()
                for lab, val in [("实线", "solid"), ("虚线", "dash"), ("点线", "dot"), ("点划线", "dashdot")]:
                    ls.addItem(lab, val)
                i = ls.findData(st.get("line_style", "solid"))
                ls.setCurrentIndex(max(0, i))

                def set_ls(ix):
                    if self._building_props:
                        return
                    self.checkpoint(); st["line_style"] = ls.itemData(ix); self.mark_dirty(); self.canvas.update()

                ls.currentIndexChanged.connect(set_ls); form.addRow("线型：", ls)
            self.props_layout.addLayout(form)

        # ---------- labels
        if l.kind != "raster":
            self.props_layout.addWidget(self._section("标注"))
            lb = l.label
            le = QCheckBox("显示标注"); le.setChecked(bool(lb.get("enabled")))

            def set_le(on):
                if self._building_props or on == bool(lb.get("enabled")):
                    return
                self.checkpoint(); lb["enabled"] = on; self.mark_dirty(); self.canvas.update()

            le.toggled.connect(set_le); self.props_layout.addWidget(le)
            form = QFormLayout()
            fld = QLineEdit(str(lb.get("field") or "name")); fld.setPlaceholderText("如 name / name_zh / name_en")

            def apply_fld():
                if self._building_props:
                    return
                t = fld.text().strip() or "name"
                if t == lb.get("field"):
                    return
                self.checkpoint(); lb["field"] = t; self.mark_dirty(); self.canvas.update()

            fld.editingFinished.connect(apply_fld); form.addRow("标注字段：", fld)
            sz = self._spin(float(lb.get("size", 6.5)), 2.0, 40.0, 0.2, 1)
            def set_sz(v):
                if self._building_props:
                    return
                self.checkpoint(); lb["size"] = float(v); self.mark_dirty(); self.canvas.update()
            sz.valueChanged.connect(set_sz); form.addRow("字号（pt）：", sz)
            fam = self._family_combo(lb.get("family", "SimSun"), lambda t: (self.checkpoint(), lb.__setitem__("family", t), self.mark_dirty(), self.canvas.update()))
            form.addRow("字体：", fam)
            bd = QCheckBox("加粗"); bd.setChecked(bool(lb.get("bold")))
            def set_bd(on):
                if self._building_props or on == bool(lb.get("bold")):
                    return
                self.checkpoint(); lb["bold"] = on; self.mark_dirty(); self.canvas.update()
            bd.toggled.connect(set_bd); form.addRow("", bd)
            form.addRow("文字颜色：", self._color_button(lb.get("color", "#333333"), lambda c: (self.checkpoint(), lb.__setitem__("color", c), self.mark_dirty(), self.canvas.update())))
            mo = QCheckBox("只在主图中显示标注"); mo.setChecked(bool(lb.get("main_only")))
            def set_mo(on):
                if self._building_props or on == bool(lb.get("main_only")):
                    return
                self.checkpoint(); lb["main_only"] = on; self.mark_dirty(); self.canvas.update()
            mo.toggled.connect(set_mo); form.addRow("", mo)
            self.props_layout.addLayout(form)
            self.props_layout.addWidget(self._hint("字段留空或不存在时，会依次尝试 name / name_zh / name_en。行政区的标注会自动避开重叠。"))

        btn = QPushButton("从工程移除这个图层")
        btn.setObjectName("dangerButton")

        def del_layer():
            self.checkpoint()
            for fr in self.project.frames:
                if l.id in fr.layer_ids:
                    fr.layer_ids.remove(l.id)
            if l in self.project.layers:
                self.project.layers.remove(l)
            self.layer_focus = None
            self.mark_dirty(); self.canvas.update()
            self._refresh_layer_list(); self._build_props()
            self.statusBar().showMessage("已移除图层；Ctrl+Z 可撤销，左侧“添加图层…”可恢复内置底图。", 5000)

        btn.clicked.connect(del_layer)
        self.props_layout.addWidget(btn)

    # ================================================================== element props
    def _element_xy_controls(self, e):
        form = QFormLayout()
        sx = self._spin(e.x, -500, 900, 0.5, 2, " mm"); sy = self._spin(e.y, -500, 900, 0.5, 2, " mm")

        def apply():
            if self._building_props:
                return
            if abs(sx.value() - e.x) < 1e-9 and abs(sy.value() - e.y) < 1e-9:
                return
            self.checkpoint(); e.x, e.y = sx.value(), sy.value(); self.mark_dirty(); self.canvas.update()

        sx.valueChanged.connect(apply); sy.valueChanged.connect(apply)
        form.addRow("X：", sx); form.addRow("Y：", sy)
        return form

    def _build_element_props(self, e):
        head = {"title": "标题文字", "source": "数据来源 / 审图号", "caption": "小图题注", "custom": "文本框"}.get(e.role, elem_short_label(e))
        self.props_layout.addWidget(self._section(f"整饰元素 · {head}"))
        # overall visual scale (also changed by dragging the blue corner handle on the canvas)
        sform = QFormLayout()
        ss = self._spin(round(float(getattr(e, "scale", 1.0) or 1.0) * 100.0), 20, 800, 5, 0, " %")

        def set_elem_scale(v):
            if self._building_props:
                return
            ns = float(v) / 100.0
            if abs(ns - float(getattr(e, "scale", 1.0) or 1.0)) < 1e-9:
                return
            self.checkpoint(); e.scale = ns; self.mark_dirty(); self.canvas.update()

        ss.valueChanged.connect(set_elem_scale)
        sform.addRow("整体缩放：", ss)
        self.props_layout.addLayout(sform)
        self.props_layout.addWidget(self._hint("拖所选元素右下角的蓝色手柄可直接改大小：图例的色块/底色、比例尺的长度与读数、指北针和文字会一起缩放。"))
        if e.type == "text":
            te = QPlainTextEdit(e.text)
            te.setMaximumHeight(110)
            self.props_layout.addWidget(te)
            apply_btn = QPushButton("应用文本修改")

            def apply_text():
                txt = te.toPlainText()
                if txt == e.text:
                    return
                self.checkpoint(); e.text = txt; self.mark_dirty(); self.canvas.update()

            apply_btn.clicked.connect(apply_text)
            self.props_layout.addWidget(apply_btn)
            self.props_layout.addWidget(self._hint("修改多行文字后请点击“应用文本修改”。"))
            form = QFormLayout()
            sz = self._spin(e.font_size, 2, 72, 0.5, 1)

            def set_sz(v):
                if self._building_props:
                    return
                self.checkpoint(); e.font_size = float(v); self.mark_dirty(); self.canvas.update()

            sz.valueChanged.connect(set_sz); form.addRow("字号（pt）：", sz)
            form.addRow("字体：", self._family_combo(e.font_family, lambda t: (self.checkpoint(), setattr(e, "font_family", t), self.mark_dirty(), self.canvas.update())))
            bl = QCheckBox("加粗"); bl.setChecked(bool(e.bold))

            def set_bl(on):
                if self._building_props or on == bool(e.bold):
                    return
                self.checkpoint(); e.bold = on; self.mark_dirty(); self.canvas.update()

            bl.toggled.connect(set_bl); form.addRow("", bl)
            it = QCheckBox("斜体"); it.setChecked(bool(e.italic))

            def set_it(on):
                if self._building_props or on == bool(e.italic):
                    return
                self.checkpoint(); e.italic = on; self.mark_dirty(); self.canvas.update()

            it.toggled.connect(set_it); form.addRow("", it)
            form.addRow("文字颜色：", self._color_button(e.color, lambda c: (self.checkpoint(), setattr(e, "color", c), self.mark_dirty(), self.canvas.update())))
            self.props_layout.addLayout(form)
        elif e.type == "north":
            frame = self.project.frame(e.frame_id) if e.frame_id else None
            form = QFormLayout()
            nv = QComboBox()
            for label, val in NORTH_VARIANTS:
                nv.addItem(label, val)
            cur = (e.style or {}).get("variant", "classic")
            nv.setCurrentIndex(max(0, nv.findData(cur)))

            def set_nv(ix, combo=nv):
                if self._building_props:
                    return
                val = combo.itemData(ix)
                if val == ((e.style or {}).get("variant", "classic")):
                    return
                self.checkpoint(); e.style["variant"] = val; self.mark_dirty(); self.canvas.update()

            nv.currentIndexChanged.connect(set_nv)
            form.addRow("样式：", nv)
            sz = self._spin(float((e.style or {}).get("size", 8.5)), 4.0, 30.0, 0.5, 1)

            def set_ns(v):
                if self._building_props:
                    return
                self.checkpoint(); e.style["size"] = float(v); self.mark_dirty(); self.canvas.update()

            sz.valueChanged.connect(set_ns); form.addRow("箭头高度（mm）：", sz)
            fs = self._spin(e.font_size, 4, 20, 0.5, 1)

            def set_fs(v):
                if self._building_props:
                    return
                self.checkpoint(); e.font_size = float(v); self.mark_dirty(); self.canvas.update()

            fs.valueChanged.connect(set_fs); form.addRow("字母 N 字号（pt）：", fs)
            self.props_layout.addLayout(form)
            self.props_layout.addWidget(self._hint("真北方向由当前图框投影在参考点的经线方向自动计算（不是简单朝上）。"))
        elif e.type == "scalebar":
            frame = self.project.frame(e.frame_id) if e.frame_id else None
            lay = self.renderer.scalebar_layout(self.project, e, 4.0) if frame else None
            if lay and lay.get("info"):
                info = lay["info"]
                txt = f"当前图框：{frame.name} · 图示长度对应约 {info['nice']:g} {info['unit']}。\n比例尺会随着图框的平移/缩放或投影切换自动重新计算。"
            else:
                txt = "当前图框使用经纬度坐标，无法绘制比例尺；请先在图框属性中切换到投影坐标系。"
            info_lab = _label(txt, small=True, color="#7a7a7a"); info_lab.setWordWrap(True)
            self.props_layout.addWidget(info_lab)
            form = QFormLayout()
            sv = QComboBox()
            for label, val in SCALEBAR_VARIANTS:
                sv.addItem(label, val)
            cur = (e.style or {}).get("variant", "classic")
            sv.setCurrentIndex(max(0, sv.findData(cur)))

            def set_sv(ix, combo=sv):
                if self._building_props:
                    return
                val = combo.itemData(ix)
                if val == ((e.style or {}).get("variant", "classic")):
                    return
                self.checkpoint(); e.style["variant"] = val; self.mark_dirty(); self.canvas.update()

            sv.currentIndexChanged.connect(set_sv)
            form.addRow("样式：", sv)
            sz = self._spin(e.font_size, 3, 20, 0.5, 1)

            def set_sz(v):
                if self._building_props:
                    return
                self.checkpoint(); e.font_size = float(v); self.mark_dirty(); self.canvas.update()

            sz.valueChanged.connect(set_sz); form.addRow("文字字号（pt）：", sz)
            self.props_layout.addLayout(form)
        elif e.type == "legend":
            ti = QLineEdit(e.text)
            ti.setPlaceholderText("可留空；例如：图例")

            def apply_title():
                if self._building_props or ti.text() == e.text:
                    return
                self.checkpoint(); e.text = ti.text(); self.mark_dirty(); self.canvas.update()

            ti.editingFinished.connect(apply_title)
            self.props_layout.addWidget(_label("图例标题（可留空）：", color="#6e6e73")); self.props_layout.addWidget(ti)
            form = QFormLayout()
            sz = self._spin(e.font_size, 3, 24, 0.5, 1)

            def set_sz(v):
                if self._building_props:
                    return
                self.checkpoint(); e.font_size = float(v); self.mark_dirty(); self.canvas.update()

            sz.valueChanged.connect(set_sz); form.addRow("文字字号（pt）：", sz)
            self.props_layout.addLayout(form)
            items = self.renderer.legend_items(self.project, e)
            self.props_layout.addWidget(self._hint("自动条目：" + ("、".join(l.legend_label for l in items) if items else "暂无。请在左侧勾选图层的“在图例中显示”。")))
        self.props_layout.addWidget(_label("位置（页面毫米坐标）：", color="#6e6e73"))
        self.props_layout.addLayout(self._element_xy_controls(e))
        self.props_layout.addWidget(self._hint("可直接在画布上拖动；选中后也可用方向键微调（Shift = 1 mm/步），或直接修改上面的 X / Y。"))
        btn = QPushButton("删除该整饰元素")
        btn.setObjectName("dangerButton")
        btn.clicked.connect(lambda: self.delete_element(e.id))
        self.props_layout.addWidget(btn)

    # ================================================================== import / add / export
    def show_add_layer_menu(self):
        menu = QMenu(self)
        act = menu.addAction("导入自己的数据（shp / GeoJSON / CSV）…")
        act.triggered.connect(lambda checked=False: self.import_dialog())
        act2 = menu.addAction("恢复缺失的内置底图图层")
        act2.triggered.connect(lambda checked=False: self.add_missing_builtin_layers())
        sender = self.sender()
        if isinstance(sender, QWidget):
            menu.exec(sender.mapToGlobal(sender.rect().bottomLeft()))
        else:
            menu.exec(self.mapToGlobal(self.rect().center()))

    def add_missing_builtin_layers(self):
        if self.project is None:
            return
        base = AutoLayout(self.store).base_layers()
        have = {l.id: l for l in self.project.layers}
        missing = [b for b in base if b.id not in have]
        if not missing:
            self.statusBar().showMessage("所有内置底图图层都在工程中。", 4000)
            return
        self.checkpoint()
        base_ids = [b.id for b in base]
        new_layers = []
        for b in base:
            l = have.get(b.id, b)
            l.fix()
            new_layers.append(l)
        new_layers.extend(l for l in self.project.layers if l.id not in base_ids)
        self.project.layers = new_layers
        self.mark_dirty(); self.canvas.update()
        self._refresh_layer_list(); self._build_props()
        self.statusBar().showMessage(f"已恢复 {len(missing)} 个内置图层；在左侧列表中勾选即可在当前图框显示。", 6000)

    def import_dialog(self, path=None):
        if self.project is None:
            QMessageBox.information(self, "还没有地图", "请先生成一张区位图（或打开工程），再导入自己的数据。")
            return
        if path is None:
            p, _ = QFileDialog.getOpenFileName(self, "导入 shp / GeoJSON / CSV", str(Path.cwd()),
                                                "矢量与点位 (*.shp *.geojson *.json *.csv);;Shapefile (*.shp);;GeoJSON (*.geojson *.json);;CSV (*.csv);;所有文件 (*.*)")
            if not p:
                return
            path = p
        try:
            fc, kind, name, notes = load_vector(path)
        except Exception as e:
            QMessageBox.critical(self, "导入失败", f"{type(e).__name__}: {e}")
            return
        self.checkpoint()
        fr = self.project.frame(self.active_frame_id) or self.project.main_frame()
        lid = new_id("import")
        st = {"fill": "#f3b26d", "fill_opacity": 0.55, "stroke": "#a45f24", "stroke_opacity": 1.0,
              "stroke_width": 0.8, "line_style": "solid", "symbol": "circle", "symbol_size": 4.2}
        if kind == "line":
            st.update({"fill": "none", "stroke": "#d0442a", "stroke_width": 1.1})
        elif kind == "point":
            st.update({"fill": "#d6362b", "stroke": "#ffffff", "stroke_width": 0.4, "symbol": "circle", "symbol_size": 4.2})
        lb = dict(layer_label_defaults())
        # guess a label field from the first non-empty string property
        field = None
        keys = ["name", "Name", "NAME", "名称", "地名", "站名", "id", "ID"]
        props0 = (fc["features"][0].get("properties") or {}) if fc.get("features") else {}
        for k in keys:
            if k in props0 and str(props0[k]).strip():
                field = k; break
        if field:
            lb.update({"field": field, "enabled": kind == "point"})
        layer = Layer(id=lid, name=name, source="inline", kind=kind, geom=fc, style=st, label=lb,
                      legend=True, legend_label=name, visible=True, builtin=False)
        layer.fix()
        self.project.layers.append(layer)
        if fr is not None and lid not in fr.layer_ids:
            fr.layer_ids.append(lid)
        self.layer_focus = lid
        self.selection = None; self.canvas.sel = None
        self.mark_dirty(); self.canvas.update()
        self._sync_frame_list(); self._refresh_layer_list(); self._build_props()
        msg = f"已导入 “{name}”：{notes or kind}，并加入图框“{fr.name if fr else '-'}”。"
        self.statusBar().showMessage(msg, 8000)
        if layer.label.get("enabled"):
            self.statusBar().showMessage(msg + " 已按字段 " + str(field) + " 开启标注。", 8000)

    # ------------------------------------------------------------------ add / delete furniture & frames
    def show_add_element_menu(self):
        menu = QMenu(self)
        entries = [("文本框", "text"), ("标题文字", "title"), ("数据来源 / 审图号", "source"),
                   None, ("比例尺", "scalebar"), ("指北针", "north"), ("图例", "legend")]
        for entry in entries:
            if entry is None:
                menu.addSeparator()
                continue
            label, kind = entry
            act = menu.addAction(label)
            act.triggered.connect(lambda checked=False, k=kind: self.add_element(k))
        sender = self.sender()
        if isinstance(sender, QWidget):
            menu.exec(sender.mapToGlobal(sender.rect().bottomLeft()))
        else:
            menu.exec(self.mapToGlobal(self.rect().center()))

    def delete_element(self, eid):
        if self.project is None:
            return
        e = self.project.element(eid)
        if e is None:
            return
        self.checkpoint()
        self.project.elements.remove(e)
        self.canvas.sel = None
        self.selection = None
        self.layer_focus = None
        self.mark_dirty()
        self.canvas.update()
        self.on_canvas_selection(None)
        self.statusBar().showMessage("已删除整饰元素；Ctrl+Z 可撤销，左侧“添加整饰元素…”可再次添加。", 5000)

    def add_frame(self):
        """Add a new independently editable map frame based on the current frame."""
        if self.project is None:
            return
        p = self.project
        src = p.frame(self.active_frame_id) or p.main_frame()
        if src is None:
            QMessageBox.information(self, "还没有图框", "请先生成一张区位图，再添加新图框。")
            return
        self.checkpoint()
        used = {f.name for f in p.frames}
        n = 1
        while f"新图框 {n}" in used:
            n += 1
        dx = max(1e-9, src.extent[2] - src.extent[0])
        dy = max(1e-9, src.extent[3] - src.extent[1])
        aspect = dx / dy
        w = min(70.0, max(30.0, src.w * 0.55))
        h = w / aspect
        if h > p.page_h - 12.0:
            h = max(12.0, p.page_h - 12.0)
            w = h * aspect
        x = min(max(2.0, src.x + 7.0), max(2.0, p.page_w - w - 2.0))
        y = min(max(2.0, src.y + 7.0), max(2.0, p.page_h - h - 2.0))
        nf = MapFrame(
            id=new_id("frame"), name=f"新图框 {n}", x=x, y=y, w=w, h=h,
            crs=src.crs, extent=list(src.extent), layer_ids=list(src.layer_ids),
            graticule=src.graticule, graticule_interval=src.graticule_interval,
            bg=src.bg, role="inset", show_border=src.show_border,
        )
        p.frames.append(nf)
        self.active_frame_id = nf.id
        self.mark_dirty()
        self.canvas.update()
        self.canvas.select(("frame", nf.id))
        self.statusBar().showMessage(f"已添加“{nf.name}”（复制自“{src.name}”），可单独调整位置、大小、投影与图层。", 7000)

    def delete_frame(self, fid):
        if self.project is None:
            return
        p = self.project
        fr = p.frame(fid)
        if fr is None:
            return
        if len(p.frames) <= 1:
            QMessageBox.information(self, "至少保留一个图框", "这是最后一个图框，不能删除。可以先用左侧“添加图框”创建新图框。")
            return
        self.checkpoint()
        p.frames.remove(fr)
        main = next((f for f in p.frames if f.role == "main"), None)
        if main is None:
            main = p.frames[0]
            main.role = "main"
        # furniture bound to the removed frame follows the new main frame
        for e in p.elements:
            if e.frame_id == fid or (e.frame_id is None and e.type in ("scalebar", "north", "legend")):
                e.frame_id = main.id
        self.active_frame_id = main.id
        self.selection = None
        self.canvas.sel = None
        self.layer_focus = None
        self.canvas._frame_cache.pop(fid, None)
        self.mark_dirty()
        self.canvas.update()
        self.canvas.select(("frame", main.id))
        self.statusBar().showMessage("已删除图框；Ctrl+Z 可撤销。", 5000)

    def add_element(self, kind):
        if self.project is None:
            return
        main = self.project.main_frame()
        if main is None:
            return
        fr = self.project.frame(self.active_frame_id) or main
        self.checkpoint()
        eid = new_id("el")
        if kind in ("text", "title", "source"):
            if kind == "title":
                e = Element(id=eid, type="text", role="title", x=4.8, y=3.1, text="标题文字", font_size=13.0, font_family="Microsoft YaHei", bold=True, color="#1f2a2e")
            elif kind == "source":
                e = Element(id=eid, type="text", role="source", x=4.8, y=self.project.page_h - 8.1, text="数据来源：______　　审图号：______", font_size=5.6, font_family="SimSun", color="#4c4c4c")
            else:
                e = Element(id=eid, type="text", role="custom", x=fr.x + fr.w * 0.45, y=fr.y + fr.h * 0.45, text="在此输入文字", font_size=9.0, font_family="SimSun", color="#222222")
        elif kind == "scalebar":
            e = Element(id=eid, type="scalebar", role="scalebar", x=fr.x + fr.w - 42.0, y=fr.y + fr.h - 8.2, font_size=6.0, font_family="SimSun", frame_id=fr.id)
        elif kind == "north":
            e = Element(id=eid, type="north", role="north", x=fr.x + fr.w - 12.0, y=fr.y + 2.4, font_size=7.0, font_family="Times New Roman", frame_id=fr.id, style={"size": 8.5})
        elif kind == "legend":
            e = Element(id=eid, type="legend", role="legend", x=fr.x + 2.4, y=fr.y + fr.h - 26.0, font_size=6.2, font_family="SimSun", frame_id=main.id, text="")
        else:
            return
        self.project.elements.append(e)
        self.mark_dirty(); self.canvas.update()
        self.canvas.select(("element", e.id))
        self.statusBar().showMessage("已添加整饰元素；可在右侧修改属性。", 4000)

    def export_dialog(self):
        if self.project is None:
            return
        dlg = ExportDialog(self, self.project)
        if dlg.exec() != ExportDialog.Accepted:
            return
        v = dlg.values()
        fmt, dpi, w, h = v["fmt"], v["dpi"], v["w"], v["h"]
        stem = self.path.name if self.path else (self.project.meta.get("title") or "区位图")
        stem = Path(stem).name.replace(".gloc.json", "").replace(".json", "")
        ext = {"PNG": "png", "TIFF": "tif", "PDF": "pdf", "SVG": "svg"}[fmt]
        base_dir = self.path.parent if self.path else Path.cwd()
        default = str(base_dir / f"{stem}_{dpi}dpi.{ext}")
        flt = f"{fmt} 文件 (*.{ext});;所有文件 (*.*)"
        out, _ = QFileDialog.getSaveFileName(self, "导出地图", default, flt)
        if not out:
            return
        outp = Path(out)
        if outp.suffix.lower() != "." + ext:
            outp = outp.with_suffix("." + ext)
        # apply page size change if requested
        if abs(w - self.project.page_w) > 1e-9 or abs(h - self.project.page_h) > 1e-9:
            self.checkpoint()
            self.project.page_w = w; self.project.page_h = h
            self.mark_dirty(); self.canvas.update()
            self._build_props()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            export_to(outp, self.project, self.renderer, fmt, dpi)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "导出失败", f"{type(e).__name__}: {e}")
            return
        QApplication.restoreOverrideCursor()
        if fmt in ("PNG", "TIFF"):
            px = pixel_size(self.project, dpi)
            desc = f"{px[0]} × {px[1]} px，{dpi} dpi"
        else:
            desc = f"矢量输出（{dpi} dpi 画布）"
        self.statusBar().showMessage(f"已导出：{outp}（{desc}）", 10000)
        QMessageBox.information(self, "导出完成", f"已导出：\n{outp}\n\n{desc}\n文件大小：{outp.stat().st_size/1024:.0f} KB")

    # ================================================================== dialogs / help
    def show_help(self):
        text = (
            "<h3>GeoLocator 研究区位图工坊 · 使用说明</h3>"
            "<ol>"
            "<li><b>生成初稿：</b>左上输入研究区名称（如“于都县”“江西省赣州市”“California”“Japan”“中国”“世界”），回车。重名时双击候选。<br>"
            "系统自动匹配行政边界、推荐投影、生成主图与区位小图、定位框、图例、比例尺、指北针、经纬网、标题与数据来源。</li>"
            "<li><b>选择、移动与缩放：</b>点击图框选中它；在图框内拖动=平移地图，滚轮=缩放地图，Shift+拖动=移动图框；选中后拖动上方蓝色名称条或边框也可移动；图框右下角手柄自由缩放（Shift 保持比例）。<br>"
            "文字、比例尺、指北针、图例都可直接拖动；选中后右下角有蓝色手柄，拖动可整体改变该元素的大小（或在右侧改“整体缩放 %”）。方向键可微调 0.2 mm，Shift+方向键 1 mm。Ctrl+滚轮缩放整个画布视图；F 键适合窗口。</li>"
            "<li><b>添加与删除：</b>左栏“图框”卡片有“＋ 添加图框”（复制当前图框，可单独调大小/投影/图层）；图框属性底部有“删除这个图框”。左栏“图层”卡片有“＋ 添加图层…”（导入自己的数据或恢复删除过的内置图层）；图层属性底部可“从工程移除这个图层”。左栏“＋ 添加整饰元素…”可加文本框/标题/数据来源/比例尺/指北针/图例；选中元素/图框后按 Delete 键或点击右侧“删除…”按钮即可删除，Ctrl+Z 可撤销。</li>"
            "<li><b>图层：</b>左下“图层”列表中，勾选=在当前图框显示。点选一行后，在右侧修改填充/描边/线宽/符号/标注/图例文字等。</li>"
            "<li><b>投影：</b>选中图框后，右侧“投影”区域列出按当前范围计算的推荐投影及理由；可手动选择或输入 EPSG/PROJ 定义。切换时保留地理范围。小图可以各自使用不同的投影。</li>"
            "<li><b>导入数据：</b>支持 shp、GeoJSON、CSV（需 lon/lat 或 经度/纬度列）。导入后添加到当前图框，可改样式和标注字段。</li>"
            "<li><b>整饰与经纬网：</b>点击图例/比例尺/指北针/文字后可修改属性、缩放或删除；通过左栏“添加整饰元素…”或菜单“添加整饰”可再加。比例尺会随图框与投影自动重算（拖动改变大小后图示长度会按比例更新读数，仍与地图比例一致）；指北针按经线方向求真北。选中图框后可在右侧设置经纬网的颜色、线宽、间隔，以及图框边线的颜色/线宽。</li>"
            "<li><b>导出：</b>菜单“文件 → 导出地图…”（Ctrl+E）：PNG/TIFF（300 或 600 dpi）或矢量 PDF/SVG；页面尺寸以毫米计，字号以 pt 计。</li>"
            "<li><b>撤销/重做：</b>Ctrl+Z / Ctrl+Y，可回退 32 步。</li>"
            "</ol>"
            "<p><b>数据说明：</b>中国行政区划来自阿里云 DataV.GeoAtlas 公开 GeoJSON；世界国界/一级行政区/水系/城市来自 Natural Earth（公有领域）；地形底图由 Mapzen / AWS Terrain Tiles（Terrarium 数字高程模型 DEM）生成，按高程分层设色并叠加山体阴影。"
            "中国境内详细河流、湖泊与水库来自 © OpenStreetMap contributors（ODbL 1.0；HOT Waterways of China 导出，快照 2026-10-09）。"
            "城市、县域等大比例尺主图会自动联网下载更高分辨率 DEM（约按 300 dpi 所需精度选择 9–13 级）并缓存到 data/hires/；离线时回退内置概览底图。也可在“视图 → 更新主图高清地形”或地形图层属性中手动下载/更新。"
            "以上均为开发/科研参考底图。正式发表涉及中国国界的地图，请以自然资源部标准地图服务或权威标准地图为准，并按要求填写审图号。"
            "数据来源与审图号可在画布下方的文字元素中直接编辑。</p>"
        )
        QMessageBox.information(self, "使用说明", text)

    def show_about(self):
        QMessageBox.information(self, "关于", f"GeoLocator · 研究区位图工坊  v{APP_VERSION}\n\n一个离线的、用于替代 ArcGIS 繁琐调图流程的轻量桌面工具。\n\n"
                                "核心：行政边界自动匹配 · 投影推荐 · 区位小图 · 整饰要素 · 自定义矢量导入 · 300–600 dpi / 矢量导出。\n\n"
                                "技术：Python + PySide6 + pyproj + shapely + rasterio。")

    def closeEvent(self, ev):
        if self._confirm_discard():
            ev.accept()
        else:
            ev.ignore()


def layer_label_defaults():
    return {"enabled": False, "field": "name", "size": 6.0, "family": "SimSun", "bold": False,
            "italic": False, "color": "#333333", "halo": True, "halo_color": "#ffffff", "main_only": False}


def run(argv=None):
    argv = list(sys.argv if argv is None else argv)
    app = QApplication(argv)
    apply_theme(app)
    w = MainWindow()
    w.show()
    if len(argv) > 1 and Path(argv[1]).exists():
        w.open_path(argv[1])
    return app.exec()
