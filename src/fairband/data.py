"""Schemas, CSV I/O and input validation. Bad rows are quarantined with a reason, never used."""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .bonds import DAY_COUNTS, FREQUENCIES, CashFlows, interpolate, year_fraction

RATINGS = ("AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-")


@dataclass(frozen=True)
class Bond:
    bond_id: str
    issuer: str
    sector: str
    rating: str
    coupon: float
    freq: int
    day_count: str
    maturity: date
    secured: bool
    subordinated: bool


@dataclass(frozen=True)
class Trade:
    trade_date: date
    bond_id: str
    clean_price: float
    volume: float  # face value traded, in crore


@dataclass
class Market:
    bonds: dict[str, Bond]
    trades: list[Trade]
    tenors: list[float]
    curves: dict[date, list[float]]  # government par yields per date
    rejected: list[tuple[str, str]] = field(default_factory=list)

    def curve_dates(self) -> list[date]:
        return sorted(self.curves)

    def gov_yield(self, on: date, maturity: date) -> float:
        return interpolate(self.tenors, self.curves[on], year_fraction(on, maturity, "ACT/365"))


def cashflows(bond: Bond, on: date) -> CashFlows:
    return CashFlows(on, bond.maturity, bond.coupon, bond.freq, bond.day_count)


def bond_problem(b: Bond) -> str | None:
    if b.freq not in FREQUENCIES:
        return "unsupported coupon frequency"
    if b.day_count not in DAY_COUNTS:
        return "unsupported day count"
    if not (math.isfinite(b.coupon) and 0.0 <= b.coupon <= 0.40):
        return "coupon outside [0, 0.40]"
    return None


def _flag(text: str) -> bool:
    value = text.strip().lower()
    if value not in ("0", "1", "true", "false"):
        raise ValueError(f"bad boolean: {text!r}")
    return value in ("1", "true")


def _rows(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as fh:
        yield from enumerate(csv.DictReader(fh), start=2)


def load_market(folder: str | Path) -> Market:
    folder = Path(folder)
    rejected: list[tuple[str, str]] = []

    curves: dict[date, dict[float, float]] = {}
    for line, r in _rows(folder / "curve.csv"):
        try:
            y = float(r["yield"])
            tenor = float(r["tenor_years"])
            if not (math.isfinite(y) and math.isfinite(tenor) and -0.05 < y < 0.5 and tenor > 0):
                raise ValueError("value out of range")
            curves.setdefault(date.fromisoformat(r["date"]), {})[tenor] = y
        except (KeyError, ValueError, TypeError) as exc:
            rejected.append((f"curve.csv:{line}", str(exc)))
    if not curves:
        raise ValueError("curve.csv has no usable rows")
    tenors = sorted(set().union(*curves.values()))
    full = {}
    for d, points in curves.items():
        have = sorted(points)
        full[d] = [interpolate(have, [points[t] for t in have], t) for t in tenors]

    bonds: dict[str, Bond] = {}
    for line, r in _rows(folder / "bonds.csv"):
        try:
            b = Bond(
                r["bond_id"].strip(), r["issuer"].strip(), r["sector"].strip(), r["rating"].strip(),
                float(r["coupon"]), int(r["freq"]), r["day_count"].strip(),
                date.fromisoformat(r["maturity"]), _flag(r["secured"]), _flag(r["subordinated"]),
            )
            problem = bond_problem(b)
            if not b.bond_id or b.bond_id in bonds:
                problem = "missing or duplicate bond_id"
            if problem:
                raise ValueError(problem)
            bonds[b.bond_id] = b
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            rejected.append((f"bonds.csv:{line}", str(exc)))

    trades: list[Trade] = []
    for line, r in _rows(folder / "trades.csv"):
        try:
            t = Trade(date.fromisoformat(r["trade_date"]), r["bond_id"].strip(),
                      float(r["clean_price"]), float(r["volume"]))
            bond = bonds.get(t.bond_id)
            if bond is None:
                raise ValueError("unknown bond_id")
            if t.trade_date not in full:
                raise ValueError("no government curve for trade date")
            if t.trade_date >= bond.maturity:
                raise ValueError("trade on or after maturity")
            if not (math.isfinite(t.clean_price) and 20.0 <= t.clean_price <= 200.0):
                raise ValueError("price outside [20, 200]")
            if not (math.isfinite(t.volume) and t.volume > 0):
                raise ValueError("volume must be positive")
            trades.append(t)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            rejected.append((f"trades.csv:{line}", str(exc)))
    trades.sort(key=lambda t: (t.trade_date, t.bond_id, t.clean_price, t.volume))
    return Market(bonds, trades, tenors, full, rejected)


def save_market(m: Market, folder: str | Path) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    def write(name, header, rows):
        with (folder / name).open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header)
            w.writerows(rows)

    write("curve.csv", ["date", "tenor_years", "yield"],
          [[d.isoformat(), t, f"{y:.8f}"] for d in m.curve_dates() for t, y in zip(m.tenors, m.curves[d])])
    write("bonds.csv", ["bond_id", "issuer", "sector", "rating", "coupon", "freq", "day_count",
                        "maturity", "secured", "subordinated"],
          [[b.bond_id, b.issuer, b.sector, b.rating, b.coupon, b.freq, b.day_count,
            b.maturity.isoformat(), int(b.secured), int(b.subordinated)] for b in m.bonds.values()])
    write("trades.csv", ["trade_date", "bond_id", "clean_price", "volume"],
          [[t.trade_date.isoformat(), t.bond_id, f"{t.clean_price:.4f}", t.volume] for t in m.trades])
