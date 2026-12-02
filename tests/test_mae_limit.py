"""PropFirm's 30% negative P&L (MAE) limit in the routing studies."""
import unittest

import numpy as np
import pandas as pd

from account_farming import Harvest, Rule, mae_limit, new_account, sod_profit, trading_day
from addiotional_helpers.signal_router import Period, RouteCfg, simulate_route
from addiotional_helpers.staggering_vs_copying import compare as c

try:
    from addiotional_helpers.single_vs_staggering import single_vs_staggering as sv
except ImportError:                     # needs I:\PycharmProjects\MT5_Redgreen_tester
    sv = None


def tape(rows):
    """(entry, exit, net, MAE, MFE, candle range in points) rows in compare.py's columns."""
    return pd.DataFrame([dict(Entry_time=pd.Timestamp(e), Exit_time=pd.Timestamp(x), net=float(n),
                              MAE=float(mae), MFE=float(mfe), Candle_range=float(points))
                         for e, x, n, mae, mfe, points in rows])


class MaeLimitTests(unittest.TestCase):
    def test_drawdown_is_the_basis_below_the_safety_net(self):
        rule = Rule(dd=1500.0, frozen_floor=100.0)
        self.assertEqual(mae_limit(rule, 0.0), 450.0)
        self.assertEqual(mae_limit(rule, -900.0), 450.0)
        self.assertEqual(mae_limit(rule, 1599.0), 450.0)
        self.assertEqual(mae_limit(Rule(dd=2500.0), 0.0), 750.0)

    def test_start_of_day_profit_is_the_basis_from_the_safety_net(self):
        rule = Rule(dd=1500.0, frozen_floor=100.0)
        self.assertAlmostEqual(mae_limit(rule, 1600.0), 480.0)
        self.assertAlmostEqual(mae_limit(rule, 3000.0), 900.0)

    def test_start_of_day_profit_is_recorded_once_per_trading_day(self):
        a = new_account(0, Rule())
        day = trading_day(pd.Timestamp("2026-03-02 01:00"))
        self.assertEqual(trading_day(pd.Timestamp("2026-03-02 23:59")), day)
        self.assertEqual(trading_day(pd.Timestamp("2026-03-03 01:00")), day + 1)
        self.assertEqual(sod_profit(a, day), 0.0)
        a["eq"] = 700.0                         # a trade closed during the day
        self.assertEqual(sod_profit(a, day), 0.0)
        self.assertEqual(sod_profit(a, day + 1), 700.0)


class CompareGateTests(unittest.TestCase):
    start, end = pd.Timestamp("2026-03-02"), pd.Timestamp("2026-03-10")

    def test_routed_signal_over_every_seat_limit_is_missed(self):
        t = tape([("2026-03-02 10:00", "2026-03-02 11:00", 100, -100, 100, 250)])   # risk $500
        refused = []
        accounts, missed, requested = c.routed(t, "RR", 1, self.start, self.end, True, False,
                                               mae=True, refused=refused)
        self.assertEqual((missed, requested, len(refused)), (1, 1, 1))
        self.assertEqual(accounts[0]["assigned"], 0)
        accounts, missed, _ = c.routed(t, "RR", 1, self.start, self.end, True, False, mae=False)
        self.assertEqual((missed, accounts[0]["assigned"]), (0, 1))

    def test_router_passes_the_signal_to_a_seat_whose_limit_covers_it(self):
        t = tape([
            ("2026-03-02 10:00", "2026-03-02 11:00", 1700, -10, 1700, 50),    # seat 0 reaches +1,700
            ("2026-03-03 10:00", "2026-03-03 11:00", -1100, -1100, 0, 50),    # seat 0 drops to +600
            ("2026-03-03 12:00", "2026-03-03 13:00", 10, -5, 10, 240),        # risk $480
        ])
        # Seat 1 has the most headroom ($1,500 against $500) but a $450 limit; seat 0 started
        # the day at +$1,700, so its limit is $510.
        accounts, missed, _ = c.routed(t, "RR", 2, self.start, self.end, True, False, mae=True)
        self.assertEqual(missed, 0)
        self.assertEqual([a["assigned"] for a in accounts], [3, 0])
        accounts, _, _ = c.routed(t, "RR", 2, self.start, self.end, True, False, mae=False)
        self.assertEqual([a["assigned"] for a in accounts], [2, 1])

    def test_copying_account_uses_start_of_day_profit(self):
        t = tape([
            ("2026-03-02 10:00", "2026-03-02 11:00", 1700, -10, 1700, 50),
            ("2026-03-02 12:00", "2026-03-02 13:00", 10, -5, 10, 240),        # $480 > $450: skipped
            ("2026-03-03 10:00", "2026-03-03 11:00", 10, -5, 10, 240),        # $480 <= $510: taken
        ])
        a = c.chain(t, self.start, "RR", self.end, True, False, mae=True)[-1]
        self.assertEqual((a["skipped"], a["eq"]), (1, 1710.0))
        a = c.chain(t, self.start, "RR", self.end, True, False, mae=False)[-1]
        self.assertEqual((a["skipped"], a["eq"]), (0, 1720.0))

    def test_breach_is_counted_only_when_the_limit_is_ignored(self):
        t = tape([("2026-03-02 10:00", "2026-03-02 11:00", -480, -480, 0, 250)])
        self.assertEqual(c.chain(t, self.start, "RR", self.end, True, False, mae=False)[-1]["breaches"], 1)
        a = c.chain(t, self.start, "RR", self.end, True, False, mae=True)[-1]
        self.assertEqual((a["breaches"], a["skipped"]), (0, 1))


class RouterGateTests(unittest.TestCase):
    period = Period("test", pd.Timestamp("2023-01-02"), pd.Timestamp("2023-01-04"), "test")

    @staticmethod
    def offers(risk, mae):
        return pd.DataFrame([dict(offer_id=0, Entry_time=pd.Timestamp("2023-01-02 10:00"),
                                  Exit_time=pd.Timestamp("2023-01-02 11:00"), net=10.0,
                                  MAE=float(mae), MFE=10.0, stop_risk=float(risk))])

    def route(self, offers, gate):
        return simulate_route(offers, self.period,
                              RouteCfg(k=2, copies=1, policy="max_headroom", replacement_reserve=0,
                                       split=1.0, mae_limit=gate),
                              Harvest("none"), Rule(dd=1_000, frozen_floor=0, cost=20))

    def test_offer_over_every_seat_limit_is_refused(self):
        on = self.route(self.offers(400, -1), True)               # limit 30% x $1,000 = $300
        self.assertEqual((on["filled_copies"], on["mae_refused_copies"]), (0, 1))
        off = self.route(self.offers(400, -1), False)
        self.assertEqual((off["filled_copies"], off["mae_refused_copies"]), (1, 0))

    def test_breach_is_counted_when_the_limit_is_ignored(self):
        self.assertEqual(self.route(self.offers(400, -350), False)["mae_breaches"], 1)
        self.assertEqual(self.route(self.offers(200, -150), True)["mae_breaches"], 0)


@unittest.skipIf(sv is None, "every-candle study needs MT5_Redgreen_tester")
class EveryCandleGateTests(unittest.TestCase):
    def setUp(self):
        self.quotes = sv.QUOTES
        sv.QUOTES = np.full(32, 100.0)          # flat prices: no open profit or loss

    def tearDown(self):
        sv.QUOTES = self.quotes

    @staticmethod
    def legs(sp, ep, xp, risk, book):
        n = len(sp)
        return {"sp": np.array(sp), "ep": np.array(ep), "xp": np.array(xp),
                "entry": np.full(n, 100.0), "net": np.full(n, 10.0), "sday": np.full(n, 20260302),
                "xday": np.full(n, 20260302), "book": np.array(book), "risk": np.array(risk, dtype=float)}

    def test_one_account_counts_the_stop_risk_of_every_open_contract(self):
        # $300 open, then $200 more would be $500 > $450; after the first exits, $200 fits.
        L = self.legs([0, 4, 12], [1, 5, 13], [8, 10, 16], [300, 200, 200], ["RTL", "GG", "RTL"])
        a = sv.single(L, 0, 1500.0, False, mae=True)[0][0]
        self.assertEqual((a.refused, a.trades, a.eq), ([4], 2, 20.0))
        a = sv.single(L, 0, 1500.0, False, mae=False)[0][0]
        self.assertEqual((a.refused, a.trades, a.eq), ([], 3, 30.0))

    def test_routed_order_over_the_seat_limit_is_missed(self):
        L = self.legs([0], [1], [8], [500], ["RTL"])
        accounts, missed, _ = sv.routed(L, {"RTL": 1}, 0, 1500.0, False, mae=True)
        self.assertEqual((missed, accounts[0].refused, accounts[0].trades), (1, [0], 0))
        accounts, missed, _ = sv.routed(L, {"RTL": 1}, 0, 1500.0, False, mae=False)
        self.assertEqual((missed, accounts[0].trades), (0, 1))


if __name__ == "__main__":
    unittest.main()
