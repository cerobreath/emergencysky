import numpy as np


def _positive_vector(values, name):
    result = np.asarray(values, dtype=float)
    if result.ndim != 1 or not len(result) or not np.isfinite(result).all() or (result <= 0).any():
        raise ValueError(f"{name} must be a finite positive vector")
    return result.copy()


def _counts(values, shape):
    result = np.asarray(values, dtype=float)
    if result.shape != shape or not np.isfinite(result).all() or (result < 0).any():
        raise ValueError("counts must be a finite nonnegative vector of the configured size")
    return result


class OnlineDirichlet:
    def __init__(self, alpha0, half_life_days=180, alpha=None):
        self.alpha0 = _positive_vector(alpha0, "alpha0")
        if not np.isfinite(half_life_days) or half_life_days <= 0:
            raise ValueError("half life must be positive")
        self.decay = 0.5 ** (1 / half_life_days)
        self.alpha = self.alpha0.copy() if alpha is None else _positive_vector(alpha, "alpha")
        if self.alpha.shape != self.alpha0.shape or (self.alpha < self.alpha0).any():
            raise ValueError("initial alpha must be at least alpha0")

    @property
    def probabilities(self):
        return self.alpha / self.alpha.sum()

    def update(self, counts):
        daily_counts = _counts(counts, self.alpha.shape)
        self.alpha = np.maximum(self.alpha0, self.decay * self.alpha + daily_counts)
        return self.probabilities.copy()


class BayesianChangepoint:
    def __init__(self, alpha0, hazard=1 / 90, short_run_days=7, alarm_probability=0.5):
        self.alpha0 = _positive_vector(alpha0, "alpha0")
        if not 0 < hazard < 1 or short_run_days < 1 or not 0 < alarm_probability < 1:
            raise ValueError("invalid changepoint settings")
        self.hazard = hazard
        self.short_run_days = short_run_days
        self.alarm_probability = alarm_probability
        self.run_probabilities = np.array([1.0])
        self.parameters = self.alpha0[None, :].copy()
        self.days = 0
        self.short_run_probability = 1.0
        self.alarm = False

    def update(self, counts):
        daily_counts = _counts(counts, self.alpha0.shape)
        if not np.equal(daily_counts, np.floor(daily_counts)).all():
            raise ValueError("Dirichlet-multinomial counts must be integers")
        log_predictive = np.zeros(len(self.run_probabilities))
        for category, count in enumerate(daily_counts.astype(int)):
            for offset in range(count):
                log_predictive += np.log(self.parameters[:, category] + offset)
        totals = self.parameters.sum(axis=1)
        for offset in range(int(daily_counts.sum())):
            log_predictive -= np.log(totals + offset)
        with np.errstate(divide="ignore"):
            log_joint = np.log(self.run_probabilities) + log_predictive
        log_next = np.r_[np.logaddexp.reduce(log_joint) + np.log(self.hazard),
                         log_joint + np.log1p(-self.hazard)]
        self.run_probabilities = np.exp(log_next - np.logaddexp.reduce(log_next))
        self.parameters = np.vstack([self.alpha0, self.parameters + daily_counts])
        self.days += 1
        self.short_run_probability = float(self.run_probabilities[:self.short_run_days].sum())
        self.alarm = self.days >= self.short_run_days and self.short_run_probability > self.alarm_probability
        return self.alarm
