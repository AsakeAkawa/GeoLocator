import sys, os
ROOT=r"D:\dshworkplace\geo_locator"; sys.path.insert(0,ROOT)
from app.geo.importer import load_vector
for f in ["sample_points.csv","sample_points.geojson","sample_points.shp","sample_area.geojson","sample_line.geojson"]:
    try:
        fc,kind,name,notes=load_vector(os.path.join(ROOT,"examples","import",f))
        print(f,kind,name,notes,len(fc["features"]), fc["features"][0]["properties"], fc["features"][0]["geometry"]["type"])
    except Exception as e: print(f,"FAIL",type(e).__name__,e)
