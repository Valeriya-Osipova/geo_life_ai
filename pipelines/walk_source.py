"""Read the actual node references from the pilot PBF, never infer junctions from XY."""
import json
from pathlib import Path
from struct import Struct

import osmium as osm

from .db import connect, measured
from .discover import source

ROOT = Path("data/walk-261224")
PAIR = Struct("<qqddddqBB")
DENIED = {"private", "no", "military", "customers", "delivery", "permit", "agricultural"}
ALLOWED = {"yes", "designated", "permissive", "official", "destination"}


def blocked(t):
    if t.get("foot") in DENIED or t.get("locked") == "yes":
        return True
    if t.get("foot") in ALLOWED:
        return False
    return (t.get("access") in DENIED or t.get("barrier") in
            {"wall","fence","retaining_wall","hedge","yes","block","city_wall","ditch"})


def walkable(t):
    if blocked(t) or t.get("area") == "yes" or t.get("ford") == "yes":
        return False
    h = t.get("highway")
    if not h or h in {"motorway","motorway_link","construction","proposed","raceway"}:
        return False
    if t.get("foot") in ALLOWED:
        return True
    return h not in {"trunk","trunk_link","cycleway"} and not (
        h in {"primary","primary_link","secondary","secondary_link"}
        and t.get("sidewalk") not in {"both","left","right","yes"})


def extract():
    ROOT.mkdir(exist_ok=True)
    ready = ROOT / "source.json"
    if ready.exists():
        print("Using", ready)
        return
    with connect() as db:
        roads = {r[0] for r in db.execute(
            "SELECT id FROM pilot_object WHERE category IN ('road','foot')")}
        sports = {r[0] for r in db.execute(
            "SELECT kind||id FROM pilot_object WHERE category='sport'")}
    denied, crossings, entries, fitness = set(), set(), [], []
    keys = ("railway","barrier","foot","entrance","leisure","highway","ford")
    fp = (osm.FileProcessor(source()).with_locations("sparse_file_array,/tmp/walk.idx")
          .with_filter(osm.filter.KeyFilter(*keys)))
    n = 0
    with (ROOT/"ways.bin").open("wb", buffering=2**20) as edges, (ROOT/"walls.bin").open("wb", buffering=2**20) as walls:
        for obj in fp:
            if obj.is_node():
                loc = obj.location
                if not (29 <= loc.lon <= 31.25 and 59.45 <= loc.lat <= 60.4):
                    continue
                t = dict(obj.tags)
                if blocked(t) or t.get("ford") == "yes":
                    denied.add(obj.id)
                elif t.get("entrance") not in (None,"no","emergency","exit") or t.get("barrier") in {"gate","entrance","stile","kissing_gate"}:
                    entries.append([loc.lon,loc.lat])
                if t.get("highway") == "crossing" or t.get("railway") in {"level_crossing","crossing"}:
                    crossings.add(obj.id)
            else:
                if obj.is_way() and obj.id not in roads and "railway" not in obj.tags and "barrier" not in obj.tags and "leisure" not in obj.tags:
                    continue
                t = dict(obj.tags)
            if t.get("leisure") == "fitness_centre":
                key = obj.type_str()+str(obj.id)
                if key in sports:
                    fitness.append(key)
            if not obj.is_way():
                continue
            rail = t.get("railway") in {"rail","light_rail","narrow_gauge"}
            separated = t.get("bridge","no") != "no" or t.get("tunnel","no") != "no"
            wall = not separated and (rail or t.get("barrier") in {"fence","wall","hedge","retaining_wall"} or
                                      t.get("highway") in {"motorway","trunk","primary"})
            use = obj.id in roads and walkable(t)
            if not (wall or use) or len(obj.nodes)<2:
                continue
            if not use:
                p=obj.nodes[0].location
                if not p.valid() or not (29 <= p.lon <= 31.25 and 59.45 <= p.lat <= 60.4):
                    continue
            direction = t.get("oneway:foot")
            fwd = direction != "-1" and t.get("foot:forward") != "no"
            rev = direction not in {"yes","true","1"} and t.get("foot:backward") != "no"
            flags = int(fwd)+2*int(rev)
            structure = 1 if t.get("bridge","no")!="no" else 2 if t.get("tunnel","no")!="no" else 0
            prev = None
            for node in obj.nodes:
                if not node.location.valid():
                    prev = None
                    continue
                curr = (node.ref, node.lon, node.lat)
                if prev and prev[0] != curr[0]:
                    args = prev[0],curr[0],*prev[1:],*curr[1:],obj.id
                    if use and flags:
                        edges.write(PAIR.pack(*args,flags,structure))
                        n += 1
                    if wall:
                        walls.write(PAIR.pack(*args,4 if rail else 8,0))
                prev = curr
    info=dict(denied=sorted(denied),crossings=sorted(crossings),entries=entries,fitness=fitness,segments=n)
    temp=ready.with_suffix(".tmp")
    temp.write_text(json.dumps(info))
    temp.replace(ready)
    print(n, "segments",len(fitness),"fitness",len(entries),"entrances")


if __name__ == "__main__":
    with measured("PBF topology"):
        extract()
