"""Command line: demo | value | generate | bench."""
from __future__ import annotations

import argparse
import csv
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

from .data import load_market, save_market
from .engine import Engine
from .report import build
from .server import serve_report
from .simulate import simulate

FIELDS = ["bond_id", "status", "grade", "reason", "tier", "price", "price_lo", "price_hi",
          "spread_bp", "spread_lo_bp", "spread_hi_bp", "own_trades", "peer_trades"]


def _csv_safe(value):
    """Stop spreadsheet formula injection from user-supplied identifiers."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    if isinstance(value, float):
        return "" if value != value else round(value, 4)
    return value


def with_demo_traps(market):
    """Add bonds the engine should treat with suspicion, so the demo shows it refusing."""
    base = next(iter(market.bonds.values()))
    last = market.curve_dates()[-1]
    for suffix, changes in (("UNRATED", {"rating": "D"}), ("MATURED", {"maturity": last}),
                            ("NEWSECTOR", {"sector": "CRYPTO"}), ("NEWISSUER", {"issuer": "ISS-NEW"})):
        bond = replace(base, bond_id=f"DEMO-{suffix}", **changes)
        market.bonds[bond.bond_id] = bond
    return market


def run_valuation(data: str, out: str, level: float, bond_id: str | None, source: str) -> int:
    start = time.perf_counter()
    market = load_market(data)
    for where, why in market.rejected[:10]:
        print(f"  quarantined {where}: {why}", file=sys.stderr)
    engine = Engine(market, level=level)
    engine.warm_up()
    if bond_id:
        if bond_id not in market.bonds:
            print(f"error: unknown bond_id {bond_id!r}", file=sys.stderr)
            return 2
        v = engine.value(market.bonds[bond_id])
        for key, value in asdict(v).items():
            print(f"{key:>14}: {value}")
        return 0

    values = engine.value_all()
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "valuations.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(FIELDS)
        for v in values:
            row = asdict(v)
            w.writerow([_csv_safe(row[k]) for k in FIELDS])
    summary, page = build(engine, level, source, values)
    (out_dir / "report.html").write_text(page, encoding="utf-8")
    covered, scored, priced = summary["covered"], summary["scored"], summary["priced"]
    grades = {g: sum(v.grade == g for v in values) for g in "ABCX"}
    print(f"valuation date      {summary['asof']}")
    print(f"bonds priced        {priced}/{len(values)}  grades {grades}")
    print(f"backtest coverage   {covered:.1%} (target {level:.0%}, {scored} unseen trades)")
    print(f"quarantined rows    {len(market.rejected)}")
    print(f"outputs             {out_dir / 'report.html'}  {out_dir / 'valuations.csv'}")
    print(f"elapsed             {time.perf_counter() - start:.1f}s")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fairband", description="Illiquid bond valuation with calibrated bands")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("demo", "value"):
        s = sub.add_parser(name)
        s.add_argument("--out", default="out")
        s.add_argument("--level", type=float, default=0.90)
        s.add_argument("--bond")
        if name == "demo":
            s.add_argument("--seed", type=int, default=7)
            s.add_argument("--serve", type=int, metavar="PORT", help="serve the report after pricing")
            s.add_argument("--host", default="127.0.0.1")
        else:
            s.add_argument("--data", required=True, help="folder with bonds.csv trades.csv curve.csv")
    g = sub.add_parser("generate")
    g.add_argument("--out", default="sample_data")
    g.add_argument("--seed", type=int, default=7)
    b = sub.add_parser("bench")
    b.add_argument("--seeds", type=int, default=10)
    b.add_argument("--out", default="out")
    a = p.parse_args(argv)

    try:
        if a.cmd == "generate":
            save_market(simulate(a.seed)[0], a.out)
            print(f"wrote {a.out}/")
            return 0
        if a.cmd == "bench":
            from .bench import run_bench
            run_bench(a.seeds, a.out)
            return 0
        if a.cmd == "demo":
            folder = Path(a.out) / "sample_data"
            save_market(with_demo_traps(simulate(a.seed)[0]), folder)
            code = run_valuation(str(folder), a.out, a.level, a.bond, f"synthetic market, seed {a.seed}")
            if code == 0 and a.serve is not None and not a.bond:
                return serve_report(a.out, a.host, a.serve)
            return code
        return run_valuation(a.data, a.out, a.level, a.bond, f"data from {Path(a.data).name}")
    except (ValueError, OSError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
