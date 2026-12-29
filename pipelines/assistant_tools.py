"""Closed, read-only tools. Proposed profiles never mutate the supplied profile."""
from typing import Literal
from pydantic import Field
from fastapi.concurrency import run_in_threadpool

from .preferences import Contract
from .scoring import Profile, Rule, AREAS, CRITERIA, DISTRICT_NAMES
from .score_api import cell, summarize, validate

TERRITORIES = {"all":"Весь регион", **AREAS, "suburbs":"Мурино и Кудрово",
               "outer":"Петербург без Центрального района",
               **{str(k):v for k,v in DISTRICT_NAMES.items()}}
AreaId = Literal[*TERRITORIES]


class Empty(Contract):
    pass


class Area(Contract):
    area: AreaId


class Lookup(Contract):
    name: str = Field(min_length=1,max_length=64)


class Location(Contract):
    place: Literal["selected","first","second","third"]


class Edit(Contract):
    feature: str
    remove: bool
    weight: int | None
    curve: Literal["default","minimize","maximize","target","range"] | None
    params: list[float] | None
    minimum: float | None
    maximum: float | None
    clear_bounds: bool


class Patch(Contract):
    fresh: bool
    area: AreaId | None
    edits: list[Edit] = Field(max_length=18)


class Answer(Contract):
    intent: Literal["proposal","clarify","unsupported","explain","coverage","tradeoffs","impact","help"]
    features: list[str] = Field(max_length=4)
    question: str | None
    guidance: str | None


TOOLS = {
    "get_available_criteria":Empty, "get_current_preferences":Empty,
    "propose_preferences_update":Patch, "validate_preferences":Patch,
    "calculate_personal_scores":Empty, "get_top_locations":Empty,
    "get_location_details":Location, "get_data_quality":Empty,
    "resolve_search_area":Lookup, "focus_map":Area,
}


def schema(model):
    result = model.model_json_schema()
    for item in [result,*result.get("$defs",{}).values()]:
        item.pop("title",None)
        for key,prop in item["properties"].items():
            prop.pop("title",None)
            if key=="feature":
                prop["enum"]=sorted(CRITERIA)
            if key=="features":
                prop["items"]["enum"]=sorted(CRITERIA)
        item["required"]=list(item["properties"])
    return result


def compact(p):
    data=p.model_dump(exclude_defaults=True,exclude={"polygon","rules"})
    data.update(areas=p.areas,custom_area=bool(p.polygon),
                rules=[r.model_dump(exclude_defaults=True) for r in p.rules if r.enabled])
    return data


def propose(profile,patch):
    data=profile.model_dump()
    if patch.area:
        district=int(patch.area) if patch.area.isdigit() else None
        areas={"suburbs":["murino","kudrovo"],"outer":["spb"],"all":list(AREAS)}
        data.update(areas=["spb"] if district else areas.get(patch.area,[patch.area]),
                    district=district,polygon=None,exclude_central=patch.area=="outer")
    rules=[] if patch.fresh else profile.rules.copy()
    seen=set()
    for e in patch.edits:
        if e.feature not in CRITERIA:
            raise ValueError("feature")
        meta=CRITERIA[e.feature]
        family=meta["family"]
        if family in seen:
            raise ValueError("conflict")
        seen.add(family)
        old=next((r for r in rules if r.feature==e.feature),None)
        rules=[r for r in rules if CRITERIA[r.feature]["family"]!=family]
        if e.remove:
            if not old or any(x is not None for x in (e.weight,e.curve,e.params,e.minimum,e.maximum)):
                raise ValueError("ambiguous deletion")
            continue
        row=old.model_dump() if old else dict(feature=e.feature,unit=meta["unit"],weight=3)
        row["enabled"]=True
        if e.clear_bounds:
            row.update(minimum=None,maximum=None)
        for k in ("minimum","maximum","weight"):
            if getattr(e,k) is not None:
                row[k]=getattr(e,k)
        if e.curve:
            row.update(curve=e.curve,params=e.params or [],points=[])
        elif e.params:
            raise ValueError("missing curve")
        rules.append(Rule.model_validate(row))
    data["rules"]=[r.model_dump() for r in rules]
    candidate=Profile.model_validate(data)
    validate(candidate)
    # Automatic replacement is isolated by the server before entering this tool.
    # A model-supplied fresh flag alone cannot bypass the relaxation check.
    active={r.feature:r for r in candidate.active}
    relaxed=[]
    for r in profile.active:
        if r.required:
            new=active.get(r.feature)
            if (not new or
                (r.minimum is not None and (new.minimum is None or new.minimum<r.minimum)) or
                (r.maximum is not None and (new.maximum is None or new.maximum>r.maximum))):
                relaxed.append(r.feature)
    return candidate,relaxed


def facts(card):
    fields=("h3","score","coverage","status","required","strengths","weaknesses","missing")
    result={k:card[k] for k in fields}
    if "criteria" in card:
        result["criteria"]=[{k:r[k] for k in ("feature","value","unit","contribution","check","reason")}
                            for r in card["criteria"]]
    return result


class Toolbox:
    def __init__(self,turn):
        self.turn=turn
        self.proposal=self.focus=self.summary=self.detail=None
        self.relaxed=[]

    async def rank(self):
        if self.summary is None:
            self.summary=await run_in_threadpool(summarize,self.turn.profile,3,True)
        return dict(statuses=self.summary["statuses"],ranked=self.summary["ranked"],
                    top=[facts(c) for c in self.summary["top"]])

    async def call(self,name,raw):
        if name not in TOOLS:
            raise ValueError("unknown tool")
        args=TOOLS[name].model_validate_json(raw)
        p=self.turn.profile
        if name=="get_available_criteria":
            return {k:v["description"] for k,v in CRITERIA.items()}
        if name=="get_current_preferences":
            return compact(p)
        if name in ("validate_preferences","propose_preferences_update"):
            candidate,relaxed=propose(p,args)
            if name=="propose_preferences_update":
                self.proposal,self.relaxed=candidate,relaxed
            return dict(valid=True,proposed=compact(candidate),requires_consent=relaxed)
        if name=="resolve_search_area":
            return {k:v for k,v in TERRITORIES.items() if args.name.casefold() in v.casefold()}
        if name=="focus_map":
            self.focus=args.area
            return TERRITORIES[args.area]
        if name in ("get_top_locations","calculate_personal_scores"):
            return await self.explanation()
        if name=="get_data_quality":
            return dict(dates={k:v["date"] for k,v in CRITERIA.items()},
                        statuses=(await self.rank())["statuses"])
        if args.place=="selected":
            index=self.turn.selected
        else:
            top=(await self.rank())["top"]
            i=["first","second","third"].index(args.place)
            index=top[i]["h3"] if i<len(top) else None
        if not index:
            return {"unavailable":True}
        self.detail=await run_in_threadpool(cell,index,p)
        return facts(self.detail)

    async def explanation(self):
        data=await self.rank()
        if self.turn.selected or data["top"]:
            place="selected" if self.turn.selected else "first"
            data["detail"]=await self.call("get_location_details", '{"place":"'+place+'"}')
        return data
