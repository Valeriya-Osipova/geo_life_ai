"""Read-only checks on the pilot snapshot."""
from collections import Counter
import csv
import numpy as np
import shapely as s
from .network import Network
from .walk_source import ROOT
from .network import RECORD
from .control import PAIRS
from .grid import TO, BACK, tree, candidates, footprint, fraction, representative
from .db import connect
from .registry import LIMIT


def audit(db,net):
    sizes=np.bincount(net.labels)
    print("components",np.histogram(sizes,[1,11,101,1001,10001,np.inf])[0],sorted(sizes)[-6:])
    walls=np.fromfile(ROOT/"walls.bin",dtype=RECORD)
    def explain(xy):
        point=s.Point(xy)
        d,node=net.lookup.query(xy)
        found,offset=net.snap([xy],LIMIT)
        if found[0]>=0:
            node=found[0]
            return f"{offset[0]:.1f}m component={sizes[net.labels[node]]} node={net.ids[node]}"
        if d>=LIMIT:
            return f"nearest {d:.1f}m"
        obs=net.obstacles
        j=obs.query(s.LineString([xy,net.xy[node]]),predicate="intersects")
        return f"blocked {d:.1f}m "+str([int(walls[i]['f6']) if i<len(walls) else 'water' for i in j])
    for area,pairs in PAIRS.items():
        for pair in pairs:
            xy=np.array([TO.transform(*pair[i:i+2]) for i in (0,2)])
            nodes,_=net.snap(xy,LIMIT,exhaustive=False)
            if min(nodes)<0 or net.labels[nodes[0]]!=net.labels[nodes[1]]:
                print(area,pair,*map(explain,xy))
    rows=db.execute("""SELECT h3,ST_X(origin),ST_Y(origin),areas,ST_AsBinary(ST_Transform(geom,32636))
          FROM walk_cell_stage05 WHERE suitability='residential' AND snap_m IS NULL ORDER BY h3""").fetchall()
    houses=tree(db,"category='residential' AND ST_Dimension(geom)=2")
    counts=Counter()
    with open("data/missing06.csv","w") as out:
        writer=csv.writer(out)
        writer.writerow(["h3","lon","lat","area","reason","alternative_building"])
        for h,x,y,a,wkb in rows:
            xy=TO.transform(x,y)
            reason=explain(xy)
            pieces=fraction(s.from_wkb(bytes(wkb)),houses)[1]
            alt=bool((net.snap(s.get_coordinates(s.point_on_surface(pieces)),LIMIT)[0]>=0).any())
            counts[reason.split()[0] if "component" not in reason else "cap"]+=1
            counts["alt"]+=alt
            writer.writerow([h,x,y,a,reason,alt])
    print(counts)
    print(db.execute("""select unnest(areas),count(*) from walk_cell_stage05 where suitability='residential'
        and snap_m is null group by 1""").fetchall())
    print(db.execute("""select z.name,count(*) from pilot_zone z join walk_cell_stage05 c on st_covers(z.geom,c.origin)
        where c.suitability='residential' and snap_m is null group by 1""").fetchall())


if __name__=="__main__":
    with connect() as db:
        audit(db,Network())
