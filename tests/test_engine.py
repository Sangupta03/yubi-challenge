import math
import unittest
from dataclasses import replace
from datetime import timedelta

from tests.helpers import Engine, small_market, warm_engine
from fairband.calibrate import Conformal
from fairband.data import Market, Trade
from fairband.model import Obs, SpreadModel


class ValuationInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = warm_engine()
        cls.values = cls.engine.value_all()

    def test_every_bond_gets_a_price_or_a_reason(self):
        self.assertEqual(len(self.values), len(self.engine.market.bonds))
        for v in self.values:
            self.assertIn(v.status, ("PRICED", "REFUSED"))
            if v.status == "REFUSED":
                self.assertTrue(v.reason)
                self.assertTrue(math.isnan(v.price))

    def test_band_contains_point_estimate_in_both_spaces(self):
        for v in self.values:
            if v.status == "PRICED":
                self.assertLessEqual(v.spread_lo_bp, v.spread_bp)
                self.assertLessEqual(v.spread_bp, v.spread_hi_bp)
                self.assertLessEqual(v.price_lo, v.price)
                self.assertLessEqual(v.price, v.price_hi)

    def test_higher_confidence_never_narrows_the_band(self):
        cal = self.engine.calibrator
        for tier in ("own", "peer", "cold"):
            pool = Conformal(level=0.80, adaptive=False)
            wide = Conformal(level=0.95, adaptive=False)
            pool.scores, wide.scores = cal.scores, cal.scores
            self.assertLessEqual(pool.multiplier(tier), wide.multiplier(tier))

    def test_deterministic(self):
        again = Engine(small_market()[0])
        again.warm_up(calibration_days=60)
        self.assertEqual(repr(again.value_all()), repr(self.values))

    def test_trade_order_does_not_matter(self):
        m = small_market()[0]
        shuffled = Market(m.bonds, list(reversed(m.trades)), m.tenors, m.curves)
        engine = Engine(shuffled)
        engine.warm_up(calibration_days=60)
        self.assertEqual(repr(engine.value_all()), repr(self.values))


class NoLookAhead(unittest.TestCase):
    def test_future_trades_cannot_change_past_predictions(self):
        m = small_market()[0]
        cut = m.curve_dates()[160]
        corrupted = [t if t.trade_date <= cut else replace(t, clean_price=min(t.clean_price * 1.2, 199.0))
                     for t in m.trades]
        a = Engine(m).run(100, 161)
        b = Engine(Market(m.bonds, corrupted, m.tenors, m.curves)).run(100, 161)
        self.assertEqual([(r.predicted, r.half_width) for r in a], [(r.predicted, r.half_width) for r in b])


class Adversarial(unittest.TestCase):
    def test_refusals(self):
        engine = warm_engine()
        base = next(iter(engine.market.bonds.values()))
        for changes in ({"rating": "D"}, {"maturity": engine.dates[-1]}, {"sector": "CRYPTO"},
                        {"coupon": float("nan")}, {"freq": 3}, {"day_count": "??"}):
            v = engine.value(replace(base, **changes))
            self.assertEqual(v.status, "REFUSED", changes)
            self.assertTrue(v.reason)

    def test_untraded_sector_in_bond_master_is_still_refused(self):
        """Regression: sectors were once learned from the bond list instead of from trades."""
        m = small_market()[0]
        ghost = replace(next(iter(m.bonds.values())), bond_id="GHOST", sector="CRYPTO")
        engine = Engine(Market({**m.bonds, "GHOST": ghost}, list(m.trades), m.tenors, m.curves))
        engine.warm_up(calibration_days=60)
        self.assertEqual(engine.value(ghost).status, "REFUSED")

    def test_band_too_wide_is_refused(self):
        engine = warm_engine()
        original = engine.calibrator.multiplier
        engine.calibrator.multiplier = lambda tier: 1000.0
        try:
            v = engine.value(next(iter(engine.market.bonds.values())))
        finally:
            engine.calibrator.multiplier = original
        self.assertEqual(v.status, "REFUSED")
        self.assertIn("too wide", v.reason)

    def test_unknown_issuer_gets_wider_band_than_traded_bond(self):
        engine = warm_engine()
        traded = max(engine.value_all(), key=lambda v: v.own_trades)
        bond = engine.market.bonds[traded.bond_id]
        stranger = engine.value(replace(bond, bond_id="NEW", issuer="NOBODY"))
        self.assertEqual(stranger.tier, "cold")
        self.assertGreater(stranger.spread_hi_bp - stranger.spread_lo_bp,
                           traded.spread_hi_bp - traded.spread_lo_bp)
        self.assertNotEqual(stranger.grade, "A")

    def test_one_fat_finger_print_barely_moves_the_price(self):
        engine = warm_engine()
        target = max(engine.value_all(), key=lambda v: v.own_trades)
        m = engine.market
        bad = Trade(m.curve_dates()[-1], target.bond_id, 45.0, 50.0)
        attacked = Engine(Market(m.bonds, m.trades + [bad], m.tenors, m.curves))
        attacked.warm_up(calibration_days=60)
        after = attacked.value(m.bonds[target.bond_id])
        self.assertLess(abs(after.spread_bp - target.spread_bp), 15.0)

    def test_too_little_data_fails_loudly(self):
        m = small_market()[0]
        with self.assertRaises(ValueError):
            Engine(Market(m.bonds, m.trades[:40], m.tenors, m.curves)).warm_up()


class PosteriorProperties(unittest.TestCase):
    def setUp(self):
        engine = warm_engine()
        self.obs = engine.obs
        self.model = SpreadModel(engine.obs, len(engine.dates))
        self.o = engine.obs[-1]

    def predict(self, extra):
        self.model.set_history(extra)
        return self.model.predict(self.o.bond_id, self.o.issuer, self.o.x)

    def observation(self, day):
        level = self.model.curve_spread(self.o.x)
        return Obs(day, self.o.bond_id, self.o.issuer, level + 0.001, 5.0, self.o.x)

    def test_evidence_reduces_uncertainty_and_fresh_beats_stale(self):
        now = self.model.asof
        none = self.predict([]).sd
        stale = self.predict([self.observation(now - 100)]).sd
        fresh = self.predict([self.observation(now - 1)]).sd
        self.assertLess(fresh, stale)
        self.assertLess(stale, none)

    def test_receipts_add_up_to_the_adjustment(self):
        p = self.predict([self.observation(self.model.asof - d) for d in (9, 5, 2)])
        self.assertAlmostEqual(p.curve + sum(row[3] for row in p.ledger), p.mean, places=12)


class ConformalMath(unittest.TestCase):
    def test_finite_sample_quantile(self):
        cal = Conformal(level=0.90, adaptive=False)
        for i in range(1, 101):
            cal.add("own", float(i))
        self.assertEqual(cal.multiplier("own"), 91.0)   # ceil(101 * 0.9)

    def test_adaptive_widens_after_misses(self):
        cal = Conformal(level=0.90)
        for i in range(1, 201):
            cal.add("own", float(i))
        before = cal.multiplier("own")
        for _ in range(3):
            cal.update("own", [True] * 5, [1.0] * 5)
        self.assertGreater(cal.multiplier("own"), before)

    def test_coverage_on_unseen_trades(self):
        engine = Engine(small_market()[0])
        engine.run(100, 160)
        test = engine.run(160, 220)
        rate = sum(abs(r.actual - r.predicted) <= r.half_width for r in test) / len(test)
        self.assertGreater(rate, 0.85)
        self.assertLess(rate, 0.95)


if __name__ == "__main__":
    unittest.main()
