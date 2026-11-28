from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .geo import EARTH_R_KM


def inside_rings(latitude: np.ndarray, longitude: np.ndarray, rings: Sequence[Sequence[Sequence[float]]]) -> np.ndarray:
    inside = np.zeros(latitude.shape, dtype=bool)
    for ring in rings:
        vertices = np.asarray(ring, dtype=float)
        x1, y1 = vertices[:, 0], vertices[:, 1]
        x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
        for ax, ay, bx, by in zip(x1, y1, x2, y2, strict=True):
            if ay == by:
                continue
            crosses = (ay > latitude) != (by > latitude)
            x_at = ax + (latitude - ay) * (bx - ax) / (by - ay)
            inside ^= crosses & (longitude < x_at)
    return inside


@dataclass
class PopulationGrid:
    latitude: np.ndarray
    longitude: np.ndarray
    population: np.ndarray
    bounds: tuple[float, float, float, float]

    @classmethod
    def load(cls, path: Path, clip_rings: Sequence[Sequence[Sequence[float]]] | None = None) -> PopulationGrid | None:
        if not path.exists():
            return None
        with np.load(path, allow_pickle=False) as data:
            latitude, longitude = np.meshgrid(data["latitude"], data["longitude"], indexing="ij")
            population = data["population"]
            if population.shape != latitude.shape or not np.isfinite(population).all() or (population < 0).any():
                raise ValueError("invalid population grid")
            occupied = population > 0
            if clip_rings:
                occupied &= inside_rings(latitude, longitude, clip_rings)
            return cls(latitude[occupied], longitude[occupied], population[occupied], tuple(data["bounds"]))

    def people_in_zone(self, ellipse: dict) -> int:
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
