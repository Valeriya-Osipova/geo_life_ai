"""Lightweight local cartography. Only the imported OSM snapshot is queried."""
from fastapi import APIRouter, Query
from .db import connect

router=APIRouter(prefix="/api/map")


@router.get("/context")
def context(bbox:str=Query(max_length=180),zoom:int=Query(ge=8,le=19)):
    from .api import extent
    coords=extent(bbox)
    roads=["primary","secondary","trunk","motorway"]
    if zoom>=11:
        roads+=["tertiary","primary_link","trunk_link","motorway_link"]
    if zoom>=13:
        roads+=["residential","unclassified","living_street","pedestrian"]
    if zoom>=15:
        roads+=["service"]
    with connect() as db:
        db.execute("SET LOCAL statement_timeout='5s'")
        rows=db.execute("""
        WITH frame AS (SELECT ST_Transform(ST_MakeEnvelope(%(x)s,%(y)s,%(X)s,%(Y)s,3857),4326) b),
        shapes AS MATERIALIZED (
            SELECT CASE WHEN category='road' THEN
              CASE WHEN highway IN ('trunk','motorway','primary') THEN 'main'
                   WHEN highway IN ('secondary','tertiary') THEN 'avenue' ELSE 'street' END
              ELSE category END k, geom,name
            FROM pilot_object,frame WHERE duplicate_of IS NULL AND geom && b AND
              (category IN ('water','park','metro') OR category='road' AND highway=ANY(%(roads)s)
              OR category='residential' AND %(zoom)s>=15)
            ORDER BY CASE category WHEN 'water' THEN 0 WHEN 'metro' THEN 1 WHEN 'park' THEN 2
             WHEN 'road' THEN CASE WHEN highway IN ('residential','service','unclassified') THEN 4 ELSE 3 END
             ELSE 5 END,id LIMIT 22000
        ), clipped AS (
            SELECT k,name,(ST_Dump(ST_Simplify(ST_ClipByBox2D(geom,b::box2d),%(tol)s))).geom g
            FROM shapes,frame
        ), grouped AS (
            SELECT k, CASE WHEN k='metro' THEN name END label,
               ST_Collect(g) g
            FROM clipped WHERE NOT ST_IsEmpty(g) GROUP BY 1,2,ST_Dimension(g)
            UNION ALL
            SELECT 'label',name,ST_LineMerge(ST_Collect(g))
            FROM clipped WHERE k IN ('main','avenue') AND name IS NOT NULL AND %(zoom)s>=12
            AND ST_Dimension(g)=1 GROUP BY name
        )
        SELECT k,label,ST_AsGeoJSON(g,6)::jsonb FROM grouped WHERE NOT ST_IsEmpty(g)
        """,dict(zip("xyXY",coords),roads=roads,zoom=zoom,tol=0.000018*2**(13-zoom))).fetchall()
    return dict(type="FeatureCollection",features=[
        dict(type="Feature",geometry=g,properties=dict(layer=k,name=name)) for k,name,g in rows])
