from pathlib import Path
import math

import numpy as np
from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.warp import reproject
import rasterio as rio

from .db import connect
from .cover import TARGET

app = FastAPI(docs_url=None, redoc_url=None)
ZONES = {"boundary": [337422,1657571,2571986,1114902,1115367,1197807],
         "poi_buffer":[3000], "graph_buffer":[5000]}
MIN = dict.fromkeys("metro entrance industrial road".split(), 12)
MIN.update(dict.fromkeys("residential grocery health stop pharmacy school kindergarten sport football food".split(),14))
MIN.update(park=10,water=10,foot=15,parking=15)
LIMIT = 2400


def extent(bbox):
    try:
        x,y,X,Y = map(float,bbox.split(","))
    except ValueError:
        raise HTTPException(422, "Expected four coordinates in EPSG:3857")
    if not (0 < X-x <= 4e6 and 0 < Y-y <= 4e6 and
            all(math.isfinite(v) and abs(v)<20037509 for v in (x,y,X,Y))):
        raise HTTPException(422, "Invalid map extent")
    return x,y,X,Y


OBJECTS = """
SELECT kind||id AS osm, name, street, house, access, highway, geom
FROM pilot_object, frame
WHERE duplicate_of IS NULL AND category=%(layer)s
AND geom && frame.b AND ST_Intersects(geom,frame.b)
LIMIT 2401
"""
BOUNDARIES = """
SELECT CASE WHEN id>5000 THEN 'r'||id END AS osm, name,
 CASE WHEN id IN (1657571,2571986) THEN 'OSM place'
 WHEN id>5000 THEN 'OSM administrative' ELSE 'pilot buffer' END AS source,
 ST_Boundary(geom) AS geom FROM pilot_zone,frame
 WHERE id=ANY(%(ids)s) AND geom && frame.b
"""


@app.get("/api/features")
def features(bbox: str, layers: str, zoom: int):
    coords = extent(bbox)
    selected = list(dict.fromkeys(filter(None, layers.split(","))))
    if any(k not in ZONES and k not in MIN for k in selected) or not 8 <= zoom <= 19:
        raise HTTPException(422, "Invalid layers or zoom")
    output, counts, truncated = [], {}, []
    with connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout='5s'")
        for layer in selected:
            if zoom < MIN.get(layer,0):
                continue
            query = BOUNDARIES if layer in ZONES else OBJECTS
            rows = db.execute("""
              WITH frame AS (SELECT ST_Transform(ST_MakeEnvelope(%(x)s,%(y)s,%(X)s,%(Y)s,3857),4326) b),
              hits AS MATERIALIZED (""" + query + """)
              SELECT jsonb_build_object('type','Feature',
                'properties',jsonb_strip_nulls(to_jsonb(hits)-'geom') ||
                   jsonb_build_object('category',%(layer)s::text),
                'geometry',ST_AsGeoJSON(ST_SimplifyPreserveTopology(
                    ST_ClipByBox2D(geom,b::box2d),%(tol)s),7)::jsonb)
              FROM hits,frame
            """, dict(zip("xyXY",coords),layer=layer,ids=ZONES.get(layer),
                      tol=(coords[2]-coords[0])/250000000)).fetchall()
            if len(rows)>LIMIT:
                truncated.append(layer)
            batch = [r[0] for r in rows[:LIMIT] if (r[0]["geometry"] or {}).get("coordinates")]
            counts[layer] = len(batch)
            output.extend(batch)
    return dict(type="FeatureCollection",features=output,counts=counts,truncated=truncated)


@app.get("/api/cover")
def cover(bbox: str):
    coords = extent(bbox)
    if not TARGET.exists():
        raise HTTPException(503,"WorldCover not processed")
    n=768
    values = np.zeros((n,n),dtype="uint8")
    with rio.Env(GDAL_CACHEMAX=16*1024**2), rio.open(TARGET) as src:
        reproject(rio.band(src,1), values, dst_transform=from_bounds(*coords,n,n),
                  dst_crs="EPSG:3857",warp_mem_limit=16)
    colors=np.zeros((256,4),dtype="uint8")
    colors[[10,20,30]]=[98,176,107,215]
    colors[50]=[231,156,92,190]
    colors[80]=[74,150,219,230]
    with MemoryFile() as buf:
        with buf.open(driver="PNG",width=n,height=n,count=4,dtype="uint8") as img:
            img.write(colors[values].transpose(2,0,1))
        return Response(buf.read(),media_type="image/png")


from .walk_api import router
from .score_api import router as scoring_router
from .context_map import router as context_router
from .assistant import router as assistant_router

app.include_router(router)
app.include_router(scoring_router)
app.include_router(context_router)
app.include_router(assistant_router)

if Path("frontend/dist/index.html").exists():
    app.mount("/",StaticFiles(directory="frontend/dist", html=True))
