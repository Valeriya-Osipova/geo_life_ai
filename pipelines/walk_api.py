"""Viewport and single-cell inspection and two-point route diagnostics."""
import math
from functools import lru_cache
from threading import Lock

import numpy as np
from fastapi import APIRouter, HTTPException, Query

from .db import connect
from .grid import TO
from .network import Network
from .registry import REGISTRY, SPEED, LIMIT, details
from .completeness import completeness,summary

router=APIRouter(prefix="/api")
route_lock=Lock()


@router.get("/metrics")
def metrics():
    return dict(features=REGISTRY,speed_kmh=SPEED,max_snap_m=LIMIT)


@router.get("/grid")
def grid(bbox:str,feature:str="entrance_min",residential_only:bool=False):
    from .api import extent
    coords=extent(bbox)
    definition=REGISTRY.get(feature)
    if not definition and feature!="quality":
        raise HTTPException(422,"Unknown feature")
    with connect() as db:
        rows=db.execute("""
           SELECT h3,ST_AsGeoJSON(geom,7)::jsonb,suitability,
                  CASE WHEN %(feature)s::text='quality' THEN metrics ELSE metrics->%(feature)s::text END,
                  CASE WHEN %(feature)s::text='quality' THEN walks ELSE walks->%(category)s::text END
           FROM walk_cell WHERE (NOT %(only)s OR suitability='residential') AND ST_Intersects(geom, ST_Transform(
              ST_MakeEnvelope(%(x)s,%(y)s,%(X)s,%(Y)s,3857),4326))
           LIMIT 3501
        """,dict(zip("xyXY",coords),feature=feature,category=(definition or {}).get("category",""),
                 only=residential_only)).fetchall()
    if len(rows)>3500:
        raise HTTPException(413,"Zoom in")
    values=[]
    for h,shape,kind,value,walk in rows:
        if feature=="quality":
            value=completeness(value,walk)
        elif "category" in definition:
            value=(walk or {}).get("min" if feature.endswith("_min") else "m")
        values.append(dict(type="Feature",geometry=shape,properties=dict(h3=h,value=value,suitability=kind)))
    return dict(type="FeatureCollection",features=values)


@router.get("/cell/{index}")
def cell(index:str):
    with connect() as db:
        row=db.execute("""SELECT areas,area_m2,suitability,raster_fraction,metrics,walks,
                           snap_m,component,ST_AsGeoJSON(origin)::jsonb,run
                           FROM walk_cell WHERE h3=%s""",(index,)).fetchone()
    if not row:
        raise HTTPException(404,"Unknown cell")
    areas,area,kind,coverage,values,walks,snap,component,origin,run=row
    return dict(h3=index,areas=areas,area_m2=area,suitability=kind,
                origin=origin,snap_m=snap,component=component,run=run,raster_fraction=coverage,
                features=details(values,walks,kind,coverage,snap),targets=walks,
                quality=completeness(values,walks),summary=summary())


@lru_cache(maxsize=1)
def network():
    return Network()


@router.get("/route")
def route(lon1:float,lat1:float,lon2:float,lat2:float,
          speed:float=Query(SPEED,gt=0,le=12)):
    points=[(lon1,lat1),(lon2,lat2)]
    if not all(29<=x<=31.25 and 59.45<=y<=60.4 for x,y in points):
        raise HTTPException(422,"Outside pilot frame")
    with route_lock:
        pair=np.array([TO.transform(*p) for p in points])
        return network().route(pair,LIMIT,speed)
