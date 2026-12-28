import h3
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from shapely import Point, Polygon

from .api import app
from .scoring import Profile, demos
from .preferences import Preferences
from .db import connect

BOX=[[30.31,59.925],[30.36,59.925],[30.36,59.957],[30.31,59.957],[30.31,59.925]]
BBOX="3350000,8360000,3400000,8410000"
BASE="/api/scoring/"


def test_offline_preview():
    with TestClient(app) as client:
        for demo in demos():
            body=demo["profile"].model_dump()
            preview=client.post(BASE+"validate",json=body).json()["preview"]
            validated=Preferences.model_validate(preview)
            assert len(validated.preferences)==len(body["rules"])
            assert len(validated.constraints)==sum(r["maximum"] is not None for r in body["rules"])
        body["rules"][0].update(curve="target",params=[10,4])
        assert client.post(BASE+"validate",json=body).json()["preview"]["unsupported"]==["entrance_min"]
        assert client.post(BASE+"validate",json={}).json()["preview"] is None


@pytest.mark.parametrize("ring",[
    BOX[:-1], [BOX[i] for i in [0,2,1,3,0]], [[0,0],[1,1],[1,0],[0,0]],
    [BOX[0]]*66, [BOX[0]]*4, [[30,60],[30.1,60],[30.2,60],[30,60]],
    [[30,60],[30.1,60.1],[float("inf"),59.9],[30,60]],
])
def test_bad_area(ring):
    with pytest.raises(ValidationError):
        Profile(polygon=ring)


def test_scoped_profile():
    profile=demos()[4]["profile"].model_dump()
    profile["polygon"]=BOX
    with TestClient(app) as client,connect() as db:
        data=client.post(BASE+"top?grouped=true",json=profile).json()
        region=Polygon(BOX)
        assert data["total"]==db.execute("""SELECT count(*) FROM walk_cell
            WHERE suitability='residential' AND ST_Covers(ST_GeomFromWKB(%s,4326),origin)""",(region.wkb,)).fetchone()[0]
        assert len(data["top"])>=2
        seen=set()
        for item in data["top"]:
            assert item["h3"] not in seen
            seen.update(h3.grid_disk(item["h3"],4))
            assert region.covers(Point(item["origin"]))
            detail=client.post(BASE+"cell/"+item["h3"],json=profile).json()
            assert detail["score"]==item["score"] and item["walk"]==detail["walk"]
        rows=client.post(BASE+"grid?bbox="+BBOX+"&metric=green",json=profile).json()["features"]
        assert len(rows)==data["total"]
        for f in rows:
            assert "value" in f["properties"]
        assert client.post(BASE+"grid?bbox="+BBOX+"&metric=invalid",json=profile).status_code==422
        assert client.post(BASE+"validate",json={**profile,"district":1114902}).status_code==422
        profile.update(polygon=None,district=1114902)
        assert client.post(BASE+"score",json=profile).json()["total"]==db.execute("""SELECT count(*)
             FROM walk_cell c,pilot_zone z WHERE z.id=1114902 AND c.suitability='residential'
             AND ST_Covers(z.geom,c.origin)""").fetchone()[0]
        assert client.post(BASE+"validate",json={**profile,"district":5000}).status_code==422
        profile.update(district=None,areas=["murino"])
        assert client.post(BASE+"cell/"+item["h3"],json=profile).status_code==404


def test_local_context():
    with TestClient(app) as client:
        response=client.get("/api/map/context?zoom=13&bbox=3360000,8370000,3390000,8400000")
        assert response.status_code==200
        assert {"water","street","park","metro"}<={f["properties"]["layer"] for f in response.json()["features"]}
        assert client.get("/api/map/context?zoom=20&bbox="+BBOX).status_code==422
