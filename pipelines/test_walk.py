import json
from pathlib import Path

import h3
import numpy as np
import pytest
import shapely as s
from fastapi.testclient import TestClient
from pydantic import ValidationError
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from .access import access_points, result, reverse_costs, RUN
from .api import app
from .db import connect
from .grid import candidates, classify, footprint, fraction, representative, TO, BACK
from .network import Network, topology
from .preferences import AIProvider, FixtureProvider, Preferences
from .registry import REGISTRY, details, SPEED
from .walk_source import walkable, blocked


def test_grid():
    g=s.box(30.42,60.05,30.43,60.06)
    cells=candidates(g)
    shapes=[footprint(c,g) for c in cells]
    assert len(cells)==len(set(cells)) and cells==candidates(g)
    assert all(h3.get_resolution(c)==9 for c in cells)
    assert s.union_all(shapes).area==pytest.approx(g.area,abs=1e-10)
    assert classify(0,{},0)=="unknown"
    assert BACK.transform(*TO.transform(30.42,60.05))==pytest.approx((30.42,60.05),abs=1e-7)


def test_buildings():
    b=s.box(0,0,10,10)
    ratio,parts=fraction(b,s.STRtree([s.box(-1,-1,5,5),s.box(4,4,6,6)]))
    assert ratio==28
    assert s.union_all(parts).covers(representative(b,parts))


@pytest.mark.parametrize("tags,ok",[
    ({"highway":"footway","access":"private"},False),
    ({"highway":"path","foot":"no"},False),
    ({"highway":"motorway"},False),
    ({"highway":"residential","access":"private","foot":"yes"},True),
    ({"highway":"footway","footway":"crossing"},True),
    ({"highway":"steps","bridge":"yes"},True),
    ({"highway":"trunk"},False),
])
def test_access(tags,ok):
    assert walkable(tags) is ok
    assert blocked({"barrier":"gate","locked":"yes"})


def tiny(bridge):
    # The crossing diagonal and bridge do not share node ids.
    rows=[(10,11),(12,13),(20,21)]
    coords=[[(0,0),(0,10)],[(10,10),(10,0)],[(5,-10),(5,20)]]
    if bridge:
        rows.append((11,12))
        coords.append([(0,10),(10,10)])
    nodes,xy,matrix,structures=topology(np.array(rows),np.array(coords),
        np.array([3]*len(rows)),np.array([0,0,0]+[1]*int(bridge)))
    net=Network.__new__(Network)
    net.xy,net.matrix,net.structures=xy,matrix,structures
    net.lookup=cKDTree(xy)
    net.labels=connected_components(matrix,directed=False)[1]
    net.obstacles=s.STRtree([s.box(3,-1,7,9)])
    return net


def test_bridge_and_snap():
    pair=np.array([[0,0],[10,0]])
    assert tiny(False).route(pair,1,4.5)["status"]=="UNREACHABLE"
    net=tiny(True)
    assert len(set(net.labels))==2
    route=net.route(pair,1,4.5)
    assert route["distance_m"]==30 and route["bridge_segments"]==1
    assert route["minutes"]==0.4
    assert net.route(pair,1,9)["minutes"]==0.2
    assert net.snap([[100,100]],5)[0][0]==-1
    assert net.snap([[4,0]],6)[0][0]==-1


def test_polygon_entrance():
    poly=s.box(0,0,20,20)
    points,mode=access_points(poly,s.STRtree([s.Point(0,7)]))
    assert mode=="mapped_entrance" and points.tolist()==[[0,7]]
    points,mode=access_points(poly,s.STRtree([]))
    assert mode=="estimated_perimeter" and all(poly.boundary.covers(s.Point(p)) for p in points)


def test_shortest_paths():
    _,_,graph,_=topology(np.array([[0,1],[1,2]]),np.array([[[0,0],[1,0]],[[1,0],[2,0]]]),
                         np.array([1,1]),np.zeros(2))
    def solve():
        return reverse_costs(graph.T.tocsr(),[1,2],[9,0])
    dist,ids=solve()
    assert dist.tolist()==[2,1,0] and ids.tolist()==[1,1,1]
    assert np.array_equal(dist,solve()[0])
    assert np.isinf(reverse_costs(graph.T.tocsr(),[0],[0])[0][2])
    assert result(-1,0,0,[],None,None)["status"]=="MISSING"
    assert result(0,0,0,[],None,None)["status"]=="ABSENT"
    assert result(0,0,1,[1],[np.inf],None)["status"]=="UNREACHABLE"
    info=details({"parking500":0},{"stop":{"status":"ERROR","reason":"ValueError"}},"unknown",0,None)
    assert info["stop_min"]["status"]=="ERROR" and info["green"]["value"] is None
    assert info["parking500"]["status"]=="ABSENT" and info["parking500"]["value"]==0


def test_live_grid():
    with connect() as db:
        assert db.execute("""SELECT count(*)=count(DISTINCT h3),bool_and(
            ST_IsValid(geom) AND ST_Covers(geom,origin) AND ST_SRID(geom)=4326
            AND area_m2>0 AND run IS NOT DISTINCT FROM %s AND walks IS NOT NULL),
            count(*) FILTER(WHERE cardinality(areas)>1)>0 FROM walk_cell""",(RUN,)).fetchone()==(True,True,True)
    with TestClient(app) as client:
        url="/api/grid?bbox=3377330,8383440,3379618,8385375&feature="
        assert client.get(url+"bad").status_code==422
        props=client.get(url+"entrance_min").json()["features"][0]["properties"]
        assert isinstance(props["h3"],str)
        card=client.get("/api/cell/"+props["h3"]).json()
        assert set(card["features"])==set(REGISTRY)
        assert card["features"]["entrance_min"]["value"]==props["value"]
        for key,f in card["features"].items():
            assert f["source"] and f["unit"] and f["version"] and f["flags"]
            if f["value"] is None:
                assert f["reason"]
            elif key.endswith("_min"):
                assert abs(f["value"]-card["features"][key[:-4]+"_m"]["value"]*.06/SPEED)<.01
        assert client.get("/api/route?lon1=0&lat1=0&lon2=0&lat2=0").status_code==422


CASES=json.loads(Path("tests/preferences.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("query",CASES)
def test_fixture(query):
    provider: AIProvider=FixtureProvider(CASES)
    obj=provider.interpret(query)
    assert Preferences.model_validate_json(obj.model_dump_json())==obj
    with pytest.raises(KeyError):
        provider.interpret(query+"?")


def test_contract_invalid():
    assert len(CASES)>=20
    base=dict(areas=["spb"])
    hard=dict(feature="green",op="lte",value=10,unit="%")
    soft=dict(feature="green",direction="maximize",unit="%",weight=1)
    for change in (dict(mode="car",preferences=[soft]),dict(areas=["unknown"],preferences=[soft]),
                   dict(constraints=[hard,{**hard,"op":"gte","value":11}]),
                   dict(constraints=[{**hard,"value":105}]),
                   dict(preferences=[{**soft,"weight":0}]),
                   dict(preferences=[{**soft,"feature":"noise"}]),
                   dict(preferences=[{**soft,"unit":"м"}])):
        with pytest.raises(ValidationError):
            Preferences.model_validate({**base,**change})
