import sys, os, time, traceback
ROOT=r"D:\dshworkplace\geo_locator"
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT,".deps"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, Qt
app=QApplication([]); app.setStyle("Fusion")
from app.ui.mainwindow import MainWindow
w=MainWindow(); w.resize(1460, 900); w.show(); app.processEvents()
print("window shown", w.width(), w.height())
w.search_edit.setText("于都县"); w.do_search(); app.processEvents()
print("project:", bool(w.project), "frames", [f.id for f in w.project.frames] if w.project else None)
print("selection", w.selection, "active", w.active_frame_id, "layer_focus", w.layer_focus)
app.processEvents()
w.grab().save(os.path.join(ROOT,"tests","gui_main.png"))
print("saved gui_main.png")
# property panels smoke
for sel in [("frame","main"), ("frame","inset_1"), ("frame","inset_2")]:
    w.canvas.select(sel); app.processEvents(); print("props ok", sel)
for eid in ["el_title","el_source","el_legend","el_scalebar","el_north","el_cap_1"]:
    w.canvas.select(("element",eid)); app.processEvents(); print("props ok", eid)
for lid in ["study_area","terrain_china","base_countries","cn_city","loc_1","world_admin1","raster"]:
    if w.project.layer(lid):
        w.layer_focus=lid; w._build_props(); app.processEvents(); print("layer props ok", lid)
w.canvas.select(("frame","main")); app.processEvents()
from app.export.exporter import export_to
t=time.time(); export_to(os.path.join(ROOT,"tests","yudu_gui_300.png"), w.project, w.renderer, "PNG", 300); print("export png 300", round(time.time()-t,1),"s")
t=time.time(); export_to(os.path.join(ROOT,"tests","yudu_gui.pdf"), w.project, w.renderer, "PDF", 600); print("export pdf", round(time.time()-t,1),"s")
t=time.time(); export_to(os.path.join(ROOT,"tests","yudu_gui.svg"), w.project, w.renderer, "SVG", 300); print("export svg", round(time.time()-t,1),"s")
t=time.time(); export_to(os.path.join(ROOT,"tests","yudu_gui.tif"), w.project, w.renderer, "TIFF", 300); print("export tiff", round(time.time()-t,1),"s")
# save/load
p=os.path.join(ROOT,"tests","yudu.gloc.json"); open(p,"w",encoding="utf-8").write(w.project.to_json(indent=1)); print("saved project", os.path.getsize(p)//1024,"KB")
from app.model.project import Project
p2=Project.from_json(open(p,encoding="utf-8").read()); print("reload frames", len(p2.frames), "layers", len(p2.layers))
print("DONE")
