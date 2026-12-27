"""Spatial sensitivity checks without persisting alternate grids."""
import h3
import numpy as np
import rasterio
from rasterio.features import geometry_mask, geometry_window
import shapely as s

from .db import connect
from .grid import COVER, TO, candidates, footprint, fraction, tree
from .network import Network
from .access import reverse_costs
from .registry import LIMIT


def spatial(db):
    zones={i:s.from_wkb(bytes(g)) for i,g in db.execute("select id,st_asbinary(geom) from pilot_zone")}
    boundary=zones[0]
    cells={h for h, in db.execute("select h3 from walk_cell")}
    check={h for h in candidates(boundary) if footprint(h,boundary).area>0}
    print("different",len(cells^check),len(check))
    s.prepare(boundary)
    shapes=s.from_wkb([bytes(g) for g, in db.execute("select st_asbinary(geom) from walk_cell")])
    print("outside",sum(g.difference(boundary).area>1e-12 for g in shapes[~s.covers(boundary,shapes)]))
    print(db.execute("""select
        count(*) filter(where cardinality(areas)>1),count(*) filter(where area_m2<10),
        count(*) filter(where suitability='water' and (metrics->>'houses')::int>0),
        count(*) filter(where suitability='residential' and (metrics->>'water')::float>=98)
        from walk_cell c join pilot_zone z on z.id=0 and c.geom && z.geom""").fetchone())
    houses=tree(db,"category='residential' and ST_Dimension(geom)=2")
    with rasterio.open(COVER) as src:
        for i in [1657571,2571986,1115367]:
            zone=zones[i]
            metric=s.transform(zone,TO.transform,interleaved=False)
            buildings=houses.geometries[houses.query(metric,predicate="intersects")]
            from .grid import BACK
            shapes=s.transform(buildings,BACK.transform,interleaved=False)
            w=geometry_window(src,[zone])
            a=src.read(1,window=w)
            mask=geometry_mask(shapes,a.shape,src.window_transform(w),invert=True)
            mask &= geometry_mask([zone],a.shape,src.window_transform(w),invert=True)
            pixels=a[mask & (a!=0)]
            print(i,len(pixels),np.mean(pixels==50),np.mean(np.isin(pixels,[10,20,30])))
    print("buffers",db.execute("""with edge as materialized (
      select st_transform(st_boundary(geom),32636) geom from pilot_zone where id=0),
      distances as materialized (
      select st_distance(st_transform(origin,32636),z.geom) d,walks
      from walk_cell c cross join edge z where suitability='residential')
      select count(*),count(*) filter(where (value->>'m')::float>=d+3000),
        count(*) filter(where (value->>'m')::float>=d+5000)
      from distances cross join lateral jsonb_each(walks) where value->>'status'='VALID'""").fetchone())
    net=Network()
    pois=np.array(db.execute("""select st_x(st_transform(geom,32636)),st_y(st_transform(geom,32636))
       from pilot_object where category='entrance' and duplicate_of is null and geometrytype(geom)='POINT'""").fetchall())
    nodes,d=net.snap(pois,LIMIT)
    costs,_=reverse_costs(net.matrix.T.tocsr(),nodes[nodes>=0],d[nodes>=0])
    anchors=[(30.345,59.934),(30.43,60.055),(30.51,59.907),(30.25,60.01)]
    for res in [8,9,10]:
        pairs=[]
        aligned=[None]*len(anchors)
        for j,(x,y) in enumerate(anchors):
            for h in sorted(h3.grid_disk(h3.latlng_to_cell(y,x,res),1)):
                geom=s.transform(footprint(h,boundary),TO.transform,interleaved=False)
                if geom.is_empty: continue
                pieces=fraction(geom,houses)[1]
                if not len(pieces): continue
                pts=sorted(s.point_on_surface(pieces),key=lambda p:p.distance(geom.centroid))
                nodes,ds=net.snap(s.get_coordinates([geom.representative_point(),*pts]),LIMIT)
                values=np.where(nodes>=0,costs[nodes]+ds,np.inf)
                pick=next((k for k in range(1,len(nodes)) if nodes[k]>=0),1)
                pairs.append([values[0],values[pick]])
                if h==h3.latlng_to_cell(y,x,res):
                    aligned[j]=round(float(values[pick]),1)
        print("anchor cells",aligned)
        m=np.array(pairs)
        finite=m[np.isfinite(m).all(axis=1)]
        print("r",res,len(m),np.isfinite(m).sum(axis=0),np.median(finite,axis=0),
              np.median(abs(finite[:,0]-finite[:,1])),np.max(abs(finite[:,0]-finite[:,1])))


if __name__=="__main__":
    with connect() as db:
        spatial(db)
