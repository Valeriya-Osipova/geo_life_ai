import os
import time
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql


def connect():
    return psycopg.connect(
        host=os.environ["PGHOST"],
        port=int(os.environ["PGPORT"]),
        dbname="lifemap",
        user="lifemap_admin",
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=3,
    )


def test_database():
    with connect() as db:
        assert db.info.server_version // 10000 == 17
        version, = db.execute("SELECT postgis_full_version()").fetchone()
        assert 'POSTGIS="3.5.' in version


def test_spatial_sql():
    with connect() as db:
        distance, srid = db.execute("""
            SELECT ST_Distance(ST_Point(0, 0), ST_Point(3, 4)),
                   ST_SRID(ST_Transform(ST_SetSRID(ST_Point(30.32, 59.94), 4326), 32636))
        """).fetchone()
        assert (distance, srid) == (5, 32636)


@pytest.mark.restart
def test_persistence():
    # Only the host controls Docker. Signal it after the INSERT is committed.
    assert os.environ["PGHOST"] == "db"
    marker = uuid4()
    table = sql.Identifier("public", "smoke_" + marker.hex)
    with connect() as db:
        before, = db.execute("SELECT pg_postmaster_start_time()").fetchone()
        db.execute(sql.SQL("CREATE TABLE {} (id uuid)").format(table))
        db.execute(sql.SQL("INSERT INTO {} VALUES (%s)").format(table), (marker,))

    try:
        print("\nLIFEMAP_READY_FOR_RESTART", flush=True)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            time.sleep(0.5)
            try:
                with connect() as db:
                    after, value = db.execute(
                        sql.SQL("SELECT pg_postmaster_start_time(), id FROM {}").format(table)
                    ).fetchone()
                    if after > before:
                        assert value == marker
                        return
            except psycopg.OperationalError:
                continue
        pytest.fail("No PostgreSQL restart detected within 90 seconds")
    finally:
        with connect() as db:
            db.execute(sql.SQL("DROP TABLE {}").format(table))
