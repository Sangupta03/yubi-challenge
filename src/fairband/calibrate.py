"""Group-conditional conformal calibration with an adaptive miscoverage level.

score = |observed - predicted| / predicted_sd

Groups follow the evidence available (own trades, issuer peers only, none), because a bond
with no history has a different error distribution from a liquid one. The adaptive step
(Gibbs & Candes, 2021) lowers alpha after misses so bands widen when the regime changes.
"""
from __future__ import annotations

import math
from collections import deque

TIERS = ("own", "peer", "cold")
MIN_GROUP = 100


def tier_of(own_trades: int, peer_trades: int) -> str:
    return "own" if own_trades else "peer" if peer_trades else "cold"


class Conformal:
    def __init__(self, level: float = 0.90, window: int = 1500, gamma: float = 0.02,
                 adaptive: bool = True):
        if not 0.5 <= level < 1.0:
            raise ValueError("level must be in [0.5, 1)")
        self.level = level
        self.target = 1.0 - level
        self.gamma = gamma
        self.adaptive = adaptive
        self.scores = {t: deque(maxlen=window) for t in TIERS}
        self.alpha = {t: self.target for t in TIERS}

    def add(self, tier: str, score: float) -> None:
        if math.isfinite(score):
            self.scores[tier].append(score)

    def pool(self, tier: str) -> list[float]:
        own = self.scores[tier]
        if len(own) >= MIN_GROUP:
            return list(own)
        return [s for t in TIERS for s in self.scores[t]]

    def multiplier(self, tier: str) -> float:
        """Finite-sample conformal quantile: the ceil((n+1)(1-alpha))-th smallest score."""
        pool = sorted(self.pool(tier))
        if not pool:
            raise ValueError("conformal calibrator has no scores")
        n = len(pool)
        alpha = self.alpha[tier] if self.adaptive else self.target
        rank = math.ceil((n + 1) * (1.0 - alpha))
        if rank > n:                       # asked for more certainty than the data supports
            return 1.5 * pool[-1]
        return pool[max(rank, 1) - 1]

    def update(self, tier: str, misses: list[bool], scores: list[float]) -> None:
        """Feed back one day of outcomes (call after predicting that whole day)."""
        if not scores:
            return
        if self.adaptive:
            rate = sum(misses) / len(misses)
            a = self.alpha[tier] + self.gamma * (self.target - rate)
            self.alpha[tier] = min(max(a, 0.001), 0.5)
        for s in scores:
            self.add(tier, s)
