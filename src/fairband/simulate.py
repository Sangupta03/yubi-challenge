"""Seeded synthetic corporate bond market with a known true spread.

Deliberately NOT the model's own assumptions: convex rating curve, humped term structure,
Student-t trade noise, issuer credit jumps, fat-finger prints and very uneven liquidity.
"""
from __future__ import annotations

import math
import random
from datetime import date, timedelta

from .bonds import add_months, interpolate, year_fraction
from .data import RATINGS, Bond, Market, Trade, cashflows

SECTORS = {"NBFC": 0.0060, "BANK": 0.0010, "INFRA": 0.0045, "POWER": 0.0030, "MFG": 0.0025}
TENORS = [0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 7.0, 10.0, 15.0]


def business_days(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _student_t(rng: random.Random, df: int) -> float:
    chi = sum(rng.gauss(0, 1) ** 2 for _ in range(df))
    return rng.gauss(0, 1) / math.sqrt(chi / df)


def simulate(seed: int = 7, n_issuers: int = 90, n_bonds: int = 540, n_days: int = 300,
             shock_day: int | None = None, shock_size: float = 0.0060):
    """Return (Market, truth) where truth[(date, bond_id)] is the noise-free spread."""
    rng = random.Random(seed)
    days = business_days(date(2025, 1, 1), n_days)

    curves, level, slope = {}, 0.0650, 0.0090
    for d in days:
        level += rng.gauss(0, 0.00025)
        slope += rng.gauss(0, 0.00010)
        curves[d] = [level + slope * (1 - math.exp(-t / 4.0)) for t in TENORS]

    issuers = []
    for i in range(n_issuers):
        issuers.append({
            "id": f"ISS{i:03d}",
            "sector": rng.choice(list(SECTORS)),
            "rating": rng.choices(range(12), weights=[8, 6, 9, 9, 10, 10, 9, 8, 7, 5, 3, 2])[0],
            "effect": rng.gauss(0, 0.0035),
            "jumps": {rng.randrange(n_days): rng.gauss(0.0025, 0.0030)} if rng.random() < 0.10 else {},
        })

    bonds, own, liquidity = {}, {}, {}
    for k in range(n_bonds):
        iss = issuers[k % n_issuers]
        bid = f"BND{k:04d}"
        maturity = add_months(days[-1], rng.randint(6, 144)) + timedelta(days=rng.randint(0, 27))
        sub = rng.random() < 0.15
        bonds[bid] = Bond(bid, iss["id"], iss["sector"], RATINGS[iss["rating"]],
                          round(rng.uniform(0.065, 0.115), 4), rng.choice([1, 1, 2, 4]),
                          rng.choice(["30/360", "ACT/365", "ACT/ACT"]), maturity,
                          rng.random() < 0.65 and not sub, sub)
        own[bid] = rng.gauss(0, 0.0015)
        # ~25% of bonds essentially never trade; the rest trade with a long-tailed intensity
        liquidity[bid] = 0.0003 if rng.random() < 0.25 else min(0.6, rng.lognormvariate(-3.2, 1.1))

    market = Market(bonds, [], TENORS, curves)
    truth: dict[tuple[date, str], float] = {}
    factor = 0.0
    level_now = {i["id"]: 0.0 for i in issuers}
    for di, d in enumerate(days):
        factor = 0.98 * factor + rng.gauss(0, 0.00025)
        shock = shock_size if shock_day is not None and di >= shock_day else 0.0
        turbulence = 2.5 if shock else 1.0
        for iss in issuers:
            level_now[iss["id"]] += rng.gauss(0, 0.00012 * turbulence) + iss["jumps"].get(di, 0.0)
        for iss_i, bid in enumerate(bonds):
            b, iss = bonds[bid], issuers[iss_i % n_issuers]
            tenor = year_fraction(d, b.maturity, "ACT/365")
            r = iss["rating"]
            spread = (0.0045 + 0.0009 * r + 0.00016 * r * r + SECTORS[b.sector]
                      + 0.0030 * (1 - math.exp(-tenor / 3.0)) - 0.0001 * max(tenor - 7, 0)
                      - 0.0025 * b.secured + 0.0085 * b.subordinated
                      + iss["effect"] + level_now[iss["id"]] + own[bid]
                      + factor * (1 + r / 8.0) + shock * (1 + r / 10.0))
            spread = max(spread, 0.0005)
            truth[(d, bid)] = spread
            p = liquidity[bid]
            while p > 0 and rng.random() < min(p, 1.0):
                volume = round(math.exp(rng.gauss(1.5, 1.0)) + 0.1, 2)
                noise = 0.0011 * turbulence * _student_t(rng, 4) / max(volume, 0.5) ** 0.2
                if rng.random() < 0.005:  # fat finger / off-market print
                    noise += rng.choice([-1, 1]) * rng.uniform(0.02, 0.05)
                y = interpolate(TENORS, curves[d], tenor) + spread + noise
                price = cashflows(b, d).clean_price(max(y, 0.001))
                if 20.0 <= price <= 200.0:
                    market.trades.append(Trade(d, bid, round(price, 4), volume))
                p *= 0.25
    market.trades.sort(key=lambda t: (t.trade_date, t.bond_id, t.clean_price, t.volume))
    return market, truth
