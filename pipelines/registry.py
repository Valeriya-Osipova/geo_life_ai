"""Public feature definitions common to API and preferences."""
import json
from pathlib import Path

CONFIG=json.loads(Path("configs/cities/ru-spb.json").read_text())["routing"]
SPEED=float(CONFIG["speed_kmh"])
LIMIT=float(CONFIG["max_snap_m"])
if not 0<SPEED<=12 or not 0<LIMIT<=500:
    raise ValueError("Invalid walking profile")

CATEGORIES=dict(entrance="Вход в метро",stop="Остановка",grocery="Продуктовый магазин",mall="Торговый центр",
                pharmacy="Аптека",health="Медицина",school="Школа",kindergarten="Детский сад",
                fitness="Фитнес-клуб",football="Футбольное поле",park="Парк",food="Кафе или ресторан")

BASE={
    "green":("Растительность","%"), "built":("Застройка","%"), "water":("Вода","%"),
    "residential":("Площадь жилых зданий","%"), "industrial":("Промзоны","%"),
    "houses":("Жилые здания","шт."),"density":("Плотность жилых зданий","шт./км²"),
    "major_road":("До крупной дороги","м"),"industry_distance":("До промзоны","м"),
    "parking500":("Парковки в 500 м","шт.")
}
REGISTRY={}
for category,label in CATEGORIES.items():
    for suffix,unit in [("min","мин"),("m","м")]:
        REGISTRY[f"{category}_{suffix}"]=dict(label=label,unit=unit,source="OSM",version="261224",
                                                 category=category,method="walking")
for key,(label,unit) in BASE.items():
    raster=key in {"water","green","built"}
    REGISTRY[key]=dict(label=label,unit=unit,source="ESA WorldCover" if raster else "OSM",
                       version="2021 v200" if raster else "261224",
                       method="pixel_fraction" if raster else "planar")


def status(key, value):
    if value is None:
        return "MISSING"
    if key in {"houses","parking500","density","residential","industrial"} and value==0:
        return "ABSENT"
    return "VALID"


def details(metrics, walks, suitability, coverage, snap):
    result={}
    for key,definition in REGISTRY.items():
        flags=[]
        if "category" in definition:
            record=(walks or {}).get(definition["category"],{})
            value=record.get("min" if key.endswith("_min") else "m")
            state=record.get("status","MISSING")
            reason=record.get("reason") if record else "not_computed"
            flags=["modelled_walk","osm_access_incomplete"]
            if record.get("access"):
                flags.append(record["access"])
            if snap is not None and snap>50:
                flags.append("long_snap")
            if suitability!="residential":
                flags.append("fallback_origin")
        else:
            value=metrics.get(key)
            state=status(key,value)
            if key=="residential" and value==0 and metrics.get("houses",0)>0:
                state="VALID"
                flags.append("rounded_below_precision")
            if (key in {"houses","residential","density"} and metrics.get("residential") is not None
                    and metrics["residential"]<0.01 and (metrics.get("houses") or 0)>0):
                flags.append("tiny_overlap")
            reason=None if value is not None else "no_valid_pixels" if definition["source"]!="OSM" else "no_source_geometry"
            if definition["source"]=="OSM":
                flags.append("osm_coverage_unknown")
                if key in {"major_road","industry_distance","parking500"} and suitability!="residential":
                    flags.append("fallback_origin")
            else:
                flags.append("historical_2021")
                if coverage<1:
                    flags.append("partial_raster")
        result[key]={**definition,"value":value,"status":state,"reason":reason,"flags":flags}
    return result
