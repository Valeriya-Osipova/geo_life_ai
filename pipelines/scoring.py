"""Deterministic scoring of columns of precomputed spatial values, independent of HTTP and SQL."""
import json
from pathlib import Path
from typing import Annotated, Literal, Self

import numpy as np
from shapely import Polygon
from pydantic import Field, model_validator

from .preferences import Contract, Criterion, Preferences
from .registry import REGISTRY, SPEED

CITY=json.loads(Path("configs/cities/ru-spb.json").read_text())
DISTRICTS=json.loads(Path("configs/cities/spb-districts.json").read_text())
DISTRICT_NAMES={r["id"]:r["name"] for r in DISTRICTS}|{1197807:"Округ Купчино"}
AREAS={a["id"]:a["name"] for a in CITY["areas"] if a["id"] in CITY["pilot_area_ids"]}
# Direction, first/last breakpoint, mutually exclusive family, interpretation.
DEFAULTS={
    "green":("maximize",0,50,"green","Растительность по спутниковой классификации. Доступ в парк оценивается отдельно."),
    "built":("minimize",10,90,"built","Доля застройки по растру. Высота зданий не учитывается."),
    "water":("maximize",0,30,"water","Доля воды в ячейке. Доступ к берегу неизвестен."),
    "major_road":("maximize",50,500,"road","Расстояние по прямой до крупной дороги. Уровень шума не измерялся."),
    "industry_distance":("maximize",0,1000,"industry","Расстояние по прямой до промзоны. Нет сведений о выбросах."),
    "industrial":("minimize",0,50,"industry","Доля промышленных территорий по контурам OSM."),
    "parking500":("maximize",0,8,"parking","Объекты парковки в 500 м. Вместимость и занятость неизвестны."),
    "residential":("maximize",0,30,"housing","Доля площади под жилыми зданиями. Этажность не учитывается."),
    "houses":("maximize",0,10,"housing","Число пересекающих ячейку домов зависит от обрезки границ."),
    "density":("maximize",0,100,"housing","Число домов на км². На границах возможны выбросы. Это не население."),
}


def definition(key,meta):
    if "category" in meta:
        family=meta["category"]
        factor=1 if meta["unit"]=="мин" else SPEED*1000/60
        points=[[5*factor,1],[15*factor,.5],[30*factor,0]]
        direction="minimize"
        note="Пешком до ближайшего достижимого объекта. Входы и проходы могут быть неполными."
    else:
        direction,a,b,family,note=DEFAULTS[key]
        points=[[a,0],[b,1]] if direction=="maximize" else [[a,1],[b,0]]
    return dict(**meta,id=key,family=family,description=meta["label"]+" · "+meta["unit"],
                date="2021" if meta["source"]!="OSM" else "2026-12-24",
                limits=note,minimum=0,maximum=100 if meta["unit"]=="%" else None,
                direction=direction,points=points,default_weight=1,default_enabled=False,
                hard=True,soft=True)


CRITERIA={k:definition(k,v) for k,v in REGISTRY.items()}
VERSION="1.0"
STATES=("eligible","rejected","unknown_required","incomplete","inactive")


class Rule(Criterion):
    enabled: bool=True
    weight: float=Field(default=1,ge=0,le=5)
    minimum: float | None=None
    maximum: float | None=None
    curve: Literal["default","minimize","maximize","target","range","threshold","piecewise"]="default"
    # target: center, tolerance. range: lower, upper, tolerance. threshold: cutoff.
    params: list[float]=Field(default_factory=list,max_length=3)
    points: list[Annotated[list[float],Field(min_length=2,max_length=2)]]=Field(default_factory=list,max_length=12)
    threshold_op: Literal["lte","gte"]="lte"

    @model_validator(mode="after")
    def check_curve(self)->Self:
        def domain(x):
            if x<0 or (self.unit=="%" and x>100) or (self.unit=="шт." and not x.is_integer()):
                raise ValueError("Значение вне диапазона критерия")
        for bound in (self.minimum,self.maximum):
            if bound is not None:
                domain(bound)
        if self.minimum is not None and self.maximum is not None and self.minimum>self.maximum:
            raise ValueError("Минимум превышает максимум")
        if len(self.params)!={"target":2,"range":3,"threshold":1}.get(self.curve,0):
            raise ValueError("Неверное количество параметров")
        if self.curve in ("target","range"):
            for x in self.params[:-1]:
                domain(x)
            if self.params[-1]<=0 or self.params[0]>self.params[-2]:
                raise ValueError("Проверьте диапазон и допуск")
        if self.curve=="threshold":
            domain(self.params[0])
        if self.curve=="piecewise":
            if len(self.points)<2:
                raise ValueError("Задайте минимум две точки")
            last=-1
            for point in self.points:
                if len(point)!=2 or point[0]<=last or not 0<=point[1]<=1:
                    raise ValueError("Координаты полезности должны возрастать по X, Y от 0 до 1")
                domain(point[0])
                last=point[0]
        elif self.points:
            raise ValueError("Точки допустимы только для piecewise")
        return self

    @property
    def required(self):
        return self.minimum is not None or self.maximum is not None


class Profile(Contract):
    areas: list[Literal["spb","murino","kudrovo"]]=Field(default_factory=lambda:list(AREAS),min_length=1,max_length=3)
    residential_only: bool=True
    district: Literal[*DISTRICT_NAMES] | None=None
    exclude_central: bool=False
    polygon: list[Annotated[list[float],Field(min_length=2,max_length=2)]] | None=Field(
        default=None,min_length=4,max_length=65)
    min_coverage: float=Field(default=80,ge=0,le=100)
    rules: list[Rule]=Field(default_factory=list,max_length=len(CRITERIA))

    @model_validator(mode="after")
    def unique(self)->Self:
        if self.polygon is not None:
            ring=self.polygon
            if (self.district is not None or ring[0]!=ring[-1] or
                any(not (28<=x<=32 and 58<=y<=61) for x,y in ring)):
                raise ValueError("Проверьте границы области поиска")
            shape=Polygon(ring)
            if not shape.is_valid or shape.area<1e-9 or len(set(map(tuple,ring)))!=len(ring)-1:
                raise ValueError("Проверьте пересечения и площадь полигона")
        if len(set(self.areas))!=len(self.areas):
            raise ValueError("Повтор территории")
        groups=[CRITERIA[r.feature]["family"] for r in self.active]
        if len(set(groups))!=len(groups):
            raise ValueError("Используйте один показатель на группу критериев")
        return self

    @property
    def active(self):
        return sorted((r for r in self.rules if r.enabled and (r.weight or r.required)),key=lambda r:r.feature)

    @classmethod
    def from_preferences(cls,p:Preferences):
        if p.clarifications or p.unsupported:
            raise ValueError("Профиль требует уточнения")
        rules={r.feature:dict(feature=r.feature,unit=r.unit,weight=r.weight,curve=r.direction) for r in p.preferences}
        for c in p.constraints:
            data=rules.setdefault(c.feature,dict(feature=c.feature,unit=c.unit,weight=0))
            key,combine=("maximum",min) if c.op=="lte" else ("minimum",max)
            data[key]=combine(data.get(key,c.value),c.value)
        return cls(areas=p.areas,rules=list(rules.values()))


def utility(rule,x):
    x=np.asarray(x,dtype=float)
    meta=CRITERIA[rule.feature]
    if rule.curve=="threshold":
        check=x<=rule.params[0] if rule.threshold_op=="lte" else x>=rule.params[0]
        return np.where(np.isnan(x),np.nan,check.astype(float))
    if rule.curve in ("target","range"):
        low,high,radius=rule.params[0],rule.params[-2],rule.params[-1]
        return np.clip(1-np.maximum(0,np.maximum(low-x,x-high))/radius,0,1)
    points=rule.points or meta["points"]
    value=np.interp(x,*zip(*points))
    if rule.curve in ("minimize","maximize") and rule.curve!=meta["direction"]:
        return 1-value
    return value


def evaluate(profile,columns,n,explain=False):
    """Same vector calculation for a whole region or one cell. NaN denotes missing."""
    total=0.
    known=np.zeros(n)
    weighted=np.zeros(n)
    failed=np.zeros(n,bool)
    unknown=np.zeros(n,bool)
    parts=[]
    rules=profile.active
    for r in rules:
        x=np.asarray(columns[r.feature],dtype=float)
        ok=np.isfinite(x)
        bad=np.zeros(n,bool)
        if r.minimum is not None:
            bad|=x<r.minimum
        if r.maximum is not None:
            bad|=x>r.maximum
        if r.required:
            failed|=ok&bad
            unknown|=~ok
        u=utility(r,x)
        total+=r.weight
        known+=ok*r.weight
        weighted+=np.where(ok,u*r.weight,0.)
        if explain:
            assert n==1
            parts.append(dict(**r.model_dump(),value=float(x[0]) if ok[0] else None,
                utility=float(u[0]) if ok[0] and r.weight else None,
                check=("unknown" if not ok[0] else "fail" if bad[0] else "pass") if r.required else None))
    coverage=np.minimum(known/total,1)*100 if total else np.full(n,np.nan)
    score=np.divide(weighted,known,out=np.full(n,np.nan),where=known>0)*100
    status=np.zeros(n,dtype=int)
    if not rules:
        status[:]=4
    elif total:
        status[(known==0)|(coverage+1e-10<profile.min_coverage)]=3
    status[unknown]=2
    status[failed]=1
    if explain:
        for part in parts:
            u=part["utility"]
            part["contribution"]=100*part["weight"]*u/float(known[0]) if u is not None else None
    return score,coverage,status,parts


def demos():
    cases=[
        ("Спорт",{"fitness_min":5,"football_min":4,"park_min":2},{"fitness_min":20}),
        ("Семья с детьми",{"school_min":4,"kindergarten_min":5,"park_min":3,"health_min":2},{"school_min":20}),
        ("Студент",{"stop_min":4,"food_min":3,"grocery_min":3,"entrance_min":2},{"grocery_min":10}),
        ("Удалённая работа",{"park_min":3,"food_min":2,"green":4,"major_road":3},{}),
        ("Зелёные районы вдали от дорог",{"green":5,"major_road":5,"industry_distance":2},{}),
        ("Ежедневные поездки на метро",{"entrance_min":5,"grocery_min":1},{"entrance_min":15}),
    ]
    return [dict(name=name,profile=Profile(rules=[Rule(feature=k,unit=REGISTRY[k]["unit"],weight=w,
            maximum=bounds.get(k)) for k,w in weights.items()])) for name,weights,bounds in cases]
