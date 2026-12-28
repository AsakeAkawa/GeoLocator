import sys, os, json
ROOT=r"D:\dshworkplace\geo_locator"; sys.path.insert(0,ROOT)
import pandas as pd, geopandas as gpd
from shapely.geometry import Point, Polygon, LineString
out=os.path.join(ROOT,"examples","import"); os.makedirs(out,exist_ok=True)
pts=[("样点A",115.43,25.97),("样点B",115.47,25.92),("样点C",115.36,25.99),("样点D",115.39,25.88),("样点E",115.52,26.02)]
df=pd.DataFrame(pts,columns=["名称","lon","lat"]); df.to_csv(os.path.join(out,"sample_points.csv"),index=False,encoding="utf-8-sig")
gdf=gpd.GeoDataFrame(df.drop(columns=["lon","lat"]), geometry=[Point(x,y) for _,x,y in pts], crs="EPSG:4326")
gdf.to_file(os.path.join(out,"sample_points.geojson"),driver="GeoJSON")
try:
    gdf.to_file(os.path.join(out,"sample_points.shp"),driver="ESRI Shapefile",encoding="utf-8")
except Exception as e: print("shp write fail",type(e).__name__,e)
poly=Polygon([(115.38,25.90),(115.50,25.90),(115.50,26.01),(115.38,26.01)])
gpd.GeoDataFrame({"名称":["调查样区"]},geometry=[poly],crs="EPSG:4326").to_file(os.path.join(out,"sample_area.geojson"),driver="GeoJSON")
line=LineString([(115.35,25.87),(115.40,25.92),(115.47,25.95),(115.55,25.98)])
gpd.GeoDataFrame({"名称":["调查样线"]},geometry=[line],crs="EPSG:4326").to_file(os.path.join(out,"sample_line.geojson"),driver="GeoJSON")
print(os.listdir(out)); print(df)

