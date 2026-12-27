"""H3 pilot cells. Geometry in WGS84, distances and intersections in UTM 36N."""
import argparse
from pathlib import Path

import h3
import numpy as np
import rasterio as rio
from rasterio.features import geometry_mask, geometry_window
from pyproj import Transformer
import shapely as s
from psycopg.types.json import Jsonb

from .db import connect, measured
from .registry import LIMIT

TO = Transformer.from_crs(4326,32636,always_xy=True)
BACK = Transformer.from_crs(32636,4326,always_xy=True)
COVER=Path("data/cover-2021.tif")
BASE_FIELDS=("green","built","water","residential","industrial","houses","density",
             "major_road","industry_distance","parking500")


def candidates(geom, resolution=9):
    return sorted(set(h3.polygon_to_cells_experimental(
        h3.geo_to_h3shape(geom.__geo_interface__), resolution, contain="overlap")))


def footprint(index, territory):
    hexagon=s.Polygon([(lon,lat) for lat,lon in h3.cell_to_boundary(index)])
    part=hexagon if territory.covers(hexagon) else hexagon.intersection(territory)
    if part.geom_type=="GeometryCollection":
        part=s.union_all([g for g in part.geoms if g.area>0])
    return part


def raster_values(src, shape):
    outline=shape.__geo_interface__
    w=geometry_window(src,[outline])
    values=src.read(1,window=w)
    inside=geometry_mask([outline],values.shape,src.window_transform(w),invert=True)
    pixels=values[inside]
    valid=pixels[pixels!=0]
    if not valid.size:
        return dict(green=None,built=None,water=None),0
    return dict(green=round(100*np.isin(valid,[10,20,30]).mean(),3),
                built=round(100*(valid==50).mean(),3),
                water=round(100*(valid==80).mean(),3)),round(valid.size/pixels.size,4)


def tree(db, where):
    rows=db.execute("SELECT ST_AsBinary(ST_Transform(geom,32636)) FROM pilot_object "
                    "WHERE duplicate_of IS NULL AND "+where+" ORDER BY kind,id")
    return s.STRtree(s.from_wkb([bytes(row[0]) for row in rows]))


def fraction(cell, tree):
    ids=tree.query(cell,predicate="intersects")
    if len(ids)==0:
        return 0.,[]
    pieces=s.intersection(tree.geometries[ids],cell)
    pieces=pieces[s.area(pieces)>0]
    return round(min(100.,100*s.union_all(pieces).area/cell.area),4),pieces


def representative(cell, pieces):
    center=cell.centroid
    if len(pieces):
        return min((p.representative_point() for p in pieces),
                   key=lambda p:(center.distance(p),p.x,p.y))
    return cell.representative_point()


def classify(houses, values, coverage):
    if houses:
        return "residential"
    if coverage<0.95:
        return "unknown"
    if values["water"]>=98:
        return "water"
    if values["industrial"]>=95:
        return "industrial"
    if values["built"]>=5:
        return "possible"
    return "unknown"


def nearest(point, index):
    hit=index.nearest(point)
    return None if hit is None else round(point.distance(index.geometries[hit]),1)


def choose_home(cell,choices,nodes,network,default):
    """Prefer a central dwelling whose component extends beyond the cell envelope."""
    x,y,X,Y=cell.bounds
    first=None
    for point,node in zip(choices,nodes):
        if node<0:
            continue
        if first is None:
            first=point
        a,b,A,B=network.component_bounds[network.labels[node]]
        if a<x or b<y or A>X or B>Y:
            return point
    return first if first is not None else default


def generate(db):
    from .network import Network
    network=Network()
    regions={name:s.from_wkb(bytes(wkb)) for name,wkb in db.execute(
        "SELECT name,ST_AsBinary(geom) FROM pilot_zone WHERE id IN (337422,1657571,2571986)")}
    boundary=s.union_all(list(regions.values()))
    s.prepare(boundary)
    for region in regions.values():
        s.prepare(region)
    houses=tree(db,"category='residential' AND ST_Dimension(geom)=2")
    industry=tree(db,"category='industrial' AND ST_Dimension(geom)=2")
    major=tree(db,"category='road' AND highway IN ('motorway','trunk','primary','secondary')")
    parking=tree(db,"category='parking'")
    indices=candidates(boundary)
    print("Candidates",len(indices),flush=True)
    with rio.Env(GDAL_CACHEMAX=64*1024**2),rio.open(COVER) as src:
        for index in indices:
            geom=footprint(index,boundary)
            if geom.area<=0:
                continue
            cell=s.transform(geom,TO.transform,interleaved=False)
            areas=sorted(name for name,g in regions.items() if g.intersects(geom)
                         and (g.covers(geom) or g.intersection(geom).area>0))
            residential,pieces=fraction(cell,houses)
            industrial,_=fraction(cell,industry)
            origin=representative(cell,pieces)
            if len(pieces)>1:
                # Prefer the most central building with a feasible graph connector.
                center=cell.centroid
                choices=sorted((p.representative_point() for p in pieces),
                               key=lambda p:(center.distance(p),p.x,p.y))
                nodes,_=network.snap([(p.x,p.y) for p in choices],LIMIT)
                origin=choose_home(cell,choices,nodes,network,origin)
            location=s.transform(origin,BACK.transform,interleaved=False)
            if not geom.covers(location):
                # A sliver on a curved projected edge may fall outside after inverse projection.
                inside=[s.transform(p,BACK.transform,interleaved=False).intersection(geom)
                        for p in pieces]
                location=representative(geom,[p for p in inside if p.area>0])
                origin=s.transform(location,TO.transform,interleaved=False)
            features,coverage=raster_values(src,geom)
            features.update(residential=residential,industrial=industrial,
                            houses=len(pieces),density=round(len(pieces)*1e6/cell.area,2),
                            major_road=nearest(origin,major),industry_distance=nearest(origin,industry),
                            parking500=len(parking.query(origin,predicate="dwithin",distance=500)))
            status=classify(len(pieces),features,coverage)
            yield (index,geom.wkb_hex,areas,cell.area,location.wkb_hex,
                   status,coverage,Jsonb(features))


def build(refresh=False):
    with connect() as db:
        if db.execute("SELECT to_regclass('walk_cell')").fetchone()[0] and not refresh:
            print("Using walk_cell")
            return
        db.execute("""CREATE TABLE IF NOT EXISTS walk_cell(
            h3 text primary key, geom geometry(Geometry,4326) NOT NULL CHECK(ST_IsValid(geom)),
            areas text[] NOT NULL CHECK(cardinality(areas)>0),area_m2 float8 CHECK(area_m2>0),
            origin geometry(Point,4326), suitability text, raster_fraction float8,
            metrics jsonb, walks jsonb, snap_m float8, component int, run text)""")
        db.execute("CREATE TEMP TABLE pending (LIKE walk_cell) ON COMMIT DROP")
        with connect() as reader, db.cursor().copy("COPY pending(h3,geom,areas,area_m2,origin,suitability,raster_fraction,metrics) FROM STDIN") as copy:
            for row in generate(reader):
                copy.write_row(row)
        if db.execute("SELECT count(*) FROM pending WHERE NOT ST_Covers(geom,origin)").fetchone()[0]:
            raise ValueError("Invalid origin")
        if db.execute("SELECT h3 FROM walk_cell EXCEPT SELECT h3 FROM pending LIMIT 1").fetchone():
            raise ValueError("New region requires a separate snapshot")
        db.execute("""INSERT INTO walk_cell SELECT * FROM pending
          ON CONFLICT(h3) DO UPDATE SET geom=excluded.geom, areas=excluded.areas,
          area_m2=excluded.area_m2,origin=excluded.origin,suitability=excluded.suitability,
          raster_fraction=excluded.raster_fraction,metrics=excluded.metrics,
          walks=NULL,snap_m=NULL,component=NULL,run=NULL""")
        db.execute("CREATE INDEX IF NOT EXISTS walk_cell_gix ON walk_cell USING gist(geom)")
        print(db.execute("SELECT suitability,count(*) FROM walk_cell GROUP BY 1").fetchall())


if __name__=="__main__":
    with measured("grid"):
        parser=argparse.ArgumentParser()
        parser.add_argument("--refresh",action="store_true")
        build(parser.parse_args().refresh)
