import sys
from math import isclose

import h3
import psycopg
import pytest
from pyproj import Transformer
from shapely.geometry import Point, box


def test_runtime():
    assert sys.version_info[:2] == (3, 12)
    assert sys.prefix != sys.base_prefix
    assert psycopg.__version__.startswith("3.")


def test_h3():
    lat, lon = 59.94, 30.32
    cell = h3.latlng_to_cell(lat, lon, 9)
    assert h3.is_valid_cell(cell)
    assert h3.get_resolution(cell) == 9
    assert h3.latlng_to_cell(*h3.cell_to_latlng(cell), 9) == cell


def test_geometry():
    area = box(0, 0, 2, 2).intersection(box(1, 1, 3, 3))
    assert area.is_valid and isclose(area.area, 1)
    assert area.contains(Point(1.5, 1.5))


def test_crs():
    forward = Transformer.from_crs(4326, 32636, always_xy=True)
    inverse = Transformer.from_crs(32636, 4326, always_xy=True)
    lon, lat = 30.32, 59.94
    x, y = forward.transform(lon, lat, errcheck=True)
    assert 340000 < x < 360000 and 6600000 < y < 6700000
    assert inverse.transform(x, y, errcheck=True) == pytest.approx((lon, lat), abs=1e-8)
