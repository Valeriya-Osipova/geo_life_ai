"""Observed computability, never a confidence or preference score."""
import json
from pathlib import Path
from collections import Counter
from .registry import REGISTRY, details
from .db import connect
from .access import RUN

REPORT=Path("data/quality06.json")


def completeness(values,walks):
    count=0
    for key,definition in REGISTRY.items():
        if "category" in definition:
            record=(walks or {}).get(definition["category"],{})
            count+=record.get("status")=="VALID" and record.get(key.rsplit("_",1)[1]) is not None
        else:
            count+=values.get(key) is not None
    return round(100*count/len(REGISTRY),1)


def usage(key,info):
    if "category" in info:
        return "Оценка пути по OSM. Входы и проходы требуют проверки."
    if info["source"]!="OSM":
        return "Исторический контекст. Снимок 2021 года."
    if key=="parking500":
        return "Справочно. Занятость и вместимость неизвестны."
    if key=="major_road":
        return "Расстояние по прямой. Шум не измерялся."
    return "Для сравнения. Покрытие OSM и границы объектов неполны."


def summary():
    if not REPORT.exists():
        return {}
    data=json.loads(REPORT.read_text())
    return data["features"] if data["run"]==RUN else {}


def build(db):
    counters={k:Counter() for k in REGISTRY}
    all_cells=Counter()
    all_count=0
    total=0
    with db.cursor(name="quality") as cursor:
        cursor.execute("""select metrics,walks,suitability,raster_fraction,snap_m,run
                from walk_cell""")
        for *args,run in cursor:
            if run!=RUN:
                raise ValueError("Rebuild accessibility first")
            all_count+=1
            residential=args[2]=="residential"
            total+=residential
            for key,metric in details(*args).items():
                all_cells[key]+=metric["value"] is not None
                if not residential:
                    continue
                counters[key]["NO_OBJECT" if metric["status"]=="ABSENT" and metric["value"] is None
                              else metric["status"]]+=1
    if not total:
        raise ValueError("No residential sample")
    result={}
    for k,c in counters.items():
        info=REGISTRY[k]
        computed=round(100*(c["VALID"]+c["ABSENT"])/total,2)
        result[k]=dict(**info,computed=computed,missing=round(100-computed,2),
                       grid_total=all_count,grid_values=all_cells[k],
                       usage=usage(k,info),counts=c,total=total,
                       date="2021" if info["source"]!="OSM" else "2026-12-24")
    temp=REPORT.with_suffix(".tmp")
    temp.write_text(json.dumps(dict(run=RUN,features=result),ensure_ascii=False))
    temp.replace(REPORT)


if __name__=="__main__":
    with connect() as db:
        build(db)
