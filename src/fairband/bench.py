"""Reproducible benchmarks: accuracy vs baselines, coverage, regime shock, latency, scale."""
from __future__ import annotations

import json
import math
import os
import platform
import statistics
import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .engine import Engine
from .simulate import simulate

CAL_START, TEST_START, END = 180, 240, 300
HOLDOUT_EVERY = 7   # every 7th bond never enters training: a true cold-start test
Z = {0.80: 1.2816, 0.90: 1.6449, 0.95: 1.9600}


def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else math.nan


def baselines(engine: Engine, records):
    """Matrix pricing (rating median) and last-own-trade, both strictly walk-forward."""
    rating = {k: b.rating for k, b in engine.market.bonds.items()}
    by_day = {}
    for o in engine.obs:
        by_day.setdefault(o.day, []).append(o)
    recent, last, preds, i = {}, {}, [], 0
    for day in range(END):
        while i < len(records) and records[i].day == day:
            r = records[i]
            pool = recent.get(rating[r.bond_id]) or [o.spread for o in by_day.get(day - 1, [])]
            matrix = statistics.median(pool)
            preds.append((matrix, last.get(r.bond_id, matrix)))
            i += 1
        for o in by_day.get(day, []):
            recent.setdefault(rating[o.bond_id], deque(maxlen=60)).append(o.spread)
            last[o.bond_id] = o.spread
    return preds


def accuracy(seed: int):
    market, truth = simulate(seed)
    engine = Engine(market)
    engine.run(CAL_START, TEST_START)
    test = engine.run(TEST_START, END)
    fair = [truth[(engine.dates[r.day], r.bond_id)] for r in test]
    base = baselines(engine, test)
    # curve-only ablation: layer 2 switched off
    curve, model, i = [], None, 0
    obs_x = {(o.day, o.bond_id): o.x for o in engine.obs}
    for r in test:
        if model is None or r.day - model.asof >= 5:
            engine._fit(r.day)
            model = engine.model
        curve.append(model.curve_spread(obs_x[(r.day, r.bond_id)]))
    return {
        "matrix (rating median)": _mean(abs(b[0] - f) for b, f in zip(base, fair)) * 1e4,
        "last trade, else matrix": _mean(abs(b[1] - f) for b, f in zip(base, fair)) * 1e4,
        "curve only (ablation)": _mean(abs(c - f) for c, f in zip(curve, fair)) * 1e4,
        "FairBand": _mean(abs(r.predicted - f) for r, f in zip(test, fair)) * 1e4,
    }


def cold_start(seed: int):
    """Price bonds whose trades were hidden from both fitting and calibration."""
    market, truth = simulate(seed)
    hidden = set(list(market.bonds)[::HOLDOUT_EVERY])
    held = [t for t in market.trades if t.bond_id in hidden]
    market.trades = [t for t in market.trades if t.bond_id not in hidden]
    engine = Engine(market)
    engine.run(CAL_START, TEST_START)
    probe = Engine(type(market)(market.bonds, held, market.tenors, market.curves))
    probe_by_day = {}
    for o in probe.obs:
        probe_by_day.setdefault(o.day, []).append(o)
    hits, errors, widths = [], [], []
    from .calibrate import tier_of
    for day in range(TEST_START, END):
        engine.run(day, day + 1)
        # predict held-out bonds with the model and calibrator state of this day
        for o in probe_by_day.get(day, []):
            p = engine.model.predict(o.bond_id, o.issuer, o.x, asof=day)
            sd = math.hypot(p.sd, engine.model.hyper.noise)
            half = engine.calibrator.multiplier(tier_of(p.own_trades, p.peer_trades)) * sd
            hits.append(abs(o.spread - p.mean) <= half)
            errors.append(abs(p.mean - truth[(engine.dates[day], o.bond_id)]) * 1e4)
            widths.append(half * 1e4)
    return {"coverage": _mean(hits), "mae_bp": _mean(errors), "half_width_bp": _mean(widths), "n": len(hits)}


def coverage(seed: int, level: float, adaptive: bool, shock: bool):
    market, _ = simulate(seed, shock_day=TEST_START if shock else None)
    engine = Engine(market, level=level, adaptive=adaptive)
    engine.run(CAL_START, TEST_START)
    test = engine.run(TEST_START, END)

    def stats(rows):
        return (_mean(abs(r.actual - r.predicted) <= r.half_width for r in rows),
                _mean(r.half_width * 1e4 for r in rows))

    gaussian = _mean(abs(r.actual - r.predicted) <= Z[level] * r.sd for r in test)
    return {"all": stats(test), "first10": stats([r for r in test if r.day < TEST_START + 10]),
            "gaussian": gaussian}


def latency(n_bonds: int, n_issuers: int):
    market, _ = simulate(7, n_issuers=n_issuers, n_bonds=n_bonds)
    t0 = time.perf_counter()
    engine = Engine(market)
    engine.warm_up()
    warm = time.perf_counter() - t0
    samples = []
    for bond in market.bonds.values():
        t = time.perf_counter()
        engine.value(bond)
        samples.append((time.perf_counter() - t) * 1e3)
    samples.sort()
    return {"bonds": n_bonds, "trades": len(market.trades), "warmup_s": warm,
            "p50_ms": samples[len(samples) // 2], "p99_ms": samples[int(len(samples) * 0.99)],
            "bonds_per_s": 1000 * len(samples) / sum(samples)}


def run_bench(n_seeds: int, out: str) -> dict:
    seeds = list(range(101, 101 + n_seeds))   # disjoint from the development seed 7
    lines = ["# Benchmark results", "",
             f"Python {platform.python_version()}, {platform.machine()}, {os.cpu_count()} CPUs (seeds run in parallel; latency is single-threaded). "
             f"Synthetic market: 540 bonds, 90 issuers, 300 business days. Seeds {seeds[0]}-{seeds[-1]}. "
             f"Calibration days {CAL_START}-{TEST_START - 1}, test days {TEST_START}-{END - 1}.", ""]

    pool = ProcessPoolExecutor()
    n = len(seeds)

    def over_seeds(fn, *args):
        return list(pool.map(fn, seeds, *[[a] * n for a in args]))

    acc = over_seeds(accuracy)
    lines += ["## Fair-spread error on unseen trade days (MAE vs true spread, bp)", "",
              "| method | mean | worst seed |", "|---|---|---|"]
    for k in acc[0]:
        lines.append(f"| {k} | {_mean(a[k] for a in acc):.1f} | {max(a[k] for a in acc):.1f} |")

    lines += ["", "## Coverage of the next trade print, calm market", "",
              "| target | raw Gaussian | conformal (static) | conformal (adaptive) | mean half-width bp |",
              "|---|---|---|---|---|"]
    for level in (0.80, 0.90, 0.95):
        st = over_seeds(coverage, level, False, False)
        ad = over_seeds(coverage, level, True, False)
        lines.append(f"| {level:.0%} | {_mean(x['gaussian'] for x in st):.1%} | "
                     f"{_mean(x['all'][0] for x in st):.1%} | {_mean(x['all'][0] for x in ad):.1%} | "
                     f"{_mean(x['all'][1] for x in ad):.1f} |")

    lines += ["", f"## Stress: +60 bp market-wide shock and 2.5x noise from day {TEST_START} (target 90%)", "",
              "| calibrator | coverage, first 10 days | coverage, all 60 days | mean half-width bp |",
              "|---|---|---|---|"]
    for name, flag in (("static", False), ("adaptive", True)):
        rows = over_seeds(coverage, 0.90, flag, True)
        lines.append(f"| {name} | {_mean(x['first10'][0] for x in rows):.1%} | "
                     f"{_mean(x['all'][0] for x in rows):.1%} | {_mean(x['all'][1] for x in rows):.1f} |")

    cold = over_seeds(cold_start)
    lines += ["", "## Cold start: every 7th bond hidden from training and calibration (target 90%)", "",
              f"Coverage {_mean(c['coverage'] for c in cold):.1%} (worst seed {min(c['coverage'] for c in cold):.1%}), "
              f"MAE {_mean(c['mae_bp'] for c in cold):.1f} bp, mean half-width "
              f"{_mean(c['half_width_bp'] for c in cold):.1f} bp, {sum(c['n'] for c in cold)} prints."]

    lines += ["", "## Latency and scale", "",
              "| bonds | trades | warm-up s | value p50 ms | value p99 ms | bonds/s |", "|---|---|---|---|---|---|"]
    pool.shutdown()   # time latency on an otherwise idle machine
    for bonds, issuers in ((540, 90), (5400, 900)):
        r = latency(bonds, issuers)
        lines.append(f"| {r['bonds']} | {r['trades']} | {r['warmup_s']:.1f} | {r['p50_ms']:.2f} | "
                     f"{r['p99_ms']:.2f} | {r['bonds_per_s']:.0f} |")

    text = "\n".join(lines) + "\n"
    Path(out).mkdir(parents=True, exist_ok=True)
    Path(out, "BENCHMARKS.md").write_text(text, encoding="utf-8")
    Path(out, "bench.json").write_text(json.dumps({"accuracy": acc, "cold": cold}, indent=1), encoding="utf-8")
    print(text)
    return {"accuracy": acc, "cold": cold}
