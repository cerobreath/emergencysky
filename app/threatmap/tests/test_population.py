import importlib.util
import shutil
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_bounds

from threatmap.alert import address_alert_text
from threatmap.config import DATA_DIR
from threatmap.population import PopulationGrid
from threatmap.risk import AddressRisk, RiskModel, default_risk_model, ellipse_contains


def test_ghsl_chernihiv_city_ellipse_exceeds_one_hundred_thousand():
    grid = PopulationGrid.load(DATA_DIR / "ghsl_chernihiv_1km.npz")
    ellipse = dict(latitude_deg=51.5, longitude_deg=31.29, semi_major_km=15, semi_minor_km=15, bearing_deg=0)
    people = grid.people_in_zone(ellipse)
    assert 100_000 < people < 400_000


def test_population_grid_matches_shared_spherical_ellipse_geometry(track):
    model = default_risk_model()
    ellipse = model.ellipse(track)
    grid = model.population
    reference = sum(people for lat, lon, people in zip(grid.latitude, grid.longitude, grid.population)
                    if ellipse_contains(ellipse, lat, lon))
    assert model.people_in_zone(ellipse) == round(reference)


def test_missing_population_file_omits_line_without_falling_back_to_prior(track, tmp_path):
    for name in ("aci_ellipse.json", "risk_prior_h3r7.csv", "targeting_metadata.json"):
        shutil.copyfile(DATA_DIR / name, tmp_path / name)
    model = RiskModel(tmp_path)
    ellipse = model.ellipse(track)
    assert model.people_in_zone(ellipse) is None
    text = address_alert_text(track, AddressRisk(True, (1, 2), "high", True), ellipse, track.updated_ts, 1)
    assert "людей у зоні" not in text


@pytest.mark.parametrize(("people", "formatted"), [(123_456, "≈123 500 людей у зоні"),
                                                  (123_449, "≈123 400 людей у зоні"),
                                                  (123_450, "≈123 500 людей у зоні"), (0, "≈0 людей у зоні")])
def test_population_line_uses_space_grouping_and_hundreds(track, people, formatted):
    risk = AddressRisk(True, (1, 2), "high", True, people)
    text = address_alert_text(track, risk, default_risk_model().ellipse(track), track.updated_ts, 1)
    assert formatted in text.splitlines()[1].split(" · ")


def test_population_precomputation_sums_counts_preserves_edges_and_ignores_nodata(tmp_path):
    script = Path(__file__).resolve().parents[3] / "model/chernihiv/population_grid.py"
    spec = importlib.util.spec_from_file_location("population_grid", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source, destination = tmp_path / "population.tif", tmp_path / "population.npz"
    fine = np.ones((14, 20), dtype=np.float32)
    fine[0, 0] = -9999
    fine[0, 1] = np.nan
    with rasterio.open(source, "w", driver="GTiff", height=14, width=20, count=1, dtype="float32",
                       crs="EPSG:4326", transform=from_bounds(*module.BOUNDS, 20, 14), nodata=-9999) as raster:
        raster.write(fine, 1)
    report = module.build_grid(source, destination)
    assert report["shape"] == (2, 2)
    assert report["people"] == 278
    with np.load(destination, allow_pickle=False) as data:
        assert data["population"].tolist() == [[214, 24], [36, 4]]
        assert data["epoch"].item() == 2025
        assert tuple(data["bounds"]) == module.BOUNDS
