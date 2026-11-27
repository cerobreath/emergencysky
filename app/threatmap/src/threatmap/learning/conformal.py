from math import ceil, isfinite


class AdaptiveConformal:
    def __init__(self, target_coverage=0.9, gamma=0.005, warmup=30):
        if not 0 < target_coverage < 1 or not isfinite(gamma) or gamma <= 0 or warmup < 1:
            raise ValueError("invalid adaptive conformal settings")
        self.target_miss = 1 - target_coverage
        self.gamma = gamma
        self.warmup = warmup
        self.alpha = self.target_miss
        self.history = []
        self.evaluated = 0
        self.misses = 0

    @property
    def scale(self):
        if not self.history:
            return 1.0
        ordered = sorted(self.history)
        if self.alpha <= 0:
            return ordered[-1] * 1.5
        level = min(max(1 - self.alpha, 0.0), 0.999)
        index = min(len(ordered) - 1, max(0, ceil(level * (len(ordered) + 1)) - 1))
        return ordered[index]

    @property
    def coverage(self):
        return 1 - self.misses / self.evaluated if self.evaluated else None

    def update(self, score, scale=None):
        if not isfinite(score) or score < 0:
            raise ValueError("conformity scores must be finite and nonnegative")
        if scale is not None and (not isfinite(scale) or scale <= 0):
            raise ValueError("prediction scale must be finite and positive")
        miss = None
        if scale is not None or len(self.history) >= self.warmup:
            miss = score > (self.scale if scale is None else scale)
            self.evaluated += 1
            self.misses += int(miss)
            self.alpha += self.gamma * (self.target_miss - miss)
        self.history.append(float(score))
        return miss
