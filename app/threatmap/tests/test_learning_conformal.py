import importlib.util
import math
from pathlib import Path

import numpy as np
import pytest

from threatmap.learning.conformal import AdaptiveConformal


def test_warmup_prequential_score_and_ties():
    aci = AdaptiveConformal(warmup=3)
    assert aci.coverage is None
    assert [aci.update(score) for score in [1, 2, 3]] == [None, None, None]
    assert aci.scale == 3
    assert not aci.update(3)
    alpha = aci.alpha
    assert aci.update(100)
    assert aci.alpha == pytest.approx(alpha + 0.005 * (0.1 - 1))
    assert aci.coverage == 0.5


def test_matches_existing_aci_ellipse_run_on_same_scores():
    model_dir = Path(__file__).resolve().parents[3] / "model" / "chernihiv"
    spec = importlib.util.spec_from_file_location("aci_ellipse_compatibility", model_dir / "aci_ellipse.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rng = np.random.default_rng(9)
    scores = np.r_[rng.lognormal(0, 0.4, 200), rng.lognormal(1, 0.4, 200)]
    for gamma in [0.005, 0.02, 0.05]:
        aci = AdaptiveConformal(gamma=gamma)
        for score in scores:
            aci.update(score)
        reference = module.run([(score, 1.0) for score in scores], gamma)
        assert round(aci.coverage, 3) == reference["coverage"]
        assert round(aci.alpha, 4) == reference["final_alpha"]


def test_nonpositive_alpha_matches_existing_scale_fallback():
    aci = AdaptiveConformal(warmup=1)
    aci.update(2)
    aci.alpha = -0.01
    assert aci.scale == 3
    assert not aci.update(2.9)


def test_adapts_to_changing_scale_at_target_coverage():
    rng = np.random.default_rng(14)
    scores = np.r_[rng.lognormal(0, 0.3, 2000), rng.lognormal(1, 0.3, 2000)]
    aci = AdaptiveConformal()
    for score in scores:
        aci.update(score)
    assert abs(aci.coverage - 0.9) < 0.015
    assert aci.scale > math.exp(1)


@pytest.mark.parametrize("score", [-1, float("inf"), float("nan")])
def test_invalid_conformity_score_is_rejected(score):
    with pytest.raises(ValueError):
        AdaptiveConformal().update(score)
