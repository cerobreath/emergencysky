from math import isfinite, log, sqrt

import numpy as np


def _bounded(value):
    if not isfinite(value) or not 0 <= value <= 1:
        raise ValueError("stream observations must lie in [0, 1]")
    return float(value)


class ADWIN:
    def __init__(self, delta=0.002, min_subwindow=5):
        if not 0 < delta < 1 or min_subwindow < 1:
            raise ValueError("invalid ADWIN settings")
        self.delta = delta
        self.min_subwindow = min_subwindow
        self.window = []
        self.drift = False

    @property
    def mean(self):
        return sum(self.window) / len(self.window) if self.window else 0.0

    def update(self, x):
        self.window.append(_bounded(x))
        self.drift = False
        while len(self.window) >= 2 * self.min_subwindow:
            size = len(self.window)
            cuts = np.arange(self.min_subwindow, size - self.min_subwindow + 1)
            cumulative = np.cumsum(self.window)
            inverse_m = 1 / cuts + 1 / (size - cuts)
            epsilon = np.sqrt(0.5 * log(4 * size / self.delta) * inverse_m)
            differences = np.abs(cumulative[cuts - 1] / cuts -
                                 (cumulative[-1] - cumulative[cuts - 1]) / (size - cuts))
            significant = np.flatnonzero(differences > epsilon)
            if not len(significant):
                break
            cut = int(cuts[significant[np.argmax((differences - epsilon)[significant])]])
            self.window = self.window[cut:]
            self.drift = True
        return self.drift


class DDM:
    def __init__(self, min_instances=30):
        if min_instances < 2:
            raise ValueError("DDM needs at least two warm-up observations")
        self.min_instances = min_instances
        self._reset()

    def _reset(self):
        self.count = 0
        self.total = 0.0
        self.minimum_mean = float("inf")
        self.minimum_std = float("inf")
        self.warning = False
        self.drift = False

    def update(self, x):
        value = _bounded(x)
        if self.drift:
            self._reset()
        self.count += 1
        self.total += value
        mean = self.total / self.count
        std = sqrt(mean * (1 - mean) / self.count)
        self.warning = False
        if self.count < self.min_instances:
            return False
        if mean + std < self.minimum_mean + self.minimum_std:
            self.minimum_mean, self.minimum_std = mean, std
        worsening = mean > self.minimum_mean
        self.warning = worsening and mean + std >= self.minimum_mean + 2 * self.minimum_std
        self.drift = worsening and mean + std >= self.minimum_mean + 3 * self.minimum_std
        return self.drift
