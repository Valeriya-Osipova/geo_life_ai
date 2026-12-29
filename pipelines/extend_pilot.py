"""Add malls and city districts to the existing 261224 snapshot without replacing it."""
import gzip
from .extract import extract
from .import_osm import LOAD, DEDUP
from .db import connect

from .scoring import DISTRICTS


def publish():
    with connect() as db, gzip.open("data/mall-261224.csv.gz") as stream:
        db.execute(LOAD)
        with db.cursor().copy("COPY stage FROM STDIN WITH (FORMAT CSV)") as copy:
            copy.write(stream.read())
        districts=dict(db.execute("""SELECT s.id,s.version FROM stage s JOIN pilot_zone z
            ON z.id=337422 WHERE s.category='zone' AND ST_IsValid(s.geom)
            AND ST_Area(ST_Intersection(s.geom,z.geom))>ST_Area(s.geom)*.99"""))
        if districts!={r["id"]:r["version"] for r in DISTRICTS}:
            raise ValueError("Check district boundaries against snapshot")
        db.execute("""INSERT INTO pilot_zone SELECT id,version,name,geom FROM stage
            WHERE category='zone' AND id=ANY(%s) ON CONFLICT DO NOTHING""",(list(districts),))
        # One primitive also represents a sports facility. Keep both meanings.
        db.execute("CREATE TABLE IF NOT EXISTS pilot_mall (LIKE pilot_object INCLUDING ALL)")
        db.execute("""INSERT INTO pilot_mall
            SELECT s.kind,s.id,s.version,s.category,s.name,s.street,s.house,s.access,s.highway,s.geom,false,NULL
            FROM stage s JOIN pilot_zone z ON z.id=3000 AND ST_Intersects(s.geom,z.geom)
            WHERE s.category='mall' AND ST_IsValid(s.geom) ON CONFLICT DO NOTHING""")
        db.execute(DEDUP.replace("pilot_object","pilot_mall"))
        print("districts",len(districts),"malls, duplicates",db.execute(
            "SELECT count(*),count(duplicate_of) FROM pilot_mall").fetchone())


if __name__=="__main__":
    extract(True)
    publish()
