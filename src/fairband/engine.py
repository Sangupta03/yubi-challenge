"""Walk-forward engine: market data in, graded price bands (or explicit refusals) out."""
from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import date

from .calibrate import Conformal, tier_of
from .data import RATINGS, Bond, Market, bond_problem, cashflows
from .model import WINDOW_DAYS, Features, Hyper, Obs, SpreadModel

REFIT_EVERY = 5
MAX_HALF_WIDTH_BP = 450.0   # wider than this is not a usable price
GRADE_A_BP, GRADE_B_BP = 120.0, 250.0


@dataclass
class Valuation:
    bond_id: str
    status: str                     # PRICED | REFUSED
    grade: str                      # A | B | C | X
    reason: str = ""
    tier: str = ""
    spread_bp: float = math.nan
    spread_lo_bp: float = math.nan
    spread_hi_bp: float = math.nan
    price: float = math.nan         # clean, per 100
    price_lo: float = math.nan
    price_hi: float = math.nan
    own_trades: int = 0
    peer_trades: int = 0
    curve_bp: float = math.nan
    receipts: list = field(default_factory=list)


@dataclass
class Record:
    """One out-of-sample prediction made before the trade was seen."""
    day: int
    bond_id: str
    tier: str
    actual: float
    predicted: float
    sd: float          # predictive sd for a trade print
    half_width: float | None   # None while the calibrator is still warming up


class Engine:
    def __init__(self, market: Market, level: float = 0.90, adaptive: bool = True):
        self.market = market
        self.dates = market.curve_dates()
        self.day_of = {d: i for i, d in enumerate(self.dates)}
        market.trades.sort(key=lambda t: (t.trade_date, t.bond_id, t.clean_price, t.volume))
        # only sectors with trade evidence count as known, not every sector in the bond master
        self.features = Features([market.bonds[t.bond_id].sector for t in market.trades])
        self.calibrator = Conformal(level=level, adaptive=adaptive)
        self.obs: list[Obs] = []
        self.skipped = 0
        for t in market.trades:
            b = market.bonds[t.bond_id]
            if b.rating not in RATINGS:
                self.skipped += 1
                continue
            try:
                y = cashflows(b, t.trade_date).yield_from_clean(t.clean_price)
            except ValueError:
                self.skipped += 1
                continue
            self.obs.append(Obs(self.day_of[t.trade_date], t.bond_id, b.issuer,
                                y - market.gov_yield(t.trade_date, b.maturity), t.volume,
                                self.features(b, t.trade_date)))
        self.model: SpreadModel | None = None
        self.hyper: Hyper | None = None
        self.records: list[Record] = []
        self.next_day = 0

    # ---- fitting and calibration -------------------------------------------------
    def _slice(self, day: int) -> list[Obs]:
        # self.obs is sorted by day (trades are sorted on entry)
        lo = bisect_left(self.obs, day - WINDOW_DAYS, key=lambda o: o.day)
        return self.obs[lo:bisect_left(self.obs, day, key=lambda o: o.day)]

    def _fit(self, day: int) -> None:
        history = self._slice(day)
        self.model = SpreadModel(history, day, self.hyper)
        if self.hyper is None:
            self.hyper = self.model.tune()

    def run(self, start: int, stop: int) -> list[Record]:
        """Predict every trade of days [start, stop) using only earlier days, then learn from it."""
        by_day: dict[int, list[Obs]] = {}
        for o in self.obs:
            if start <= o.day < stop:
                by_day.setdefault(o.day, []).append(o)
        out: list[Record] = []
        for day in range(start, stop):
            if self.model is None or day - self.model.asof >= REFIT_EVERY:
                self._fit(day)
            else:
                self.model.set_history(self._slice(day))
            feedback: dict[str, tuple[list[bool], list[float]]] = {}
            for o in by_day.get(day, []):
                p = self.model.predict(o.bond_id, o.issuer, o.x, asof=day)
                tier = tier_of(p.own_trades, p.peer_trades)
                sd = math.hypot(p.sd, self.model.hyper.noise)
                half = self.calibrator.multiplier(tier) * sd if self._warm() else None
                score = abs(o.spread - p.mean) / sd
                out.append(Record(day, o.bond_id, tier, o.spread, p.mean, sd, half))
                miss, scores = feedback.setdefault(tier, ([], []))
                miss.append(half is not None and abs(o.spread - p.mean) > half)
                scores.append(score)
                # leave-own-history-out replay so the thinner tiers get calibration data too
                if tier == "own":
                    q = self.model.predict(o.bond_id, o.issuer, o.x, asof=day, exclude_own=True)
                    t2 = tier_of(0, q.peer_trades)
                    self.calibrator.add(t2, abs(o.spread - q.mean) / math.hypot(q.sd, self.model.hyper.noise))
                cold_sd = math.sqrt(self.model.hyper.tau_issuer ** 2 + self.model.hyper.tau_bond ** 2
                                    + self.model.hyper.noise ** 2)
                self.calibrator.add("cold", abs(o.spread - self.model.curve_spread(o.x)) / cold_sd)
            for tier, (miss, scores) in feedback.items():
                self.calibrator.update(tier, miss, scores)
        self.records.extend(out)
        self.next_day = stop
        return out

    def _warm(self) -> bool:
        return sum(len(v) for v in self.calibrator.scores.values()) >= 200

    def warm_up(self, calibration_days: int = 90) -> None:
        """Replay the last `calibration_days` before the latest date to calibrate the bands."""
        last = len(self.dates)
        counts = 0
        first = None
        per_day: dict[int, int] = {}
        for o in self.obs:
            per_day[o.day] = per_day.get(o.day, 0) + 1
        for day in range(last):
            if counts >= 100:
                first = day
                break
            counts += per_day.get(day, 0)
        if first is None:
            raise ValueError("not enough trade history to fit and calibrate (need >100 trades)")
        self.run(max(first, last - calibration_days), last)
        if not self._warm():
            raise ValueError("not enough recent trades to calibrate confidence bands (need 200 scores)")
        self._fit(last)   # includes the final day, for valuing as of the latest close

    # ---- valuation ---------------------------------------------------------------
    def value(self, bond: Bond, on: date | None = None) -> Valuation:
        """Value one bond at the latest close. Never guesses: unusable input is REFUSED."""
        if self.model is None or self.model.asof < len(self.dates):
            raise RuntimeError("call warm_up() before value()")
        on = on or self.dates[-1]

        def refuse(reason: str) -> Valuation:
            return Valuation(bond.bond_id, "REFUSED", "X", reason)

        problem = bond_problem(bond)
        if problem:
            return refuse(problem)
        if bond.rating not in RATINGS:
            return refuse(f"rating {bond.rating!r} is outside the supported scale")
        if bond.maturity <= on:
            return refuse("matured")
        if bond.sector not in self.features.sectors:
            return refuse(f"sector {bond.sector!r} never seen in training data")
        x = self.features(bond, on)
        p = self.model.predict(bond.bond_id, bond.issuer, x, asof=len(self.dates))
        tier = tier_of(p.own_trades, p.peer_trades)
        half = self.calibrator.multiplier(tier) * math.hypot(p.sd, self.model.hyper.noise)
        if half * 1e4 > MAX_HALF_WIDTH_BP:
            return refuse(f"band of +/-{half * 1e4:.0f} bp is too wide to be a usable price")
        cf = cashflows(bond, on)
        gov = self.market.gov_yield(on, bond.maturity)
        lo, mid, hi = p.mean - half, p.mean, p.mean + half
        try:
            price, price_lo, price_hi = (cf.clean_price(gov + s) for s in (mid, hi, lo))
        except (ValueError, OverflowError):
            return refuse("implied yield is not computable")
        grade = "A" if half * 1e4 <= GRADE_A_BP and tier == "own" else "B" if half * 1e4 <= GRADE_B_BP else "C"
        top = sorted(p.ledger, key=lambda r: -abs(r[3]))[:5]
        receipts = [{"date": self.dates[d].isoformat(), "bond_id": b, "residual_bp": round(r * 1e4, 1),
                     "moved_price_spread_bp": round(c * 1e4, 1)} for d, b, r, c in top]
        return Valuation(bond.bond_id, "PRICED", grade, "", tier, mid * 1e4, lo * 1e4, hi * 1e4,
                         price, price_lo, price_hi, p.own_trades, p.peer_trades, p.curve * 1e4, receipts)

    def value_all(self) -> list[Valuation]:
        return [self.value(b) for b in self.market.bonds.values()]
