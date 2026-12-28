import sys, os, time, traceback
ROOT=r"D:\dshworkplace\geo_locator"; sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,".deps"))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
app=QApplication([]); app.setStyle("Fusion")
from app.ui.mainwindow import MainWindow
from app.export.exporter import export_to
w=MainWindow(); w.resize(1480,920); w.show(); app.processEvents()
e=w.store.search("于都县")[0]; w.generate_from_entry(e); app.processEvents(); cv=w.canvas; proj=w.project
print("initial selection",cv.sel,"undo",w.undo_index)
fr=proj.frame("main"); ext0=list(fr.extent); u0=w.undo_index
r=cv._frame_widget_rect(fr); p1=QPoint(int(r.center().x()), int(r.center().y()))
QTest.mousePress(cv, Qt.LeftButton, Qt.NoModifier, p1); app.processEvents()
QTest.mouseMove(cv, p1+QPoint(35,25)); app.processEvents()
QTest.mouseRelease(cv, Qt.LeftButton, Qt.NoModifier, p1+QPoint(35,25)); app.processEvents()
print("pan extent changed", [round(a-b,1) for a,b in zip(fr.extent,ext0)], "undo", u0, "->", w.undo_index, "sel",cv.sel)
# drag title element
te=proj.element("el_title"); b=cv._element_widget_bbox(te); c=QPoint(int(b.center().x()), int(b.center().y())); te_x0=te.x; te_y0=te.y; u_before=w.undo_index
QTest.mousePress(cv, Qt.LeftButton, Qt.NoModifier, c); app.processEvents(); QTest.mouseMove(cv, c+QPoint(45,28)); app.processEvents(); QTest.mouseRelease(cv, Qt.LeftButton, Qt.NoModifier, c+QPoint(45,28)); app.processEvents()
print("title moved", round(te.x-te_x0,2), round(te.y-te_y0,2), "sel", cv.sel, "undo", u_before,"->",w.undo_index)
w.undo(); app.processEvents(); print("after undo title", round(w.project.element("el_title").x,2), "expected", round(te_x0,2), "undo_index", w.undo_index)
w.redo(); app.processEvents(); print("after redo title", round(w.project.element("el_title").x,2), "expected", round(te_x0+45/w.canvas.s,2))
w.undo(); app.processEvents(); proj=w.project; fr=proj.frame("main")
# layer toggle unchecked study_area
items=[w.layer_list.item(i) for i in range(w.layer_list.count())]; it=[x for x in items if x.data(Qt.UserRole)=="study_area"][0]
ub=w.undo_index; it.setCheckState(Qt.Unchecked); app.processEvents(); print("study_area in main after uncheck:", "study_area" in fr.layer_ids, "undo", ub,"->",w.undo_index)
it=w.layer_list.item([w.layer_list.item(i).data(Qt.UserRole) for i in range(w.layer_list.count())].index("study_area")); it.setCheckState(Qt.Checked); app.processEvents(); print("rechecked:", "study_area" in fr.layer_ids)
# projection change to Web Mercator then undo
w.canvas.select(("frame","main")); app.processEvents(); oldcrs=fr.crs; ob=list(fr.extent); ub=w.undo_index
w._apply_projection_custom(fr,"EPSG:3857"); app.processEvents(); print("crs changed:", fr.crs, "undo", ub,"->",w.undo_index, "extent len", len(fr.extent))
w.undo(); app.processEvents(); fr2=w.project.frame("main"); print("after undo crs restored:", fr2.crs==oldcrs, fr2.crs[:30])
# import sample csv
w.canvas.select(("frame","main")); app.processEvents()
w.import_dialog(os.path.join(ROOT,"examples","import","sample_points.csv")); app.processEvents()
nl=[l for l in w.project.layers if not l.builtin]; print("imported layers", [(l.id,l.name,l.kind,l.label.get("enabled"),l.label.get("field"), len(w.project.frame("main").layer_ids)) for l in nl])
print("layer_focus", w.layer_focus)
# import area & line
w.import_dialog(os.path.join(ROOT,"examples","import","sample_area.geojson")); app.processEvents()
w.import_dialog(os.path.join(ROOT,"examples","import","sample_line.geojson")); app.processEvents()
print("layers now", [(l.name,l.kind) for l in w.project.layers if not l.builtin])
w.canvas.select(("frame","main")); app.processEvents(); app.processEvents()
t=time.time(); export_to(os.path.join(ROOT,"tests","yudu_with_imports.png"), w.project, w.renderer, "PNG", 200); print("export with imports", round(time.time()-t,1),"s")
w.grab().save(os.path.join(ROOT,"tests","gui_with_imports.png")); print("DONE")

