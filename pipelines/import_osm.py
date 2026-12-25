"""Publish the pilot atomically. Only replace this importer's own snapshot."""
import gzip
from pathlib import Path
from .db import connect, measured

SCHEMA = """
CREATE TABLE IF NOT EXISTS pilot_zone (
    id bigint PRIMARY KEY, version int, name text NOT NULL,
    geom geometry(Geometry,4326) NOT NULL CHECK (ST_IsValid(geom) AND NOT ST_IsEmpty(geom))
);
CREATE TABLE IF NOT EXISTS pilot_object (
    kind char(1), id bigint, version int, category text NOT NULL,
    name text, street text, house text, access text, highway text,
    geom geometry(Geometry,4326) NOT NULL,
    repaired boolean NOT NULL, duplicate_of text,
    PRIMARY KEY (kind,id)
);
CREATE INDEX IF NOT EXISTS pilot_gix ON pilot_object USING gist(geom);
CREATE INDEX IF NOT EXISTS pilot_category ON pilot_object(category);
CREATE INDEX IF NOT EXISTS pilot_zone_gix ON pilot_zone USING gist(geom);
"""

LOAD = """
CREATE TEMP TABLE stage (
    kind text,id bigint,version int,category text,name text,street text,house text,
    access text,highway text,geom geometry(Geometry,4326)
) ON COMMIT DROP;
"""

PUBLISH = """
INSERT INTO pilot_zone
SELECT id,version,name,geom FROM stage WHERE category='zone';
INSERT INTO pilot_zone
SELECT 0,NULL,'Пилот',ST_Union(geom) FROM pilot_zone WHERE id IN (337422,1657571,2571986);
INSERT INTO pilot_zone
SELECT distance,NULL,'Буфер '||(distance/1000)||' км',
       ST_Transform(ST_Buffer(ST_Transform(geom,32636),distance),4326)
FROM pilot_zone CROSS JOIN (VALUES (3000),(5000)) d(distance) WHERE id=0;
"""

OBJECTS = """
WITH clean AS MATERIALIZED (
 SELECT *, NOT ST_IsValid(geom,0) AS invalid FROM stage WHERE category <> 'zone'
), fixed AS (
 SELECT *, CASE WHEN invalid THEN ST_MakeValid(geom) ELSE geom END AS shape FROM clean
)
INSERT INTO pilot_object
SELECT kind,id,version,category,name,street,house,access,highway,shape,invalid,NULL
FROM fixed CROSS JOIN (SELECT geom g3 FROM pilot_zone WHERE id=3000) a
CROSS JOIN (SELECT geom g5 FROM pilot_zone WHERE id=5000) b
WHERE ST_Intersects(shape, CASE WHEN category IN ('road','foot') THEN g5 ELSE g3 END);
ANALYZE pilot_object;
"""

DEDUP = """
WITH matches AS (
 SELECT pt.id, min(poly.kind || poly.id) AS ref
 FROM pilot_object pt JOIN pilot_object poly
   ON poly.geom && pt.geom AND poly.category=pt.category
  AND lower(btrim(poly.name))=lower(btrim(pt.name))
  AND (poly.house IS NULL OR pt.house IS NULL OR poly.house=pt.house)
  AND (poly.street IS NULL OR pt.street IS NULL OR poly.street=pt.street)
  AND ST_Dimension(poly.geom)=2 AND ST_Covers(poly.geom,pt.geom)
 WHERE pt.kind='n' AND pt.name IS NOT NULL AND pt.category NOT IN ('entrance','stop')
 GROUP BY pt.id HAVING count(*)=1
)
UPDATE pilot_object p SET duplicate_of=m.ref FROM matches m WHERE p.kind='n' AND p.id=m.id;
"""


def publish(db, stream):
    with db.transaction():
        db.execute("SET LOCAL max_parallel_workers_per_gather=0")
        db.execute("SET LOCAL work_mem='32MB'")
        db.execute(SCHEMA)
        db.execute(LOAD)
        with db.cursor().copy("COPY stage FROM STDIN WITH (FORMAT CSV)") as copy:
            while chunk := stream.read(1024*1024):
                copy.write(chunk)
        actual = dict(db.execute("SELECT id,version FROM stage WHERE category='zone'").fetchall())
        if actual != {337422:319,1657571:33,2571986:33,1114902:72,1115367:119,1197807:37}:
            raise ValueError(f"Unexpected boundary versions {actual}")
        db.execute("TRUNCATE pilot_zone, pilot_object")
        db.execute(PUBLISH)
        if not db.execute("""SELECT ST_Covers(ST_MakeEnvelope(29,59.45,31.25,60.4,4326),geom)
                             FROM pilot_zone WHERE id=5000""").fetchone()[0]:
            raise ValueError("Increase extraction frame")
        db.execute(OBJECTS)
        db.execute(DEDUP)
        count = db.execute("SELECT count(*),count(duplicate_of) FROM pilot_object").fetchone()
        if not count[0]:
            raise ValueError("Empty import")
        db.execute("DROP TABLE pg_temp.stage")
        return count


if __name__ == "__main__":
    with measured("import"), connect() as db, gzip.open(Path("data/pilot.csv.gz")) as f:
        print(publish(db, f))
