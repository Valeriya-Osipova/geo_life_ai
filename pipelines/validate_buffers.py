"""Compare smaller catchments on existing data. Does not extend or modify the graph."""
import numpy as np
import shapely as s

from .access import reverse_costs, targets
from .db import connect
from .grid import TO
from .network import Network
from .registry import LIMIT


def compare(db):
    import json
    from .network import ROOT
    net=Network()
    bounds={i:s.from_wkb(bytes(w)) for i,w in db.execute(
        "select id,st_asbinary(st_transform(geom,32636)) from pilot_zone where id in (0,3000)")}
    inner=bounds[0].buffer(1000)
    s.prepare(inner)
    zone=bounds[3000]
    s.prepare(zone)
    # Keep both ends inside and check segments near the boundary exactly.
    inside=s.contains_xy(zone,*net.xy.T)
    small=net.matrix.copy()
    for i in range(0,len(net.xy),25000):
        j=min(i+25000,len(net.xy))
        start,end=small.indptr[i],small.indptr[j]
        a=np.repeat(np.arange(i,j),np.diff(small.indptr[i:j+1]))
        b=small.indices[start:end]
        good=inside[a]&inside[b]
        check=np.flatnonzero(good&(~s.contains_xy(inner,*net.xy[a].T)|(small.data[start:end]>1900)))
        if len(check):
            lines=s.linestrings(np.stack((net.xy[a[check]],net.xy[b[check]]),axis=1))
            good[check]=s.covers(zone,lines)
        small.data[start:end][~good]=0
    small.eliminate_zeros()
    meta=json.loads((ROOT/"source.json").read_text())
    entries=s.STRtree(s.points(np.column_stack(TO.transform(*np.array(meta["entries"]).T))))
    for category in ("entrance","grocery","fitness"):
        rows=db.execute("""select st_x(origin),st_y(origin),(walks->%s::text->>'m')::float
            from walk_cell where suitability='residential' and (walks->%s::text->>'m')::float>3000
            order by h3""",(category,category)).fetchall()
        sample=np.array(rows)[np.linspace(0,len(rows)-1,min(len(rows),100),dtype=int)]
        nodes,offsets=net.snap(np.column_stack(TO.transform(*sample[:,:2].T)),LIMIT)
        _,dest=targets(db,net,category,entries,set(meta["fitness"]))
        for graph,limit in [(net.matrix,3),(small,3),(net.matrix,1)]:
            selected=[n for n in dest if limit==3 or inner.covers(s.Point(net.xy[n]))]
            costs,_=reverse_costs(graph.T.tocsr(),selected,[dest[n][0] for n in selected])
            delta=np.round(costs[nodes]+offsets,1)-sample[:,2]
            if graph is net.matrix and limit==3:
                assert np.allclose(delta,0,atol=.1)
            finite=delta[np.isfinite(delta)]
            print(category,len(nodes),"graph",5 if graph is net.matrix else 3,"poi",limit,
                  "lost",len(nodes)-len(finite),"longer",sum(finite>.1),"max",max(finite,default=None))


if __name__=="__main__":
    with connect() as db:
        compare(db)
