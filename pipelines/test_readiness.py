import math
from types import SimpleNamespace

import numpy as np
import shapely as s
from fastapi.testclient import TestClient

from .access import RUN
from .api import app
from .db import connect
from .grid import choose_home
from .preferences import strict_preferences_schema,Preferences
from .registry import CATEGORIES,REGISTRY,BASE,SPEED,LIMIT,details
from .test_walk import CASES


def test_prefer_external_network_without_creating_a_link():
    net=SimpleNamespace(labels=[0,1],component_bounds=np.array([[1,1,2,2],[5,4,11,7]]))
    a,b=s.Point(4,4),s.Point(6,7)
    cell=s.box(0,0,10,10)
    assert choose_home(cell,[a,b],[0,1],net,a)==b
    assert choose_home(cell,[a,b],[0,-1],net,b)==a
    assert choose_home(cell,[a,b],[-1,-1],net,a)==a


def test_strict_schema():
    schema=strict_preferences_schema()
    for model in [schema,*schema["$defs"].values()]:
        assert model["additionalProperties"] is False
        assert set(model["required"])==set(model["properties"])
        assert all("default" not in p for p in model["properties"].values())
    for name in ("Constraint","Preference"):
        assert schema["$defs"][name]["properties"]["feature"]["enum"]==sorted(REGISTRY)
    for example in CASES.values():
        obj=Preferences.model_validate(example)
        assert Preferences.model_validate_json(obj.model_dump_json())==obj
        assert set(obj.model_dump())==set(schema["required"])


def test_all_cells():
    assert len(REGISTRY)==34 and {"mall_min","mall_m"}<=REGISTRY.keys()
    with connect() as db,db.cursor(name="validate07") as rows:
        rows.execute("""select metrics,walks,suitability,raster_fraction,snap_m,area_m2,run
                        from walk_cell""")
        seen=set()
        for metrics,walks,kind,coverage,snap,area,run in rows:
            assert run==RUN and set(metrics)==set(BASE) and set(walks)==set(CATEGORIES)
            assert 0<=coverage<=1 and area>0 and (snap is None or 0<=snap<=LIMIT)
            assert abs(metrics["density"]-metrics["houses"]*1e6/area)<.006
            for key,entry in details(metrics,walks,kind,coverage,snap).items():
                value=entry["value"]
                if value is None:
                    assert entry["reason"] and entry["status"] in {"ABSENT","MISSING","UNREACHABLE"}
                    continue
                assert entry["status"] in {"VALID","ABSENT"} and not entry["reason"]
                assert math.isfinite(value) and value>=0
                assert entry["unit"] in {"%","шт.","шт./км²","мин","м"}
                if entry["unit"]=="%":
                    assert value<=100
                if entry["unit"]=="шт.":
                    assert type(value) is int
            for entry in walks.values():
                if snap is None:
                    assert entry["reason"] in {"outside_snap_limit","blocked_connectors"}
                else:
                    assert entry["status"] in {"VALID","UNREACHABLE"}
                if entry["status"]=="VALID":
                    assert abs(entry["min"]-entry["m"]*.06/SPEED)<.01
                    assert entry["m"]+.05>=snap and entry["osm"]
                    seen.add(kind)
                else:
                    assert entry.get("min") is None and entry.get("m") is None
        assert {"residential","industrial","possible","unknown"}<=seen


def test_grid_card_consistency():
    bbox="3377330,8383440,3379618,8385375"
    with TestClient(app) as client,connect() as db:
        def grid(feature,only=False):
            response=client.get("/api/grid",params=dict(feature=feature,bbox=bbox,residential_only=only))
            assert response.status_code==200
            return {f["properties"]["h3"]:f["properties"] for f in response.json()["features"]}
        full=grid("entrance_min")
        assert grid("entrance_min",True)=={h:v for h,v in full.items() if v["suitability"]=="residential"}
        h=next(iter(full))
        card=client.get("/api/cell/"+h).json()
        totals=db.execute("""select count(*),count(*) filter(where walks->'entrance'->>'status'='VALID')
                            from walk_cell""").fetchone()
        assert totals==(card["summary"]["entrance_min"]["grid_total"],card["summary"]["entrance_min"]["grid_values"])
        row=db.execute("select metrics,walks from walk_cell where h3=%s",(h,)).fetchone()
        for key,definition in REGISTRY.items():
            value=row[1][definition["category"]].get(key.rsplit("_",1)[1]) if "category" in definition else row[0][key]
            assert grid(key)[h]["value"]==card["features"][key]["value"]==value
        for h in ["8911060607bffff","89110606427ffff"]:
            item=client.get("/api/cell/"+h).json()["features"]["entrance_min"]
            assert item["value"] is None and item["reason"]=="isolated_component"
