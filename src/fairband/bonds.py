"""Fixed-income conventions: day counts, schedules, price <-> yield.

Dates are datetime.date. Yields are decimals compounded at the coupon frequency.
Prices are per 100 face. The same formula is used in both directions, so
price -> yield -> price round-trips exactly (up to solver tolerance).
"""
from __future__ import annotations

import calendar
from bisect import bisect_left
from datetime import date

DAY_COUNTS = ("30/360", "ACT/365", "ACT/ACT")
FREQUENCIES = (1, 2, 4, 12)


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def year_fraction(start: date, end: date, convention: str) -> float:
    if convention == "30/360":  # bond basis
        d1 = min(start.day, 30)
        d2 = min(end.day, 30) if d1 == 30 else end.day
        return (360 * (end.year - start.year) + 30 * (end.month - start.month) + d2 - d1) / 360.0
    if convention == "ACT/365":
        return (end - start).days / 365.0
    if convention == "ACT/ACT":  # average-year approximation, used for time-to-cashflow only
        return (end - start).days / 365.25
    raise ValueError(f"unknown day count: {convention}")


def coupon_dates(settle: date, maturity: date, freq: int) -> tuple[date, list[date]]:
    """Return (previous coupon date, remaining coupon dates), rolled back from maturity.

    Each date is offset from maturity directly, so month-end clamping never accumulates.
    """
    if maturity <= settle:
        raise ValueError("bond has matured")
    step = 12 // freq
    remaining, k = [], 0
    while True:
        d = add_months(maturity, -step * k)
        if d <= settle:
            return d, remaining[::-1]
        remaining.append(d)
        k += 1


class CashFlows:
    """Cash flows of a bullet bond as seen from one settlement date."""

    __slots__ = ("times", "amounts", "accrued", "freq")

    def __init__(self, settle: date, maturity: date, coupon: float, freq: int, day_count: str):
        if freq not in FREQUENCIES:
            raise ValueError(f"unsupported frequency: {freq}")
        prev, dates = coupon_dates(settle, maturity, freq)
        cpn = 100.0 * coupon / freq
        period = year_fraction(prev, dates[0], day_count)
        elapsed = year_fraction(prev, settle, day_count) / period
        elapsed = min(max(elapsed, 0.0), 1.0)
        self.freq = freq
        self.accrued = cpn * elapsed
        # time measured in coupon periods (street convention), expressed in years
        self.times = [(1.0 - elapsed + i) / freq for i in range(len(dates))]
        self.amounts = [cpn] * len(dates)
        self.amounts[-1] += 100.0

    def dirty_price(self, y: float) -> float:
        base = 1.0 + y / self.freq
        if base <= 0:
            raise ValueError("yield below -100% per period")
        return sum(a * base ** (-t * self.freq) for a, t in zip(self.amounts, self.times))

    def clean_price(self, y: float) -> float:
        return self.dirty_price(y) - self.accrued

    def yield_from_clean(self, clean: float, tol: float = 1e-12) -> float:
        """Safeguarded Newton: falls back to bisection whenever a step leaves the bracket."""
        target = clean + self.accrued
        lo, hi = -0.5, 5.0
        if not self.dirty_price(hi) <= target <= self.dirty_price(lo):
            raise ValueError(f"price {clean} has no yield in [{lo}, {hi}]")
        y = 0.09
        for _ in range(100):
            base = 1.0 + y / self.freq
            price = slope = 0.0
            for a, t in zip(self.amounts, self.times):
                pv = a * base ** (-t * self.freq)
                price += pv
                slope -= t * pv / base
            diff = price - target
            if diff > 0:
                lo = y
            else:
                hi = y
            nxt = y - diff / slope if slope else lo
            if not lo < nxt < hi:
                nxt = 0.5 * (lo + hi)
            if abs(nxt - y) < tol:
                return nxt
            y = nxt
        return y


def interpolate(tenors: list[float], values: list[float], t: float) -> float:
    """Linear interpolation with flat extrapolation."""
    if t <= tenors[0]:
        return values[0]
    if t >= tenors[-1]:
        return values[-1]
    i = bisect_left(tenors, t)
    w = (t - tenors[i - 1]) / (tenors[i] - tenors[i - 1])
    return values[i - 1] + w * (values[i] - values[i - 1])
