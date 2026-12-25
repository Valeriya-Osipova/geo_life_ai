"""Report candidate named boundaries without assuming that names are unique."""
import json
from pathlib import Path

import osmium as o

NAMES = {"Санкт-Петербург", "Мурино", "Кудрово", "Центральный район",
         "Приморский район", "Купчино", "округ Купчино"}


def source():
    entry = json.loads(Path("configs/sources.json").read_text())[0]
    path = Path("data/raw", entry["source_id"], entry["version"], entry["url"].split("/")[-1])
    manifest = json.loads(Path(str(path)+".json").read_text())
    if manifest["verification_status"] != "verified" or path.stat().st_size != entry["size_bytes"]:
        raise ValueError("Check PBF before extraction")
    return str(path)


if __name__ == "__main__":
    for obj in o.FileProcessor(source(), o.osm.RELATION | o.osm.WAY).with_filter(
        o.filter.TagFilter(*[("name", name) for name in NAMES])
    ):
        if "boundary" in obj.tags or "place" in obj.tags or obj.is_relation():
            print(obj.type_str(), obj.id, obj.version, obj.timestamp, dict(obj.tags))
