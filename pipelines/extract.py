"""Stream selected objects to a compact COPY input. Use a disk-backed node index."""
import csv
import gzip
from pathlib import Path
import osmium as o
from shapely import from_wkb, box
from .categories import category, KEYS
from .discover import source
from .db import measured

IDS = {337422, 1657571, 2571986, 1114902, 1115367, 1197807}
FRAME = box(29, 59.45, 31.25, 60.4)
OUT = Path("data/pilot.csv.gz")


def extract(extra=False):
    factory = o.geom.WKBFactory()
    keys = ("shop","boundary") if extra else (*KEYS, "boundary", "place")
    objects = (o.FileProcessor(source()).with_locations("sparse_file_array,/tmp/nodes.idx")
               .with_areas(o.filter.KeyFilter(*keys))
               .with_filter(o.filter.EntityFilter(o.osm.NODE | o.osm.WAY | o.osm.AREA))
               .with_filter(o.filter.KeyFilter(*keys)))
    found = set()
    errors = 0
    output=Path("data/mall-261224.csv.gz") if extra else OUT
    temp = output.with_suffix(".partial")
    with gzip.open(temp, "wt", compresslevel=1) as stream:
        writer = csv.writer(stream)
        for obj in objects:
            area = obj.is_area()
            kind = ("w" if obj.from_way() else "r") if area else obj.type_str()
            oid = obj.orig_id() if area else obj.id
            if obj.is_node() and not (29 <= obj.location.lon <= 31.25 and
                                      59.45 <= obj.location.lat <= 60.4):
                continue
            tags = dict(obj.tags)
            zone = kind == "r" and oid in IDS
            if extra:
                zone=kind=="r" and tags.get("boundary")=="administrative" and tags.get("name","").endswith(" район")
                if not zone and tags.get("shop")!="mall":
                    continue
            # Keep the original single-category snapshot intact. Import malls
            # separately so dual-use primitives retain their original category.
            cat = "zone" if zone else category(tags if extra or tags.get("shop")!="mall" else
                                              {k:v for k,v in tags.items() if k!="shop"})
            if not cat:
                continue
            line = cat in ("road", "foot")
            if obj.is_way() and not line and obj.is_closed() and tags.get("area") != "no":
                continue
            if line and not obj.is_way():
                continue
            try:
                raw = (factory.create_multipolygon(obj) if area else
                       factory.create_point(obj) if obj.is_node() else factory.create_linestring(obj))
            except (RuntimeError, o.InvalidLocationError):
                errors += 1
                continue
            if not obj.is_node() and not FRAME.intersects(from_wkb(raw)):
                continue
            if zone:
                found.add(oid)
                print("boundary", oid, obj.version, tags.get("admin_level"),tags.get("name"), flush=True)
            writer.writerow([kind, oid, obj.version, cat, tags.get("name"),
                             tags.get("addr:street"), tags.get("addr:housenumber"),
                             tags.get("access"), tags.get("highway"), raw])
    print("NWFD geometry failures", errors)
    if not extra and found != IDS:
        raise ValueError(f"Missing boundaries {IDS-found}")
    temp.replace(output)


if __name__ == "__main__":
    with measured("extract"):
        extract()
