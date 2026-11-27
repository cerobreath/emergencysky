from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .geo import EARTH_R_KM
from .warning import ellipse_polygon


@dataclass
class PopulationGrid:
    latitude: np.ndarray
    longitude: np.ndarray
    population: np.ndarray
    bounds: tuple[float, float, float, float]

    @classmethod
    def load(cls, path: Path) -> PopulationGrid | None:
        if not path.exists():
            return None
        with np.load(path, allow_pickle=False) as data:
            latitude, longitude = np.meshgrid(data["latitude"], data["longitude"], indexing="ij")
            population = data["population"]
            if population.shape != latitude.shape or not np.isfinite(population).all() or (population < 0).any():
                raise ValueError("invalid population grid")
            occupied = population > 0
            return cls(latitude[occupied], longitude[occupied], population[occupied], tuple(data["bounds"]))

    def people_in_zone(self, ellipse: dict) -> int | None:
        west, south, east, north = self.bounds
        if any(not south <= lat <= north or not west <= lon <= east for lat, lon in ellipse_polygon(ellipse, 128)):
            return None
        lat0 = np.radians(ellipse["latitude_deg"])
        lat = np.radians(self.latitude)
        delta = np.radians(self.longitude - ellipse["longitude_deg"])
        haversine = np.sin((lat - lat0) / 2) ** 2 + np.cos(lat0) * np.cos(lat) * np.sin(delta / 2) ** 2
        distance = 2 * EARTH_R_KM * np.arcsin(np.sqrt(np.clip(haversine, 0, 1)))
        bearing = np.arctan2(np.sin(delta) * np.cos(lat),
                             np.cos(lat0) * np.sin(lat) - np.sin(lat0) * np.cos(lat) * np.cos(delta))
        angle = bearing - np.radians(ellipse["bearing_deg"])
        inside = ((distance * np.cos(angle) / ellipse["semi_major_km"]) ** 2
                  + (distance * np.sin(angle) / ellipse["semi_minor_km"]) ** 2 <= 1 + 1e-10)
        return round(float(self.population[inside].sum()))
