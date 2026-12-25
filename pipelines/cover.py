"""Validate all 2021 WorldCover blocks, clip to the 5 km pilot and keep class IDs."""
from collections import Counter
import json
from pathlib import Path

import numpy as np
import rasterio as rio
from rasterio.features import geometry_mask
from rasterio.windows import Window, from_bounds
from shapely import box, from_wkb, prepare

from .db import connect, measured
from .download import download

CLASSES = {0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100}
TARGET = Path("data/cover-2021.tif")


def process():
    with connect() as db:
        geom = from_wkb(bytes(db.execute(
            "SELECT ST_AsBinary(geom) FROM pilot_zone WHERE id=5000"
        ).fetchone()[0]))
    prepare(geom)
    geometry = geom.__geo_interface__
    left, bottom, right, top = geom.bounds
    scale = 12000
    x0, y0 = int(left*scale), int(np.ceil(top*scale))
    transform = rio.Affine(1/scale, 0, x0/scale, 0, -1/scale, y0/scale)
    temp = TARGET.with_suffix(".partial.tif")
    total = Counter()
    with rio.open(temp, "w", driver="GTiff", width=int(np.ceil(right*scale))-x0,
                  height=y0-int(bottom*scale), count=1, dtype="uint8", nodata=0,
                  tiled=True, blockxsize=512, blockysize=512, compress="deflate",
                  transform=transform, crs="EPSG:4326") as dst:
        dst.update_tags(source="ESA WorldCover 2021 v200", license="CC BY 4.0")
        for entry in json.loads(Path("configs/sources.json").read_text()):
            if entry["source_id"] != "worldcover":
                continue
            path = Path("data/raw/worldcover",entry["version"],entry["url"].split("/")[-1])
            if not path.exists():
                raise FileNotFoundError(path)
            download(entry)  # checks the local SHA-256 without a network request
            with rio.open(path) as src:
                if (src.crs.to_epsg() != 4326 or src.shape != (36000,36000)
                        or not np.allclose(src.bounds, entry["coverage"]["bbox"])
                        or src.dtypes != ("uint8",)):
                    raise ValueError(f"Unexpected raster {path}")
                classes = set()
                for _, block in src.block_windows(1):
                    pixels = src.read(1, window=block)
                    classes.update(np.flatnonzero(np.bincount(pixels.ravel())).tolist())
                    if not classes <= CLASSES:
                        raise ValueError(classes)
                    bounds = src.window_bounds(block)
                    rect = box(*bounds)
                    if not geom.intersects(rect):
                        continue
                    if not geom.covers(rect):
                        outside = geometry_mask([geometry], pixels.shape,
                                                src.window_transform(block))
                        pixels[outside] = 0
                    offset = from_bounds(*bounds, transform)
                    x, y = round(offset.col_off), round(offset.row_off)
                    startx, starty = max(0,x), max(0,y)
                    crop = pixels[starty-y:min(pixels.shape[0],dst.height-y),
                                  startx-x:min(pixels.shape[1],dst.width-x)]
                    if not crop.size:
                        continue
                    dst.write(crop, 1, window=Window(startx,starty,crop.shape[1],crop.shape[0]))
                    total.update({i:int(n) for i,n in enumerate(np.bincount(crop.ravel())) if i and n})
                print(path.name, src.nodata, sorted(classes), flush=True)
    if not {10,50,80} <= total.keys():
        raise ValueError("Incomplete coverage")
    temp.replace(TARGET)
    print(total, TARGET.stat().st_size)


if __name__ == "__main__":
    with measured("WorldCover"), rio.Env(GDAL_CACHEMAX=64*1024**2):
        process()
