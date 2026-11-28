from __future__ import annotations

import csv
import json
from dataclasses import dataclass

from .config import DATA_DIR


def ring_contains(ring, latitude: float, longitude: float) -> bool:
    inside = False
    for first, second in zip(ring, [*ring[1:], ring[0]], strict=True):
        x1, y1 = first[:2]
        x2, y2 = second[:2]
        if (y1 > latitude) != (y2 > latitude) and longitude < (x2 - x1) * (latitude - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


@dataclass(frozen=True)
class Hromada:
    name_uk: str
    pcode: str
    latitude: float
    longitude: float


class Hromadas:
    def __init__(self, data_dir=DATA_DIR):
        with (data_dir / "hromadas_chernihiv.csv").open(encoding="utf-8") as stream:
            self.rows = [Hromada(row["name_uk"], row["pcode"], float(row["latitude"]), float(row["longitude"]))
                         for row in csv.DictReader(stream)]
        self.by_pcode = {row.pcode: row for row in self.rows}
        boundaries = data_dir / "hromadas_chernihiv.geojson"
        self.features = json.loads(boundaries.read_text())["features"] if boundaries.exists() else []

    def locate(self, latitude: float, longitude: float) -> str | None:
        for feature in self.features:
            geometry = feature["geometry"]
            polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
            for polygon in polygons:
                if ring_contains(polygon[0], latitude, longitude) and not any(
                    ring_contains(hole, latitude, longitude) for hole in polygon[1:]
                ):
                    return feature["properties"]["pcode"]
        return None
