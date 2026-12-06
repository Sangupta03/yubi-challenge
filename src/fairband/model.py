"""Two-layer spread model.

Layer 1  Robust ridge curve (Huber IRLS) over bond features, recency and size weighted.
Layer 2  Exact Gaussian posterior of the bond's residual from trades of the same issuer:

    Cov(r_a, r_b) = tau_i^2 + tau_b^2 [same bond] + q * min(age_a, age_b)      (random-walk drift)
                    + delta_ab * noise_a^2

The drift term is Brownian covariance measured backwards from the valuation date, so two old
trades share their staleness instead of counting as independent evidence.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .bonds import year_fraction
from .data import RATINGS, Bond
from .linalg import cholesky, forward, solve_spd

WINDOW_DAYS = 120      # business days of history used
HALF_LIFE = 30.0       # recency half-life of the curve fit
MAX_OBS = 40           # most recent trades per issuer used in layer 2
HUBER_K = 1.5
OUTLIER_Z = 4.0


@dataclass(frozen=True)
class Obs:
    day: int           # business-day index
    bond_id: str
    issuer: str
    spread: float
    volume: float
    x: tuple[float, ...]


class Features:
    """Fixed, ordered design vector. Sectors are learned from the data."""

    def __init__(self, sectors: list[str]):
        self.sectors = sorted(set(sectors))

    def __call__(self, b: Bond, on) -> tuple[float, ...]:
        r = RATINGS.index(b.rating) / 4.0
        t = max(year_fraction(on, b.maturity, "ACT/365"), 0.02)
        return (1.0, r, r * r, math.log1p(t), t / 10.0, float(b.secured), float(b.subordinated),
                *[float(b.sector == s) for s in self.sectors])


def robust_ridge(rows, weights, targets, ridge=0.05, iterations=5):
    """Huber IRLS. Returns (coefficients, robust residual scale)."""
    p = len(rows[0])
    robust = [1.0] * len(rows)
    beta, scale = [0.0] * p, 1.0
    for _ in range(iterations):
        a = [[0.0] * p for _ in range(p)]
        c = [0.0] * p
        for x, w, y, h in zip(rows, weights, targets, robust):
            wh = w * h
            for i in range(p):
                if x[i]:
                    v = wh * x[i]
                    ai = a[i]
                    for j in range(i + 1):
                        ai[j] += v * x[j]
                    c[i] += v * y
        for i in range(p):
            for j in range(i):
                a[j][i] = a[i][j]
            a[i][i] += ridge if i else 1e-9
        beta = solve_spd(a, c)
        res = [y - sum(bi * xi for bi, xi in zip(beta, x)) for x, y in zip(rows, targets)]
        mad = sorted(abs(e) for e in res)[len(res) // 2]
        scale = max(1.4826 * mad, 1e-5)
        robust = [min(1.0, HUBER_K * scale / max(abs(e), 1e-12)) for e in res]
    return beta, scale


@dataclass(frozen=True)
class Hyper:
    tau_issuer: float = 0.0030
    tau_bond: float = 0.0015
    noise: float = 0.0012
    drift: float = 0.00025   # std-dev of the random walk per sqrt(business day)


@dataclass
class Posterior:
    mean: float                        # spread, decimal
    sd: float                          # uncertainty of the fair spread
    curve: float                       # layer-1 part of the mean
    own_trades: int
    peer_trades: int
    ledger: list[tuple[int, str, float, float]]   # (day, bond_id, residual, contribution)


class SpreadModel:
    def __init__(self, observations: list[Obs], asof: int, hyper: Hyper | None = None):
        """Fit using only observations strictly before business day `asof`."""
        used = [o for o in observations if asof - WINDOW_DAYS <= o.day < asof]
        if len(used) < 50:
            raise ValueError(f"need at least 50 trades to fit, got {len(used)}")
        self.asof = asof
        weights = [0.5 ** ((asof - o.day) / HALF_LIFE) * min(math.sqrt(o.volume), 3.0) / 2.0
                   for o in used]
        self.beta, self.scale = robust_ridge([o.x for o in used], weights, [o.spread for o in used])
        self.set_history(used)
        self.hyper = hyper or Hyper()

    def set_history(self, observations: list[Obs]) -> None:
        """Replace the layer-2 evidence (chronological order) without refitting the curve."""
        grouped: dict[str, list[Obs]] = {}
        for o in observations:
            grouped.setdefault(o.issuer, []).append(o)
        self.by_issuer = {k: v[-MAX_OBS:] for k, v in grouped.items()}

    def curve_spread(self, x) -> float:
        return sum(b * v for b, v in zip(self.beta, x))

    def _system(self, obs: list[Obs], asof: int):
        h = self.hyper
        res = [o.spread - self.curve_spread(o.x) for o in obs]
        # gate off-market prints against the issuer's own median residual
        centre = sorted(res)[len(res) // 2] if len(res) >= 3 else 0.0
        limit = OUTLIER_Z * math.sqrt(self.scale ** 2 + (h.tau_bond ** 2 if len(res) >= 3 else h.tau_issuer ** 2))
        keep = [i for i, r in enumerate(res) if abs(r - centre) <= limit]
        obs, res = [obs[i] for i in keep], [res[i] for i in keep]
        ages = [max(asof - o.day, 1) for o in obs]
        n = len(obs)
        k = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1):
                v = h.tau_issuer ** 2 + h.drift ** 2 * min(ages[i], ages[j])
                if obs[i].bond_id == obs[j].bond_id:
                    v += h.tau_bond ** 2
                k[i][j] = k[j][i] = v
            k[i][i] += h.noise ** 2 / min(max(obs[i].volume, 0.25), 9.0) ** 0.5
        return obs, res, k

    def predict(self, bond_id: str, issuer: str, x, asof: int | None = None,
                exclude_own: bool = False) -> Posterior:
        asof = self.asof if asof is None else asof
        h = self.hyper
        curve = self.curve_spread(x)
        prior_var = h.tau_issuer ** 2 + h.tau_bond ** 2
        obs = [o for o in self.by_issuer.get(issuer, [])
               if o.day < asof and not (exclude_own and o.bond_id == bond_id)]
        if obs:
            obs, res, k = self._system(obs, asof)
        if not obs:
            return Posterior(curve, math.sqrt(prior_var), curve, 0, 0, [])
        cross = [h.tau_issuer ** 2 + (h.tau_bond ** 2 if o.bond_id == bond_id else 0.0) for o in obs]
        low = cholesky(k)
        half = forward(low, cross)
        half_r = forward(low, res)
        shift = sum(a * b for a, b in zip(half, half_r))
        var = max(prior_var - sum(a * a for a in half), 1e-10)
        weights = [0.0] * len(obs)
        n = len(obs)
        for i in range(n - 1, -1, -1):
            weights[i] = (half[i] - sum(low[m][i] * weights[m] for m in range(i + 1, n))) / low[i][i]
        ledger = [(o.day, o.bond_id, r, w * r) for o, r, w in zip(obs, res, weights)]
        own = sum(o.bond_id == bond_id for o in obs)
        return Posterior(curve + shift, math.sqrt(var), curve, own, len(obs) - own, ledger)

    def log_likelihood(self, hyper: Hyper) -> float:
        """Marginal likelihood of issuer residual blocks (constant dropped)."""
        previous, self.hyper = self.hyper, hyper
        total = 0.0
        for obs in self.by_issuer.values():
            kept, res, k = self._system(obs, self.asof)
            if not kept:
                continue
            low = cholesky(k)
            z = forward(low, res)
            total -= 0.5 * sum(v * v for v in z) + sum(math.log(low[i][i]) for i in range(len(low)))
        self.hyper = previous
        return total

    def tune(self, sweeps: int = 2) -> Hyper:
        """Coordinate search on the marginal likelihood; deterministic."""
        best = self.hyper
        score = self.log_likelihood(best)
        for _ in range(sweeps):
            for name in ("tau_issuer", "tau_bond", "noise", "drift"):
                for factor in (0.6, 1.6):
                    trial = Hyper(**{**best.__dict__, name: getattr(best, name) * factor})
                    value = self.log_likelihood(trial)
                    if value > score:
                        best, score = trial, value
        self.hyper = best
        return best
