"""Integration checks against a completed pilot. Writes are isolated and rolled back."""
import io
import csv
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from pyproj import Geod, Transformer
from shapely import Point, box

from .api import app
from .db import connect
from .categories import category
from .import_osm import publish


@pytest.mark.parametrize("tags,expected",[
    ({"railway":"subway_entrance"},"entrance"),
    ({"station":"subway","railway":"station"},"metro"),
    ({"leisure":"pitch","sport":"soccer"},"football"),
    ({"amenity":"clinic"},"health"),
    ({"building":"apartments"},"residential"),
    ({"highway":"footway"},"foot"),
    ({"shop":"convenience"},"grocery"),
    ({"amenity":"pharmacy"},"pharmacy"),
    ({"highway":"service","access":"no"},None),
])
def test_category(tags,expected):
    assert category(tags)==expected


def test_crs():
    project=Transformer.from_crs(4326,32636,always_xy=True)
    geod=Geod(ellps="WGS84")
    for x,y in [(29.34,59.9),(30.84,59.9),(30.43,60.05)]:
        a,b,_=geod.fwd(x,y,90,5000)
        error=abs(Point(project.transform(x,y)).distance(Point(project.transform(a,b)))-5000)
        assert error<3


def test_zones():
    with connect() as db:
        assert db.execute("""SELECT count(*),bool_and(st_isvalid(geom)) FROM pilot_zone""").fetchone()==(25,True)
        assert db.execute("SELECT count(*) FROM pilot_zone WHERE name LIKE '% район'").fetchone()==(18,)
        assert db.execute("""SELECT ST_Covers(b.geom,a.geom),ST_Covers(c.geom,b.geom)
            FROM pilot_zone a,pilot_zone b,pilot_zone c WHERE a.id=0 AND b.id=3000 AND c.id=5000""").fetchone()==(True,True)
        assert db.execute("""SELECT count(*) FROM pilot_object WHERE ST_IsEmpty(geom)
            OR NOT ST_IsValid(geom) OR ST_SRID(geom)<>4326""").fetchone()==(0,)


def test_pilot_extent_matches_config():
    region = json.loads(Path("configs/cities/ru-spb.json").read_text(encoding="utf8"))
    areas = {area["id"]: area for area in region["areas"]}
    expected = {}
    for key in region["pilot_area_ids"]:
        area = areas[key]
        source, kind, ref, version = area["boundary_ref"].split(":")
        assert (source, kind) == ("osm", "relation")
        expected[int(ref)] = (int(version), area["name"])
    assert len(expected) == len(region["pilot_area_ids"])
    spatial = region["spatial"]
    with connect() as db:
        rows = db.execute("SELECT id,version,name FROM pilot_zone WHERE id=ANY(%s)",
                          (list(expected),)).fetchall()
        assert {ref: (version, name) for ref, version, name in rows} == expected
        assert db.execute("""
            SELECT ST_Equals(geom, (SELECT ST_Union(geom) FROM pilot_zone WHERE id=ANY(%s)))
            FROM pilot_zone WHERE id=0
        """, (list(expected),)).fetchone() == (True,)
        for key in ("poi_buffer_m", "graph_buffer_m"):
            distance = spatial[key]
            assert db.execute("""
                SELECT ST_Equals(b.geom, ST_Transform(
                    ST_Buffer(ST_Transform(a.geom,32636), %s::double precision),4326))
                FROM pilot_zone a, pilot_zone b WHERE a.id=0 AND b.id=%s
            """, (distance, distance)).fetchone() == (True,)


def test_repeat_import():
    with connect() as db, db.transaction(force_rollback=True):
        stream=io.StringIO()
        out=csv.writer(stream)
        out.writerows(db.execute("""SELECT 'r',id,version,'zone',name,NULL,NULL,NULL,NULL,
             encode(st_asbinary(geom),'hex') FROM public.pilot_zone
             WHERE id IN (337422,1657571,2571986,1114902,1115367,1197807)"""))
        for kind,ref,geom in [('n',1,Point(30.35,59.93)),('w',2,box(30.349,59.929,30.351,59.931)),
                              ('n',3,Point(10,20))]:
            out.writerow([kind,ref,1,'pharmacy','test',None,None,None,None,geom.wkb_hex])
        schema=sql.Identifier("test_"+uuid4().hex)
        db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        db.execute(sql.SQL("SET LOCAL search_path TO {},public").format(schema))
        for _ in range(2):
            stream.seek(0)
            assert publish(db,stream)==(2,1)
            assert db.execute("SELECT duplicate_of FROM pilot_object WHERE id=1").fetchone()==("w2",)


def test_viewport():
    with TestClient(app) as client:
        bbox="3376000,8380000,3381000,8383000"
        url="/api/features?bbox="+bbox+"&zoom=15&layers="
        data=client.get(url+"residential,road").json()
        assert 0<len(data["features"])<=4800
        assert data["counts"]["residential"]>0
        assert all(f["properties"]["osm"] for f in data["features"])
        assert client.get(url+"bad").status_code==422
        assert client.get("/api/features?bbox=nan,1,1,2&zoom=12&layers=road").status_code==422
        assert client.get("/api/cover?bbox="+bbox).content.startswith(b"\x89PNG")
