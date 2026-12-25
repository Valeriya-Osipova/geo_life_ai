"""Count features once per study area by representative point, retaining source faults."""
import csv
from .db import connect, measured

SQL = """
WITH chosen AS (
 SELECT z.name area,o.*
 FROM pilot_zone z JOIN pilot_object o ON o.geom && z.geom
 AND ST_Covers(z.geom,ST_PointOnSurface(o.geom))
 WHERE z.id IN (1114902,1115367,1197807,1657571,2571986)
), grouped AS (
 SELECT area,category,count(*) FILTER (WHERE duplicate_of IS NULL) n,
 count(*) FILTER (WHERE name IS NULL AND duplicate_of IS NULL) unnamed,
 count(*) FILTER (WHERE (street IS NULL OR house IS NULL) AND duplicate_of IS NULL) no_address,
 count(duplicate_of) duplicates,count(*) FILTER (WHERE repaired) repaired,
 count(*) FILTER (WHERE NOT ST_IsValid(geom)) invalid
 FROM chosen GROUP BY area,category
)
SELECT z.name, c.category, coalesce(n,0),coalesce(unnamed,0),coalesce(no_address,0),
coalesce(duplicates,0),coalesce(repaired,0),coalesce(invalid,0)
FROM pilot_zone z CROSS JOIN (SELECT DISTINCT category FROM pilot_object) c
LEFT JOIN grouped g ON g.area=z.name AND g.category=c.category
WHERE z.id IN (1114902,1115367,1197807,1657571,2571986)
ORDER BY 1,2
"""


if __name__ == "__main__":
    with measured("quality"), connect() as db:
        with open("data/quality.csv","w",encoding="utf-8",newline="") as file:
            writer=csv.writer(file)
            writer.writerow(["area","category","objects","unnamed","incomplete_address",
                             "duplicates","repaired","invalid"])
            writer.writerows(db.execute(SQL))
        print(db.execute("""SELECT category,count(*)-count(duplicate_of),count(duplicate_of),
                            count(*) FILTER (WHERE repaired) FROM pilot_object GROUP BY 1 ORDER BY 1""").fetchall())
        print(db.execute("""SELECT id,name,version, round(ST_Area(geom::geography)/1e6::numeric)
                            FROM pilot_zone ORDER BY id""").fetchall())
        print(db.execute("""SELECT pg_database_size(current_database()),pg_total_relation_size('pilot_object'),
                                  pg_total_relation_size('pilot_zone')""").fetchone())
