import sys, os, time, traceback
ROOT=r"D:\dshworkplace\geo_locator"; sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,".deps"))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor
app=QApplication([])
from app.geo.datastore import DataStore
from app.model.autolayout import build_project
from app.render.renderer import Renderer
from app.export.exporter import render_image
store=DataStore(); rend=Renderer(store)
cases=["于都县","赣州市","江西省","海淀区","中国","Japan","California","世界","Russia","Singapore"]
os.makedirs(os.path.join(ROOT,"tests","previews"),exist_ok=True)
for q in cases:
    t=time.time()
    try:
        res=store.search(q,limit=5)
        if not res: print("CASE",q,"NO RESULT"); continue
        e=res[0]; proj=build_project(store,e); tb=time.time()-t
        t2=time.time(); img=render_image(proj,rend,100); img.save(os.path.join(ROOT,"tests","previews",f"{q}.png")); tr=time.time()-t2
        print("CASE",q,"=>",e["name"], e["level"], "build %.1fs render %.1fs"%(tb,tr), "| frames:", [(f.name,round(f.w,1),round(f.h,1)) for f in proj.frames], "| mainCRS:", proj.frames[0].crs[:45], "| insets", [f.id for f in proj.frames[1:]])
    except Exception as ex:
        print("CASE",q,"FAILED:",type(ex).__name__,ex); traceback.print_exc()
print("DONE")
