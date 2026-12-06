import random
import unittest
from datetime import date, timedelta

from tests import helpers  # noqa: F401  (puts src on the path)
from fairband.bonds import CashFlows, add_months, coupon_dates, year_fraction


class DayCountTests(unittest.TestCase):
    def test_30_360_month_ends(self):
        self.assertAlmostEqual(year_fraction(date(2025, 1, 31), date(2025, 3, 31), "30/360"), 60 / 360)

    def test_act_365_leap_year(self):
        self.assertAlmostEqual(year_fraction(date(2024, 1, 1), date(2025, 1, 1), "ACT/365"), 366 / 365)

    def test_schedule_does_not_drift_after_february(self):
        _, dates = coupon_dates(date(2025, 1, 15), date(2027, 8, 31), 2)
        self.assertEqual(dates, [date(2025, 2, 28), date(2025, 8, 31), date(2026, 2, 28),
                                 date(2026, 8, 31), date(2027, 2, 28), date(2027, 8, 31)])

    def test_leap_day_roll(self):
        self.assertEqual(add_months(date(2024, 2, 29), 12), date(2025, 2, 28))


class PricingInvariants(unittest.TestCase):
    def random_cashflows(self, rng):
        settle = date(2025, 1, 1) + timedelta(days=rng.randrange(700))
        maturity = settle + timedelta(days=rng.randint(1, 11000))
        return CashFlows(settle, maturity, rng.uniform(0, 0.2), rng.choice([1, 2, 4, 12]),
                         rng.choice(["30/360", "ACT/365", "ACT/ACT"]))

    def test_price_yield_round_trip(self):
        rng = random.Random(1)
        for _ in range(2000):
            cf = self.random_cashflows(rng)
            y = rng.uniform(0.0, 0.35)
            price = cf.clean_price(y)
            self.assertAlmostEqual(cf.clean_price(cf.yield_from_clean(price)), price, places=7)

    def test_price_strictly_decreases_in_yield(self):
        rng = random.Random(2)
        for _ in range(500):
            cf = self.random_cashflows(rng)
            self.assertGreater(cf.dirty_price(0.05), cf.dirty_price(0.051))

    def test_par_bond_on_coupon_date(self):
        cf = CashFlows(date(2025, 6, 15), date(2030, 6, 15), 0.08, 2, "30/360")
        self.assertAlmostEqual(cf.accrued, 0.0)
        self.assertAlmostEqual(cf.clean_price(0.08), 100.0, places=9)

    def test_matured_bond_rejected(self):
        with self.assertRaises(ValueError):
            CashFlows(date(2025, 1, 1), date(2025, 1, 1), 0.08, 2, "30/360")

    def test_impossible_price_raises_instead_of_guessing(self):
        cf = CashFlows(date(2025, 1, 1), date(2030, 1, 1), 0.08, 1, "30/360")
        with self.assertRaises(ValueError):
            cf.yield_from_clean(100000.0)


if __name__ == "__main__":
    unittest.main()
