import argparse
import json
import math
import sys
from pathlib import Path

TARGET_MISS = 0.10
GAMMAS = (0.005, 0.02, 0.05)
WARMUP = 30


def quantile(values, q):
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(q * (len(ordered) + 1)) - 1))
    return ordered[index]


def run(pairs, gamma):
    alpha, history, misses, areas, alphas = TARGET_MISS, [], [], [], []
    for score, base_area in pairs:
        if len(history) >= WARMUP:
            level = min(max(1 - alpha, 0.0), 0.999)
            scale = quantile(history, level) if alpha > 0 else max(history) * 1.5
            miss = score > scale
            misses.append(miss)
            areas.append(base_area * scale * scale)
            alpha += gamma * (TARGET_MISS - miss)
            alphas.append(alpha)
        history.append(score)
    coverage = 1 - sum(misses) / len(misses)
    half = len(misses) // 2
    return {
        "gamma": gamma,
        "evaluated": len(misses),
        "coverage": round(coverage, 3),
        "coverage_first_half": round(1 - sum(misses[:half]) / half, 3),
        "coverage_second_half": round(1 - sum(misses[half:]) / (len(misses) - half), 3),
        "median_area_km2": round(sorted(areas)[len(areas) // 2], 1),
        "final_alpha": round(alpha, 4),
        "scale_90": quantile(history, min(max(1 - alpha, 0.0), 0.999)),
    }


def fixed(pairs):
    hits = sum(score <= 1 for score, _ in pairs[WARMUP:])
    areas = sorted(area for _, area in pairs[WARMUP:])
    return {"coverage": round(hits / len(pairs[WARMUP:]), 3), "median_area_km2": round(areas[len(areas) // 2], 1)}


def main():
    parser = argparse.ArgumentParser(description="calibrate the warning ellipse scale with adaptive conformal inference")
    parser.add_argument("pairs", type=Path, help="JSON list of [normalised_distance, base_area_km2] in time order")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "data" / "aci_ellipse.json")
    options = parser.parse_args()
    pairs = [tuple(pair) for pair in json.loads(options.pairs.read_text())]
    result = {
        "pairs": len(pairs),
        "target_coverage": 1 - TARGET_MISS,
        "fixed_ellipse": fixed(pairs),
        "aci": [run(pairs, g) for g in GAMMAS],
        "method": "adaptive conformal inference (Gibbs & Candes 2021) on the normalised ellipse distance of the next observed track point",
    }
    options.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    sys.exit(main())
