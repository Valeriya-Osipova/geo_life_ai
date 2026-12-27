"""Candidate matching only. Never write into pilot_object."""
import json
from collections import Counter
import unicodedata
import shapely as s

from .db import connect
from .grid import TO
from .places import WINDOWS


def mapped(tag):
    if tag in {"restaurant","coffee_shop","cafe"} or (tag or "").endswith("_restaurant"):
        return "food"
    if tag in {"grocery_store","organic_grocery_store","supermarket"}:
        return "grocery"
    if tag=="pharmacy":
        return tag


def normal(name):
    return "".join(c for c in unicodedata.normalize("NFKC",name or "").casefold() if c.isalnum())


def matches(a,b):
    category,name,point=a
    return (category==b[0] and len(normal(name))>=3 and normal(name)==normal(b[1])
            and point.distance(b[2])<=40)


def compare(db):
    records=json.load(open("data/places06.json"))
    for area,bbox in WINDOWS.items():
        region={"spb":337422,"murino":1657571,"kudrovo":2571986}[area]
        zone=s.from_wkb(bytes(db.execute("SELECT ST_AsBinary(ST_Intersection(geom,ST_MakeEnvelope(%s,%s,%s,%s,4326))) FROM pilot_zone WHERE id=%s",(*bbox,region)).fetchone()[0]))
        local=[]
        for row in records:
            cat=mapped((row["taxonomy"] or {}).get("primary"))
            pt=s.Point(row["bbox"]["xmin"],row["bbox"]["ymin"])
            if row["area"]==area and cat and zone.covers(pt):
                local.append((cat,(row["names"] or {}).get("primary"),s.transform(pt,TO.transform,interleaved=False)))
        osm=[(k,n,s.from_wkb(bytes(g))) for k,n,g in db.execute("""SELECT category,name,ST_AsBinary(ST_Transform(geom,32636))
              FROM pilot_object WHERE category IN ('food','grocery','pharmacy') AND duplicate_of IS NULL
              AND ST_Intersects(geom,ST_GeomFromWKB(%s,4326))""",(zone.wkb,))]
        index=s.STRtree([p[2] for p in osm])
        seen=[]
        counts=Counter()
        for rec in local:
            if any(matches(rec,p) for p in seen):
                counts['internal']+=1
                continue
            seen.append(rec)
            near=[osm[i] for i in index.query(rec[2],predicate='dwithin',distance=80) if osm[i][0]==rec[0]]
            if any(matches(rec,p) for p in near):
                counts['match']+=1
            elif near or not normal(rec[1]):
                counts['review']+=1
            else:
                counts['candidate']+=1
        print(area,Counter(r[0] for r in osm),Counter(r[0] for r in local),counts)


if __name__=="__main__":
    with connect() as db:
        compare(db)
