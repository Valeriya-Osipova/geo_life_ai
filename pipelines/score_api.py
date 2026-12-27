"""Bounded read-only scoring endpoints. No route computation."""
from collections import Counter
from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Annotated

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from psycopg import sql, errors

from .access import RUN
from .db import connect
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
    return dict(profile=profile,active=[r.feature for r in profile.active],
                can_rank=any(r.weight for r in profile.active))


def column(rule):
    meta=CRITERIA[rule.feature]
    if "category" in meta:
        return sql.SQL("(walks -> {} ->> {})::float8").format(
            sql.Literal(meta["category"]),sql.Literal(rule.feature.rsplit("_",1)[1]))
    return sql.SQL("(metrics ->> {})::float8").format(sql.Literal(rule.feature))


def load(db,profile,bbox=None):
    fields=[sql.SQL("h3,suitability,run")]
    rules=profile.active
    fields.extend(column(r) for r in rules)
    params=dict(names=[AREAS[k] for k in profile.areas],only=profile.residential_only)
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
    query=sql.SQL("""SELECT {} FROM walk_cell WHERE areas && %(names)s::text[]
         AND (NOT %(only)s OR suitability='residential') {} LIMIT %(cap)s""").format(
             sql.SQL(",").join(fields),condition)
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


def summarize(profile,limit):
    with session() as db:
        rows,values=load(db,profile)
        score,coverage,status,_=values
        order=sorted(np.flatnonzero((status==0)&np.isfinite(score)),
                     key=lambda i:(-score[i],-coverage[i],rows[i][0]))
        winners=order[:limit]
        coords={h:(lon,lat) for h,lon,lat in db.execute(
            "select h3,st_x(origin),st_y(origin) from walk_cell where h3=any(%s::text[])",
            ([rows[i][0] for i in winners],))} if winners else {}
        distribution=None
        if order:
            ranked=score[order]
            distribution=dict(minimum=number(ranked[-1]),median=number(np.median(ranked)),
                              maximum=number(ranked[0]),mean=number(ranked.mean()))
        return dict(run=RUN,version=VERSION,total=len(rows),ranked=len(order),distribution=distribution,
                    statuses=Counter(STATES[s] for s in status),
                    top=[dict(**basic(rows[i],values,i),origin=coords[rows[i][0]]) for i in winners])


@router.post("/score")
def score_area(profile:Profile):
    return summarize(profile,0)


@router.post("/top")
def top(profile:Profile,limit:Annotated[int,Query(ge=1,le=50)]=10):
    return summarize(profile,limit)


@router.post("/grid")
def grid(profile:Profile,bbox:Annotated[str,Query(max_length=180)]):
    with session() as db:
        rows,values=load(db,profile,bbox)
    return dict(type="FeatureCollection",run=RUN,version=VERSION,features=[
        dict(type="Feature",geometry=row[-1],properties=basic(row,values,i))
        for i,row in enumerate(rows)])


@router.post("/cell/{h3}")
def cell(h3:str,profile:Profile):
    if len(h3)!=15 or any(c not in "0123456789abcdef" for c in h3):
        raise HTTPException(422,"Некорректный индекс H3")
    with session() as db:
        row=db.execute("""SELECT h3,suitability,run,metrics,walks,raster_fraction,snap_m,areas
            FROM walk_cell WHERE h3=%s AND areas && %s::text[] AND (NOT %s OR suitability='residential')""",
            (h3,[AREAS[k] for k in profile.areas],profile.residential_only)).fetchone()
    if not row:
        raise HTTPException(404,"Ячейка вне профиля поиска")
    _,kind,run,metrics,walks,raster,snap,areas=row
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
                missing=[p["feature"] for p in parts if p["value"] is None],
                strengths=[p["feature"] for p in strengths[:3]],
                weaknesses=[p["feature"] for p in weaknesses[:3]])
