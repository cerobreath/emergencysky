from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import from_bounds

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "var/ghsl/GHS_POP_E2025_GLOBE_R2023A_4326_3ss_V1_0_R4_C22.tif"
DESTINATION = ROOT / "data/ghsl_chernihiv_1km.npz"
BOUNDS = (30.4, 50.2, 33.6, 52.4)
ROWS_PER_CELL, COLUMNS_PER_CELL = 12, 18


def build_grid(source: Path = SOURCE, destination: Path = DESTINATION) -> dict:
    with rasterio.open(source) as raster:
        if raster.crs.to_epsg() != 4326:
            raise ValueError("expected a WGS84 population raster")
        window = from_bounds(*BOUNDS, raster.transform).round_offsets().round_lengths()
        fine = raster.read(1, window=window, masked=True).filled(0).astype(np.float64)
        transform = raster.window_transform(window)
    fine[~np.isfinite(fine) | (fine < 0)] = 0
    rows, columns = fine.shape
    padded = np.pad(fine, ((0, -rows % ROWS_PER_CELL), (0, -columns % COLUMNS_PER_CELL)))
    population = padded.reshape(padded.shape[0] // ROWS_PER_CELL, ROWS_PER_CELL,
                                padded.shape[1] // COLUMNS_PER_CELL, COLUMNS_PER_CELL).sum(axis=(1, 3))
    row_centres = (np.arange(population.shape[0]) * ROWS_PER_CELL
                   + np.minimum(ROWS_PER_CELL, rows - np.arange(population.shape[0]) * ROWS_PER_CELL) / 2)
    column_centres = (np.arange(population.shape[1]) * COLUMNS_PER_CELL
                      + np.minimum(COLUMNS_PER_CELL, columns - np.arange(population.shape[1]) * COLUMNS_PER_CELL) / 2)
    destination.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(destination, population=population, latitude=transform.f + row_centres * transform.e,
                        longitude=transform.c + column_centres * transform.a, bounds=np.array(BOUNDS),
                        epoch=np.array(2025), source=np.array(source.name))
    return {"shape": population.shape, "people": float(population.sum()), "bytes": destination.stat().st_size}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=DESTINATION)
    options = parser.parse_args()
    print(build_grid(options.source, options.output))


if __name__ == "__main__":
    main()
