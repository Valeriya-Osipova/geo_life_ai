"""Compact directed graph keyed by true OSM node ids."""
from functools import cached_property
import json

import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
import shapely as s

from .db import connect, measured
from .grid import TO, BACK, tree
from .walk_source import ROOT, PAIR

RECORD=np.dtype("i8,i8,f8,f8,f8,f8,i8,u1,u1")
assert RECORD.itemsize==PAIR.size
GRAPH=ROOT/"network.npz"


def points(records):
    a=TO.transform(records["f2"],records["f3"])
    b=TO.transform(records["f4"],records["f5"])
    return np.stack((np.column_stack(a),np.column_stack(b)),axis=1)


def barriers(db, rail_only=False):
    data=np.fromfile(ROOT/"walls.bin",dtype=RECORD)
    if rail_only:
        data=data[data["f7"]==4]
    lines=s.linestrings(points(data))
    if not rail_only:
        lines=np.concatenate((lines,tree(db,"category='water'").geometries))
    return s.STRtree(lines)


def topology(pairs, xy, directions, structures):
    ids, first, inverse=np.unique(pairs.ravel(),return_index=True,return_inverse=True)
    coords=xy.reshape(-1,2)[first]
    i,j=inverse.reshape(-1,2).T
    fwd,rev=directions&1!=0,directions&2!=0
    a,b=np.r_[i[fwd],j[rev]],np.r_[j[fwd],i[rev]]
    # Parallel representations of the same directed arc must not double its cost.
    order=np.lexsort((b,a))
    keep=order[np.r_[True,(np.diff(a[order])!=0)|(np.diff(b[order])!=0)]]
    a,b=a[keep],b[keep]
    lengths=np.linalg.norm(coords[a]-coords[b],axis=1)
    matrix=csr_matrix((lengths,(a,b)),shape=(len(ids),len(ids)))
    return ids,coords,matrix,np.r_[structures[fwd],structures[rev]][keep]


def build():
    if GRAPH.exists():
        print("Using",GRAPH)
        return
    meta=json.loads((ROOT/"source.json").read_text())
    ways=np.fromfile(ROOT/"ways.bin",dtype=RECORD)
    if len(ways)!=meta["segments"]:
        raise ValueError("Incomplete topology cache")
    with connect() as db:
        boundary=s.from_wkb(bytes(db.execute(
            "SELECT ST_AsBinary(ST_Transform(geom,32636)) FROM pilot_zone WHERE id=5000").fetchone()[0]))
        water=tree(db,"category='water' AND ST_Dimension(geom)=2")
        rails=barriers(db,rail_only=True)
    s.prepare(boundary)
    rail=np.fromfile(ROOT/"walls.bin",dtype=RECORD)
    rail=rail[rail["f7"]==4]
    denied=np.union1d(meta["denied"],np.setdiff1d(np.r_[rail["f0"],rail["f1"]],meta["crossings"]))
    del rail
    keep=~(np.isin(ways["f0"],denied)|np.isin(ways["f1"],denied))
    print("Blocked node segments",len(ways)-keep.sum(),flush=True)
    for i in range(0,len(ways),30000):
        chunk=ways[i:i+30000]
        mask=keep[i:i+30000]
        xy=points(chunk)
        lines=s.linestrings(xy)
        mask &= s.covers(boundary,lines)
        normal=np.where(mask & (chunk["f8"]==0))[0]
        candidates=lines[normal]
        for obstacles in [water,rails]:
            ix,_=obstacles.query(candidates,predicate="crosses")
            mask[normal[ix]]=False
        ix,_=water.query(candidates,predicate="within")
        mask[normal[ix]]=False
    del rails,water
    ways=ways[keep]
    ids,xy,matrix,structure=topology(np.column_stack((ways["f0"],ways["f1"])),
                                        points(ways),ways["f7"],ways["f8"])
    count,labels=connected_components(matrix,directed=True,connection="weak")
    print("nodes",len(ids),"arcs",matrix.nnz,"segments",len(ways),"components",count,
          "largest",np.bincount(labels).max(),"arc types",np.bincount(structure))
    tmp=GRAPH.with_suffix(".tmp.npz")
    np.savez(tmp,ids=ids,xy=xy,labels=labels,structure=structure,data=matrix.data,
             indices=matrix.indices,indptr=matrix.indptr)
    tmp.replace(GRAPH)


class Network:
    def __init__(self):
        with np.load(GRAPH) as data:
            self.ids=data["ids"]
            self.xy=data["xy"]
            self.labels=data["labels"]
            self.structures=data["structure"]
            self.matrix=csr_matrix((data["data"],data["indices"],data["indptr"]),
                                   shape=(len(self.xy),len(self.xy)))
        self.lookup=cKDTree(self.xy)

    @cached_property
    def obstacles(self):
        with connect() as db:
            return barriers(db)

    @cached_property
    def component_bounds(self):
        size=int(self.labels.max())+1
        low=np.full((size,2),np.inf)
        high=np.full((size,2),-np.inf)
        np.minimum.at(low,self.labels,self.xy)
        np.maximum.at(high,self.labels,self.xy)
        return np.column_stack((low,high))

    def snap(self, origins, limit, *, exhaustive=True):
        """Check the nearest twelve in bulk, then any remaining candidates in range."""
        origins=np.asarray(origins)
        dist,idx=self.lookup.query(origins,k=12,distance_upper_bound=limit)
        nodes=np.full(len(origins),-1,dtype=int)
        lengths=np.full(len(origins),np.inf)
        for k in range(idx.shape[1]):
            todo=np.where((nodes<0)&np.isfinite(dist[:,k]))[0]
            if not len(todo):
                continue
            lines=s.linestrings(np.stack((origins[todo],self.xy[idx[todo,k]]),axis=1))
            safe=np.ones(len(todo),bool)
            for predicate in ("crosses","within"):
                unsafe,_=self.obstacles.query(lines,predicate=predicate)
                safe[unsafe]=False
            ok=todo[safe]
            nodes[ok]=idx[ok,k]
            lengths[ok]=dist[ok,k]
        if exhaustive:
            for i in np.flatnonzero((nodes<0)&np.isfinite(dist[:,-1])):
                more=np.setdiff1d(self.lookup.query_ball_point(origins[i],limit),idx[i])
                if not len(more):
                    continue
                d=np.linalg.norm(self.xy[more]-origins[i],axis=1)
                lines=s.linestrings(np.stack((np.broadcast_to(origins[i],(len(more),2)),self.xy[more]),axis=1))
                for predicate in ("crosses","within"):
                    blocked,_=self.obstacles.query(lines,predicate=predicate)
                    d[blocked]=np.inf
                k=d.argmin()
                if d[k]<limit:
                    nodes[i],lengths[i]=more[k],d[k]
        return nodes,lengths

    def route(self, pair, limit, speed):
        nodes,offsets=self.snap(pair,limit)
        a,b=nodes
        if min(a,b)<0:
            return {"status":"MISSING","reason":"snap_failed"}
        if self.labels[a]!=self.labels[b]:
            return {"status":"UNREACHABLE","reason":"different_components"}
        dist,pred=dijkstra(self.matrix,indices=int(a),return_predecessors=True)
        if not np.isfinite(dist[b]):
            return {"status":"UNREACHABLE","reason":"direction"}
        path=[b]
        while path[-1]!=a:
            path.append(pred[path[-1]])
        path=np.array(path[::-1])
        edge_ids=[self.matrix.indptr[i]+np.searchsorted(self.matrix.indices[
            self.matrix.indptr[i]:self.matrix.indptr[i+1]],j) for i,j in zip(path,path[1:])]
        types=self.structures[edge_ids]
        coords=np.vstack((pair[0],self.xy[path],pair[1]))
        meters=dist[b]+sum(offsets)
        return {"status":"VALID","distance_m":round(meters,1),"minutes":round(meters*0.06/speed,2),
                "snap_m":offsets.round(2).tolist(),"bridge_segments":int(sum(types==1)),
                "tunnel_segments":int(sum(types==2)),
                "geometry":{"type":"LineString","coordinates":np.column_stack(
                    BACK.transform(*coords.T)).tolist()}}


if __name__=="__main__":
    with measured("CSR build"):
        build()
