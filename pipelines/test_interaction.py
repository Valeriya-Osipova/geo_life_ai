from fastapi.testclient import TestClient
import pytest
from .api import app
from . import assistant, ai_provider
from .categories import category
from .db import connect
from .test_assistant import Mock,call,patch,edit,turn,BASE
from .ai_provider import Ledger
from fastapi import HTTPException


def test_budget_survives_restart(tmp_path,monkeypatch):
    monkeypatch.setattr(ai_provider,"ATTEMPT_LIMIT",2)
    path=tmp_path/"usage.json"
    first=Ledger(path)
    first.start("s")
    first.reserve("s",.01)
    second=Ledger(path)
    assert second.sessions["s"]==.01 and second.total==.01
    second.reserve("s",.01)
    with pytest.raises(HTTPException) as error:
        Ledger(path).reserve("s",.01)
    assert error.value.status_code==402


def test_ten_more_turns(tmp_path,monkeypatch):
    path=tmp_path/"usage.json"
    monkeypatch.setattr(ai_provider,"ATTEMPT_LIMIT",32)
    monkeypatch.setattr(ai_provider,"SESSION_LIMIT",.25)
    meter=Ledger(path)
    meter.start("old")
    for _ in range(2):
        meter.reserve("old",.003)
    meter=Ledger(path)
    for _ in range(10):
        meter.start("new")
        for _ in range(3):
            meter.reserve("new",.015)
            meter.charge("new",-.012)
    assert meter.attempts==32 and meter.total==pytest.approx(.096)
    with pytest.raises(HTTPException) as error:
        Ledger(path).reserve("new",.001)
    assert error.value.status_code==402


@pytest.fixture
def send(monkeypatch):
    provider=Mock()
    monkeypatch.setattr(assistant,"enabled",lambda:True)
    monkeypatch.setattr(assistant,"ledger",ai_provider.Ledger())
    monkeypatch.setattr(assistant,"OpenAIResponses",lambda:provider)
    with TestClient(app,headers={"x-lifemap":"chat"}) as client:
        def post(text,profile=BASE,**extra):
            data=turn(text,profile=profile,automatic=True,**extra)
            response=client.post("/api/ai/chat",json=data.model_dump())
            assert response.status_code==200
            return response.json()
        yield post


def test_chain(send):
    p=BASE.model_copy(deep=True)
    p.rules[0].maximum=None
    for i,message in enumerate(["Хочу жить в Мурино рядом с парком и футбольным полем",
        "Добавь торговые центры","До метро не больше 15 минут",
        "Теперь ищи только в Приморском районе","Сделай торговые центры менее важными",
        "Верни поиск по всему Петербургу"]):
        result=send(message,p)
        assert result["applied"] and result["answer"]["guidance"]
        p=type(BASE).model_validate(result["profile"])
        rules={r.feature:r for r in p.active}
        assert result["profile_intent"]==("replace_profile" if i==0 else "update_profile")
        assert rules["park_min"].weight==3 and "football_min" in rules
        if i==0:
            assert set(rules)=={"park_min","football_min"}
        assert p.areas==(["murino"] if i<3 else ["spb"])
        assert p.district==(1115367 if i in (3,4) else None)
        if i>=1:
            assert rules["mall_min"].weight==(3 if i<4 else 2)
        if i>=2:
            assert rules["entrance_min"].maximum==15
        with TestClient(app) as c:
            top=c.post("/api/scoring/top?grouped=true&limit=3",json=p.model_dump()).json()
            assert result["summary"]==top
            assert top["total"]>0
            if p.district:
                with connect() as db:
                    assert db.execute("""SELECT count(*) FROM walk_cell c,pilot_zone z
                        WHERE z.id=1115367 AND ST_Covers(z.geom,c.origin) AND c.suitability='residential'
                        AND 'Санкт-Петербург'=ANY(c.areas)""").fetchone()[0]==top["total"]


@pytest.mark.parametrize("text,areas,district",[
    ("Рассматриваю только Кудрово",["kudrovo"],None),("Хочу жить в Мурино",["murino"],None),
    ("Хочу жить в Приморском районе",["spb"],1115367),
    ("Покажи подходящие места в Выборгском районе",["spb"],1114354),
    ("Рассматриваю Мурино и Кудрово",["murino","kudrovo"],None),
    ("Теперь ищи по всему Петербургу",["spb"],None)])
def test_scope(send,text,areas,district):
    result=send(text)
    assert result["profile"]["areas"]==areas and result["profile"]["district"]==district
    assert result["profile"]["rules"]==BASE.model_dump()["rules"]
    assert result["summary"]["total"]>0


def test_bounds_and_center(send):
    assert not send("До метро не больше 15 минут")["applied"]
    question=send("Не хочу жить в центре")
    assert question["answer"]["question"] and not question["profile"]
    result=send("да",history=["Ассистент: "+question["answer"]["question"]])
    assert result["profile"]["exclude_central"]
    with connect() as db:
        for place in result["summary"]["top"]:
            assert not db.execute("""SELECT ST_Covers(z.geom,c.origin) FROM walk_cell c,pilot_zone z
                WHERE z.id=1114902 AND c.h3=%s""",(place["h3"],)).fetchone()[0]


@pytest.mark.parametrize("name",["ТЦ","ТРК","ТРЦ","торгово-развлекательные центры"])
def test_mall(send,name):
    assert category({"shop":"mall"})=="mall" and category({"shop":"supermarket"})=="grocery"
    result=send("Добавь "+name)
    assert result["profile"]["rules"][-1]["feature"]=="mall_min"


def test_model_scope(send,monkeypatch):
    safe=call("propose_preferences_update",patch(edit("mall_min",weight=4)))
    unexpected=call("propose_preferences_update",patch(edit("school_min"),area="kudrovo"))
    provider=Mock(unexpected,safe)
    monkeypatch.setattr(assistant,"OpenAIResponses",lambda:provider)
    assert not send("Хочу ТРК поближе")["profile"]
    assert send("Хочу ТРК поближе")["applied"]


@pytest.mark.parametrize("message,features,area",[
    ("Хочу жить рядом с метро и парком",["entrance_min","park_min"],None),
    ("Подбери мне место в Мурино рядом с футбольным полем",["football_min"],"murino"),
    ("Найди район с хорошей доступностью магазинов и торговых центров",["grocery_min","mall_min"],None),
    ("Хочу жить в Мурино рядом с парком и футбольным полем",["park_min","football_min"],"murino"),
])
def test_replace_isolated(send,message,features,area):
    from .scoring import Profile,Rule
    old=Profile(areas=["kudrovo"],min_coverage=93,residential_only=False,
        polygon=[[30.1,59.9],[30.4,59.9],[30.4,60.0],[30.1,59.9]],
        rules=[*BASE.rules,Rule(feature="school_min",unit="мин",maximum=1),
               Rule(feature="health_min",unit="мин",weight=5),
               Rule(feature="grocery_min",unit="мин",curve="range",params=[1,3,2],weight=1)])
    answer=send(message,old,recent_results=True,history=["Оставь школы"])
    expected=Profile(rules=[Rule(feature=f,unit="мин",weight=3) for f in features])
    if area:
        expected.areas=[area]
    assert answer["profile_intent"]=="replace_profile"
    assert answer["profile"]==expected.model_dump()
    expected.rules.append(Rule(feature="school_min",unit="мин",maximum=0,weight=5,enabled=False))
    with TestClient(app) as client:
        assert answer["summary"]==client.post("/api/scoring/top?grouped=true&limit=3",json=expected.model_dump()).json()
    assert old.rules[0].maximum==10 and old.polygon


def test_partial_changes(send):
    from .scoring import Profile
    p=Profile(areas=["murino"],rules=[*BASE.rules,dict(feature="football_min",unit="мин")])
    for text in ["А еще добавь торговые центры","Сделай метро важнее","Убери футбольные поля",
                 "Оставь все остальное, но измени район на Приморский"]:
        response=send(text,p)
        assert response["profile_intent"]=="update_profile"
        p=Profile.model_validate(response["profile"])
        rules={r.feature:r for r in p.rules}
        assert rules["entrance_min"].maximum==10 and rules["park_min"]==BASE.rules[1]
        assert "mall_min" in rules
    assert rules["entrance_min"].weight==5 and "football_min" not in rules and p.district==1115367


def test_ambiguous_intent(send):
    result=send("Метро")
    assert result["answer"]["intent"]=="clarify" and not result["applied"]
    history=["Пользователь: Метро","Ассистент: "+result["answer"]["question"]]
    assert len(send("Новый поиск",history=history)["profile"]["rules"])==1
    assert len(send("Добавить",history=history)["profile"]["rules"])==2


def test_provider_isolation(send,monkeypatch):
    provider=Mock(call("propose_preferences_update",patch(edit("park_min"),fresh=True)),
                  call("propose_preferences_update",patch(edit("park_min"),fresh=True)))
    monkeypatch.setattr(assistant,"OpenAIResponses",lambda:provider)
    result=send("Подбери мне место поближе к парку",history=["old-context"],recent_results=True)
    assert result["applied"] and len(result["profile"]["rules"])==1
    assert "old-context" not in provider.sent[0]
    assert not send("Добавь парк пожалуйста")["applied"]
