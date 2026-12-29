import httpx
import numpy as np
import pytest
import shapely as s
from fastapi.testclient import TestClient
from scipy.spatial import cKDTree

from .api import app
from .compare import mapped, matches
from .grid import candidates, footprint, fraction
from .network import Network
from .places import RangeReader
from .completeness import completeness
from .registry import details


def test_windowed_source(tmp_path):
    folder=tmp_path/"pilot"
    folder.mkdir()
    def serve(r):
        assert r.headers["range"]=="bytes=2-4"
        return httpx.Response(206,headers={"Content-Range":"bytes 2-4/10"},content=b"abc")
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        reader=RangeReader(client,"https://example.test/data",10,folder,4)
        reader.seek(2)
        assert reader.read(3)==b"abc"
        reader.seek(2)
        assert reader.read(3)==b"abc"
        with pytest.raises(ValueError):
            reader.read(2)


def test_refuse_full_file(tmp_path):
    with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200))) as client:
        with pytest.raises(IOError):
            RangeReader(client,"https://example.test/data",1000,tmp_path,100000).read(2)


def test_matching():
    p=(mapped("cafe"),"Кофе +",s.Point(0,0))
    assert matches(p,("food","КОФЕ",s.Point(39,0)))
    assert not matches(p,("food","КОФЕ",s.Point(41,0)))
    assert not matches(p,("pharmacy","кофе",s.Point(0,0)))
    assert not matches(p,("food",None,s.Point(0,0)))
    assert mapped(None) is None and mapped("medical_school") is None


def test_overlap_aggregation():
    zone=s.box(30.42,60.05,30.43,60.06)
    index=s.STRtree([s.box(30.42,60.05,30.426,60.06),s.box(30.425,60.05,30.429,60.06)])
    for resolution in [8,9,10]:
        cells=[footprint(h,zone) for h in candidates(zone,resolution)]
        area=sum(fraction(g,index)[0]*g.area/100 for g in cells if g.area>0)
        assert area/zone.area==pytest.approx(.9,abs=1e-6)


def test_thirteenth_node():
    net=Network.__new__(Network)
    net.xy=np.array([(i,0) for i in range(2,14)]+[(-15,0)])
    net.lookup=cKDTree(net.xy)
    net.obstacles=s.STRtree([s.LineString([(1,-1),(1,1)])])
    assert net.snap([[0,0]],20,exhaustive=False)[0][0]==-1
    assert net.snap([[0,0]],20)[0][0]==12
    assert net.snap([[0,0]],14)[0][0]==-1


def test_missing_and_rounding():
    assert completeness({},None)==0
    assert completeness({"houses":0},{"park":{"status":"UNREACHABLE"}})==2.9
    info=details({"houses":1,"residential":0},None,"residential",0,None)
    assert info["residential"]["status"]=="VALID"
    assert "tiny_overlap" in info["residential"]["flags"]
    assert info["green"]["status"]=="MISSING"


def test_layer():
    with TestClient(app) as client:
        f=client.get("/api/grid?bbox=3377330,8383440,3379618,8385375&feature=quality").json()["features"][0]
        cell=client.get("/api/cell/"+f["properties"]["h3"]).json()
        assert 0<=cell["quality"]==f["properties"]["value"]<=100
        assert set(cell["summary"])==set(cell["features"])
        for entry in cell["summary"].values():
            assert entry["computed"]+entry["missing"]==pytest.approx(100)
            assert sum(entry["counts"].values())==entry["total"]
