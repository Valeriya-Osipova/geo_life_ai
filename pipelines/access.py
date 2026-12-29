"""Reverse multi-source shortest paths with explicit last-metre costs."""
from collections import Counter
import json
from time import monotonic

import numpy as np
from psycopg.types.json import Jsonb
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
import shapely as s

from .db import connect, measured
from .grid import TO
from .network import Network, ROOT
from .registry import CATEGORIES, LIMIT, SPEED

RUN=f"261224-r9-v3-{SPEED}-{LIMIT}"


def reverse_costs(reverse, nodes, offsets):
    """Attach one virtual source per target, carrying its connector cost."""
    n=reverse.shape[0]
    starts=np.arange(n,n+len(nodes),dtype=np.int32)
    matrix=csr_matrix((np.r_[reverse.data,offsets],
                       np.r_[reverse.indices,np.asarray(nodes,dtype=np.int32)],
                       np.r_[reverse.indptr,reverse.nnz+np.arange(1,len(nodes)+1,dtype=np.int32)]),
                      shape=(n+len(nodes),n+len(nodes)))
    costs,_,sources=dijkstra(matrix,indices=starts,min_only=True,return_predecessors=True)
    return costs[:n],sources[:n]-n


def access_points(geom, entries):
    if geom.geom_type=="Point":
        return np.array(geom.coords),"osm_point"
    border=geom.boundary if geom.geom_type in ("Polygon","MultiPolygon") else geom
    gates=entries.query(border,predicate="dwithin",distance=2)
    if len(gates):
        return s.get_coordinates(entries.geometries[np.sort(gates)]),"mapped_entrance"
    # No gate in OSM. Sample the perimeter and keep only short clear approaches.
    coords=s.get_coordinates(s.segmentize(border,25))
    return coords[::max(1,len(coords)//256)],"estimated_perimeter"


def targets(db,net,key,entries,fitness):
    table="pilot_mall" if key=="mall" else "pilot_object"
    rows=db.execute(f"""SELECT kind||id,ST_AsBinary(ST_Transform(geom,32636))
        FROM {table} WHERE category=%s AND duplicate_of IS NULL
        AND coalesce(access,'') NOT IN ('no','private','military')
        ORDER BY kind,id""",("sport" if key=="fitness" else key,))
    best={}
    count=0
    points,labels=[],[]

    def flush():
        if not points:
            return
        coords=np.concatenate(points)
        nodes,dist=net.snap(coords,LIMIT)
        for node,d,(oid,method) in zip(nodes,dist,labels):
            if node<0 or (method=="estimated_perimeter" and d>25):
                continue
            best[node]=min(best.get(node,(np.inf,"","")),(float(d),oid,method))
        points.clear()
        labels.clear()

    for oid,wkb in rows:
        if key=="fitness" and oid not in fitness:
            continue
        count+=1
        coords,method=access_points(s.from_wkb(bytes(wkb)),entries)
        points.append(coords)
        labels.extend([(oid,method)]*len(coords))
        if len(labels)>=6000:
            flush()
    flush()
    return count,best


def result(node,offset,count,values,costs,source):
    if node<0:
        return dict(status="MISSING",reason="snap_failed")
    if not count:
        return dict(status="ABSENT",reason="no_mapped_target")
    if not values:
        return dict(status="MISSING",reason="no_access_point")
    if not np.isfinite(costs[node]):
        return dict(status="UNREACHABLE",reason="no_path_in_graph")
    meters=float(costs[node]+offset)
    _,oid,method=values[source[node]]
    return dict(status="VALID",m=round(meters,1),min=round(meters*0.06/SPEED,2),osm=oid,access=method)


def build():
    with connect() as db:
        existing,complete=db.execute("""SELECT bool_and(run IS NOT DISTINCT FROM %s),
            bool_and(coalesce(walks ? 'mall',false)) FROM walk_cell""",(RUN,)).fetchone()
        if existing and complete:
            print("Using",RUN)
            return
        cells=db.execute("""SELECT h3,ST_X(origin),ST_Y(origin),suitability
            FROM walk_cell ORDER BY h3""").fetchall()
        net=Network()
        meta=json.loads((ROOT/"source.json").read_text())
        entries=s.STRtree(s.points(np.column_stack(TO.transform(*np.array(meta["entries"]).T))))
        fitness=set(meta["fitness"])
        reverse=net.matrix.T.tocsr()
        origins=np.column_stack(TO.transform(*np.array([r[1:3] for r in cells]).T))
        nodes,offsets=net.snap(origins,LIMIT)
        nearest,_=net.lookup.query(origins)
        print("Snapped",Counter(r[3] for i,r in enumerate(cells) if nodes[i]>=0),flush=True)
        results=[{} for _ in cells]
        failures=[]
        for key in (["mall"] if existing else CATEGORIES):
            start=monotonic()
            count,points=targets(db,net,key,entries,fitness)
            if key=="mall" and not points:
                raise ValueError("Run pipelines.extend_pilot before access")
            values=list(points.values())
            costs=source=None
            try:
                if points:
                    costs,source=reverse_costs(reverse,list(points),[v[0] for v in values])
                components=set(net.labels[list(points)]) if points else set()
                for i,(node,dist) in enumerate(zip(nodes,offsets)):
                    record=result(node,dist,count,values,costs,source)
                    if node<0:
                        record["reason"]="outside_snap_limit" if nearest[i]>=LIMIT else "blocked_connectors"
                    elif record["status"]=="UNREACHABLE":
                        record["reason"]="no_directed_path" if net.labels[node] in components else "isolated_component"
                    results[i][key]=record
            except (ArithmeticError, ValueError, IndexError) as exc:
                failures.append(key)
                for row in results:
                    row[key]=dict(status="ERROR",reason=type(exc).__name__)
            print(key,count,len(points),Counter(r[key]["status"] for r in results),
                  round(monotonic()-start,2),flush=True)
        db.execute("""CREATE TEMP TABLE access_batch(h3 text, walks jsonb, snap_m float8,
                       component int) ON COMMIT DROP""")
        with db.cursor().copy("COPY access_batch FROM STDIN") as copy:
            for i,(cell,node,dist) in enumerate(zip(cells,nodes,offsets)):
                copy.write_row((cell[0],Jsonb(results[i]),float(dist) if node>=0 else None,
                                int(net.labels[node]) if node>=0 else None))
        if failures:
            raise ValueError(f"Calculation failed for {failures}")
        db.execute("""UPDATE walk_cell c SET walks=coalesce(c.walks,'{}'::jsonb)||b.walks,snap_m=b.snap_m,
                       component=b.component, run=%s FROM access_batch b WHERE b.h3=c.h3""",
                   (RUN,))


if __name__=="__main__":
    with measured("access"):
        build()
