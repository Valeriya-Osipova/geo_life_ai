import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from .api import app
from .preferences import Preferences
from .scoring import CRITERIA, Profile, Rule, STATES, demos, evaluate, utility


def rule(key="entrance_min",**kwargs):
    return Rule(feature=key,unit=CRITERIA[key]["unit"],**kwargs)


def run(rules,values,minimum=80):
    p=Profile(rules=rules,min_coverage=minimum)
    score,coverage,status,parts=evaluate(p,{r.feature:[v] for r,v in zip(rules,values)},1,True)
    clean=lambda x:None if np.isnan(x[0]) else x[0]
    return clean(score),clean(coverage),STATES[status[0]],parts


# Hand-calculated examples with fixed inputs and expectations.
@pytest.mark.parametrize("spec,x,expected",[
    ({},0,100),({},5,100),({},10,75),({},15,50),({},22.5,25),({},30,0),({},100,0),
    (dict(curve="maximize"),0,0),(dict(curve="maximize"),10,25),(dict(curve="maximize"),15,50),
    (dict(curve="maximize"),30,100),
    (dict(curve="target",params=[10,4]),5,0),(dict(curve="target",params=[10,4]),8,50),
    (dict(curve="target",params=[10,4]),10,100),(dict(curve="target",params=[10,4]),11,75),
    (dict(curve="target",params=[10,4]),14,0),
    (dict(curve="range",params=[10,20,5]),0,0),(dict(curve="range",params=[10,20,5]),9,80),
    (dict(curve="range",params=[10,20,5]),10,100),(dict(curve="range",params=[10,20,5]),15,100),
    (dict(curve="range",params=[10,20,5]),20,100),(dict(curve="range",params=[10,20,5]),22,60),
    (dict(curve="range",params=[10,20,5]),25,0),
    (dict(curve="threshold",params=[15]),14,100),(dict(curve="threshold",params=[15]),15,100),
    (dict(curve="threshold",params=[15]),15.01,0),
    (dict(curve="threshold",params=[15],threshold_op="gte"),14,0),
    (dict(curve="threshold",params=[15],threshold_op="gte"),15,100),
    (dict(curve="threshold",params=[15],threshold_op="gte"),16,100),
    (dict(curve="piecewise",points=[[2,.2],[4,1],[9,0]]),0,20),
    (dict(curve="piecewise",points=[[2,.2],[4,1],[9,0]]),3,60),
    (dict(curve="piecewise",points=[[2,.2],[4,1],[9,0]]),4,100),
    (dict(curve="piecewise",points=[[2,.2],[4,1],[9,0]]),5,80),
    (dict(curve="piecewise",points=[[2,.2],[4,1],[9,0]]),10,0),
])
def test_examples(spec,x,expected):
    score,coverage,state,parts=run([rule(**spec)],[x])
    assert score==pytest.approx(expected)
    assert parts[0]["contribution"]==pytest.approx(expected)
    assert coverage==100 and state=="eligible"


def test_monotonicity():
    for key,meta in CRITERIA.items():
        scores=utility(rule(key),np.linspace(0,meta["maximum"] or 5000,1001))
        assert np.all((0<=scores)&(scores<=1))
        assert np.all(np.diff(scores)*(1 if meta["direction"]=="maximize" else -1)>=0)


@pytest.mark.parametrize("rules,values,expected",[
    ([],[],(None,None,"inactive")),
    ([rule(weight=0)],[5],(None,None,"inactive")),
    ([rule(enabled=False,maximum=1)],[5],(None,None,"inactive")),
    ([rule(maximum=15,weight=0)],[15],(None,None,"eligible")),
    ([rule(maximum=15,weight=0)],[16],(None,None,"rejected")),
    ([rule(maximum=15,weight=0)],[None],(None,None,"unknown_required")),
    ([rule()],[None],(None,0,"incomplete")),
    ([rule(weight=4),rule("green")],[5,None],(100,80,"eligible")),
    ([rule(weight=3),rule("green")],[5,None],(100,75,"incomplete")),
    ([rule(weight=4),rule("green",minimum=10)],[5,None],(100,80,"unknown_required")),
    ([rule(weight=4),rule("green",minimum=10,weight=0)],[5,0],(100,100,"rejected")),
    ([rule(weight=4),rule("green",minimum=10,weight=0)],[5,10],(100,100,"eligible")),
    ([rule(maximum=5),rule("green",minimum=10)],[6,None],(95,50,"rejected")),
    ([rule(),rule("green",weight=3)],[15,50],(87.5,100,"eligible")),
    ([rule("green")],[0],(0,100,"eligible")),
])
def test_decisions(rules,values,expected):
    score,cov,status,parts=run(rules,values)
    assert (score,cov)==pytest.approx(expected[:2])
    assert status==expected[2]
    if score is not None:
        assert sum(p["contribution"] or 0 for p in parts)==pytest.approx(score)
    assert (score,cov,status,parts)==run(rules[::-1],values[::-1])


def test_limits_and_conversion():
    assert run([rule(),rule("green")],[5,None],50)[2]=="eligible"
    assert run([rule()],[None],0)[2]=="incomplete"
    p=Preferences(areas=["spb"],preferences=[dict(feature="green",unit="%",weight=2,direction="maximize")],
                  constraints=[dict(feature="entrance_min",unit="мин",op="lte",value=10)])
    assert Profile.from_preferences(p).active[0].weight==0
    for options in [dict(weight=-1),dict(weight=6),dict(weight=math.nan),dict(minimum=6,maximum=5),
                    dict(curve="target",params=[5,0]),dict(curve="range",params=[10,5,1]),
                    dict(curve="piecewise",points=[[1,0],[1,1]])]:
        with pytest.raises(ValidationError):
            rule(**options)
    for pair in [(rule(),rule("entrance_m")),(rule("density"),rule("houses")),
                 (rule("industry_distance"),rule("industrial"))]:
        with pytest.raises(ValidationError):
            Profile(rules=list(pair))


def test_api_profiles():
    url="/api/scoring/"
    with TestClient(app) as client:
        catalog=client.get(url+"criteria").json()
        assert len(catalog["criteria"])==34 and {"mall_min","mall_m"}<=catalog["criteria"].keys()
        assert len(catalog["demos"])>=6
        leaders=set()
        for demo in demos():
            profile=demo["profile"].model_dump()
            assert client.post(url+"validate",json=profile).json()["can_rank"]
            data=client.post(url+"top",json=profile).json()
            assert data["ranked"]>=10 and len(data["top"])==10
            distribution=data["distribution"]
            assert 0<=distribution["minimum"]<=distribution["median"]<=distribution["maximum"]<=100
            leaders.add(data["top"][0]["h3"])
            assert all(t["status"]=="eligible" and t["coverage"]>=80 for t in data["top"])
            assert data==client.post(url+"top",json=profile).json()
            best=data["top"][0]
            card=client.post(url+"cell/"+best["h3"],json=profile).json()
            assert card["score"]==best["score"] and card["required"]=="passed"
            assert sum(p["contribution"] or 0 for p in card["criteria"])==pytest.approx(card["score"])
        assert len(leaders)==6
        profile=Profile(areas=["murino"],rules=[rule("green")]).model_dump()
        assert client.post(url+"top?limit=51",json=profile).status_code==422
        assert client.post(url+"score",json={**profile,"min_coverage":101}).status_code==422
        assert client.post(url+"validate",json={"areas":[]}).status_code==422
        data=client.post(url+"score",json=profile).json()
        assert 0<data["total"]<5482
        assert client.post(url+"cell/8911060607bffff",json=profile).status_code==404
        assert client.post(url+"top",json={}).json()["top"]==[]
        assert client.post(url+"score",json={}).json()["distribution"] is None
        assert client.post(url+"top",json={"rules":[rule(maximum=5,weight=0).model_dump()]}).json()["top"]==[]
        assert client.post(url+"grid?bbox=0,0,5000000,1",json={}).status_code==422
        assert client.post(url+"grid?bbox=3000000,8000000,4000000,9000000",json={}).status_code==413
        grid=client.post(url+"grid?bbox=3377330,8383440,3379618,8385375",json={"rules":[rule().model_dump()]}).json()
        assert grid["features"]
        row=grid["features"][0]["properties"]
        card=client.post(url+"cell/"+row["h3"],json={"rules":[rule().model_dump()]}).json()
        assert all(card[k]==v for k,v in row.items())
