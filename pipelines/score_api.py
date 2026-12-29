"""Bounded read-only scoring endpoints. No route computation."""
from collections import Counter
from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Annotated

import numpy as np
from h3 import grid_disk
from shapely import Polygon
from fastapi import APIRouter, HTTPException, Query
from psycopg import sql, errors

from .access import RUN
from .db import connect
from .preferences import Preferences
from .registry import details
from .scoring import AREAS, CRITERIA, STATES, VERSION, Profile, demos, evaluate

router=APIRouter(prefix="/api/scoring")
slots=BoundedSemaphore(2)
GRID_LIMIT=2500
ROW_LIMIT=50000


@contextmanager
def session():
    if not slots.acquire(blocking=False):
        raise HTTPException(429,"Повторите запрос позже")
    try:
        with connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout='5s'")
            yield db
    except errors.QueryCanceled:
        raise HTTPException(503,"Превышено время запроса")
    finally:
        slots.release()


@router.get("/criteria")
def catalog():
    return dict(criteria=CRITERIA,areas=AREAS,demos=demos(),defaults=Profile(),run=RUN,version=VERSION)


@router.post("/validate")
def validate(profile:Profile):
    # Preview the representable subset for the disabled assistant. No inference.
    constraints=[]
    preferences=[]
    unsupported=[]
    for r in profile.active:
        key=dict(feature=r.feature,unit=r.unit)
        for op,value in (("lte",r.maximum),("gte",r.minimum)):
            if value is not None:
                constraints.append(dict(**key,op=op,value=value))
        if r.weight:
            if r.curve not in ("minimize","maximize","default"):
                unsupported.append(r.feature)
                continue
            direction=CRITERIA[r.feature]["direction"] if r.curve=="default" else r.curve
            preferences.append(dict(**key,direction=direction,weight=r.weight))
    preview=Preferences(areas=profile.areas,constraints=constraints,preferences=preferences,
                        unsupported=unsupported) if profile.active else None
    return dict(profile=profile,preview=preview,active=[r.feature for r in profile.active],
                can_rank=any(r.weight for r in profile.active))


def column(key):
    meta=CRITERIA[key]
    if "category" in meta:
        return sql.SQL("(walks -> {} ->> {})::float8").format(
            sql.Literal(meta["category"]),sql.Literal(key.rsplit("_",1)[1]))
    return sql.SQL("(metrics ->> {})::float8").format(sql.Literal(key))


def scope(profile):
    where=sql.SQL("areas && %(names)s::text[] AND (NOT %(only)s OR suitability='residential')")
    params=dict(names=[AREAS[k] for k in profile.areas],only=profile.residential_only)
    if profile.polygon:
        where+=sql.SQL(" AND ST_Covers(ST_GeomFromWKB(%(poly)s,4326),origin)")
        params["poly"]=Polygon(profile.polygon).wkb
    if profile.district:
        where+=sql.SQL(" AND ST_Covers((SELECT geom FROM pilot_zone WHERE id=%(district)s),origin)")
        params["district"]=profile.district
    if profile.exclude_central:
        where+=sql.SQL(" AND NOT ST_Covers((SELECT geom FROM pilot_zone WHERE id=1114902),origin)")
    return where,params


def load(db,profile,bbox=None,metric=None):
    fields=[sql.SQL("h3,suitability,run")]
    rules=profile.active
    fields.extend(column(r.feature) for r in rules)
    if metric:
        fields.append(column(metric))
    where,params=scope(profile)
    condition=sql.SQL("")
    limit=ROW_LIMIT
    if bbox is not None:
        from .api import extent
        coords=extent(bbox)
        params.update(zip("xyXY",coords))
        condition=sql.SQL(""" AND ST_Intersects(geom,ST_Transform(
            ST_MakeEnvelope(%(x)s,%(y)s,%(X)s,%(Y)s,3857),4326))""")
        fields.append(sql.SQL("ST_AsGeoJSON(geom,7)::jsonb"))
        limit=GRID_LIMIT
    params["cap"]=limit+1
    query=sql.SQL("SELECT {} FROM walk_cell WHERE {} {} LIMIT %(cap)s").format(
             sql.SQL(",").join(fields),where,condition)
    rows=db.execute(query,params).fetchall()
    if len(rows)>limit:
        raise HTTPException(413,"Уменьшите область запроса")
    if any(row[2]!=RUN for row in rows):
        raise HTTPException(503,"Данные требуют пересчёта")
    columns={r.feature:np.asarray([row[i] for row in rows],dtype=float) for i,r in enumerate(rules,3)}
    return rows,evaluate(profile,columns,len(rows))


def number(x):
    return round(float(x),6) if np.isfinite(x) else None


def basic(row,values,i):
    score,coverage,status,_=values
    return dict(h3=row[0],suitability=row[1],status=STATES[status[i]],
                score=number(score[i]),coverage=number(coverage[i]),
                required="failed" if status[i]==1 else "unknown" if status[i]==2 else "passed")


def diverse(order,rows,limit):
    chosen=[]
    blocked=set()
    for i in order:
        index=rows[i][0]
        if index not in blocked:
            chosen.append(i)
            blocked.update(grid_disk(index,4))
            if len(chosen)==limit:
                break
    return chosen


def summarize(profile,limit,grouped=False):
    with session() as db:
        rows,values=load(db,profile)
        score,coverage,status,_=values
        order=sorted(np.flatnonzero((status==0)&np.isfinite(score)),
                     key=lambda i:(-score[i],-coverage[i],rows[i][0]))
        winners=diverse(order,rows,limit) if grouped else order[:limit]
        coords={h:(lon,lat) for h,lon,lat in db.execute(
            "select h3,st_x(origin),st_y(origin) from walk_cell where h3=any(%s::text[])",
            ([rows[i][0] for i in winners],))} if winners else {}
        distribution=None
        if order:
            ranked=score[order]
            distribution=dict(minimum=number(ranked[-1]),median=number(np.median(ranked)),
                              maximum=number(ranked[0]),mean=number(ranked.mean()))
        top_rows=[dict(**basic(rows[i],values,i),origin=coords[rows[i][0]]) for i in winners]
        if grouped:
            for item in top_rows:
                card=describe(get_row(db,item["h3"],profile),profile)
                item.update({k:card[k] for k in ("areas","strengths","weaknesses","nearby","walk","missing")})
        return dict(run=RUN,version=VERSION,total=len(rows),ranked=len(order),distribution=distribution,
                    statuses=Counter(STATES[s] for s in status),
                    top=top_rows)


@router.post("/score")
def score_area(profile:Profile):
    return summarize(profile,0)


@router.post("/top")
def top(profile:Profile,limit:Annotated[int,Query(ge=1,le=50)]=10,grouped:bool=False):
    return summarize(profile,min(limit,10) if grouped else limit,grouped)


@router.post("/grid")
def grid(profile:Profile,bbox:Annotated[str,Query(max_length=180)],metric:str|None=None):
    if metric is not None and metric not in CRITERIA:
        raise HTTPException(422,"Неизвестный показатель")
    with session() as db:
        rows,values=load(db,profile,bbox,metric)
    return dict(type="FeatureCollection",run=RUN,version=VERSION,features=[
        dict(type="Feature",geometry=row[-1],properties=dict(**basic(row,values,i),
            **({"value":row[-2]} if metric else {})))
        for i,row in enumerate(rows)])


@router.post("/cell/{h3}")
def cell(h3:str,profile:Profile):
    if len(h3)!=15 or any(c not in "0123456789abcdef" for c in h3):
        raise HTTPException(422,"Некорректный индекс H3")
    with session() as db:
        return describe(get_row(db,h3,profile),profile)


def get_row(db,index,profile):
    where,params=scope(profile)
    row=db.execute(sql.SQL("""SELECT h3,suitability,run,metrics,walks,raster_fraction,snap_m,areas,
        ST_X(origin),ST_Y(origin),(SELECT name FROM pilot_object
        WHERE category='road' AND name IS NOT NULL AND highway NOT IN ('service','track')
        AND geom && ST_Expand(c.origin,0.004) AND ST_DWithin(geom::geography,c.origin::geography,200)
        ORDER BY geom <-> c.origin,id LIMIT 1)
        FROM walk_cell c WHERE h3=%(index)s AND """)+where,dict(params,index=index)).fetchone()
    if not row:
        raise HTTPException(404,"Ячейка вне профиля поиска")
    return row


def describe(row,profile):
    kind,run,metrics,walks,raster,snap,areas,x,y,nearby=row[1:]
    if run!=RUN:
        raise HTTPException(503,"Данные требуют пересчёта")
    meta=details(metrics,walks,kind,raster,snap)
    values=evaluate(profile,{k:[v["value"]] for k,v in meta.items()},1,True)
    parts=values[-1]
    for part in parts:
        k=part["feature"]
        part.update(meta[k],date=CRITERIA[k]["date"],limits=CRITERIA[k]["limits"])
    soft=[p for p in parts if p["utility"] is not None]
    strengths=sorted((p for p in soft if p["utility"]>=.75),key=lambda p:-p["contribution"])
    weaknesses=sorted((p for p in soft if p["utility"]<=.25),key=lambda p:-p["weight"]*(1-p["utility"]))
    return dict(**basic(row,values,0),run=run,version=VERSION,areas=areas,criteria=parts,
                origin=[x,y],nearby=nearby,walk={k:v.get("min") for k,v in walks.items()},
                values={k:v["value"] for k,v in meta.items()},
                reasons={k:v["reason"] for k,v in meta.items() if v["value"] is None},
                missing=[p["feature"] for p in parts if p["value"] is None],
                strengths=[p["feature"] for p in strengths[:3]],
                weaknesses=[p["feature"] for p in weaknesses[:3]])
